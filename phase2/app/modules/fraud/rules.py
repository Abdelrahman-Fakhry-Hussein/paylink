"""Fraud Checks module (Chain of Responsibility pattern).

Problem: a payment must pass several independent checks, in order, and we stop at
the first one that fails. New checks will be added (e.g. "new device").
Solution: each check is a Rule object with a link to the next rule.
A rule either rejects, or passes the request to the next rule.

The rules are pure: they read a FraudContext prepared by the payment service and
return a Decision. They never touch the database, so they are easy to unit test.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal


@dataclass
class FraudContext:
    amount: Decimal
    verification_level: str  # basic | verified
    blocked: bool  # blocked by support or by an earlier velocity block
    today_total: Decimal  # amount already paid today (not counting this payment)
    recent_count: int  # payments created in the last window_seconds (not counting this one)
    service_min: Decimal
    service_max: Decimal
    rules: dict
    now: datetime


@dataclass
class Decision:
    ok: bool
    reason: str = ""
    block_minutes: int = 0  # > 0: the payment service must block the account


class Rule(ABC):
    def __init__(self) -> None:
        self.next_rule: Rule | None = None

    def then(self, rule: "Rule") -> "Rule":
        """Link the next rule and return it, so chains read left to right."""
        self.next_rule = rule
        return rule

    def check(self, ctx: FraudContext) -> Decision:
        decision = self.evaluate(ctx)
        if not decision.ok or self.next_rule is None:
            return decision
        return self.next_rule.check(ctx)

    @abstractmethod
    def evaluate(self, ctx: FraudContext) -> Decision: ...


class BlockedAccountRule(Rule):
    def evaluate(self, ctx: FraudContext) -> Decision:
        if ctx.blocked:
            return Decision(False, "Account is blocked")
        return Decision(True)


class AmountRangeRule(Rule):
    """Single payment between 5 and 10,000 EGP (and inside the biller service range)."""

    def evaluate(self, ctx: FraudContext) -> Decision:
        minimum = max(Decimal(ctx.rules["limits"]["single_min"]), ctx.service_min)
        maximum = min(Decimal(ctx.rules["limits"]["single_max"]), ctx.service_max)
        if ctx.amount < minimum:
            return Decision(False, f"Amount is below the minimum of {minimum} EGP")
        if ctx.amount > maximum:
            return Decision(False, f"Amount is above the maximum of {maximum} EGP for one payment")
        return Decision(True)


class DailyLimitRule(Rule):
    """5,000 EGP per day for basic accounts, 30,000 EGP for verified accounts."""

    def evaluate(self, ctx: FraudContext) -> Decision:
        limit = Decimal(ctx.rules["limits"]["daily"][ctx.verification_level])
        if ctx.today_total + ctx.amount > limit:
            return Decision(False, f"Daily limit of {limit} EGP would be exceeded")
        return Decision(True)


class VelocityRule(Rule):
    """More than 5 payments in 60 seconds: reject and block the account for 10 minutes."""

    def evaluate(self, ctx: FraudContext) -> Decision:
        velocity = ctx.rules["velocity"]
        if ctx.recent_count >= velocity["max_payments"]:
            return Decision(
                False,
                f"Too many payments: account blocked for {velocity['block_minutes']} minutes",
                block_minutes=velocity["block_minutes"],
            )
        return Decision(True)


def build_chain() -> Rule:
    first = BlockedAccountRule()
    first.then(AmountRangeRule()).then(DailyLimitRule()).then(VelocityRule())
    return first
