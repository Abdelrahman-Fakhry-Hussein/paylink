"""Mock billers and SMS provider: a small fake of the outside world, following the contracts.

One server plays four parts:
  ElectroCo  REST/JSON, fast                          /electroco/v1/...
  AquaCo     SOAP-style XML, slow, error codes         /aquaco/soap
  TopUpNet   REST/JSON, answers "accepted", calls back /topupnet/v1/...
  SMS        provider used by Notifications            /sms

It can be told to misbehave (needed for the hard cases):
  POST /_control/electroco {"mode": "refuse"}          answer "not paid"
  POST /_control/electroco {"delay": 12}               answer after 12 seconds
  POST /_control/aquaco    {"mode": "refuse", "error_code": "E102"}
  POST /_control/sms       {"mode": "down"}            SMS provider returns 503
  POST /_control/topupnet  {"duplicate_callback": true}
  POST /_control/reset                                 back to normal, forget payments
Settlement files for reconciliation:  GET /{biller}/settlement?date=2026-12-01
"""

import asyncio
import hashlib
import hmac
import json
import os
import random
import uuid
import xml.etree.ElementTree as ET
from datetime import date
from decimal import Decimal
from xml.sax.saxutils import escape

import httpx
from fastapi import BackgroundTasks, FastAPI, Request, Response
from fastapi.responses import JSONResponse, PlainTextResponse

app = FastAPI(title="PayLink mock billers")

REALISTIC = os.getenv("MOCK_REALISTIC_DELAYS", "0") == "1"
CALLBACK_TOKEN = os.getenv("TOPUPNET_CALLBACK_TOKEN", "topupnet-dev-token")

DEFAULT = {
    "mode": "ok",
    "delay": 0.0,
    "error_code": "E102",
    "duplicate_callback": False,
    "callback_delay": 3.0,
    "callback_status": "success",
}
NAMES = ("electroco", "aquaco", "topupnet", "sms")
behaviour: dict[str, dict] = {}
received: dict[str, dict[str, dict]] = {}  # biller -> reference -> {"amount": "350.00", "status": ..., "day": ...}
sms_sent: list[dict] = []


def reset() -> None:
    for name in NAMES:
        behaviour[name] = dict(DEFAULT)
    for name in ("electroco", "aquaco", "topupnet"):
        received[name] = {}
    sms_sent.clear()


reset()


async def _delay(name: str) -> None:
    seconds = behaviour[name]["delay"]
    if name == "aquaco" and REALISTIC and seconds == 0:
        seconds = random.uniform(2, 4)  # contract: AquaCo answers in 2 to 4 seconds
    if seconds:
        await asyncio.sleep(seconds)


def _down(name: str) -> Response | None:
    if behaviour[name]["mode"] == "down":
        return JSONResponse(status_code=503, content={"error": "service unavailable"})
    return None


def _record(name: str, reference: str, amount: Decimal, status: str) -> None:
    received[name][reference] = {"amount": f"{amount:.2f}", "status": status, "day": date.today().isoformat()}


# ---------------------------------------------------------------- control


@app.post("/_control/reset")
def control_reset():
    reset()
    return {"ok": True}


@app.post("/_control/{name}")
async def control(name: str, request: Request):
    behaviour[name].update(await request.json())
    return behaviour[name]


@app.get("/_control")
def control_show():
    return {"behaviour": behaviour, "received": received}


# ---------------------------------------------------------------- ElectroCo v1 (amounts in pounds)


@app.get("/electroco/v1/bills/{meter}")
async def electroco_bill(meter: str):
    if down := _down("electroco"):
        return down
    await _delay("electroco")
    if meter.startswith("0000"):
        return JSONResponse(status_code=404, content={"error": "METER_NOT_FOUND"})
    return {"meter_number": meter, "customer_name": "Sara Ahmed", "amount_due": 350.00}


@app.post("/electroco/v1/payments")
async def electroco_pay(request: Request):
    if down := _down("electroco"):
        return down
    body = await request.json()
    if behaviour["electroco"]["mode"] == "refuse":
        await _delay("electroco")
        return {"status": "REJECTED", "reason": "Meter is not active"}
    # Record first, then wait: if PayLink times out, ElectroCo still has the payment (hard case 2).
    _record("electroco", body["reference"], Decimal(str(body["amount"])), "PAID")
    await _delay("electroco")
    return {"status": "PAID", "receipt_no": "EC-" + uuid.uuid4().hex[:8]}


@app.get("/electroco/v1/payments/{reference}")
def electroco_status(reference: str):
    item = received["electroco"].get(reference)
    if item is None:
        return JSONResponse(status_code=404, content={"status": "NOT_FOUND"})
    return {"status": item["status"], "receipt_no": "EC-" + reference[-6:]}


# ---------------------------------------------------------------- ElectroCo v2 (piasters, signed requests)

ELECTROCO_SECRET = os.getenv("ELECTROCO_SECRET", "electroco-dev-secret")


def _signature_ok(request: Request, body: bytes) -> bool:
    canonical = f"{request.method}\n{request.url.path}\n{body.decode()}"
    expected = hmac.new(ELECTROCO_SECRET.encode(), canonical.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, request.headers.get("X-Signature", ""))


def _unsigned() -> Response:
    return JSONResponse(status_code=401, content={"result": "ERROR", "declineReason": "Bad or missing signature"})


@app.get("/electroco/v2/bills/{meter_id}")
async def electroco_v2_bill(meter_id: str, request: Request):
    if not _signature_ok(request, b""):
        return _unsigned()
    if down := _down("electroco"):
        return down
    await _delay("electroco")
    if meter_id.startswith("0000"):
        return JSONResponse(status_code=404, content={"result": "NOT_FOUND"})
    return {"meterId": meter_id, "holderName": "Sara Ahmed", "dueAmountPiasters": 35000}


@app.post("/electroco/v2/payments")
async def electroco_v2_pay(request: Request):
    raw = await request.body()
    if not _signature_ok(request, raw):
        return _unsigned()
    if down := _down("electroco"):
        return down
    body = json.loads(raw)
    if behaviour["electroco"]["mode"] == "refuse":
        await _delay("electroco")
        return {"result": "DECLINED", "declineReason": "Meter is not active"}
    _record("electroco", body["paymentRef"], Decimal(body["amountPiasters"]) / 100, "PAID")
    await _delay("electroco")
    return {"result": "SUCCESS", "receiptNumber": "EC2-" + uuid.uuid4().hex[:8]}


@app.get("/electroco/v2/payments/{payment_ref}")
def electroco_v2_status(payment_ref: str, request: Request):
    if not _signature_ok(request, b""):
        return _unsigned()
    if payment_ref not in received["electroco"]:
        return JSONResponse(status_code=404, content={"result": "NOT_FOUND"})
    return {"result": "SUCCESS", "receiptNumber": "EC2-" + payment_ref[-6:]}


# ---------------------------------------------------------------- AquaCo (SOAP-style XML)

AQUA_BILLS = {"999999": None}  # 999999 = unknown account; any other 6-digit account owes 120.50


def _xml(operation: str, fields: dict) -> Response:
    body = "".join(f"<{k}>{escape(str(v))}</{k}>" for k, v in fields.items())
    return Response(f"<Envelope><Body><{operation}>{body}</{operation}></Body></Envelope>", media_type="text/xml")


@app.post("/aquaco/soap")
async def aquaco(request: Request):
    if down := _down("aquaco"):
        return down
    operation = ET.fromstring(await request.body()).find("Body")[0]
    data = {child.tag: child.text or "" for child in operation}
    await _delay("aquaco")
    if operation.tag == "InquiryRequest":
        if data["AccountNo"] in AQUA_BILLS:
            return _xml("InquiryResponse", {"ResultCode": "E101", "ResultText": "Account not found"})
        return _xml("InquiryResponse", {"ResultCode": "0", "DueAmount": "120.50", "CustomerName": "Omar Hassan"})
    if operation.tag == "PayRequest":
        if behaviour["aquaco"]["mode"] == "refuse":
            return _xml("PayResponse", {"ResultCode": behaviour["aquaco"]["error_code"], "ResultText": "Refused"})
        if Decimal(data["PayAmount"]) > Decimal("120.50"):  # contract: rejects payments above the bill
            return _xml("PayResponse", {"ResultCode": "E201", "ResultText": "Amount exceeds bill"})
        _record("aquaco", data["TransRef"], Decimal(data["PayAmount"]), "PAID")
        return _xml("PayResponse", {"ResultCode": "0", "ResultText": "OK", "AquaRef": "AQ-" + uuid.uuid4().hex[:8]})
    if operation.tag == "StatusRequest":
        if data["TransRef"] in received["aquaco"]:
            return _xml("StatusResponse", {"ResultCode": "0", "AquaRef": "AQ-" + data["TransRef"][-6:]})
        return _xml("StatusResponse", {"ResultCode": "E404", "ResultText": "No such payment"})
    return _xml("Fault", {"ResultCode": "E500", "ResultText": "Unknown operation"})


# ---------------------------------------------------------------- TopUpNet (asynchronous)


async def _send_callbacks(callback_url: str, ref: str) -> None:
    b = behaviour["topupnet"]
    await asyncio.sleep(b["callback_delay"])
    received["topupnet"][ref]["status"] = b["callback_status"]
    payload = {"ref": ref, "status": b["callback_status"], "txn_id": "TN-" + ref[-6:]}
    times = 2 if b["duplicate_callback"] else 1
    async with httpx.AsyncClient(timeout=10) as client:
        for _ in range(times):
            try:
                await client.post(callback_url, json=payload, headers={"X-Callback-Token": CALLBACK_TOKEN})
            except httpx.HTTPError:
                pass  # PayLink is down: it will find the result with a status query or the settlement file


@app.post("/topupnet/v1/topups", status_code=202)
async def topupnet_topup(request: Request, background: BackgroundTasks):
    if down := _down("topupnet"):
        return down
    body = await request.json()
    if behaviour["topupnet"]["mode"] == "refuse":
        return JSONResponse(status_code=422, content={"error": "Number is not a TopUpNet subscriber"})
    _record("topupnet", body["ref"], Decimal(str(body["amount"])), "pending")
    background.add_task(_send_callbacks, body["callback_url"], body["ref"])
    return {"status": "accepted", "txn_id": "TN-" + body["ref"][-6:]}


@app.get("/topupnet/v1/topups/{ref}")
def topupnet_status(ref: str):
    item = received["topupnet"].get(ref)
    return {"ref": ref, "status": item["status"] if item else "not_found"}


# ---------------------------------------------------------------- settlement files and SMS


@app.get("/{biller}/settlement", response_class=PlainTextResponse)
def settlement(biller: str, day: date | None = None):
    """CSV of every payment the biller really received on that day."""
    day = day or date.today()
    lines = ["reference,amount"]
    for reference, item in received.get(biller, {}).items():
        if item["day"] == day.isoformat() and item["status"] in ("PAID", "success"):
            lines.append(f"{reference},{item['amount']}")
    return "\n".join(lines) + "\n"


@app.post("/sms")
async def sms(request: Request):
    if down := _down("sms"):
        return down
    sms_sent.append(await request.json())
    return {"status": "queued"}


@app.get("/sms")
def sms_list():
    return sms_sent
