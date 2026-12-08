from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_staff
from app.enums import Stage
from app.models import SalesStaff
from app.schemas import (
    MissingItem,
    StageCheckResponse,
    StageTransitionRequest,
    StageTransitionResponse,
)
from app.services.stage_service import apply_transition, evaluate, load_lead_in_scope

router = APIRouter(prefix="/api/sales/leads", tags=["sales-stage"])

ERROR_RESPONSES = {
    401: {"model": dict, "description": "缺少或非法的调用人身份"},
    403: {"model": dict, "description": "角色无权执行本次流转（lost 重新激活仅主管与会所负责人）"},
    404: {"model": dict, "description": "线索不存在或不在招商数据范围内"},
    409: {"model": dict, "description": "expected_version 与库中版本不一致，返回当前阶段与版本"},
    422: {"model": dict, "description": "缺少前置条件，返回 missing 列表（code + 中文提示）"},
}


@router.post(
    "/{lead_id}/stage",
    response_model=StageTransitionResponse,
    responses=ERROR_RESPONSES,
    summary="流转线索的漏斗阶段（看板拖拽落位）",
    description=(
        "把一条线索从当前阶段移动到 target_stage，成功后 stage 更新、version 加一、"
        "写入一条 trigger=manual 的阶段日志。\n\n"
        "拒绝规则与错误码：\n"
        "- 422 STAGE_PREREQUISITE_MISSING：缺少前置条件，missing 每项含 code 与中文提示，"
        "如 VISIT_NOT_CREATED「需先创建参观预约」、QUOTE_NOT_APPROVED「需有审批通过的报价单」；\n"
        "- 422 STAGE_SIGNED_SYSTEM_ONLY：signed 只由系统签约流程写入，人工流转一律拒绝；\n"
        "- 422 LEAD_IN_PUBLIC_POOL：公海线索不可流转，需先认领；\n"
        "- 422 REASON_INVALID：后退或标记 lost 时 reason 去空白后不足 10 个字；\n"
        "- 422 LOST_REASON_CODE_INVALID：target_stage=lost 时 lost_reason_code 缺失或不在枚举内；\n"
        "- 409 LEAD_VERSION_CONFLICT：expected_version 过期，响应附 current_stage 与 current_version；\n"
        "- 403 STAGE_REACTIVATION_FORBIDDEN：顾问把 lost 线索重新激活为 new；\n"
        "- 404 LEAD_NOT_FOUND：线索不存在，或不在调用人的招商数据范围内。"
    ),
)
def transition_stage(
    lead_id: uuid.UUID,
    payload: StageTransitionRequest,
    db: Session = Depends(get_db),
    staff: SalesStaff = Depends(get_current_staff),
) -> StageTransitionResponse:
    lead = load_lead_in_scope(db, lead_id, staff)
    result = apply_transition(db, lead, staff, payload)
    return StageTransitionResponse(
        lead_id=result.lead_id,
        from_stage=Stage(result.from_stage),
        stage=Stage(result.stage),
        version=result.version,
        trigger="manual",
        stage_log_id=result.stage_log_id,
        updated_at=result.updated_at,
    )


@router.get(
    "/{lead_id}/stage-check",
    response_model=StageCheckResponse,
    responses={401: {"model": dict}, 404: {"model": dict}},
    summary="预校验：这条线索能否流转到目标阶段（不写库）",
    description=(
        "只做预校验，供看板拖拽悬停时提示能否放下：不修改 stage/version，不写阶段日志，"
        "整个请求在一个 READ ONLY 事务里执行，任何写入都会直接报错。\n\n"
        "返回 allowed 表示能否放下；不能放下时 code 给出原因（与写接口一致："
        "STAGE_PREREQUISITE_MISSING / STAGE_SIGNED_SYSTEM_ONLY / LEAD_IN_PUBLIC_POOL / "
        "STAGE_REACTIVATION_FORBIDDEN / STAGE_FROM_LOST_INVALID / STAGE_SAME_AS_CURRENT），"
        "missing 给出缺失项，reason_required 与 lost_reason_code_required 告诉前端要不要展开输入框。"
    ),
)
def stage_check(
    lead_id: uuid.UUID,
    target: Stage = Query(
        ...,
        description="悬停时想放下的目标阶段；signed 会被判为不允许（系统专属阶段）",
    ),
    db: Session = Depends(get_db),
    staff: SalesStaff = Depends(get_current_staff),
) -> StageCheckResponse:
    # Hard guarantee for the read-only contract: this transaction cannot write.
    db.execute(text("SET TRANSACTION READ ONLY"))
    lead = load_lead_in_scope(db, lead_id, staff)
    result = evaluate(
        db,
        lead,
        staff,
        target,
        reason=None,
        lost_reason_code=None,
        check_reason=False,
    )
    return StageCheckResponse(
        lead_id=lead.id,
        current_stage=Stage(lead.stage),
        current_version=lead.version,
        target_stage=target,
        allowed=result.allowed,
        code=result.code,
        missing=[MissingItem(**item) for item in result.missing],
        reason_required=result.reason_required,
        lost_reason_code_required=result.lost_reason_code_required,
    )
