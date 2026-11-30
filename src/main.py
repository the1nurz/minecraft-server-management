from fastapi import FastAPI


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
