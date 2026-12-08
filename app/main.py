from __future__ import annotations

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError

from app.api.leads_stage import router as leads_router
from app.errors import ApiError, api_error_handler, validation_error_handler

DESCRIPTION = (
    "会员空间平台 · 招商线索漏斗阶段流转与预校验（S3-SALES-014）。\n\n"
    "两个接口共用同一套判定逻辑：POST 写库并做乐观锁，GET stage-check 只预校验不写库。"
    "所有查询都经过招商数据范围过滤（org_id + site_id，会所级隔离），公海线索不可流转。"
)

app = FastAPI(
    title="会员空间平台 · 招商线索漏斗阶段接口",
    version="1.0.0",
    description=DESCRIPTION,
    openapi_tags=[{"name": "sales-stage", "description": "线索阶段流转与预校验"}],
)
app.add_exception_handler(ApiError, api_error_handler)
app.add_exception_handler(RequestValidationError, validation_error_handler)
app.include_router(leads_router)


@app.get("/healthz", tags=["ops"], summary="健康检查")
def healthz() -> dict[str, str]:
    return {"status": "ok"}
