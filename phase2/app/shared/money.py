"""Money helpers. Rule: exact decimals only, never float.

In Python we use Decimal with 2 places (pounds and piasters, e.g. 352.50).
In the database we store whole piasters as integers (352.50 EGP -> 35250),
because an integer is exact in every database (SQLite has no exact decimal type).
"""

from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")
ZERO = Decimal("0.00")


def to_money(value: object) -> Decimal:
    """'352.5', 352.5 or Decimal('352.5') -> Decimal('352.50')."""
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def to_piasters(amount: Decimal) -> int:
    return int(to_money(amount) * 100)


def from_piasters(piasters: int) -> Decimal:
    return (Decimal(piasters) / 100).quantize(CENT)
