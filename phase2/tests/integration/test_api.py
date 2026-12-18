"""API and database integration tests for the rest of the requirements."""

from sqlalchemy import inspect

from app import db
from app.db import Base
from app.shared.clock import clock
from app.shared.jobs import run_due_jobs
from tests.conftest import ADMIN, SUPPORT, pay, wallet

# ---------- accounts ----------


def test_register_gives_basic_level_and_empty_wallet(client):
    user = client.post("/customers", json={"name": "Sara Ahmed", "phone": "01011112222"}).json()
    assert user["verification_level"] == "basic" and user["role"] == "customer"
    assert wallet(client, user["id"])["available"] == "0.00"
    assert client.post("/customers", json={"name": "Copy", "phone": "01011112222"}).status_code == 400


def test_card_and_agent_cash_topups_create_ledger_entries(client, customer):
    agent = customer("1000.00", role="agent")
    sara = customer("0")
    response = client.post(
        f"/customers/{sara}/topups", json={"amount": "200", "method": "agent_cash", "agent_id": agent}
    )
    assert response.status_code == 201
    assert wallet(client, sara)["available"] == "200.00"
    assert wallet(client, agent)["available"] == "800.00"
    kinds = [t["kind"] for t in client.get(f"/customers/{sara}/transactions").json()]
    assert kinds == ["topup"]


def test_agent_cash_topup_cannot_overdraw_the_agent(client, customer):
    agent = customer("50.00", role="agent")
    sara = customer("0")
    response = client.post(
        f"/customers/{sara}/topups", json={"amount": "60", "method": "agent_cash", "agent_id": agent}
    )
    assert response.status_code == 400
    assert wallet(client, agent)["available"] == "50.00"


def test_support_blocks_and_unblocks_account(client, customer):
    sara = customer("1000.00")
    assert client.post(f"/support/customers/{sara}/block", json={"reason": "fraud report"}).status_code == 401
    client.post(f"/support/customers/{sara}/block", json={"reason": "fraud report"}, headers=SUPPORT)
    assert pay(client, sara).json()["failure_reason"] == "Account is blocked"
    client.post(f"/support/customers/{sara}/unblock", json={"reason": "checked"}, headers=SUPPORT)
    assert pay(client, sara).json()["state"] == "Completed"


def test_verified_customer_can_pay_above_basic_daily_limit(client, customer):
    sara = customer("20000.00")
    assert pay(client, sara, amount="6000.00").json()["failure_reason"].startswith("Daily limit")
    client.post(f"/support/customers/{sara}/verification", json={"level": "verified"}, headers=SUPPORT)
    assert pay(client, sara, amount="6000.00").json()["state"] == "Completed"


# ---------- limits ----------


def test_rejections_have_clear_reasons_and_keep_money(client, customer):
    sara = customer("100.00")
    assert pay(client, sara, amount="350.00").json()["failure_reason"] == "Insufficient wallet balance"
    assert pay(client, sara, amount="4.00").json()["failure_reason"] == "Amount is below the minimum of 5.00 EGP"
    assert wallet(client, sara)["available"] == "100.00"


def test_velocity_sixth_payment_in_a_minute_blocks_for_10_minutes(client, customer):
    sara = customer("1000.00")
    states = [pay(client, sara, amount="10.00").json()["state"] for _ in range(6)]
    assert states == ["Completed"] * 5 + ["Rejected"]
    assert client.get(f"/customers/{sara}").json()["blocked_until"] is not None
    assert pay(client, sara, amount="10.00").json()["failure_reason"] == "Account is blocked"
    clock.advance(minutes=11)
    assert pay(client, sara, amount="10.00").json()["state"] == "Completed"


def test_bad_input_is_refused_before_any_payment(client, customer):
    sara = customer("1000.00")
    assert pay(client, sara, account="12").status_code == 400  # meter must be 8 digits
    assert pay(client, sara, biller="NOPE").status_code == 404


# ---------- catalog and admin ----------


def test_billers_list_shows_input_fields(client):
    billers = {b["code"]: b for b in client.get("/billers").json()}
    assert set(billers) == {"ELECTROCO", "AQUACO", "TOPUPNET"}
    assert billers["ELECTROCO"]["services"][0]["input_fields"][0]["name"] == "meter_number"


def test_admin_disables_a_biller(client, customer):
    assert client.post("/admin/billers/AQUACO/disable").status_code == 401
    client.post("/admin/billers/AQUACO/disable", headers=ADMIN)
    assert "AQUACO" not in {b["code"] for b in client.get("/billers").json()}
    assert pay(client, customer("500"), biller="AQUACO", account="123456", amount="100").status_code == 400


def test_admin_changes_fee_without_redeploy_and_it_is_audited(client):
    fees = client.get("/admin/settings", headers=ADMIN).json()["fees"]
    fees["electricity"] = {"type": "fixed", "amount": "3.00"}
    assert client.put("/admin/settings/fees", json={"value": fees}, headers=ADMIN).status_code == 200
    quote = client.post("/inquiries", json={"biller_code": "ELECTROCO", "account_number": "12345678"}).json()
    assert quote["fee"] == "3.00"
    actions = [a["action"] for a in client.get("/admin/audit-log", headers=ADMIN).json()]
    assert "setting_changed" in actions


def test_every_money_movement_has_an_audit_record(client, customer):
    sara = customer("1000.00")
    reference = pay(client, sara).json()["reference"]
    actions = {
        a["action"] for a in client.get("/admin/audit-log", params={"entity_id": reference}, headers=ADMIN).json()
    }
    assert {"funds_held", "payment_completed"} <= actions


# ---------- other biller results ----------


def test_electroco_refuses_money_returned(client, customer, mock):
    mock("electroco", mode="refuse")
    sara = customer("1000.00")
    payment = pay(client, sara).json()
    assert payment["state"] == "Refunded" and payment["failure_reason"] == "Meter is not active"
    assert wallet(client, sara)["available"] == "1000.00"


def test_biller_outage_does_not_stop_other_billers(client, customer, mock):
    mock("aquaco", mode="down")
    sara = customer("1000.00")
    assert pay(client, sara, biller="AQUACO", account="123456", amount="100.00").json()["state"] == "Unknown"
    assert pay(client, sara).json()["state"] == "Completed"


def test_topupnet_failed_callback_refunds(client, customer, mock):
    mock("topupnet", callback_delay=600)
    sara = customer("500.00")
    payment = pay(client, sara, biller="TOPUPNET", account="01098765432", amount="100.00").json()
    client.post(
        "/callbacks/topupnet",
        json={"ref": payment["reference"], "status": "failed"},
        headers={"X-Callback-Token": "topupnet-dev-token"},
    )
    assert client.get(f"/payments/{payment['reference']}").json()["state"] == "Refunded"
    assert wallet(client, sara)["available"] == "500.00"


def test_callback_with_wrong_token_is_refused(client):
    assert client.post("/callbacks/topupnet", json={"ref": "PLX", "status": "success"}).status_code == 401


def test_unknown_payment_waits_for_reconciliation_after_three_requeries(client, customer, mock):
    client.put("/admin/settings/biller_timeout_seconds", json={"value": 0.5}, headers=ADMIN)
    mock("aquaco", delay=1.5)
    sara = customer("500.00")
    payment = pay(client, sara, biller="AQUACO", account="123456", amount="100.00").json()
    mock("aquaco", mode="down")  # AquaCo stays silent during every re-query
    for minutes in (1, 4, 10):  # attempts at 1, 5 and 15 minutes
        clock.advance(minutes=minutes, seconds=1)
        run_due_jobs()
    assert client.get(f"/payments/{payment['reference']}").json()["state"] == "Unknown"  # never refunded blindly
    actions = [
        a["action"]
        for a in client.get("/admin/audit-log", params={"entity_id": payment["reference"]}, headers=ADMIN).json()
    ]
    assert "requery_exhausted" in actions


# ---------- reconciliation ----------


def test_reconciliation_resolves_unknown_payments(client, customer, mock):
    client.put("/admin/settings/biller_timeout_seconds", json={"value": 0.5}, headers=ADMIN)
    mock("electroco", delay=1.5)
    sara = customer("2000.00")
    in_file = pay(client, sara).json()["reference"]
    not_in_file = pay(client, sara).json()["reference"]
    csv = f"reference,amount\n{in_file},350.00\nPLNOTOURS000,99.00\n"
    today = clock.now().date().isoformat()
    report_id = client.post(
        "/admin/reconciliation", json={"biller_code": "ELECTROCO", "file_date": today, "csv": csv}, headers=ADMIN
    ).json()["report_id"]
    report = client.get(f"/admin/reconciliation/{report_id}", headers=ADMIN).json()
    issues = {item["reference"]: item["issue"] for item in report["items"]}
    assert issues == {
        in_file: "resolved_completed",
        not_in_file: "resolved_failed",
        "PLNOTOURS000": "unknown_reference",
    }
    assert client.get(f"/payments/{in_file}").json()["state"] == "Completed"
    assert client.get(f"/payments/{not_in_file}").json()["state"] == "Refunded"


def test_broken_settlement_file_is_rejected(client):
    body = {"biller_code": "ELECTROCO", "file_date": "2026-12-01", "csv": "hello"}
    assert client.post("/admin/reconciliation", json=body, headers=ADMIN).status_code == 400


# ---------- refund of a completed payment (FR-27) and reports ----------


def test_refund_of_completed_payment_after_support_approval(client, customer):
    sara = customer("1000.00")
    reference = pay(client, sara).json()["reference"]
    request = client.post(
        f"/payments/{reference}/refund-requests", json={"user_id": sara, "reason": "paid twice"}
    ).json()
    assert wallet(client, sara)["available"] == "647.50"
    client.post(f"/support/refund-requests/{request['id']}/decision", json={"approve": True}, headers=SUPPORT)
    assert wallet(client, sara)["available"] == "1000.00"


def test_daily_report_counts_failures_per_biller(client, customer, mock):
    sara = customer("1000.00")
    pay(client, sara)
    pay(client, sara, biller="AQUACO", account="123456", amount="200.00")  # refused (E201)
    report = client.get("/admin/reports/daily", headers=ADMIN).json()
    assert report["payments_by_state"] == {"Completed": 1, "Refunded": 1}
    assert report["failures_per_biller"] == {"AQUACO": 1}


def test_health(client):
    assert client.get("/health").json() == {"status": "ok", "database": "ok"}


# ---------- database schema ----------


def test_migrations_create_the_same_tables_as_the_models(tmp_path, monkeypatch):
    """Alembic migration files and the Python models must not drift apart."""
    from alembic import command
    from alembic.config import Config

    url = f"sqlite:///{tmp_path}/migrated.db"
    monkeypatch.setenv("DATABASE_URL", url)
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", url)
    command.upgrade(config, "head")

    from sqlalchemy import create_engine

    tables = set(inspect(create_engine(url)).get_table_names()) - {"alembic_version"}
    assert tables == set(Base.metadata.tables)
    assert len(tables) >= 10
    assert db.engine is not None
