"""Money handling (ADR-0002): Decimal only, two places, transmitted as strings, floats rejected."""

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Annotated, Any

from pydantic import BeforeValidator, PlainSerializer

CENT = Decimal("0.01")
ZERO = Decimal("0.00")
MAX = Decimal("1e16")


def to_money(value: Any) -> Decimal:
    if isinstance(value, bool) or isinstance(value, float):
        raise ValueError('money must be a decimal string like "12.50", not a float')
    if isinstance(value, Decimal):
        d = value
    elif isinstance(value, int):
        d = Decimal(value)
    elif isinstance(value, str):
        try:
            d = Decimal(value.strip())
        except InvalidOperation as e:
            raise ValueError("invalid money amount") from e
    else:
        raise ValueError("invalid money amount")
    if not d.is_finite() or abs(d) >= MAX:  # NUMERIC(18,2) holds up to 16 digits before the point
        raise ValueError("invalid money amount")
    try:
        q = d.quantize(CENT)
    except InvalidOperation as e:
        raise ValueError("invalid money amount") from e
    if d != q:
        raise ValueError("money has at most 2 decimal places")
    return q


def fmt(d: Decimal) -> str:
    return str(d.quantize(CENT, rounding=ROUND_HALF_UP))


Money = Annotated[Decimal, BeforeValidator(to_money), PlainSerializer(fmt, return_type=str, when_used="json")]
