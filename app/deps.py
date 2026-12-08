from __future__ import annotations

import uuid

from fastapi import Depends, Header
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import ApiError
from app.models import SalesStaff


def get_current_staff(
    x_actor_id: str | None = Header(
        default=None,
        alias="X-Actor-Id",
        description="调用人标识（sales_staff.id）。生产环境由统一登录态注入，本单先用请求头承接身份",
    ),
    db: Session = Depends(get_db),
) -> SalesStaff:
    if not x_actor_id:
        raise ApiError(
            401, "UNAUTHENTICATED", "缺少调用人标识，请通过统一登录态或 X-Actor-Id 请求头传入"
        )
    try:
        staff_id = uuid.UUID(x_actor_id)
    except (ValueError, AttributeError):
        raise ApiError(401, "UNAUTHENTICATED", "调用人标识格式不正确")
    staff = db.get(SalesStaff, staff_id)
    if staff is None or staff.deleted_at is not None:
        raise ApiError(401, "STAFF_NOT_FOUND", "调用人不存在或已停用")
    return staff
