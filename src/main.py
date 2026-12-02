from fastapi import FastAPI, HTTPException

from src.database import is_database_available


app = FastAPI(title="Minecraft Server Management Backend")


@app.get("/")
def read_root() -> dict[str, str]:
    return {
        "project": "Minecraft Server Management Backend",
        "message": "Вітаємо в backend-системі управління ігровими серверами Minecraft!",
    }


@app.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/db", responses={503: {"description": "Database unavailable"}})
def database_health_check() -> dict[str, str]:
    if not is_database_available():
        raise HTTPException(status_code=503, detail="Database unavailable")
    return {"status": "ok"}
