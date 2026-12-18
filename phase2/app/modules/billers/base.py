"""Biller Integration module: the common interface every biller adapter implements.

Adapter pattern: each biller speaks a different "language" (JSON in pounds, XML with
error codes, asynchronous callbacks, ...). The rest of PayLink only knows this
interface: inquiry(), pay(), status(). Each adapter translates.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum

import httpx

# One shared client = reused TCP connections to the billers (much faster under load).
_http = httpx.Client(limits=httpx.Limits(max_connections=20, max_keepalive_connections=20))


class BillerStatus(str, Enum):
    CONFIRMED = "confirmed"  # biller says: paid
    REFUSED = "refused"  # biller says: not paid (or never received it) -> safe to refund
    ACCEPTED = "accepted"  # biller will tell us later through a callback (TopUpNet)
    UNKNOWN = "unknown"  # no clear answer (timeout) -> keep the money held


@dataclass
class BillInfo:
    amount: Decimal
    customer_name: str = ""


@dataclass
class BillerResult:
    status: BillerStatus
    message: str = ""
    biller_reference: str | None = None


class BillerError(Exception):
    """A bill inquiry failed (unknown account, biller down). No money is involved."""


class BillerAdapter(ABC):
    supports_inquiry = True

    def __init__(self, base_url: str, timeout: float) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    @abstractmethod
    def inquiry(self, account_number: str) -> BillInfo: ...

    @abstractmethod
    def pay(self, reference: str, account_number: str, amount: Decimal, callback_url: str) -> BillerResult: ...

    @abstractmethod
    def status(self, reference: str) -> BillerResult: ...

    def _send(self, method: str, path: str, **kwargs) -> httpx.Response | BillerResult:
        """Send one HTTP request and turn network problems into a safe BillerResult.

        - Could not connect: the biller never received the request -> REFUSED (refund is safe).
        - Timeout or 5xx after sending: the biller MAY have received it -> UNKNOWN (keep money held).
        """
        try:
            return self._check(_http.request(method, self.base_url + path, timeout=self.timeout, **kwargs))
        except (httpx.ConnectError, httpx.ConnectTimeout):
            return BillerResult(BillerStatus.REFUSED, "Biller is not reachable, please try again later")
        except httpx.TimeoutException:
            return BillerResult(BillerStatus.UNKNOWN, "Biller did not answer in time")
        except httpx.HTTPError as exc:
            return BillerResult(BillerStatus.UNKNOWN, f"Biller communication error: {exc}")

    @staticmethod
    def _check(response: httpx.Response) -> httpx.Response | BillerResult:
        if response.status_code >= 500:
            return BillerResult(BillerStatus.UNKNOWN, f"Biller error HTTP {response.status_code}")
        return response
