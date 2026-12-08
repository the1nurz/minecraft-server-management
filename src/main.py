from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from src.api.analytics import router as analytics_router
from src.api.contracts import error_response
from src.api.players import router as players_router
from src.api.servers import router as servers_router
from src.database import is_database_available
from src.schemas.common import POSTGRES_BIGINT_MAX


class MinecraftAPI(FastAPI):
    def openapi(self) -> dict[str, Any]:
        schema = super().openapi()
        components = schema["components"]["schemas"]
        # FastAPI stores component bounds as floats, which rounds the BIGINT limit.
        components["ServerCreate"]["properties"]["owner_id"]["maximum"] = POSTGRES_BIGINT_MAX
        components["LeaveRequest"]["properties"]["session_id"]["maximum"] = POSTGRES_BIGINT_MAX
        return schema


app = MinecraftAPI(title="Minecraft Server Management Backend")
app.include_router(servers_router)
app.include_router(players_router)
app.include_router(analytics_router)


@app.exception_handler(RequestValidationError)
async def request_validation_error_handler(_request: Request, error: RequestValidationError) -> JSONResponse:
    details = [
        {
            "loc": item["loc"][:-1] if item["type"] == "extra_forbidden" else item["loc"],
            "msg": item["msg"],
            "type": item["type"],
        }
        for item in error.errors()
    ]
    return JSONResponse(status_code=422, content={"detail": details})


@app.get("/")
def read_root() -> dict[str, str]:
    return {
        "project": "Minecraft Server Management Backend",
        "message": "Вітаємо в backend-системі управління ігровими серверами Minecraft!",
    }


@app.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/db", responses={503: error_response("Database unavailable")})
def database_health_check() -> dict[str, str]:
    if not is_database_available():
        raise HTTPException(status_code=503, detail="Database unavailable")
    return {"status": "ok"}
