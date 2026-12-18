"""Fees and Commissions module (Strategy pattern).

Problem: there are several ways to compute a fee (fixed, percentage, tiered) and
more will come. Without a pattern this becomes one growing if/elif block.
Solution: each way is a small class with the same method fee(amount). The
FeeCalculator chooses the strategy from configuration (business_rules.json -> "fees").
A new fee rule = one new class + one line in FEE_TYPES. Nothing else changes.
"""

from abc import ABC, abstractmethod
from datetime import date
from decimal import Decimal

from app.shared.money import ZERO, to_money


class FeeStrategy(ABC):
    @abstractmethod
    def fee(self, amount: Decimal) -> Decimal: ...


class FixedFee(FeeStrategy):
    """Electricity and water: always 2.50 EGP."""

    def __init__(self, amount: str) -> None:
        self.amount = to_money(amount)

    def fee(self, amount: Decimal) -> Decimal:
        return self.amount


class PercentageFee(FeeStrategy):
    """Mobile top-up: 1.5% of the amount, at least 1.00 EGP."""

    def __init__(self, percent: str, minimum: str) -> None:
        self.percent = Decimal(percent)
        self.minimum = to_money(minimum)

    def fee(self, amount: Decimal) -> Decimal:
        return max(to_money(amount * self.percent / 100), self.minimum)


class TieredFee(FeeStrategy):
    """Internet: 2.00 EGP up to 200 EGP, 4.00 EGP above. up_to = null means 'no upper limit'."""

    def __init__(self, tiers: list[dict]) -> None:
        self.tiers = [(None if t["up_to"] is None else to_money(t["up_to"]), to_money(t["fee"])) for t in tiers]

    def fee(self, amount: Decimal) -> Decimal:
        for up_to, fee in self.tiers:
            if up_to is None or amount <= up_to:
                return fee
        return self.tiers[-1][1]


FEE_TYPES = {
    "fixed": lambda cfg: FixedFee(cfg["amount"]),
    "percentage": lambda cfg: PercentageFee(cfg["percent"], cfg["minimum"]),
    "tiered": lambda cfg: TieredFee(cfg["tiers"]),
}


def build_strategy(config: dict) -> FeeStrategy:
    return FEE_TYPES[config["type"]](config)


class FeeCalculator:
    def __init__(self, rules: dict) -> None:
        self.rules = rules

    def promotion_active(self, biller_code: str, today: date) -> bool:
        promo = self.rules["promotion"]
        if promo.get("biller_code") != biller_code or not promo.get("start") or not promo.get("end"):
            return False
        return date.fromisoformat(promo["start"]) <= today <= date.fromisoformat(promo["end"])

    def fee_for(self, biller_code: str, category: str, amount: Decimal, today: date) -> Decimal:
        if self.promotion_active(biller_code, today):
            return ZERO
        return build_strategy(self.rules["fees"][category]).fee(amount)

    def commission(self, fee: Decimal) -> Decimal:
        """Agent commission: 40% of the service fee."""
        return to_money(fee * Decimal(self.rules["agent_commission_percent"]) / 100)
