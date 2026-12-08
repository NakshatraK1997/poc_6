"""Decimal context and rounding rules (financial-model.md section 1). No float anywhere."""
from __future__ import annotations

import decimal
from collections.abc import Iterator
from contextlib import contextmanager
from decimal import ROUND_HALF_EVEN, Context, Decimal

ZERO = Decimal(0)
ONE = Decimal(1)
CONTEXT = Context(prec=28, rounding=ROUND_HALF_EVEN, traps=[decimal.InvalidOperation, decimal.DivisionByZero, decimal.Overflow])

_MONEY = Decimal("0.01")
_RATE = Decimal("0.000001")
MAX_TOTAL = Decimal("1e15")


@contextmanager
def engine_context() -> Iterator[None]:
    """Thread-local context: precision 28, half-even. Everything in the engine runs inside it."""
    with decimal.localcontext(CONTEXT):
        yield


def money(x: Decimal) -> Decimal:
    """Round to 2 decimals (money, payback, npv) - applied to outputs only."""
    return x.quantize(_MONEY, rounding=ROUND_HALF_EVEN)


def rate(x: Decimal) -> Decimal:
    """Round to 6 decimals (ROI and other fractions) - applied to outputs only."""
    return x.quantize(_RATE, rounding=ROUND_HALF_EVEN)


def canonical(x: Decimal) -> str:
    """Normalised string used in the input hash: no exponent, no trailing zeros, no negative zero."""
    if x == 0:
        return "0"
    text = format(x.normalize(), "f")
    return text
