import os

# Keep the test suite isolated and independent of Docker/PostgreSQL.
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("APP_SECRET_KEY", "test-secret-key-with-enough-entropy-for-tests-123456")
os.environ.setdefault("DEMO_USER_EMAIL", "admin@demo.local")
os.environ.setdefault("DEMO_USER_PASSWORD", "DemoPass123!")

import pytest
from fastapi.testclient import TestClient

from app.database import Base, engine
from app.main import app


@pytest.fixture
def client():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with TestClient(app) as test_client:
        yield test_client
    Base.metadata.drop_all(bind=engine)


@pytest.fixture
def auth_headers(client):
    response = client.post("/api/auth/login", json={
        "email": "admin@demo.local",
        "password": "DemoPass123!",
    })
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture
def account_ids(client, auth_headers):
    response = client.get("/api/accounts", headers=auth_headers)
    assert response.status_code == 200
    return [account["id"] for account in response.json()]
