"""First test (Phase 1 requirement: the pipeline runs at least one test on every push).

The second test is a first business rule written test-first (TDD): money must be exact.
"""

from decimal import Decimal

from fastapi.testclient import TestClient

from app.main import app
from app.money import fee_total

client = TestClient(app)


def test_health_reports_app_and_database_ok():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


def test_bill_total_is_exact_decimal():
    # Section 2.2 of the brief: bill 350.00 EGP + fee 2.50 EGP = 352.50 EGP
    assert fee_total(Decimal("350.00"), Decimal("2.50")) == Decimal("352.50")
