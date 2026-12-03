from fastapi import FastAPI

from app.core.config import settings

app = FastAPI(
    title="settings.app_name",
    description="A URL shortener with analytics",
    version="1.0.0"
    )


@app.get("/health")
async def health():
    return {
        "status": "ok", 
        "service": "link-shortener",
        }
