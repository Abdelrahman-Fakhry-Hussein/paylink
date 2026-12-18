"""One automated test for each hard case of section 2.7 of the brief."""

import threading
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

from app import db
from app.modules.billers.base import BillerAdapter, BillerResult, BillerStatus, BillInfo
from app.modules.billers.factory import _REGISTRY, register_adapter
from app.modules.payments.service import PaymentService
from app.shared.clock import clock
from app.shared.jobs import run_due_jobs
from tests.conftest import ADMIN, pay, wallet


def test_hc1_same_payment_sent_twice_is_charged_once(client, customer):
    sara = customer("1000.00")
    first = pay(client, sara, key="app-request-001")
    second = pay(client, sara, key="app-request-001")  # the app retried because the network was slow

    assert first.status_code == 201
    assert second.status_code == 200 and second.headers["Idempotent-Replay"] == "true"
    assert second.json()["reference"] == first.json()["reference"]
    assert wallet(client, sara)["available"] == "647.50"  # charged once: 1000 - 352.50


def test_hc1_duplicates_arriving_at_the_same_moment_create_one_payment(client, customer):
    sara = customer("1000.00")
    barrier = threading.Barrier(2)

    def send(_):
        with db.SessionLocal() as session:
            barrier.wait()
            payment, _ = PaymentService(session).pay(sara, "ELECTROCO", "12345678", Decimal("350.00"), "same-key")
            return payment.reference

    with ThreadPoolExecutor(2) as pool:
        references = list(pool.map(send, range(2)))
    assert references[0] == references[1]
    assert wallet(client, sara)["available"] == "647.50"


def test_hc2_slow_electroco_makes_payment_unknown_and_keeps_money_held(client, customer, mock):
    client.put("/admin/settings/biller_timeout_seconds", json={"value": 0.5}, headers=ADMIN)
    mock("electroco", delay=1.5)  # answers after the timeout (12 s in the brief, shortened to keep tests fast)
    sara = customer("1000.00")

    payment = pay(client, sara).json()
    assert payment["state"] == "Unknown"
    assert "being processed" in payment["message"]
    balance = wallet(client, sara)
    assert (balance["available"], balance["held"]) == ("647.50", "352.50")

    # Re-query after 1 minute: ElectroCo did receive the payment, so it completes.
    clock.advance(minutes=1, seconds=1)
    run_due_jobs()
    assert client.get(f"/payments/{payment['reference']}").json()["state"] == "Completed"
    assert wallet(client, sara)["held"] == "0.00"


def test_hc3_aquaco_refuses_with_error_code_hold_released_and_clear_sms(client, customer):
    omar = customer("500.00")
    # AquaCo rejects payments above the bill (the bill is 120.50): error code E201
    payment = pay(client, omar, biller="AQUACO", account="123456", amount="200.00").json()

    assert payment["state"] == "Refunded"  # Failed, then the hold was released
    assert payment["failure_reason"] == "Amount is more than the water bill"
    balance = wallet(client, omar)
    assert (balance["available"], balance["held"]) == ("500.00", "0.00")
    sms = [n for n in client.get(f"/customers/{omar}/notifications").json() if n["channel"] == "sms"]
    assert "Amount is more than the water bill" in sms[0]["message"]


def test_hc4_two_payments_at_the_same_moment_only_one_fits(client, customer):
    sara = customer("400.00")  # enough for ONE payment of 352.50
    barrier = threading.Barrier(2)

    def send(key):
        with db.SessionLocal() as session:
            barrier.wait()
            payment, _ = PaymentService(session).pay(sara, "ELECTROCO", "12345678", Decimal("350.00"), key)
            return payment.state

    with ThreadPoolExecutor(2) as pool:
        states = sorted(pool.map(send, ["key-a", "key-b"]))
    assert states == ["Completed", "Rejected"]
    balance = wallet(client, sara)
    assert (balance["available"], balance["held"]) == ("47.50", "0.00")  # never negative


def test_hc5_sms_provider_down_payment_still_completes_sms_marked_undelivered(client, customer, mock):
    mock("sms", mode="down")
    sara = customer("1000.00")
    payment = pay(client, sara).json()
    assert payment["state"] == "Completed"

    for _ in range(3):  # 3 retries, 30 seconds apart
        clock.advance(seconds=31)
        run_due_jobs()
    notes = {n["channel"]: n for n in client.get(f"/customers/{sara}/notifications").json()}
    assert notes["sms"]["status"] == "undelivered" and notes["sms"]["attempts"] == 4  # 1 try + 3 retries
    assert notes["push"]["status"] == "sent"


def test_hc6_topupnet_calls_back_twice_payment_completes_once(client, customer, mock):
    mock("topupnet", callback_delay=600)  # the test sends the callbacks itself
    sara = customer("1000.00")
    payment = pay(client, sara, biller="TOPUPNET", account="01098765432", amount="100.00").json()
    assert payment["state"] == "SentToBiller"  # TopUpNet only said "accepted"

    headers = {"X-Callback-Token": "topupnet-dev-token"}
    body = {"ref": payment["reference"], "status": "success"}
    first = client.post("/callbacks/topupnet", json=body, headers=headers).json()
    second = client.post("/callbacks/topupnet", json=body, headers=headers).json()

    assert first == {"processed": True} and second == {"processed": False}
    assert client.get(f"/payments/{payment['reference']}").json()["state"] == "Completed"
    assert wallet(client, sara)["available"] == "898.50"  # 1000 - (100 + 1.5% fee 1.50), charged once
    audit = client.get("/admin/audit-log", params={"entity_id": payment["reference"]}, headers=ADMIN).json()
    assert any(a["action"] == "duplicate_callback_ignored" for a in audit)


def test_hc7_settlement_lists_a_payment_paylink_has_as_failed(client, customer):
    omar = customer("500.00")
    failed = pay(client, omar, biller="AQUACO", account="123456", amount="200.00").json()
    assert failed["state"] == "Refunded"

    csv = f"reference,amount\n{failed['reference']},200.00\n"
    today = clock.now().date().isoformat()
    report_id = client.post(
        "/admin/reconciliation", json={"biller_code": "AQUACO", "file_date": today, "csv": csv}, headers=ADMIN
    ).json()["report_id"]
    report = client.get(f"/admin/reconciliation/{report_id}", headers=ADMIN).json()

    assert report["status"] == "done"
    assert report["items"] == [
        {
            "reference": failed["reference"],
            "issue": "settled_but_failed_in_paylink",
            "our_state": "Refunded",
            "our_amount_piasters": 20000,
            "biller_amount_piasters": 20000,
            "needs_review": True,
        }
    ]


class FiberNetAdapter(BillerAdapter):
    """A brand-new internet biller. Only this class + one registration + catalog config were needed."""

    def inquiry(self, account_number):
        return BillInfo(Decimal("150.00"), "Nour Ali")

    def pay(self, reference, account_number, amount, callback_url):
        return BillerResult(BillerStatus.CONFIRMED, "Paid", "FN-1")

    def status(self, reference):
        return BillerResult(BillerStatus.CONFIRMED, "Paid", "FN-1")


def test_hc8_new_biller_needs_only_an_adapter_and_configuration(client, customer):
    register_adapter("FIBERNET", FiberNetAdapter)  # Biller Integration module
    try:
        new_biller = {  # configuration, sent through the admin API
            "code": "FIBERNET",
            "name": "FiberNet",
            "category": "internet",
            "protocol": "test",
            "services": [
                {
                    "code": "FIBER_BILL",
                    "name": "Internet bill",
                    "min_amount": "5.00",
                    "max_amount": "5000.00",
                    "input_fields": [{"name": "line", "label": "Line number", "pattern": "^[0-9]{6}$"}],
                }
            ],
        }
        assert client.post("/admin/billers", json=new_biller, headers=ADMIN).status_code == 201

        quote = client.post("/inquiries", json={"biller_code": "FIBERNET", "account_number": "654321"}).json()
        assert quote["fee"] == "2.00"  # tiered internet fee: 2 EGP up to 200 EGP
        nour = customer("500.00")
        assert pay(client, nour, biller="FIBERNET", account="654321", amount="150.00").json()["state"] == "Completed"
    finally:
        _REGISTRY.pop("FIBERNET", None)
