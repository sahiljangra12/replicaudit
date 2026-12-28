"""The v1 matching engine (ReplicAudit 0.2.0, commit 6afa0b2), frozen unchanged so the benchmark can compare it with v2.
Nothing in the application imports this file."""
from __future__ import annotations

import math
import re
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

def decimals_of(s) -> int:
    s = str(s).strip()
    m = re.search(r"\.(\d+)", s)
    return len(m.group(1)) if m else 0


def pvalue(b, se):
    if b is None or not se:
        return None
    z = abs(b / se)
    return math.erfc(z / math.sqrt(2))


def stars(p):
    if p is None:
        return ""
    return "***" if p < 0.01 else "**" if p < 0.05 else "*" if p < 0.10 else ""


def verdict(target_b, target_se, b, se, target_n=None, n=None) -> dict:
    if b is None:
        return {"verdict": "failed"}
    tb = float(target_b)
    dec = decimals_of(target_b)
    tol = 0.5 * 10 ** (-dec) + 1e-12 if dec else abs(tb) * 0.005
    out = {"diff_b": b - tb, "rel_diff": (b - tb) / tb if tb else None,
           "p": pvalue(b, se), "stars": stars(pvalue(b, se))}
    b_ok = abs(b - tb) <= tol
    se_ok = True
    if target_se not in (None, "") and se is not None:
        tse = float(target_se)
        se_tol = 0.5 * 10 ** (-decimals_of(target_se)) + 1e-12
        se_ok = abs(se - tse) <= se_tol
        out["diff_se"] = se - tse
        out["target_stars"] = stars(pvalue(tb, tse))
    n_ok = True
    if target_n not in (None, "") and n not in (None, ""):
        n_ok = int(float(target_n)) == int(float(n))
        out["n_matches"] = n_ok
    same_sign = (b > 0) == (tb > 0)
    if b_ok and se_ok and n_ok:
        v = "exact"
    elif same_sign and tb and abs(b - tb) / abs(tb) <= 0.05:
        v = "close"
    elif same_sign:
        v = "same_sign"
    else:
        v = "different"
    out["verdict"] = v
    return out


NUM_RE = re.compile(r"(?<![\w.])[-−]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?")
WINDOW = 260  # characters after the coefficient in which the standard error must appear


def _round(x: float, d: int) -> Decimal:
    return Decimal(repr(x)).quantize(Decimal(1).scaleb(-d), rounding=ROUND_HALF_UP)


def _target(s: str):
    d = decimals_of(s)
    return Decimal(str(s).replace("−", "-").strip()).quantize(Decimal(1).scaleb(-d)), d


def numbers(text: str):
    for m in NUM_RE.finditer(text):
        try:
            yield m.start(), float(m.group().replace("−", "-")), m.group()
        except ValueError:
            continue


def find_claim(claim: dict, texts: dict[str, str], max_hits: int = 3) -> list[dict]:
    try:
        tb, db = _target(claim["b"])
    except Exception:
        return []
    se = claim.get("se")
    tse, dse = _target(se) if se not in (None, "") else (None, None)
    hits = []
    for fname, text in texts.items():
        nums = list(numbers(text))
        for i, (pos, val, raw) in enumerate(nums):
            if "." not in raw and "e" not in raw.lower():
                continue
            if _round(val, db) != tb:
                continue
            if tse is None:
                hits.append(_hit(fname, text, pos, raw, None))
            else:
                for pos2, val2, raw2 in nums[i + 1:i + 12]:
                    if pos2 - pos > WINDOW:
                        break
                    if _round(abs(val2), dse) == abs(tse):
                        hits.append(_hit(fname, text, pos, raw, raw2))
                        break
            if len(hits) >= max_hits:
                return hits
    return hits


def _hit(fname, text, pos, raw, raw_se):
    a = text.rfind("\n", 0, max(0, pos - 1))
    a = text.rfind("\n", 0, max(0, a - 1)) if a > 0 else 0
    b = text.find("\n", pos + 120)
    snippet = text[max(0, a):b if b > 0 else pos + 200].strip("\n")
    line = text.count("\n", 0, pos) + 1
    return {"file": fname, "line": line, "coef_text": raw, "se_text": raw_se, "snippet": snippet[:600]}


def load_texts(run_dir: Path) -> dict[str, str]:
    run_dir = Path(run_dir)
    out = {}
    for p in sorted(run_dir.rglob("*")):
        if p.is_file() and p.suffix.lower() in {".txt", ".log", ".csv", ".tsv", ".tex", ".md", ".html", ".out", ".smcl", ".json", ".rout"}:
            if p.name == "run_log.txt" or p.name.endswith(".stderr.txt") and p.stat().st_size == 0:
                continue
            try:
                out[str(p.relative_to(run_dir))] = p.read_text(errors="replace")[:5_000_000]
            except Exception:
                pass
    return out


def match_claims(claims: list[dict], run_dir: Path) -> None:
    texts = load_texts(run_dir)
    for c in claims:
        hits = find_claim(c, texts)
        c["authors_code"] = {"found": bool(hits), "hits": hits}


def v1_authors_code(claim: dict, texts: dict[str, str]) -> str:
    """What pipeline.py 0.2.0 did: any hit was given the verdict "exact"."""
    return "exact" if find_claim(claim, texts) else "not_found"
