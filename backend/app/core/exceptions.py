"""Exceptions métier et handlers globaux (erreurs 4xx/5xx au format JSON normalisé).

Objectif : ne jamais renvoyer de stack trace Python à l'utilisateur (fuite d'informations) et
garantir un format d'erreur unique : {"error": {"code": ..., "message": ..., "details": [...]}}.
"""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from ..schemas.chat import ErrorDetail, ErrorResponse

logger = logging.getLogger("cyberguard.errors")


class AppError(Exception):
    """Erreur métier dont le message est destiné à être montré à l'utilisateur."""

    status_code = 500
    code = "internal_error"

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class ServiceUnavailableError(AppError):
    status_code = 503
    code = "service_unavailable"


class LLMError(ServiceUnavailableError):
    code = "llm_unavailable"


class RetrieverError(ServiceUnavailableError):
    code = "retriever_unavailable"


def _error_response(status_code: int, code: str, message: str, details: list[dict] | None = None) -> JSONResponse:
    body = ErrorResponse(error=ErrorDetail(code=code, message=message, details=details))
    return JSONResponse(status_code=status_code, content=body.model_dump(exclude_none=True))


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        # On ne renvoie que l'emplacement, le message et le type : pas la valeur saisie ni le contexte.
        details = [{"loc": [str(p) for p in e["loc"]], "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
        return _error_response(422, "validation_error", "La requête est invalide.", details)

    @app.exception_handler(StarletteHTTPException)
    async def http_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        return _error_response(exc.status_code, f"http_{exc.status_code}", str(exc.detail))

    @app.exception_handler(AppError)
    async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
        logger.warning("Erreur métier %s : %s", exc.code, exc.message)
        return _error_response(exc.status_code, exc.code, exc.message)

    @app.exception_handler(Exception)
    async def unhandled_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Erreur non gérée sur %s %s", request.method, request.url.path)
        return _error_response(500, "internal_error", "Une erreur interne est survenue.")
