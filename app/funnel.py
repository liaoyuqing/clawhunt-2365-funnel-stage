from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.enums import QuoteStatus, Stage, VisitStatus
from app.models import SalesContract, SalesLead, SalesQuote, SalesVisit

STAGE_ORDER: dict[Stage, int] = {
    Stage.NEW: 0,
    Stage.CONTACTED: 1,
    Stage.VISITED: 2,
    Stage.QUOTED: 3,
    Stage.NEGOTIATING: 4,
    Stage.CONTRACTED: 5,
}


def is_backward(current: Stage, target: Stage) -> bool:
    """True only for a real retreat inside the funnel; signed/lost are handled elsewhere."""
    if current is Stage.LOST or target is Stage.SIGNED:
        return False
    if current not in STAGE_ORDER or target not in STAGE_ORDER:
        return False
    return STAGE_ORDER[target] < STAGE_ORDER[current]


def requires_reason(current: Stage, target: Stage) -> bool:
    if target is Stage.SIGNED:
        return False
    if target is Stage.LOST or current is Stage.LOST:
        return True
    return is_backward(current, target)


def _count(db: Session, stmt) -> int:
    value = db.scalar(stmt)
    return int(value or 0)


def collect_prerequisite_missing(
    db: Session, lead: SalesLead, target: Stage
) -> list[dict[str, str]]:
    """Return the missing prerequisites for a forward move to the target stage.

    Backward moves and moves to lost do not re-check prerequisites: the
    historical records that justified the earlier stage are still in place.
    """
    if target is Stage.LOST:
        return []
    missing: list[dict[str, str]] = []

    visit_count = _count(
        db,
        select(func.count())
        .select_from(SalesVisit)
        .where(
            SalesVisit.lead_id == lead.id,
            SalesVisit.deleted_at.is_(None),
            SalesVisit.status.in_(
                [VisitStatus.SCHEDULED.value, VisitStatus.COMPLETED.value]
            ),
        ),
    )
    quote_any_count = _count(
        db,
        select(func.count())
        .select_from(SalesQuote)
        .where(
            SalesQuote.lead_id == lead.id,
            SalesQuote.deleted_at.is_(None),
            SalesQuote.status.in_(
                [QuoteStatus.PENDING_APPROVAL.value, QuoteStatus.APPROVED.value]
            ),
        ),
    )
    approved_quote_count = _count(
        db,
        select(func.count())
        .select_from(SalesQuote)
        .where(
            SalesQuote.lead_id == lead.id,
            SalesQuote.deleted_at.is_(None),
            SalesQuote.status == QuoteStatus.APPROVED.value,
        ),
    )
    approved_contract_count = _count(
        db,
        select(func.count())
        .select_from(SalesContract)
        .where(
            SalesContract.lead_id == lead.id,
            SalesContract.deleted_at.is_(None),
            SalesContract.status == "approved",
        ),
    )

    if target in (Stage.VISITED, Stage.QUOTED, Stage.NEGOTIATING, Stage.CONTRACTED):
        if visit_count == 0:
            missing.append({"code": "VISIT_NOT_CREATED", "message": "需先创建参观预约"})
    if target in (Stage.QUOTED, Stage.NEGOTIATING, Stage.CONTRACTED):
        if quote_any_count == 0:
            missing.append({"code": "QUOTE_NOT_CREATED", "message": "需先创建报价单"})
    if target in (Stage.NEGOTIATING, Stage.CONTRACTED):
        if approved_quote_count == 0:
            missing.append(
                {"code": "QUOTE_NOT_APPROVED", "message": "需有审批通过的报价单"}
            )
    if target is Stage.CONTRACTED:
        if approved_contract_count == 0:
            missing.append(
                {"code": "CONTRACT_NOT_APPROVED", "message": "需有审批通过的合同"}
            )
    return missing