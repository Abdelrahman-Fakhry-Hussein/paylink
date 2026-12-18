"""Money rule from the brief: exact decimal types, never floating point."""

from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")


def fee_total(amount: Decimal, fee: Decimal) -> Decimal:
    """Bill amount + service fee, rounded to piasters (2 decimal places)."""
    return (amount + fee).quantize(CENT, rounding=ROUND_HALF_UP)
