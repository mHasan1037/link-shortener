from pydantic import AnyHttpUrl, BaseModel


class LinkCreate(BaseModel):
    original_url: AnyHttpUrl
    # Temporary until JWT authentication supplies the owner from the request.
    user_id: int


class LinkRead(BaseModel):
    id: int
    original_url: AnyHttpUrl
    short_code: str

    model_config = {"from_attributes": True}
