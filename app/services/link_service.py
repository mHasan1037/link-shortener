from uuid import uuid4

from app.db.models import Link

_BASE62 = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"


def encode_id_base62(value: int) -> str:
    """Encode a positive database ID as a compact, URL-safe base62 string."""
    if value < 0:
        raise ValueError("value must be non-negative")
    if value == 0:
        return _BASE62[0]

    chars: list[str] = []
    while value:
        value, remainder = divmod(value, len(_BASE62))
        chars.append(_BASE62[remainder])
    return "".join(reversed(chars))


async def create_link(session, original_url: str, user_id: int) -> Link:
    """Insert a link, then derive its short code from the assigned primary key."""
    # The column is NOT NULL and uniquely indexed, so use a unique temporary
    # value for the initial INSERT before the generated primary key is known.
    link = Link(
        original_url=original_url,
        short_code=f"p{uuid4().hex[:12]}",
        user_id=user_id,
    )
    session.add(link)
    await session.flush()
    link.short_code = encode_id_base62(link.id)
    await session.commit()
    await session.refresh(link)
    return link
