"""From a model that was read in some output to a specification that can be fitted again, and from there to code to keep.

What the output does not say stays None and is asked for (refit.missing); a formula that is not understood gives no specification.
"""
from __future__ import annotations

import re

from ..claims import estimator_family

_METHOD = {"ols": "ols", "logit": "logit", "probit": "probit", "poisson": "poisson", "iv": "iv"}


def _vcov(s, variance):
    v = str(variance or "").lower()
    if "cluster" in v or s.get("cluster"):
        return "cluster"
    if m := re.search(r"hc([0-3])", v):
        return "hc" + m.group(1)
    if "robust" in v and "non" not in v or "hetero" in v:
        return "hc1"
    return "conventional" if v or s.get("reader") in ("R", "Stata") else None        # both print these unless told otherwise


def from_model(m: dict) -> dict | None:
    """m: a candidate as match.py gives it."""
    fam, f, term = _METHOD.get(estimator_family(m.get("estimator")) or ""), str(m.get("formula") or ""), m.get("term")
    if not fam:
        return None
    s = {"method": fam, "y": m.get("outcome"), "x": term, "controls": None, "vcov": _vcov(m, m.get("variance")), "cluster": m.get("cluster"), "fixed_effects": m.get("fixed_effects"), "weights": m.get("weights"), "sample": m.get("subset")}
    if m.get("reader") == "Stata" and f:
        body, _, opts = f.partition(",")
        w = re.search(r"\[\s*(aw|aweight|pw|pweight|w|weight|fw|fweight|iw|iweight)\w*\s*=\s*([^\]]+)\]", body)
        cond = re.search(r"\sif\s+(.*?)(?=\sin\s|\[|$)", body)
        words = re.sub(r"\[.*?\]|\s(if|in)\s.*$", "", body).split()
        if fam == "iv" or not words or re.search(r"[*?]|\w-\w", " ".join(words)) or w and w.group(1).startswith(("fw", "fr")):
            return None
        reg = [_factor(t) for t in words[1:]]
        if None in reg:
            return None
        s.update(y=words[0], controls=" + ".join(t for t in reg if t != term) or "none", sample=cond.group(1).strip() if cond else None, weights=w.group(2).strip() if w else None)
        if m.get("fixed_effects") == "panel":
            s["fixed_effects"] = None
            s["ask"] = "The output says fixed effects, but not of which column."
        return s
    if f.count("~") == 1:
        lhs, rhs = (x.strip() for x in f.split("~"))
        bar = [x.strip() for x in rhs.split("|")]
        if len(bar) > 2 or re.search(r"[()]\s*\^|\bI\(|\bpoly\(|\bns\(|\bbs\(|%in%|(?<![\w.])-\s*\w", bar[0]) or fam == "iv":
            return None
        rhs = re.sub(r"\bas\.factor\(|\bfactor\(", "C(", bar[0])
        from .refit import terms_of
        t = [x for x in terms_of(rhs) if x not in ("0", "1")]
        s.update(y=lhs, controls=" + ".join(x for x in t if x != term) or "none", fixed_effects=bar[1] if len(bar) == 2 and bar[1] != "0" else s["fixed_effects"])
        return s
    return s


def _factor(t):
    if m := re.fullmatch(r"i\.(\w+)", t):
        return f"C({m.group(1)})"
    if m := re.fullmatch(r"c\.(\w+)", t):
        return m.group(1)
    return t if re.fullmatch(r"\w+", t) else None


def python(spec: dict, data: str) -> str:
    """The same model as a script that runs outside the studio, with pandas and statsmodels."""
    from .refit import _split, terms_of
    q = lambda c: f"Q({c!r})" if not c.isidentifier() else c

    def term(t):
        out = []
        for f in t.split(":"):
            m = re.fullmatch(r"([A-Za-z]\w*)\s*\((.+)\)", f.strip())
            fn = {"log": "np.log", "ln": "np.log", "log10": "np.log10", "log1p": "np.log1p", "sqrt": "np.sqrt", "exp": "np.exp", "asinh": "np.arcsinh", "sq": "np.square", "c": "C", "i": "C", "factor": "C"}
            out.append(f"{fn[m.group(1).lower()]}({q(m.group(2).strip())})" if m and m.group(1).lower() in fn else q(f.strip()))
        return ":".join(out)
    none = lambda s: not s or str(s).strip().lower() in ("none", "no")
    read = {"dta": "pd.read_stata({!r}, convert_categoricals=False)", "parquet": "pd.read_parquet({!r})", "tsv": "pd.read_csv({!r}, sep='\\t')"}.get(data.rsplit(".", 1)[-1].lower(), "pd.read_csv({!r})").format(data)
    L = ["# Written by Data AI Studio from the confirmed specification. An independent implementation, not the authors' code.", "import numpy as np", "import pandas as pd", "import statsmodels.formula.api as smf", "", f"df = {read}"]
    if not none(spec.get("sample")):
        L += [f"# Sample rule: {spec['sample']}", f"df = df.query({re.sub(r'(?<![<>=!])=(?!=)', '==', str(spec['sample']))!r})"]
    m = spec["method"]
    if m not in ("ols", "logit", "probit", "poisson"):
        return "\n".join([*L, f"# {m}: this method is calculated in the studio; no script is written for it.", ""])
    x = terms_of(spec["x"]) + [t for t in terms_of("" if none(spec.get("controls")) else spec["controls"])]
    fe = [] if none(spec.get("fixed_effects")) else [f"C({q(c)})" for c in _split(spec["fixed_effects"])]
    f = f"{term(spec['y'])} ~ " + " + ".join(dict.fromkeys([*map(term, x), *fe]))
    used = [c for c in (spec.get("cluster") if spec.get("vcov") == "cluster" else None, None if none(spec.get("weights")) else spec["weights"]) if c]
    if used:
        L.append(f"df = df.dropna(subset={used!r})")
    fun = "wls" if len(used) and not none(spec.get("weights")) else m
    L.append(f"formula = {f!r}")
    w = f", weights=df[{spec['weights']!r}]" if fun == "wls" else ""
    cov = {"conventional": "", "cluster": f"cov_type='cluster', cov_kwds={{'groups': df.loc[model.data.row_labels, {spec.get('cluster')!r}]}}"}.get(spec["vcov"], f"cov_type={spec['vcov'].upper()!r}")
    L += [f"model = smf.{fun}(formula, df{w})", f"print(model.fit({cov}{', use_t=True' if cov and m == 'ols' else ''}).summary())", ""]
    return "\n".join(L)
