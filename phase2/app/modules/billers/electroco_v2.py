"""ElectroCo API v2 adapter (change request of section 2.4).

What changed at ElectroCo:
  1. field names:  meter_number -> meterId, reference -> paymentRef, amount_due -> dueAmountPiasters, ...
  2. amounts:      pounds (350.00)  -> piasters (35000)
  3. security:     every request carries X-Signature = HMAC-SHA256(secret, "METHOD\\nPATH\\nBODY")

Only this file is new. The rest of PayLink still calls inquiry() / pay() / status()
and still works with Decimal pounds; the translation stays inside the adapter.
"""

import hashlib
import hmac
import json
from decimal import Decimal

from app.config import settings
from app.modules.billers.base import BillerAdapter, BillerError, BillerResult, BillerStatus, BillInfo
from app.shared.money import from_piasters, to_piasters


def sign(secret: str, method: str, path: str, body: str) -> str:
    return hmac.new(secret.encode(), f"{method}\n{path}\n{body}".encode(), hashlib.sha256).hexdigest()


class ElectroCoV2Adapter(BillerAdapter):
    def _signed(self, method: str, path: str, body: dict | None = None):
        raw = json.dumps(body, separators=(",", ":")) if body is not None else ""
        headers = {
            "X-Signature": sign(settings.electroco_secret, method, path, raw),
            "Content-Type": "application/json",
        }
        return self._send(method, path, content=raw or None, headers=headers)

    def inquiry(self, account_number: str) -> BillInfo:
        response = self._signed("GET", f"/electroco/v2/bills/{account_number}")
        if isinstance(response, BillerResult) or response.status_code != 200:
            raise BillerError("ElectroCo: meter not found or ElectroCo unavailable")
        data = response.json()
        return BillInfo(from_piasters(int(data["dueAmountPiasters"])), data.get("holderName", ""))

    def pay(self, reference: str, account_number: str, amount: Decimal, callback_url: str) -> BillerResult:
        body = {"paymentRef": reference, "meterId": account_number, "amountPiasters": to_piasters(amount)}
        response = self._signed("POST", "/electroco/v2/payments", body)
        if isinstance(response, BillerResult):
            return response
        return self._result(response.json())

    def status(self, reference: str) -> BillerResult:
        response = self._signed("GET", f"/electroco/v2/payments/{reference}")
        if isinstance(response, BillerResult):
            return response
        if response.status_code == 404:
            return BillerResult(BillerStatus.REFUSED, "ElectroCo has no record of this payment")
        return self._result(response.json())

    @staticmethod
    def _result(data: dict) -> BillerResult:
        if data.get("result") == "SUCCESS":
            return BillerResult(BillerStatus.CONFIRMED, "Paid", data.get("receiptNumber"))
        return BillerResult(BillerStatus.REFUSED, data.get("declineReason", "ElectroCo refused the payment"))
