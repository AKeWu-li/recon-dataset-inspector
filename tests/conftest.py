import os
import tempfile
from contextlib import contextmanager
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
REAL_DATABASE_PATH = PROJECT_ROOT / "recon_jobs.db"
_TEST_DATABASE_DIR = tempfile.TemporaryDirectory()
TEST_DATABASE_PATH = Path(_TEST_DATABASE_DIR.name) / "test_recon_jobs.db"

os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DATABASE_PATH}"
os.environ.setdefault("ENABLE_TRUSTED_INTERNAL_MCP", "false")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from backend.database import Base, engine, get_db
import backend.models  # noqa: F401


@pytest.fixture(scope="session")
def test_database_path():
    return TEST_DATABASE_PATH


@pytest.fixture(scope="session")
def real_database_path():
    return REAL_DATABASE_PATH


@pytest.fixture(scope="function")
def db_engine():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)

    try:
        yield engine
    finally:
        Base.metadata.drop_all(bind=engine)


@pytest.fixture(scope="function")
def app_with_test_db(db_engine):
    from backend.main import app

    TestingSessionLocal = sessionmaker(
        autocommit=False,
        autoflush=False,
        bind=db_engine,
    )

    def override_get_db():
        db = TestingSessionLocal()

        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db

    try:
        yield app
    finally:
        app.dependency_overrides.clear()


@pytest.fixture(scope="function")
def client_factory(app_with_test_db):
    @contextmanager
    def make_client():
        with TestClient(app_with_test_db) as test_client:
            yield test_client

    return make_client


@pytest.fixture(scope="function")
def client(client_factory):
    with client_factory() as test_client:
        yield test_client


@pytest.fixture
def auth_headers(client):
    return register_and_login(client, "testuser", "test123456")


def register_and_login(client, username, password):
    register_response = client.post(
        "/api/v1/auth/register",
        json={
            "username": username,
            "password": password
        }
    )

    assert register_response.status_code == 200

    login_response = client.post(
        "/api/v1/auth/login",
        data={
            "username": username,
            "password": password
        }
    )

    assert login_response.status_code == 200

    token = login_response.json()["access_token"]

    return {
        "Authorization": f"Bearer {token}"
    }
