"""Checks of the paper against itself, using only its printed numbers.

Every check uses interval arithmetic on the printed precision, so rounding alone can never raise a flag.
Findings describe the numbers. They never say why the numbers differ, and they are not evidence of misconduct.
"""
from __future__ import annotations

from .claims import RATIO_TYPES, name_key
from .numeric import p_value, parse

CLASSES = {"confirmed": "Confirmed discrepancy", "potential": "Potential discrepancy", "ambiguity": "Reporting ambiguity",
           "method": "Methodological concern", "evidence": "Requires additional evidence"}


def _iv(p):
    return float(p.lo), float(p.hi)


def _ratio(b, se):
    """Range of |b/se| allowed by rounding."""
    blo, bhi = _iv(b)
    slo, shi = _iv(se)
    if slo <= 0:
        return None
    small = 0.0 if blo <= 0 <= bhi else min(abs(blo), abs(bhi))
    return small / shi, max(abs(blo), abs(bhi)) / slo


def check(claims: list[dict]) -> list[dict]:
    out = []

    def add(kind, claim_ids, text, evidence):
        out.append({"class": kind, "class_label": CLASSES[kind], "claims": claim_ids, "finding": text, "evidence": evidence})

    ts = {}
    for c in claims:
        i, ratio = c["id"], c.get("coefficient_type") in RATIO_TYPES
        b, se, st, p = (parse(c.get(k)) for k in ("b", "se", "statistic", "p"))
        lo, hi = parse(c.get("ci_low")), parse(c.get("ci_high"))
        if se is not None and se.value < 0:
            add("confirmed", [i], "The reported standard error is negative.", f"se = {c['se']}")
            continue
        if lo and hi and lo.value > hi.value:
            add("confirmed", [i], "The lower confidence limit is above the upper one.", f"[{c['ci_low']}, {c['ci_high']}]")
        elif b and lo and hi:
            if b.hi < lo.lo or b.lo > hi.hi:
                add("confirmed", [i], "The estimate lies outside its own confidence interval.", f"b = {c['b']}, interval [{c['ci_low']}, {c['ci_high']}]")
            elif not ratio:
                mid = (_iv(lo)[0] + _iv(hi)[0]) / 2, (_iv(lo)[1] + _iv(hi)[1]) / 2
                if mid[0] > float(b.hi) + 1e-12 or mid[1] < float(b.lo) - 1e-12:
                    add("potential", [i], "The confidence interval is not centred on the estimate. Bootstrap or transformed intervals can do this.", f"b = {c['b']}, midpoint between {mid[0]:.4g} and {mid[1]:.4g}")
        r = _ratio(b, se) if b and se and not ratio else None
        if r and st:
            s = sorted(abs(x) for x in _iv(st))
            if s[0] > r[1] * (1 + 1e-9) or s[1] < r[0] * (1 - 1e-9):
                add("confirmed", [i], "The test statistic is not the estimate divided by its standard error (for a test against zero).", f"b/se is between {r[0]:.3f} and {r[1]:.3f}; reported {c['statistic']}")
        if p and st and c.get("df") and parse(c["df"]):
            a, z = sorted(abs(x) for x in _iv(st))
            df = float(parse(c["df"]))
            pmin, pmax = p_value(z, "t", df), p_value(a, "t", df)
            if p.inequality in ("<", "<="):
                bad = pmin > float(p.value)
            elif p.inequality:
                bad = pmax < float(p.value)
            else:
                bad = pmax < float(p.lo) or pmin > float(p.hi)
            if bad:
                add("potential", [i], "The p-value does not follow from the test statistic and degrees of freedom (two-sided t test).", f"t = {c['statistic']}, df = {c['df']} gives p between {pmin:.4g} and {pmax:.4g}; reported {c['p']}")
        if r and c.get("stars") is not None:
            ts.setdefault((c.get("table"), c.get("panel")), []).append((c, r))
    # More stars must not go with a clearly smaller |t| in the same table. No star convention is assumed.
    for (table, _), rows in ts.items():
        if table is None:
            continue
        for x, rx in rows:
            worse = next((y for y, ry in rows if len(x["stars"]) > len(y["stars"] or "") and rx[1] + 0.1 < ry[0]), None)
            if worse:
                add("potential", [x["id"], worse["id"]], "An estimate with more significance marks has a smaller |estimate/se| than one with fewer marks in the same table.",
                    f"{x['b']} ({x['se']}) against {worse['b']} ({worse['se']})")
    cell, ncol = {}, {}
    for c in claims:
        if not c.get("table") or not c.get("column"):
            continue
        key = (c["table"], c.get("panel"), c["column"])
        if c.get("variable"):
            cell.setdefault((*key, name_key(c["variable"])), []).append(c)
        if c.get("n") and parse(c["n"]):
            ncol.setdefault(key, {}).setdefault(parse(c["n"]).value, []).append(c["id"])
    for k, cs in cell.items():
        if len({(c["b"], c.get("se")) for c in cs}) > 1:
            add("ambiguity", [c["id"] for c in cs], f"Table {k[0]}, column {k[2]} has several different values under the same row label.",
                "; ".join(f"{c['b']} ({c.get('se')})" for c in cs[:6]))
    for k, ns in ncol.items():
        if len(ns) > 1:
            add("potential", [i for v in ns.values() for i in v], f"Table {k[0]}, column {k[2]} is listed with different sample sizes.", ", ".join(f"{int(n):,}" for n in ns))
    return out
