"""Custom exception classes and FastAPI exception handlers."""
from __future__ import annotations
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


class FinShieldError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        self.message = message
        self.status_code = status_code
        super().__init__(message)

class NotFoundError(FinShieldError):
    def __init__(self, resource: str, resource_id: str = ""):
        super().__init__(f"{resource} not found: {resource_id}", status_code=404)

class PermissionError(FinShieldError):
    def __init__(self, action: str = ""):
        super().__init__(f"Permission denied: {action}", status_code=403)

class ValidationError(FinShieldError):
    def __init__(self, message: str):
        super().__init__(message, status_code=422)


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(FinShieldError)
    async def finshield_error_handler(request: Request, exc: FinShieldError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})

    @app.exception_handler(Exception)
    async def generic_error_handler(request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(status_code=500, content={"detail": "Internal server error"})
