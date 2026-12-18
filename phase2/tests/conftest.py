"""Shared test setup.

- Unit tests (tests/unit) need nothing.
- Integration and hard-case tests get a fresh database per test, the real FastAPI app,
  and the REAL mock billers server started on a free port (so timeouts are real).

Database: SQLite file by default. CI also runs everything on PostgreSQL by setting
TEST_DATABASE_URL=postgresql+psycopg2://...
"""

import os
import socket
import threading
import time

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient

import app.models  # noqa: F401
from app import db
from app.config import settings
from app.db import Base
from app.seed import seed
from app.shared.clock import clock
from app.wiring import build_bus

ADMIN = {"X-Api-Key": settings.admin_api_key}
SUPPORT = {"X-Api-Key": settings.support_api_key}


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def mock_url():
    from mock_billers.main import app as mock_app

    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(mock_app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)


@pytest.fixture(scope="session")
def database_url(tmp_path_factory):
    return os.getenv("TEST_DATABASE_URL") or f"sqlite:///{tmp_path_factory.mktemp('db')}/paylink_test.db"


@pytest.fixture
def env(database_url, mock_url):
    """Fresh database + seed + in-memory event bus + normal clock + well-behaved mock."""
    settings.database_url = database_url
    settings.billers_base_url = mock_url
    settings.sms_provider_url = f"{mock_url}/sms"
    settings.event_bus = "memory"
    settings.electroco_api_version = os.getenv("TEST_ELECTROCO_VERSION", "v1")
    db.init_db(database_url)
    Base.metadata.drop_all(db.engine)
    Base.metadata.create_all(db.engine)
    with db.SessionLocal() as session:
        seed(session)
    build_bus()
    clock.reset()
    httpx.post(f"{mock_url}/_control/reset")
    yield
    clock.reset()


@pytest.fixture
def client(env):
    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def mock(mock_url):
    """mock("electroco", mode="refuse") changes how a fake biller behaves."""

    def configure(name: str, **behaviour):
        httpx.post(f"{mock_url}/_control/{name}", json=behaviour).raise_for_status()

    return configure


@pytest.fixture
def customer(client):
    """Factory: customer(balance="1000.00") -> user id with that much money."""
    counter = {"n": 0}

    def make(balance: str = "1000.00", role: str = "customer") -> str:
        counter["n"] += 1
        phone = f"010{os.getpid() % 1000:03d}{counter['n']:05d}"
        path = "/agents" if role == "agent" else "/customers"
        user = client.post(path, json={"name": f"Test {role} {counter['n']}", "phone": phone}).json()
        if balance != "0":
            client.post(
                f"/customers/{user['id']}/topups", json={"amount": balance, "method": "card"}
            ).raise_for_status()
        return user["id"]

    return make


def wallet(client, user_id: str) -> dict:
    return client.get(f"/customers/{user_id}/wallet").json()


def pay(client, user_id, biller="ELECTROCO", account="12345678", amount="350.00", key=None):
    headers = {"Idempotency-Key": key} if key else {}
    return client.post(
        "/payments",
        json={"payer_id": user_id, "biller_code": biller, "account_number": account, "amount": amount},
        headers=headers,
    )
