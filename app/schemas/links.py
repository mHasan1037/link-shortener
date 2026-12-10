from pydantic import AnyHttpUrl, BaseModel


class LinkCreate(BaseModel):
    original_url: AnyHttpUrl


class LinkRead(BaseModel):
    id: int
    original_url: AnyHttpUrl
    short_code: str

    model_config = {"from_attributes": True}
