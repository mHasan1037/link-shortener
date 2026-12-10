import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_current_user
from app.api.links import get_db
from app.main import app


class FakeResult:
    def scalar_one_or_none(self):
        return None


class FakeSession:
    async def execute(self, statement):
        return FakeResult()


@pytest.fixture
def client():
    async def override_get_db():
        yield FakeSession()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_current_user, None)


def test_login_rejects_unknown_email(client):
    response = client.post(
        "/auth/login",
        json={"email": "unknown@example.com", "password": "some-password"},
    )

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_protected_link_creation_requires_authentication(client):
    response = client.post(
        "/links",
        json={"original_url": "https://example.com/path"},
    )

    assert response.status_code == 401


def test_protected_link_creation_rejects_invalid_token(client):
    response = client.post(
        "/links",
        json={"original_url": "https://example.com/path"},
        headers={"Authorization": "Bearer invalid.token.value"},
    )

    assert response.status_code == 401
