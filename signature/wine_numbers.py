"""Percentages that never claim more than was measured (signature scripts; see README).

Plain rounding can state something false at the two ends of the scale: 20,403 of 20,411 kg is
99.96%, which rounds to "100.0%", a full truck; a loss of $4 on $1,000,000 rounds to "0.00%", no
loss. percent() rounds half up everywhere else, but it returns exactly 100 only when part equals
whole and exactly 0 only when part is 0. Otherwise it returns the nearest step on the true side
(99.9 and 0.1 with one digit). percent_text() writes the tiny case as "<0.1%", so a nonzero share
is never shown larger than it is. The web page (wine_web.py, pctText) follows the same rule.

Written with AI assistance as part of the signature extension.
"""
import math
from fractions import Fraction


def percent(part, whole, digits=1):
    """100 * part / whole rounded to `digits` decimals, never across 0 or 100. None if whole is 0."""
    if not whole:
        return None
    exact = Fraction(part) * 100 / Fraction(whole)
    step = Fraction(1, 10 ** digits)
    value = math.floor(abs(exact) / step + Fraction(1, 2)) * step   # half up, by size
    if exact != 0 and value == 0:
        value = step                      # some, but less than one step
    if abs(exact) < 100 and value >= 100:
        value = 100 - step                # almost all, but not all
    value = value if exact >= 0 else -value
    return round(float(value), digits)


def percent_text(part, whole, digits=1):
    """percent() as text: '99.9%', '100.0%', '<0.1%', or 'n/a' when whole is 0."""
    value = percent(part, whole, digits)
    if value is None:
        return "n/a"
    exact = Fraction(part) * 100 / Fraction(whole)
    step = 10 ** -digits
    if 0 < abs(exact) < step / 2:
        return f"{'-' if exact < 0 else ''}<{step:.{digits}f}%"
    return f"{value:.{digits}f}%"
