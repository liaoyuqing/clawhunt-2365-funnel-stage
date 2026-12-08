from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.enums import Stage


class MissingItem(BaseModel):
    code: str = Field(..., description="机器可读的缺失项编码，前端据此定位引导动作")
    message: str = Field(..., description="中文提示，可直接展示给业务员")


class StageTransitionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    target_stage: Stage = Field(
        ...,
        description=(
            "目标阶段。合法值 new/contacted/visited/quoted/negotiating/contracted/lost；"
            "signed 为系统签约流程专属阶段，人工调用会被拒绝"
        ),
    )
    reason: str | None = Field(
        default=None,
        max_length=500,
        description="流转说明；后退或标记流失时必填，去掉空白后不少于 10 个字",
    )
    lost_reason_code: str | None = Field(
        default=None,
        max_length=32,
        description=(
            "流失原因编码，target_stage=lost 时必填："
            "PRICE/LOCATION/COMPETITOR/NO_BUDGET/TIMING/OTHER"
        ),
    )
    expected_version: int = Field(
        ...,
        ge=1,
        le=2147483647,
        description="客户端读到的线索版本号，用于乐观锁；与库中 version 不一致时返回 409",
    )


class StageTransitionResponse(BaseModel):
    lead_id: uuid.UUID
    from_stage: Stage
    stage: Stage = Field(..., description="流转后的新阶段")
    version: int = Field(..., description="流转后的新版本号，等于流转前 version 加一")
    trigger: str = Field("manual", description="阶段日志触发来源，本接口固定为 manual")
    stage_log_id: uuid.UUID = Field(..., description="本次写入的阶段日志 id")
    updated_at: datetime


class StageCheckResponse(BaseModel):
    lead_id: uuid.UUID
    current_stage: Stage
    current_version: int
    target_stage: Stage
    allowed: bool = Field(
        ..., description="true 表示前端可以把卡片放到该列；false 时看 code 与 missing"
    )
    code: str | None = Field(None, description="不允许时的机器可读原因编码")
    missing: list[MissingItem] = Field(default_factory=list)
    reason_required: bool = Field(..., description="本次流转是否需要填写 reason")
    lost_reason_code_required: bool = Field(
        ..., description="本次流转是否必须填写 lost_reason_code"
    )


class ApiErrorBody(BaseModel):
    code: str
    message: str
    missing: list[MissingItem] = Field(default_factory=list)
    current_stage: Stage | None = None
    current_version: int | None = None
