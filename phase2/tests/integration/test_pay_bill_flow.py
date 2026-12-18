"""Happy path of section 2.2: Sara pays her 350.00 EGP electricity bill."""

from decimal import Decimal

from tests.conftest import ADMIN, SUPPORT, pay, wallet


def test_inquiry_shows_amount_fee_and_total(client):
    response = client.post("/inquiries", json={"biller_code": "ELECTROCO", "account_number": "12345678"})
    assert response.status_code == 200
    quote = response.json()
    assert (quote["amount"], quote["fee"], quote["total"]) == ("350.00", "2.50", "352.50")


def test_pay_electricity_bill_completes_and_moves_money(client, customer):
    sara = customer("1000.00")
    response = pay(client, sara)
    assert response.status_code == 201
    payment = response.json()
    assert payment["state"] == "Completed"
    assert payment["total"] == "352.50"
    assert wallet(client, sara) == {
        "wallet_id": wallet(client, sara)["wallet_id"],
        "available": "647.50",
        "held": "0.00",
    }

    history = client.get(f"/support/payments/{payment['reference']}", headers=SUPPORT).json()["history"]
    assert [step["to"] for step in history] == ["Initiated", "FundsHeld", "SentToBiller", "Completed"]

    sms = [n for n in client.get(f"/customers/{sara}/notifications").json() if n["channel"] == "sms"]
    assert sms[0]["status"] == "sent" and payment["reference"] in sms[0]["message"]


def test_fee_income_and_ledger_balance_to_zero(client, customer):
    sara = customer("1000.00")
    pay(client, sara)
    report = client.get("/admin/reports/daily", headers=ADMIN).json()
    assert report["fees_earned"] == "2.50"
    assert report["paid_amount"] == "350.00"

    from sqlalchemy import func, select

    from app import db
    from app.modules.accounts.models import LedgerEntry

    with db.SessionLocal() as session:
        assert session.scalar(select(func.sum(LedgerEntry.amount_piasters))) == 0  # money is never created


def test_agent_pays_and_earns_40_percent_commission(client, customer):
    agent = customer("1000.00", role="agent")
    payment = pay(client, agent).json()
    assert payment["state"] == "Completed"
    assert payment["commission"] == "1.00"  # 40% of 2.50
    assert Decimal(wallet(client, agent)["available"]) == Decimal("1000.00") - Decimal("352.50") + Decimal("1.00")
