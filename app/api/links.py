import hashlib
import json

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.config import settings
from app.db.models import Click, IdempotencyKey, Link, User
from app.db.session import get_db
from app.schemas.links import LinkBulkCreate, LinkCreate, LinkPage, LinkRead
from app.services.cache import cache_url, get_cached_url
from app.services.events import click_events, make_click_event
from app.services.link_service import create_link

router = APIRouter(tags=["links"])


@router.get("/links/{link_id}/stats")
async def link_stats(
    link_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    owned_link = await session.execute(
        select(Link.id).where(Link.id == link_id, Link.user_id == current_user.id)
    )
    if owned_link.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Link not found")

    total_result = await session.execute(
        select(func.count(Click.id)).where(Click.link_id == link_id)
    )
    daily_result = await session.execute(
        select(func.date_trunc("day", Click.clicked_at).label("day"), func.count(Click.id))
        .where(Click.link_id == link_id)
        .group_by("day")
        .order_by("day")
    )
    referrer_result = await session.execute(
        select(Click.referrer, func.count(Click.id).label("clicks"))
        .where(Click.link_id == link_id, Click.referrer.is_not(None))
        .group_by(Click.referrer)
        .order_by(func.count(Click.id).desc(), Click.referrer)
        .limit(10)
    )
    return {
        "link_id": link_id,
        "total_clicks": total_result.scalar_one(),
        "clicks_per_day": [
            {"day": day.isoformat(), "clicks": count}
            for day, count in daily_result.all()
        ],
        "top_referrers": [
            {"referrer": referrer, "clicks": count}
            for referrer, count in referrer_result.all()
        ],
    }


@router.post("/links", response_model=LinkRead, status_code=status.HTTP_201_CREATED)
async def create_short_link(
    payload: LinkCreate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key", min_length=1, max_length=255),
):
    request_data = {"original_url": str(payload.original_url)}
    request_hash = hashlib.sha256(json.dumps(request_data, sort_keys=True).encode()).hexdigest()
    if idempotency_key:
        existing = await session.execute(select(IdempotencyKey).where(
            IdempotencyKey.user_id == current_user.id, IdempotencyKey.key == idempotency_key
        ))
        record = existing.scalar_one_or_none()
        if record:
            if record.request_hash != request_hash:
                raise HTTPException(status_code=409, detail="Idempotency-Key was used with a different request")
            return record.response

    try:
        link = await create_link(session, request_data["original_url"], current_user.id)
        result = LinkRead.model_validate(link).model_dump(mode="json")
        if idempotency_key:
            session.add(IdempotencyKey(user_id=current_user.id, key=idempotency_key,
                                       request_hash=request_hash, response=result))
        await session.commit()
        return result
    except Exception:
        await session.rollback()
        raise


@router.get("/links", response_model=LinkPage)
async def list_links(
    cursor: int | None = Query(default=None, gt=0),
    limit: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    statement = select(Link).where(Link.user_id == current_user.id)
    if cursor is not None:
        statement = statement.where(Link.id < cursor)
    statement = statement.order_by(Link.id.desc()).limit(limit + 1)
    result = await session.execute(statement)
    rows = result.scalars().all()
    has_more = len(rows) > limit
    rows = rows[:limit]
    return LinkPage(items=rows, next_cursor=rows[-1].id if has_more and rows else None)


@router.post("/links/bulk", response_model=list[LinkRead], status_code=status.HTTP_201_CREATED)
async def create_bulk_links(
    payload: LinkBulkCreate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        links = []
        for item in payload.links:
            links.append(await create_link(session, str(item.original_url), current_user.id))
        await session.commit()
        return links
    except Exception:
        await session.rollback()
        raise


@router.get("/{code}")
async def redirect_short_link(
    code: str,
    request: Request,
    session: AsyncSession = Depends(get_db),
):
    cached_url = await get_cached_url(code)
    if cached_url is not None:
        click_events.publish(make_click_event(
            code,
            request.client.host if request.client else None,
            request.headers.get("user-agent"),
            request.headers.get("referer"),
        ))
        return RedirectResponse(url=cached_url, status_code=status.HTTP_302_FOUND)
    result = await session.execute(select(Link).where(Link.short_code == code))
    link = result.scalar_one_or_none()
    if link is None or not link.is_active:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Link not found")
    await cache_url(code, link.original_url, settings.REDIRECT_CACHE_TTL_SECONDS)
    click_events.publish(make_click_event(
        code,
        request.client.host if request.client else None,
        request.headers.get("user-agent"),
        request.headers.get("referer"),
    ))
    return RedirectResponse(url=link.original_url, status_code=status.HTTP_302_FOUND)
