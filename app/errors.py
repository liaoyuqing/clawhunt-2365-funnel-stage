from __future__ import annotations

from typing import Any

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class ApiError(Exception):
    """Business error carrying a stable machine readable code."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        missing: list[dict[str, str]] | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.missing = missing or []
        self.extra = extra or {}

    def body(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "code": self.code,
            "message": self.message,
            "missing": self.missing,
        }
        payload.update(self.extra)
        return payload


async def api_error_handler(_: Request, exc: ApiError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content=exc.body())


async def validation_error_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    missing = []
    for item in exc.errors():
        loc = ".".join(str(part) for part in item.get("loc", ()) if part != "body")
        missing.append(
            {
                "code": "INVALID_FIELD",
                "message": "字段 " + (loc or "body") + " 校验未通过：" + str(item.get("msg", "")),
            }
        )
    return JSONResponse(
        status_code=422,
        content={
            "code": "REQUEST_VALIDATION_FAILED",
            "message": "请求参数校验未通过",
            "missing": missing,
        },
    )
