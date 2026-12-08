import json
from collections.abc import Callable, Coroutine
from typing import Any, NoReturn

from fastapi import Request, Response
from fastapi.routing import APIRoute
from pydantic import BaseModel


class ErrorResponse(BaseModel):
    detail: str


class ValidationIssue(BaseModel):
    loc: list[str | int]
    msg: str
    type: str


class ValidationErrorResponse(BaseModel):
    detail: list[ValidationIssue]


def error_response(description: str) -> dict[str, Any]:
    return {"description": description, "model": ErrorResponse}


COMMON_ERRORS = {
    422: {"description": "Помилка валідації запиту", "model": ValidationErrorResponse},
    500: error_response("Внутрішня помилка сервера"),
}
BODY_DECODING_ERROR = error_response("Тіло запиту неможливо декодувати")


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for key, value in pairs:
        if key in values:
            raise json.JSONDecodeError("Duplicate object key", "", 0)
        values[key] = value
    return values


def _reject_non_json_constant(_value: str) -> NoReturn:
    raise json.JSONDecodeError("Non-standard numeric constant", "", 0)


class _JsonRequest(Request):
    async def json(self) -> Any:
        if not hasattr(self, "_json"):
            self._json = json.loads(
                await self.body(), object_pairs_hook=_unique_keys, parse_constant=_reject_non_json_constant,
            )
        return self._json


class JsonBodyRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()
        if self.body_field is None:
            return handler

        async def handle(request: Request) -> Response:
            return await handler(_JsonRequest(request.scope, request.receive))

        return handle
