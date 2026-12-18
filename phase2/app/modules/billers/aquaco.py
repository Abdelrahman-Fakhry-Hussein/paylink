"""AquaCo adapter: SOAP-style XML over HTTP, slow (2-4 s), its own field names and error codes.

The adapter hides all of this: the rest of PayLink never sees XML or codes like E201.
"""

import xml.etree.ElementTree as ET
from decimal import Decimal
from xml.sax.saxutils import escape

from app.modules.billers.base import BillerAdapter, BillerError, BillerResult, BillerStatus, BillInfo
from app.shared.money import to_money

# AquaCo error code -> clear message for the customer SMS (hard case 3)
ERROR_MESSAGES = {
    "E101": "Water account number was not found",
    "E102": "Water account is suspended",
    "E201": "Amount is more than the water bill",
    "E404": "AquaCo has no record of this payment",
    "E500": "AquaCo had an internal error",
}


def build_envelope(operation: str, fields: dict) -> str:
    body = "".join(f"<{name}>{escape(str(value))}</{name}>" for name, value in fields.items())
    return f"<Envelope><Body><{operation}>{body}</{operation}></Body></Envelope>"


def parse_envelope(xml_text: str) -> dict[str, str]:
    """<Envelope><Body><PayResponse><ResultCode>0</ResultCode>...</PayResponse></Body></Envelope> -> dict."""
    operation = ET.fromstring(xml_text).find("Body")[0]
    return {child.tag: (child.text or "") for child in operation}


class AquaCoAdapter(BillerAdapter):
    def _call(self, operation: str, fields: dict):
        response = self._send(
            "POST", "/aquaco/soap", content=build_envelope(operation, fields), headers={"Content-Type": "text/xml"}
        )
        if isinstance(response, BillerResult):
            return response
        return parse_envelope(response.text)

    def inquiry(self, account_number: str) -> BillInfo:
        data = self._call("InquiryRequest", {"AccountNo": account_number})
        if isinstance(data, BillerResult):
            raise BillerError("AquaCo is unavailable")
        if data["ResultCode"] != "0":
            raise BillerError(ERROR_MESSAGES.get(data["ResultCode"], data.get("ResultText", "AquaCo error")))
        return BillInfo(to_money(data["DueAmount"]), data.get("CustomerName", ""))

    def pay(self, reference: str, account_number: str, amount: Decimal, callback_url: str) -> BillerResult:
        data = self._call("PayRequest", {"AccountNo": account_number, "TransRef": reference, "PayAmount": str(amount)})
        if isinstance(data, BillerResult):
            return data
        if data["ResultCode"] == "0":
            return BillerResult(BillerStatus.CONFIRMED, "Paid", data.get("AquaRef"))
        return BillerResult(BillerStatus.REFUSED, ERROR_MESSAGES.get(data["ResultCode"], "AquaCo refused the payment"))

    def status(self, reference: str) -> BillerResult:
        data = self._call("StatusRequest", {"TransRef": reference})
        if isinstance(data, BillerResult):
            return data
        if data["ResultCode"] == "0":
            return BillerResult(BillerStatus.CONFIRMED, "Paid", data.get("AquaRef"))
        if data["ResultCode"] == "E404":
            return BillerResult(BillerStatus.REFUSED, ERROR_MESSAGES["E404"])
        return BillerResult(BillerStatus.UNKNOWN, ERROR_MESSAGES.get(data["ResultCode"], "AquaCo error"))
