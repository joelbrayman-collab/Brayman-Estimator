"""One strict reader for every number a person types into a service screen (hours, quantity, prices, rates, payments, changes,
HST). It never guesses: a typed value is accepted only when it can be read one way. A comma is a thousands separator only in
groups of three ("1,500.00"); "1,5" or "12,50" (a decimal comma) is refused with the correction, never read as 15 or 1250.
More decimal places than the field keeps are refused, not rounded away (0.001 is not zero). NaN, Infinity, exponents, signs
where none belong and non-ASCII digits are refused. Nothing is saved when a value is refused."""
from __future__ import annotations

import re
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

from app.services.service_work_orders import ServiceError

_PLAIN = re.compile(r"^(?P<int>[0-9]+)?(?:\.(?P<frac>[0-9]+))?$")
_GROUPED = re.compile(r"^(?P<int>[0-9]{1,3}(?:,[0-9]{3})+)(?:\.(?P<frac>[0-9]+))?$")
STORED_MAX = Decimal("999999999999.99")      # the largest value a Numeric(14,2) column keeps
HINT = "use a point for decimals (1.5) and a comma only for thousands (1,500)"


def parse_decimal(raw, label: str, *, places: int = 2, minimum: Optional[Decimal] = Decimal("0"), maximum: Optional[Decimal] = None,
                  allow_zero: bool = False, allow_negative: bool = False, currency: bool = False) -> Decimal:
    shown = str(raw if raw is not None else "").strip()[:24]
    text = str(raw if raw is not None else "").strip()
    if not text or len(text) > 32:
        raise ServiceError(f"{label}: enter a number, {HINT}.")
    sign = 1
    if allow_negative and text[0] == "-":
        sign, text = -1, text[1:]
    if currency and text.startswith("$"):
        text = text[1:]
    elif text.startswith("$"):
        raise ServiceError(f"{label}: '{shown}' is not a money amount. Enter just the number, {HINT}. Nothing was saved.")
    m = _GROUPED.match(text) or _PLAIN.match(text)
    if not m or not ((m.group("int") or "") or (m.group("frac") or "")):
        raise ServiceError(f"{label}: '{shown}' cannot be read as a number. Enter a number, {HINT}. Nothing was saved.")
    whole = (m.group("int") or "0").replace(",", "")
    frac = m.group("frac") or ""
    if len(frac) > places and frac[places:].strip("0"):
        raise ServiceError(f"{label}: '{shown}' has more than {places} decimal places. "
                           f"Enter at most {places}, for example 1.25. Nothing was saved.")
    exact = sign * Decimal(f"{whole}.{frac[:places] or '0'}")          # exact, no context rounding: safe at any length
    if abs(exact) > STORED_MAX or (maximum is not None and exact > maximum):
        # bounds are judged on the exact value, before anything is quantized or stored
        if maximum is not None and abs(exact) <= STORED_MAX:
            raise ServiceError(f"{label}: enter an amount between 0 and {maximum}. Nothing was saved.")
        raise ServiceError(f"{label}: '{shown}' is larger than can be entered (the most is {STORED_MAX:,}). Nothing was saved.")
    value = exact.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    if value == 0 and not allow_zero:
        raise ServiceError(f"{label}: enter an amount above zero." if maximum is None else f"{label}: enter an amount between 0 and {maximum}.")
    if (minimum is not None and value < minimum) or (maximum is not None and value > maximum):
        if allow_negative:
            raise ServiceError(f"{label}: '{shown}' is outside the amount that can be entered.")
        raise ServiceError(f"{label}: enter an amount above zero." if maximum is None else f"{label}: enter an amount between 0 and {maximum}.")
    return value


def fit(value, what: str = "That amount") -> Decimal:
    """A derived money figure (a line, subtotal, tax or total) must fit the stored column; refused clearly otherwise, never a crash."""
    value = Decimal(value)
    if abs(value) > STORED_MAX:
        raise ServiceError(f"{what} would be larger than can be stored (the most is {STORED_MAX:,}). Nothing was saved. "
                           f"Check the hours, quantities and prices.")
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def library_number(raw: str, label: str, *, maximum: Decimal, places: int = 2):
    """Validate a cost or component against the precision of its storage column."""
    if not raw:
        return None, f"{label} is required."
    try:
        return parse_decimal(raw, label, places=places, maximum=maximum, allow_zero=True), None
    except ServiceError:
        return None, (f"{label} must be between 0 and {maximum:,} with up to {places} decimal places. "
                      "Nothing was saved.")
