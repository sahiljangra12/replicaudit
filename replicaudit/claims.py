"""The structured statistical claim.

One claim is one reported number together with everything known about the model it came from. A field that
is not known is None and stays None: nothing here guesses. `unknown()` lists the gaps, and the matcher lowers
its verdict when a gap matters.
"""
from __future__ import annotations

import csv
import json
import re
from pathlib import Path

from .numeric import MINUS, parse

FIELDS = {
    # identity of the paper
    "paper_id": "Paper identifier", "paper_version": "Paper version", "doi": "DOI",
    # where the number is printed
    "table": "Table", "figure": "Figure", "panel": "Panel", "column": "Column", "page": "Page",
    "bbox": "Position on the page", "source": "How the claim was listed", "evidence": "Text it was read from",
    # which model
    "model_id": "Model identifier", "specification": "Regression specification", "outcome": "Dependent variable",
    "variable": "Independent variable", "transformation": "Variable transformation", "interaction": "Interaction term",
    "reference_category": "Reference category", "sample": "Sample restrictions", "estimator": "Estimation method",
    "variance": "Variance estimator", "cluster": "Clustering level", "fixed_effects": "Fixed effects",
    "weights": "Weighting", "data_transformation": "Data transformation", "missing_data": "Missing-data treatment",
    # the numbers
    "coefficient_type": "Coefficient type", "b": "Estimate", "se": "Standard error", "ci_low": "CI lower",
    "ci_high": "CI upper", "ci_level": "Confidence level", "statistic": "Test statistic", "p": "P-value",
    "df": "Degrees of freedom", "n": "Sample size", "units": "Units", "stars": "Significance marks",
    # a tolerance is only used when a reason is given with it
    "tolerance": "Tolerance", "tolerance_reason": "Reason for the tolerance",
    # how sure we are about the extraction (not about the statistics)
    "extraction_notes": "Extraction warnings", "confirmed_by": "Mapping confirmed by",
}
ALIASES = {
    "dependent_variable": "outcome", "depvar": "outcome", "dep_var": "outcome", "col": "column", "coef": "b",
    "coefficient": "b", "estimate": "b", "std_error": "se", "std.error": "se", "standard_error": "se", "nobs": "n",
    "observations": "n", "sample_size": "n", "term": "variable", "independent_variable": "variable",
    "p_value": "p", "pvalue": "p", "model": "model_id", "clustering": "cluster", "vcov": "variance",
}
COEF_TYPES = {"coefficient", "log_odds", "odds_ratio", "hazard_ratio", "risk_ratio", "incidence_rate_ratio",
              "marginal_effect", "standardized", "mean", "mean_difference", "correlation", "proportion", "other"}
RATIO_TYPES = {"odds_ratio", "hazard_ratio", "risk_ratio", "incidence_rate_ratio"}
_BLANK = {"", "null", "none", "na", "n/a", "unknown", "not stated"}
_DESC = re.compile(r"^\s*(?:(?:Supplementary\s+)?Table\s+(?P<table>[A-Z]?\d+[A-Za-z]?)|Page\s+(?P<page>\d+))"
                   r"(?:[,\s]+panel\s+(?P<panel>\w+))?(?:[,\s]+col(?:umn)?\.?\s*(?P<column>\d+))?\s*:\s*(?P<rest>.*)$", re.I)


def _clean(v):
    if v is None:
        return None
    if isinstance(v, (list, dict, bool)):
        return v
    s = str(v).strip()
    return None if s.lower() in _BLANK else s


def normalise(row: dict, paper: dict | None = None) -> dict:
    """One submitted, extracted or legacy row -> a full claim. Unknown fields are present and None."""
    r = {}
    for k, v in row.items():
        if k is None:
            continue
        key = str(k).strip().lower().replace(" ", "_")
        key = ALIASES.get(key, key)
        if key not in r or r[key] is None:
            r[key] = v if key in ("attempts", "authors_code", "compare", "rebuilt") else _clean(v)
    c = {"id": str(r.get("id") or "claim"), "description": str(r.get("description") or ""),
         "main": str(r.get("main") or "").strip().lower() in {"1", "true", "yes", "y"}}
    for f in FIELDS:
        c[f] = r.get(f)
    for f in ("b", "se", "n"):
        if c[f] is not None:
            c[f] = str(c[f]).translate(MINUS)
    m = _DESC.match(c["description"])
    if m:  # "Table 2 col 3: Rainfall" states these; it does not state the outcome
        for f in ("table", "page", "panel", "column"):
            c[f] = c[f] or m.group(f)
        rest = m.group("rest").strip()
        if not c["variable"] and rest and len(rest) <= 70 and not re.search(r"\b(on|effect|of|by)\b", rest):
            c["variable"] = rest
            c["variable_from"] = "row label"
    p = parse(c["b"])
    if p and p.stars and not c["stars"]:
        c["stars"] = p.stars
    if p and p.stars:  # keep the marks in one place only
        c["b"] = re.sub(r"[*\u2217\u2020+]+$", "", c["b"].strip()).strip()
    if c["coefficient_type"]:
        t = c["coefficient_type"].lower().replace(" ", "_").replace("-", "_")
        c["coefficient_type"] = {"or": "odds_ratio", "hr": "hazard_ratio", "rr": "risk_ratio",
                                 "irr": "incidence_rate_ratio"}.get(t, t if t in COEF_TYPES else "other")
    for k, v in (paper or {}).items():
        if k in FIELDS and not c.get(k):
            c[k] = v
    return c


def unknown(c: dict) -> list[str]:
    return [f for f in FIELDS if c.get(f) in (None, "")]


def load_claims(path, paper: dict | None = None) -> list[dict]:
    path = Path(path)
    if path.suffix.lower() == ".json":
        rows = json.loads(path.read_text(encoding="utf-8"))
    else:
        with open(path, newline="", encoding="utf-8-sig") as fh:
            rows = list(csv.DictReader(fh))
    seen, out = {}, []
    for row in rows:
        c = normalise(row, paper)
        c["id"] = re.sub(r"[^\w.-]+", "_", c["id"])[:60] or "claim"  # used in file names
        seen[c["id"]] = seen.get(c["id"], 0) + 1
        if seen[c["id"]] > 1:
            c["id"] = f"{c['id']}_{seen[c['id']]}"
        out.append(c)
    return out


_DIGITS = re.compile(r"(?<![A-Za-z_])[-+\u2212]?\d*\.\d+(?:[eE][-+]?\d+)?\*{0,3}")


def blind_description(c: dict) -> str:
    """What the reconstruction stage may see: the model, never the numbers it is supposed to arrive at."""
    known = [f"{FIELDS[f]}: {c[f]}" for f in ("table", "panel", "column", "outcome", "variable", "interaction", "transformation",
                                              "sample", "estimator", "variance", "cluster", "fixed_effects", "weights",
                                              "coefficient_type", "specification") if c.get(f)]
    return "; ".join([_DIGITS.sub("[number withheld]", c.get("description") or "")] +
                     [_DIGITS.sub("[number withheld]", k) for k in known])


# ------------------------------------------------------------------ names of variables
_FN = re.compile(r"^(log10|log2|log1p|log|ln|sqrt|exp|asinh|ihs|scale|std|z|factor|as\.factor|c|i|diff|lag|l|d)\((.*)\)$")
_PRE = re.compile(r"^(log10|log2|log1p|log|ln|asinh|ihs|sqrt)[\s_.](.+)$")
_SUF = re.compile(r"^(.+?)[\s,]*\((log|ln|logged|logs|log10|asinh|ihs|standardi[sz]ed|std)\)$")
_CANON = {"ln": "log", "logged": "log", "logs": "log", "ihs": "asinh", "std": "scale", "standardized": "scale",
          "standardised": "scale", "z": "scale", "l": "lag", "d": "diff"}
_NOOP = {"factor", "as.factor", "c", "i"}


def name_key(s: str | None):
    """(set of (transform, base) parts) so that log(Wage), ln_wage and 'Wage (log)' compare equal,
    while wage and log(wage) do not. An interaction has several parts."""
    if not s:
        return None
    s = str(s).strip().strip("`\"'").lower().replace("\u00d7", ":").replace("#", ":")
    s = re.sub(r"\s+x\s+", ":", s)
    s = re.sub(r"(?<=[\w)])\s*\*\s*(?=[\w(])", ":", s).strip("*\u2020 ")
    parts = []
    for part in re.split(r":+", s):
        part, tr = part.strip(), []
        for _ in range(4):
            m = _FN.match(part)
            if m:
                f, part = _CANON.get(m.group(1), m.group(1)), m.group(2).strip()
            else:
                m = _PRE.match(part)
                if m:
                    f, part = _CANON.get(m.group(1), m.group(1)), m.group(2).strip()
                else:
                    m = _SUF.match(part)
                    if not m:
                        break
                    f, part = _CANON.get(m.group(2), m.group(2)), m.group(1).strip()
            if f not in _NOOP:
                tr.append(f)
        part = re.sub(r"\[t\.(.*?)\]", r"\1", part)
        base = re.sub(r"[^0-9a-z\u00c0-\uffff]+", "", part)
        if base:
            parts.append(("+".join(tr), base))
    return frozenset(parts) or None


def same_name(a, b) -> str:
    """'match', 'transform' (same variable, different transformation), 'different' or 'unknown'."""
    ka, kb = name_key(a), name_key(b)
    if not ka or not kb:
        return "unknown"
    if ka == kb:
        return "match"
    if {x[1] for x in ka} == {x[1] for x in kb}:
        return "transform"
    return "different"


_EST = [(r"\b(2sls|tsls|iv|ivreg\w*|instrumental|two.stage)\b", "iv"), (r"\b(logit|logistic|binomial)\b", "logit"), (r"\bprobit\b", "probit"),
        (r"\b(poisson|ppml|fepois)\b", "poisson"), (r"\b(neg\w*.?bin\w*|nbreg)\b", "negbin"), (r"\b(cox\w*|coxph)\b", "cox"),
        (r"\b(quantile|quantreg|rq|qreg)\b", "quantile"), (r"\b(random.effects?|lmer|mixed\w*|multilevel|glmer)\b", "mixed"),
        (r"\b(ols|lm|least.squares|feols|regress|reg|areg|reghdfe|linear|wls|panelols|within|fixed.effects?|xtreg)\b", "ols")]


def estimator_family(s: str | None) -> str | None:
    if not s:
        return None
    t = str(s).lower().replace("_", " ")
    for rx, fam in _EST:
        if re.search(rx, t):
            return fam
    return None
