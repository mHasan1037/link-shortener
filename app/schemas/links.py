from pydantic import AnyHttpUrl, BaseModel, Field


class LinkCreate(BaseModel):
    original_url: AnyHttpUrl


class LinkRead(BaseModel):
    id: int
    original_url: AnyHttpUrl
    short_code: str

    model_config = {"from_attributes": True}


class LinkBulkCreate(BaseModel):
    links: list[LinkCreate] = Field(min_length=1, max_length=100)


class LinkPage(BaseModel):
    items: list[LinkRead]
    next_cursor: int | None
