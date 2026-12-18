"""TopUpNet adapter: REST + JSON, asynchronous.

pay() only gets "accepted". The real answer arrives later at POST /callbacks/topupnet,
which the Payment module handles (and where duplicate callbacks are ignored).
"""

from decimal import Decimal

from app.modules.billers.base import BillerAdapter, BillerError, BillerResult, BillerStatus, BillInfo


class TopUpNetAdapter(BillerAdapter):
    supports_inquiry = False  # a top-up has no bill; the customer chooses the amount

    def inquiry(self, account_number: str) -> BillInfo:
        raise BillerError("TopUpNet has no bill inquiry; send the top-up amount")

    def pay(self, reference: str, account_number: str, amount: Decimal, callback_url: str) -> BillerResult:
        response = self._send(
            "POST",
            "/topupnet/v1/topups",
            json={"ref": reference, "msisdn": account_number, "amount": str(amount), "callback_url": callback_url},
        )
        if isinstance(response, BillerResult):
            return response
        if response.status_code == 202:
            return BillerResult(BillerStatus.ACCEPTED, "Accepted, waiting for TopUpNet", response.json().get("txn_id"))
        return BillerResult(BillerStatus.REFUSED, response.json().get("error", "TopUpNet refused the top-up"))

    def status(self, reference: str) -> BillerResult:
        response = self._send("GET", f"/topupnet/v1/topups/{reference}")
        if isinstance(response, BillerResult):
            return response
        state = response.json().get("status")
        if state == "success":
            return BillerResult(BillerStatus.CONFIRMED, "Top-up done")
        if state in ("failed", "not_found"):
            return BillerResult(BillerStatus.REFUSED, "TopUpNet did not complete the top-up")
        return BillerResult(BillerStatus.UNKNOWN, "TopUpNet is still processing")
