from fastapi import FastAPI

from app.api.links import router as links_router
from app.api.auth import router as auth_router
from app.core.config import settings
from app.core.rate_limit import rate_limit_request
from app.services.redis_client import redis_client

app = FastAPI(
    title=settings.app_name,
    description="A URL shortener with analytics",
    version="1.0.0"
    )

app.middleware("http")(rate_limit_request)


@app.on_event("shutdown")
async def close_redis():
    await redis_client.aclose()

@app.get("/health")
async def health():
    return {
        "status": "ok", 
        "service": "link-shortener",
        }


app.include_router(links_router)
app.include_router(auth_router)
