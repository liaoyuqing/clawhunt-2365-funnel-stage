from __future__ import annotations

from enum import Enum


class Stage(str, Enum):
    NEW = "new"
    CONTACTED = "contacted"
    VISITED = "visited"
    QUOTED = "quoted"
    NEGOTIATING = "negotiating"
    CONTRACTED = "contracted"
    LOST = "lost"
    SIGNED = "signed"


class StaffRole(str, Enum):
    CONSULTANT = "consultant"
    SUPERVISOR = "supervisor"
    CLUB_MANAGER = "club_manager"


class DataScope(str, Enum):
    SITE = "site"
    ORG = "org"


class PoolState(str, Enum):
    OWNED = "owned"
    PUBLIC = "public"


class VisitStatus(str, Enum):
    SCHEDULED = "scheduled"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class QuoteStatus(str, Enum):
    DRAFT = "draft"
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    REJECTED = "rejected"


class ContractStatus(str, Enum):
    DRAFT = "draft"
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"


class LogTrigger(str, Enum):
    MANUAL = "manual"
    SYSTEM = "system"


LOST_REASON_CODES = (
    "PRICE",
    "LOCATION",
    "COMPETITOR",
    "NO_BUDGET",
    "TIMING",
    "OTHER",
)

REACTIVATION_ROLES = (StaffRole.SUPERVISOR, StaffRole.CLUB_MANAGER)

