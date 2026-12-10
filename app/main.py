from fastapi import FastAPI

from app.api.links import router as links_router
from app.api.auth import router as auth_router
from app.core.config import settings

app = FastAPI(
    title=settings.app_name,
    description="A URL shortener with analytics",
    version="1.0.0"
    )

@app.get("/health")
async def health():
    return {
        "status": "ok", 
        "service": "link-shortener",
        }


app.include_router(links_router)
app.include_router(auth_router)
