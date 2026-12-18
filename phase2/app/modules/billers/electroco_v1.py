"""ElectroCo API v1 adapter: REST + JSON, amounts in pounds, fast, confirms immediately."""

from decimal import Decimal

from app.modules.billers.base import BillerAdapter, BillerError, BillerResult, BillerStatus, BillInfo
from app.shared.money import to_money


class ElectroCoV1Adapter(BillerAdapter):
    def inquiry(self, account_number: str) -> BillInfo:
        response = self._send("GET", f"/electroco/v1/bills/{account_number}")
        if isinstance(response, BillerResult) or response.status_code != 200:
            raise BillerError("ElectroCo: meter not found or ElectroCo unavailable")
        data = response.json()
        return BillInfo(to_money(data["amount_due"]), data.get("customer_name", ""))

    def pay(self, reference: str, account_number: str, amount: Decimal, callback_url: str) -> BillerResult:
        response = self._send(
            "POST",
            "/electroco/v1/payments",
            json={"reference": reference, "meter_number": account_number, "amount": str(amount)},
        )
        if isinstance(response, BillerResult):
            return response
        data = response.json()
        if data.get("status") == "PAID":
            return BillerResult(BillerStatus.CONFIRMED, "Paid", data.get("receipt_no"))
        return BillerResult(BillerStatus.REFUSED, data.get("reason", "ElectroCo refused the payment"))

    def status(self, reference: str) -> BillerResult:
        response = self._send("GET", f"/electroco/v1/payments/{reference}")
        if isinstance(response, BillerResult):
            return response
        if response.status_code == 404:
            return BillerResult(BillerStatus.REFUSED, "ElectroCo has no record of this payment")
        data = response.json()
        if data.get("status") == "PAID":
            return BillerResult(BillerStatus.CONFIRMED, "Paid", data.get("receipt_no"))
        return BillerResult(BillerStatus.REFUSED, data.get("reason", "ElectroCo refused the payment"))
