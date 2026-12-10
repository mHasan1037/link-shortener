from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.models import Link, User
from app.db.session import get_db
from app.schemas.links import LinkCreate, LinkRead
from app.services.link_service import create_link

router = APIRouter(tags=["links"])


@router.post("/links", response_model=LinkRead, status_code=status.HTTP_201_CREATED)
async def create_short_link(
    payload: LinkCreate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await create_link(session, str(payload.original_url), current_user.id)


@router.get("/{code}")
async def redirect_short_link(code: str, session: AsyncSession = Depends(get_db)):
    result = await session.execute(select(Link).where(Link.short_code == code))
    link = result.scalar_one_or_none()
    if link is None or not link.is_active:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Link not found")
    return RedirectResponse(url=link.original_url, status_code=status.HTTP_302_FOUND)
