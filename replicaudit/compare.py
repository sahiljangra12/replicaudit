"""Guards and summaries shared by the pipeline. The comparison rules themselves are in numeric.py and match.py."""
from __future__ import annotations

import re

from .numeric import p_value, stars  # noqa: F401  (stars is imported from here by older code)


def target_literals(target_b) -> list[str]:
    """Spellings of the target number that must not be hard-coded in a script."""
    s = str(target_b).replace("\u2212", "-").strip().lstrip("+").rstrip("*")
    neg = s.startswith("-")
    core = s.lstrip("-")
    if core.startswith("."):
        core = "0" + core
    forms = {core, core.lstrip("0") if core.startswith("0.") else core}
    return [("-" if neg else "") + f for f in forms if len(f.replace(".", "").strip("0")) >= 2]  # skip trivial numbers like 0.1


_READS_RESULTS = re.compile(r"""['"][^'"\n]*\.(?:log|smcl|lst|tex|rout)['"]""", re.I)


def script_problem(code: str, target_b) -> str | None:
    """Reasons to refuse a model-written script: it types the answer in, or reads it from a results file."""
    if any(lit in code for lit in target_literals(target_b)):
        return "The script contains a number that must be computed from the data. Remove hard-coded results."
    if _READS_RESULTS.search(code):
        return "The script reads a log or table file. Compute the estimate from the data instead."
    return None


_FORMULA = re.compile(r"""['"]([^'"\n~]+)~([^'"\n]+)['"]""")


def outcome_as_control(code: str) -> str | None:
    """A formula with its own outcome on the right-hand side is not a check of anything."""
    for y, x in _FORMULA.findall(code):
        name = re.findall(r"[A-Za-z_][\w.]*", y)
        if name and re.search(rf"(?<![\w.]){re.escape(name[-1])}(?![\w.])", x):
            return f"The outcome {name[-1]} is also used as a control."
    return None


def robustness_summary(base_b, variants: list[dict]) -> dict:
    """Describes how the estimate moves. There is no pass mark: a share of significant specifications is not a
    measure of whether a result is right, and specifications that change the estimand are counted apart."""
    ok = [v for v in variants if v.get("b") is not None]
    if not ok:
        return {"n": 0, "n_failed": len(variants)}
    comparable = [v for v in ok if not v.get("changes_estimand")]
    withp = [v for v in ok if v.get("p") is not None]
    return {"n": len(ok), "n_failed": len(variants) - len(ok), "n_comparable": len(comparable),
            "n_same_sign": sum((v["b"] > 0) == (base_b > 0) for v in ok),
            "n_with_p": len(withp), "n_p_below_05": sum(v["p"] < 0.05 for v in withp),
            "min_b": min(v["b"] for v in ok), "max_b": max(v["b"] for v in ok)}
