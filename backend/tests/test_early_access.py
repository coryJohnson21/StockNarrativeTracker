import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql

from app.database import get_db
from app.routers import early_access


class FakeDb:
    def __init__(self):
        self.statements = []
        self.commits = 0

    async def execute(self, statement):
        self.statements.append(statement.compile(dialect=postgresql.dialect()))

    async def commit(self):
        self.commits += 1


@pytest.fixture
def db():
    return FakeDb()


@pytest.fixture
def client(db):
    app = FastAPI()
    app.include_router(early_access.router, prefix="/api")
    app.dependency_overrides[get_db] = lambda: db
    return TestClient(app)


def test_signup_is_normalized_and_saved(client, db):
    res = client.post("/api/early-access", json={"email": "  Ada@Example.COM "})
    assert res.status_code == 201
    assert db.statements[0].params["email"] == "ada@example.com"
    assert db.commits == 1


def test_repeat_signup_is_ignored_by_the_database(client, db):
    client.post("/api/early-access", json={"email": "ada@example.com"})
    assert "ON CONFLICT (email) DO NOTHING" in str(db.statements[0])


@pytest.mark.parametrize("email", ["", "ada", "ada@example", "a b@example.com", "ada@.com", "a@b@c.com", "a" * 250 + "@x.com"])
def test_invalid_email_is_rejected(client, db, email):
    assert client.post("/api/early-access", json={"email": email}).status_code == 422
    assert db.statements == []


def test_the_list_cannot_be_read(client):
    assert client.get("/api/early-access").status_code == 405
