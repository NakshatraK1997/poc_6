"""One error shape for the whole API: {"detail": {"code", "message", "issues"?, ...}} (api-design.md section 1)."""
from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy.exc import DBAPIError, OperationalError

from app.finance.scope import FinanceError
from app.finance.validation import EngineValidationError
from app.services.llm import LLMNotConfiguredError
from app.services.structured import AgentError

log = logging.getLogger("poc6")

_RANGE = {"greater_than", "greater_than_equal", "less_than", "less_than_equal", "decimal_max_digits", "decimal_whole_digits",
          "decimal_max_places", "multiple_of", "finite_number"}


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, issues: list[dict] | None = None, **extra: Any) -> None:
        super().__init__(message)
        self.status, self.code, self.message, self.issues, self.extra = status, code, message, issues, extra

    def body(self) -> dict:
        detail: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.issues:
            detail["issues"] = self.issues
        detail.update(self.extra)
        return {"detail": detail}


def not_found(what: str) -> ApiError:
    return ApiError(404, "not_found", f"{what} not found")


def conflict(code: str, message: str, **extra: Any) -> ApiError:
    return ApiError(409, code, message, **extra)


def unprocessable(code: str, message: str, path: str | None = None) -> ApiError:
    issue = {"severity": "error", "code": code, "message": message, **({"path": path} if path else {})}
    return ApiError(422, code, message, [issue])


def _format_path(loc: list) -> str:
    """('items', 1, 'amount') -> 'items[1].amount' (the notation of api-design.md validation issues)."""
    out = ""
    for part in loc:
        if isinstance(part, int):
            out += f"[{part}]"
        else:
            out += f".{part}" if out else str(part)
    return out


def issues_from_pydantic(errors: list[dict], prefix: str = "") -> list[dict]:
    """Translate pydantic errors into validation issues with the stable codes of api-design.md."""
    out = []
    for e in errors:
        kind = e.get("type", "")
        ctx = e.get("ctx") or {}
        path = _format_path([p for p in e.get("loc", ()) if p not in ("body", "query")]) or ctx.get("path", "")
        if kind in _RANGE:
            code = "value.out_of_range"
        elif kind == "string_too_long":
            code = "value.too_long"
        elif kind == "string_too_short":
            code = "value.too_short"
        elif kind in ("enum", "literal_error"):
            code = "enum.invalid"
        elif kind == "too_long":
            code = "limit.exceeded"
        elif kind == "missing":
            code = "field.required"
        elif kind == "extra_forbidden":
            code = "field.unknown"
        elif kind == "string_pattern_mismatch":
            code = "value.invalid_format"
        elif "." in kind:  # custom rule raised with PydanticCustomError(code, ...)
            code = kind
        else:
            code = "value.invalid"
        message = e.get("msg", "invalid value")
        out.append({"severity": "error", "code": code, "path": f"{prefix}{path}", "message": message})
    return out


def api_error_from_validation(exc: ValidationError | RequestValidationError, prefix: str = "") -> ApiError:
    issues = issues_from_pydantic(exc.errors(include_url=False, include_context=True, include_input=False)
                                  if isinstance(exc, ValidationError) else exc.errors(), prefix)
    first = issues[0] if issues else {"code": "validation_failed", "message": "invalid request"}
    code = first["code"] if len(issues) == 1 else "validation_failed"
    return ApiError(422, code, first["message"] if len(issues) == 1 else f"{len(issues)} validation errors", issues)


def install(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api(_: Request, exc: ApiError):
        return JSONResponse(exc.body(), status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    async def _request(_: Request, exc: RequestValidationError):
        err = api_error_from_validation(exc)
        return JSONResponse(err.body(), status_code=422)

    @app.exception_handler(EngineValidationError)
    async def _engine_validation(_: Request, exc: EngineValidationError):
        issues = [i.as_dict() for i in exc.issues]
        return JSONResponse({"detail": {"code": "validation_failed", "message": str(exc), "issues": issues}}, status_code=422)

    @app.exception_handler(FinanceError)
    async def _finance(_: Request, exc: FinanceError):
        return JSONResponse({"detail": {"code": exc.code, "message": str(exc)}}, status_code=exc.http_status)

    @app.exception_handler(LLMNotConfiguredError)
    async def _llm_not_configured(_: Request, exc: LLMNotConfiguredError):
        return JSONResponse({"detail": {"code": "llm_not_configured", "message": str(exc)}}, status_code=503)

    @app.exception_handler(AgentError)
    async def _agent(_: Request, exc: AgentError):
        return JSONResponse({"detail": {"code": exc.code, "message": str(exc)}}, status_code=exc.http_status)

    @app.exception_handler(OperationalError)
    async def _db_down(_: Request, exc: OperationalError):
        log.error("database unavailable: %s", type(exc).__name__)
        return JSONResponse({"detail": {"code": "database_unavailable", "message": "The database is unavailable"}}, status_code=503)

    @app.exception_handler(DBAPIError)
    async def _db_error(_: Request, exc: DBAPIError):
        log.error("database error: %s", type(exc.orig).__name__)  # never log statements or parameters
        return JSONResponse({"detail": {"code": "database_error", "message": "The database rejected the request"}}, status_code=500)

    @app.exception_handler(Exception)
    async def _unexpected(_: Request, exc: Exception):
        log.error("unhandled error: %s", type(exc).__name__)
        return JSONResponse({"detail": {"code": "internal_error", "message": "Unexpected server error"}}, status_code=500)
