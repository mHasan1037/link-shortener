from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api.links import get_db
from app.api.deps import get_current_user
from app.main import app
from app.schemas.links import LinkCreate
from app.services.link_service import encode_id_base62


class FakeResult:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value


class FakeSession:
    def __init__(self, link=None):
        self.link = link
        self.added = None

    def add(self, value):
        self.added = value

    async def flush(self):
        self.added.id = 62

    async def commit(self):
        pass

    async def refresh(self, value):
        pass

    async def execute(self, statement):
        return FakeResult(self.link)


@pytest.fixture
def client_and_sessions():
    sessions = []

    async def override_get_db():
        session = sessions[-1] if sessions else FakeSession()
        if not sessions:
            sessions.append(session)
        yield session

    app.dependency_overrides[get_db] = override_get_db
    async def override_current_user():
        return SimpleNamespace(id=1)

    app.dependency_overrides[get_current_user] = override_current_user
    with TestClient(app) as client:
        yield client, sessions
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_current_user, None)


def test_create_link_generates_base62_code(client_and_sessions):
    client, sessions = client_and_sessions
    response = client.post(
        "/links",
        json={"original_url": "https://example.com/path"},
    )

    assert response.status_code == 201
    assert response.json()["short_code"] == "10"
    assert sessions[0].added.original_url == "https://example.com/path"
    assert encode_id_base62(62) == "10"


def test_create_link_rejects_non_http_urls(client_and_sessions):
    client, _ = client_and_sessions
    response = client.post(
        "/links",
        json={"original_url": "not-a-url"},
    )

    assert response.status_code == 422


def test_link_schema_rejects_unsupported_scheme():
    with pytest.raises(ValidationError):
        LinkCreate(original_url="ftp://example.com/file")


def test_redirect_returns_302(client_and_sessions):
    client, sessions = client_and_sessions
    sessions.append(
        FakeSession(
            link=SimpleNamespace(
                short_code="abc",
                original_url="https://example.com/target",
                is_active=True,
            )
        )
    )

    response = client.get("/abc", follow_redirects=False)

    assert response.status_code == 302
    assert response.headers["location"] == "https://example.com/target"


def test_redirect_unknown_code_returns_404(client_and_sessions):
    client, _ = client_and_sessions
    response = client.get("/missing", follow_redirects=False)

    assert response.status_code == 404
