"""Exact handling of printed numbers.

A paper prints a rounded number. The only thing it tells us is an interval: "-.042" means the unrounded
value lies in [-0.0425, -0.0415]. Every comparison in ReplicAudit is made against that interval, computed
in decimal arithmetic. There is no percentage tolerance.

The interval is closed at both ends because software uses both half-up and half-to-even rounding, so a value
exactly on the boundary could have been printed either way.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

MINUS = dict.fromkeys(map(ord, "\u2212\u2013\u2014\u2012\ufe63\uff0d"), "-")
SPACES = dict.fromkeys(map(ord, "\u00a0\u2009\u202f\u200a"), " ")
_SUP = str.maketrans("\u2070\u00b9\u00b2\u00b3\u2074\u2075\u2076\u2077\u2078\u2079\u207b\u207a", "0123456789-+")
_NUM = re.compile(r"^(?P<ineq><=|>=|<|>|=|\u2264|\u2265)?\s*(?P<num>[-+]?(?:\d{1,3}(?:,\d{3})+(?:\.\d*)?|\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)"
                  r"\s*(?P<pct>%|bps?|basis points)?\s*(?P<stars>\*{1,4}|\u2020|\+)?$")
_MISSING = {"", "na", "n/a", "nan", "none", "null", ".", "-", "--", "\u2014", "inf", "-inf", "+inf", "infinity", "-infinity"}


@dataclass(frozen=True)
class Printed:
    """A number as printed: value, the size of its last printed digit, and any marks around it."""
    text: str
    value: Decimal
    ulp: Decimal                 # value of one unit in the last printed place
    sigfigs: int
    unit: str | None = None      # "percent", "bp" or None
    inequality: str | None = None
    stars: str = ""

    @property
    def lo(self) -> Decimal:
        return self.value - self.ulp / 2

    @property
    def hi(self) -> Decimal:
        return self.value + self.ulp / 2

    def __float__(self):
        return float(self.value)

    @property
    def informative(self) -> bool:
        """False for a printed 0.000: it matches every small number, so agreement says nothing."""
        return self.value != 0

    @property
    def sign(self) -> int:
        """Sign that survives rounding: 0 when the printed interval contains zero."""
        return 1 if self.lo > 0 else -1 if self.hi < 0 else 0


def parse(x) -> Printed | None:
    """Parse a printed number. Returns None for missing, infinite, undefined or unreadable text."""
    if x is None or isinstance(x, bool):
        return None
    if isinstance(x, (int, float)):
        if isinstance(x, float) and not math.isfinite(x):
            return None
        x = repr(x)
    text = str(x)
    s = text.translate(MINUS).translate(SPACES).strip().replace("\u2217", "*")
    m = re.match(r"^(.*?)\s*[x\u00d7\u00b7]\s*10\s*(?:\^?\{?([-+]?\d+)\}?|([\u2070\u00b9\u00b2\u00b3\u2074-\u2079\u207b\u207a]+))(.*)$", s)
    if m:
        s = f"{m.group(1)}e{m.group(2) or m.group(3).translate(_SUP)}{m.group(4)}"
    s = re.sub(r"^\((.*)\)$|^\[(.*)\]$", lambda k: k.group(1) or k.group(2), s).strip()
    if s.lower() in _MISSING:
        return None
    m = _NUM.match(s)
    if not m:
        return None
    num = m.group("num").replace(",", "")
    try:
        v = Decimal(num)
    except InvalidOperation:
        return None
    mant, _, exp = num.lower().partition("e")
    dec = len(mant.split(".")[1]) if "." in mant else 0
    ulp = Decimal(1).scaleb(-dec + (int(exp) if exp else 0))
    digits = re.sub(r"\D", "", mant).lstrip("0")
    pct = m.group("pct")
    ineq = {"\u2264": "<=", "\u2265": ">="}.get(m.group("ineq"), m.group("ineq"))
    return Printed(text, v, ulp, len(digits), {"%": "percent"}.get(pct, "bp") if pct else None,
                   None if ineq in (None, "=") else ineq, m.group("stars") or "")


AGREE, DIFFER, UNDETERMINED = "agrees", "differs", "undetermined"


def compare(reported, computed) -> str:
    """Could `computed` have been printed as `reported`?

    agrees        the computed value lies inside the printed rounding interval
    differs       it cannot
    undetermined  the computed value was itself printed too coarsely to tell, or a value is missing
    """
    r = reported if isinstance(reported, Printed) else parse(reported)
    c = computed if isinstance(computed, Printed) else parse(computed)
    if r is None or c is None:
        return UNDETERMINED
    if r.inequality:
        ok = {"<": c.value < r.value, "<=": c.value <= r.value, ">": c.value > r.value, ">=": c.value >= r.value}
        return AGREE if ok[r.inequality] else DIFFER
    if c.inequality:
        return UNDETERMINED
    if c.ulp <= r.ulp:
        return AGREE if r.lo <= c.value <= r.hi else DIFFER
    if c.hi < r.lo or c.lo > r.hi:
        return DIFFER
    return UNDETERMINED


def compare_count(reported, computed) -> str:
    """Sample sizes are exact integers: no rounding, no tolerance."""
    r, c = parse(reported), parse(computed)
    if r is None or c is None:
        return UNDETERMINED
    if r.value != r.value.to_integral_value() or c.value != c.value.to_integral_value():
        return UNDETERMINED
    return AGREE if r.value == c.value else DIFFER


def scaled(p: Printed, factor) -> Printed:
    f = Decimal(str(factor))
    return Printed(p.text, p.value * f, p.ulp * abs(f), p.sigfigs, p.unit, p.inequality, p.stars)


def sign_of(x) -> int:
    p = x if isinstance(x, Printed) else parse(x)
    return 0 if p is None else p.sign


def p_value(stat, dist=None, df=None):
    """Two-sided p-value, only when the reference distribution is known.

    dist: "t" (needs df), "z"/"normal". Anything else returns None; the normal distribution is never assumed.
    """
    try:
        t = abs(float(stat))
    except (TypeError, ValueError):
        return None
    if not math.isfinite(t):
        return None
    if dist in ("z", "normal"):
        return math.erfc(t / math.sqrt(2))
    if dist == "t" and df:
        from scipy.stats import t as T
        return float(2 * T.sf(t, float(df)))
    return None


def stars(p, levels=(0.01, 0.05, 0.10)) -> str:
    if p is None:
        return ""
    return "***" if p < levels[0] else "**" if p < levels[1] else "*" if p < levels[2] else ""
