from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.enums import (
    LOST_REASON_CODES,
    REACTIVATION_ROLES,
    DataScope,
    LogTrigger,
    PoolState,
    Stage,
)
from app.errors import ApiError
from app.funnel import collect_prerequisite_missing, is_backward, requires_reason
from app.models import SalesLead, SalesStageLog, SalesStaff
from app.schemas import StageTransitionRequest

REASON_MIN_LENGTH = 10
REASON_CODES = {"REASON_TOO_SHORT", "LOST_REASON_CODE_REQUIRED", "LOST_REASON_CODE_INVALID"}


@dataclass
class CheckResult:
    allowed: bool
    code: str | None = None
    message: str = ""
    missing: list[dict[str, str]] = field(default_factory=list)
    reason_required: bool = False
    lost_reason_code_required: bool = False
    status_code: int = 200
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class TransitionResult:
    lead_id: uuid.UUID
    from_stage: str
    stage: str
    version: int
    stage_log_id: uuid.UUID
    updated_at: datetime


def scope_conditions(staff: SalesStaff) -> list[Any]:
    """Data-scope filter applied to every lead lookup (club site isolation)."""
    conditions: list[Any] = [
        SalesLead.org_id == staff.org_id,
        SalesLead.deleted_at.is_(None),
    ]
    if staff.data_scope != DataScope.ORG.value:
        allowed_sites = [uuid.UUID(str(item)) for item in (staff.scope_site_ids or [])]
        if not allowed_sites:
            allowed_sites = [staff.site_id]
        conditions.append(SalesLead.site_id.in_(allowed_sites))
    return conditions


def load_lead_in_scope(db: Session, lead_id: uuid.UUID, staff: SalesStaff) -> SalesLead:
    stmt = select(SalesLead).where(SalesLead.id == lead_id, *scope_conditions(staff))
    lead = db.scalars(stmt).one_or_none()
    if lead is None:
        raise ApiError(404, "LEAD_NOT_FOUND", "线索不存在或不在你的招商数据范围内")
    return lead


def _reject(
    code: str,
    message: str,
    status_code: int,
    *,
    current: Stage,
    lead: SalesLead,
    reason_required: bool = False,
    lost_code_required: bool = False,
) -> CheckResult:
    return CheckResult(
        allowed=False,
        status_code=status_code,
        code=code,
        message=message,
        reason_required=reason_required,
        lost_reason_code_required=lost_code_required,
        extra={"current_stage": current.value, "current_version": lead.version},
    )


def evaluate(
    db: Session,
    lead: SalesLead,
    staff: SalesStaff,
    target: Stage,
    *,
    reason: str | None,
    lost_reason_code: str | None,
    expected_version: int | None = None,
    check_reason: bool = True,
) -> CheckResult:
    """Single decision function shared by the write endpoint and the precheck."""
    current = Stage(lead.stage)
    reason_required = requires_reason(current, target)
    lost_code_required = target is Stage.LOST

    if lead.pool_state == PoolState.PUBLIC.value:
        return _reject(
            "LEAD_IN_PUBLIC_POOL",
            "公海线索不可流转，请先认领后由归属人操作",
            422,
            current=current,
            lead=lead,
            reason_required=reason_required,
            lost_code_required=lost_code_required,
        )
    if target is Stage.SIGNED:
        return _reject(
            "STAGE_SIGNED_SYSTEM_ONLY",
            "signed 为系统签约流程专属阶段，不允许人工流转",
            422,
            current=current,
            lead=lead,
        )
    if current is Stage.LOST and target is not Stage.NEW:
        return _reject(
            "STAGE_FROM_LOST_INVALID",
            "lost 线索只能重新激活为 new，不能流转到其它阶段",
            422,
            current=current,
            lead=lead,
            reason_required=True,
        )
    if (
        current is Stage.LOST
        and target is Stage.NEW
        and staff.role not in {role.value for role in REACTIVATION_ROLES}
    ):
        return _reject(
            "STAGE_REACTIVATION_FORBIDDEN",
            "lost 线索重新激活仅主管与会所负责人可调用",
            403,
            current=current,
            lead=lead,
            reason_required=True,
        )
    if expected_version is not None and lead.version != expected_version:
        return _reject(
            "LEAD_VERSION_CONFLICT",
            "线索版本已变化，请刷新后重试",
            409,
            current=current,
            lead=lead,
        )
    if target is current:
        return _reject(
            "STAGE_SAME_AS_CURRENT",
            "目标阶段与当前阶段相同，无需流转",
            422,
            current=current,
            lead=lead,
            reason_required=reason_required,
            lost_code_required=lost_code_required,
        )

    missing: list[dict[str, str]] = []
    if check_reason and reason_required and len((reason or "").strip()) < REASON_MIN_LENGTH:
        missing.append(
            {
                "code": "REASON_TOO_SHORT",
                "message": "后退或标记流失时需填写不少于 10 个字的原因",
            }
        )
    if check_reason and lost_code_required:
        if not lost_reason_code:
            missing.append(
                {
                    "code": "LOST_REASON_CODE_REQUIRED",
                    "message": "标记流失时必须选择流失原因",
                }
            )
        elif lost_reason_code not in LOST_REASON_CODES:
            missing.append(
                {"code": "LOST_REASON_CODE_INVALID", "message": "流失原因不在允许的枚举值内"}
            )

    if target is not Stage.LOST and not is_backward(current, target):
        missing.extend(collect_prerequisite_missing(db, lead, target))

    if missing:
        reason_items = [item for item in missing if item["code"] in REASON_CODES]
        prereq_items = [item for item in missing if item["code"] not in REASON_CODES]
        if prereq_items:
            code = "STAGE_PREREQUISITE_MISSING"
        elif any(item["code"] == "REASON_TOO_SHORT" for item in reason_items):
            code = "REASON_INVALID"
        else:
            code = "LOST_REASON_CODE_INVALID"
        return CheckResult(
            allowed=False,
            status_code=422,
            code=code,
            message="目标阶段前置条件未满足",
            missing=missing,
            reason_required=reason_required,
            lost_reason_code_required=lost_code_required,
            extra={"current_stage": current.value, "current_version": lead.version},
        )

    return CheckResult(
        allowed=True,
        missing=[],
        reason_required=reason_required,
        lost_reason_code_required=lost_code_required,
        extra={"current_stage": current.value, "current_version": lead.version},
    )


def apply_transition(
    db: Session,
    lead: SalesLead,
    staff: SalesStaff,
    payload: StageTransitionRequest,
) -> TransitionResult:
    result = evaluate(
        db,
        lead,
        staff,
        payload.target_stage,
        reason=payload.reason,
        lost_reason_code=payload.lost_reason_code,
        expected_version=payload.expected_version,
    )
    if not result.allowed:
        raise ApiError(
            result.status_code,
            result.code or "STAGE_TRANSITION_REJECTED",
            result.message,
            missing=result.missing,
            extra=result.extra,
        )

    current = Stage(lead.stage)
    target = payload.target_stage
    version_before = lead.version
    now = datetime.now(timezone.utc)
    new_version = version_before + 1
    lost_code = payload.lost_reason_code if target is Stage.LOST else None
    lost_at = now if target is Stage.LOST else None

    stmt = (
        update(SalesLead)
        .where(
            SalesLead.id == lead.id,
            SalesLead.version == version_before,
            SalesLead.stage == lead.stage,
            SalesLead.deleted_at.is_(None),
        )
        .values(
            stage=target.value,
            version=new_version,
            updated_at=now,
            updated_by=staff.id,
            lost_reason_code=lost_code,
            lost_at=lost_at,
        )
    )
    rowcount = db.execute(stmt).rowcount
    if rowcount != 1:
        db.rollback()
        fresh = db.execute(
            select(SalesLead.stage, SalesLead.version).where(SalesLead.id == lead.id)
        ).one_or_none()
        raise ApiError(
            409,
            "LEAD_VERSION_CONFLICT",
            "线索已被其他同事修改，请刷新后重试",
            extra={
                "current_stage": fresh[0] if fresh else None,
                "current_version": fresh[1] if fresh else None,
            },
        )

    log = SalesStageLog(
        id=uuid.uuid4(),
        lead_id=lead.id,
        org_id=lead.org_id,
        site_id=lead.site_id,
        from_stage=current.value,
        to_stage=target.value,
        trigger=LogTrigger.MANUAL.value,
        actor_staff_id=staff.id,
        reason=(payload.reason or "").strip() or None,
        lost_reason_code=lost_code,
        version_before=version_before,
        version_after=new_version,
    )
    db.add(log)
    db.commit()

    return TransitionResult(
        lead_id=lead.id,
        from_stage=current.value,
        stage=target.value,
        version=new_version,
        stage_log_id=log.id,
        updated_at=now,
    )