"""An independent implementation: fit the model that a person has described, on the data they supplied.

Nothing here runs the authors' code. Each supported method is calculated twice, by two routes that share no estimator
code (a library, and the formula written out in numpy); a result is returned only when both agree. The specification is
never completed by guessing: what is missing is returned as a question, and what is not supported is refused by name.

A refit that agrees with the paper supports it. A refit that differs proves nothing about the paper, because the
description may be incomplete. `match._judge` therefore never turns one into a discrepancy.
"""
from __future__ import annotations

import ast
import math
import operator
import re

import numpy as np
import pandas as pd

from .offered import METHODS, MODELS, VCOV, VCOV_NAME

FNS = {"log": np.log, "ln": np.log, "log10": np.log10, "log1p": np.log1p, "sqrt": np.sqrt, "exp": np.exp, "asinh": np.arcsinh,
       "sq": np.square, "c": None, "i": None, "factor": None}
class SpecError(ValueError):
    """Something in the specification is missing or not supported. The text is shown to the person."""


# ------------------------------------------------------------------ the sample rule: comparisons joined by and / or / not
_CMP = {ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge}


def sample_mask(df: pd.DataFrame, rule: str | None) -> pd.Series:
    if not rule or not str(rule).strip():
        return pd.Series(True, index=df.index)
    names, text = {}, str(rule)
    for k, c in enumerate(sorted(map(str, df.columns), key=len, reverse=True)):
        if not c.isidentifier() and c in text:
            names[f"col_{k}_"] = c
            text = text.replace(f"`{c}`", f"col_{k}_").replace(c, f"col_{k}_")
    text = re.sub(r"&&?", " and ", re.sub(r"\|\|?", " or ", re.sub(r"(?<![<>=!])=(?!=)", "==", text)))
    text = re.sub(r"(?<![\w)])!(?!=)", " not ", text)
    try:
        tree = ast.parse(text.strip(), mode="eval").body
    except SyntaxError:
        raise SpecError(f"The sample rule could not be read: {rule}. Write it like  year >= 2000 and region == \"North\".") from None

    def val(n):
        if isinstance(n, ast.Name):
            c = names.get(n.id, n.id)
            if c not in df.columns:
                raise SpecError(f"The sample rule names {c}, which is not a column of the data.")
            return df[c]
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float, str)):
            return n.value
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
            return -val(n.operand)
        raise SpecError(f"The sample rule may hold only columns, numbers, texts and comparisons: {rule}")

    def walk(n):
        if isinstance(n, ast.BoolOp):
            m = [walk(v) for v in n.values]
            out = m[0]
            for x in m[1:]:
                out = out & x if isinstance(n.op, ast.And) else out | x
            return out
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not):
            return ~walk(n.operand)
        if isinstance(n, ast.Compare):
            left, out = val(n.left), pd.Series(True, index=df.index)
            for op, r in zip(n.ops, n.comparators):
                right = val(r)
                if type(op) not in _CMP:
                    raise SpecError(f"This comparison is not supported in a sample rule: {rule}")
                s = left if isinstance(left, pd.Series) else right
                try:
                    step = pd.Series(_CMP[type(op)](left, right), index=df.index).fillna(False).astype(bool)
                except TypeError:
                    raise SpecError(f"The sample rule compares a text with a number: {rule}") from None
                out &= step & (s.notna() if isinstance(s, pd.Series) else True)   # a missing value never satisfies a rule
                left = right
            return out
        raise SpecError(f"The sample rule could not be read: {rule}")
    return walk(tree)


# ------------------------------------------------------------------ terms
def _split(s):
    """'a + log(b) , c' -> [a, log(b), c]"""
    out, depth, cur = [], 0, ""
    for ch in str(s or ""):
        depth += (ch == "(") - (ch == ")")
        if ch in "+,;" and depth == 0:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    return [x for x in [*out, cur.strip()] if x and x != "1"]


def _factor(df, name):
    """One column or fn(column) -> (values as Series, is it a category, the label)."""
    name = name.strip().strip("`")
    if name in df.columns:
        s = df[name]
        return s, not pd.api.types.is_numeric_dtype(s), name
    m = re.fullmatch(r"([A-Za-z]\w*)\s*\((.+)\)|(i)\.(.+)|(ln|log)_(.+)", name)
    if m:
        fn, arg = (m.group(1) or m.group(3) or m.group(5)).lower(), (m.group(2) or m.group(4) or m.group(6)).strip().strip("`")
        if fn in FNS and arg in df.columns:
            if FNS[fn] is None:
                return df[arg], True, name
            x = pd.to_numeric(df[arg], errors="coerce").astype(float)
            if fn in ("log", "ln", "log10") and (x <= 0).any():
                raise SpecError(f"{name} cannot be calculated: {int((x <= 0).sum())} values of {arg} are zero or negative. The paper must say how they were treated.")
            with np.errstate(all="ignore"):
                return pd.Series(FNS[fn](x.to_numpy()), index=df.index), False, name
    near = [c for c in map(str, df.columns) if c.lower() == name.lower()]
    raise SpecError(f"{name} is not a column of the data." + (f" Did you mean {near[0]}?" if near else ""))


def _columns(df, term):
    """A term -> [(label, values)]. Categories become indicators; the first level in sorted order is the reference."""
    parts = [[(None, pd.Series(1.0, index=df.index))]]
    for f in term.split(":"):
        s, cat, lab = _factor(df, f)
        if cat:
            lv = sorted(s.dropna().unique(), key=lambda v: (str(type(v)), v))
            if len(lv) > 200:
                raise SpecError(f"{lab} has {len(lv)} categories. Put it under fixed effects instead.")
            cols = [(f"{lab}[{v}]", (s == v).astype(float).where(s.notna())) for v in lv[1:]]
            if len(lv) < 2:
                raise SpecError(f"{lab} has one category in this sample, so it has no effect to estimate.")
        else:
            cols = [(lab, pd.to_numeric(s, errors="coerce").astype(float))]
        parts.append(cols)
    out = [(None, pd.Series(1.0, index=df.index))]
    for cols in parts[1:]:
        out = [((a + ":" if a else "") + b, x * y) for a, x in out for b, y in cols]
    return out


def terms_of(text):
    """x*z means x + z + x:z"""
    out = []
    for t in _split(text):
        f = [x.strip() for x in re.split(r"\*(?![^()]*\))|\s+x\s+", t) if x.strip()]
        for mask in sorted(range(1, 1 << len(f)), key=lambda m: bin(m).count("1")) if len(f) > 1 else [1]:
            out.append(":".join(f[i] for i in range(len(f)) if mask >> i & 1))
    return list(dict.fromkeys(re.sub(r"\s*:\s*", ":", t) for t in out))


def missing(spec: dict) -> list[str]:
    """What has to be known before anything is fitted."""
    m, q = spec.get("method"), []
    if not m:
        return ["Which method did the paper use?"]
    if m not in METHODS:
        return []
    if not spec.get("y"):
        q.append("Which column is the outcome?" if m in MODELS else "Which column is it?")
    if m in MODELS + ("correlation", "ttest", "chi2", "anova") and not spec.get("x"):
        q.append("Which column is the variable of interest?" if m in MODELS else "Which column is it compared with?")
    if m in MODELS and spec.get("controls") is None:
        q.append("Which controls are in the model? Say none if there are none.")
    if m in MODELS and not spec.get("vcov"):
        q.append("Which standard errors: conventional, robust or clustered?")
    if spec.get("vcov") == "cluster" and not spec.get("cluster"):
        q.append("Which column are the standard errors clustered by?")
    if m == "iv" and not spec.get("instruments"):
        q.append("Which columns are the instruments?")
    if m == "ttest" and spec.get("equal_variances") is None:
        q.append("Does the t test assume equal variances (Student) or not (Welch)?")
    return q


# ------------------------------------------------------------------ design
def design(df, spec):
    m = spec["method"]
    d = df.loc[sample_mask(df, spec.get("sample"))]
    inside = len(d)
    y = _factor(d, spec["y"])
    if y[1]:
        raise SpecError(f"{spec['y']} holds texts, so it cannot be the outcome of this model.")
    tests, ctrl = terms_of(spec["x"]), [t for t in terms_of(spec.get("controls") or "") if t.lower() not in ("none", "no")]
    cols = {"_y": pd.to_numeric(y[0], errors="coerce").astype(float)}
    names = []
    for t in tests + [c for c in ctrl if c not in tests]:
        for lab, v in _columns(d, t):
            if lab not in cols:
                cols[lab] = v
                names.append(lab)
    endog = [lab for t in tests for lab, _ in _columns(d, t)] if m == "iv" else []
    inst = []
    for t in terms_of(spec.get("instruments") or "") if m == "iv" else []:
        for lab, v in _columns(d, t):
            cols["_z_" + lab] = v
            inst.append("_z_" + lab)
    fe = [c.strip() for c in _split(spec.get("fixed_effects") or "") if c.strip().lower() not in ("none", "no")]
    extra = {f"_fe_{c}": c for c in fe}
    if spec.get("vcov") == "cluster":
        extra["_cl"] = spec["cluster"].strip()
    if spec.get("weights") and str(spec["weights"]).lower() not in ("none", "no", "unweighted"):
        extra["_w"] = spec["weights"].strip()
    for k, c in extra.items():
        if c not in d.columns:
            raise SpecError(f"{c} is not a column of the data.")
        cols[k] = d[c]
    f = pd.DataFrame(cols, index=d.index).replace([np.inf, -np.inf], np.nan)
    full = f.dropna()
    if "_w" in full and (pd.to_numeric(full["_w"], errors="coerce").fillna(-1) < 0).any():
        raise SpecError(f"The weights in {extra['_w']} include negative or unreadable values.")
    if "_w" in full:
        full = full[full["_w"].astype(float) > 0]
    # an indicator that never varies after rows were left out is a level that is not in the sample
    gone = [c for c in names if "[" in c and full[c].nunique() < 2]
    full, names = full.drop(columns=gone), [c for c in names if c not in gone]
    info = {"rows_in_data": len(df), "rows_after_rule": inside, "rows_used": len(full), "rows_left_out_missing": inside - len(full), "levels_without_rows": gone,
            "duplicate_rows": int(df.duplicated().sum()), "missing_by_column": {k.lstrip("_"): int(v) for k, v in f.isna().sum().items() if v}}
    if len(full) < len(names) + 2 + sum(full[k].nunique() for k in full if k.startswith("_fe_")):
        raise SpecError(f"Only {len(full)} complete rows are left, too few for this model.")
    return full, names, endog, inst, [k for k in extra if k.startswith("_fe_")], info


def _group(s):
    return pd.factorize(s)[0]


def _within(M, codes, w):
    """Take out one or more sets of group means (alternating projections)."""
    M = M.copy()
    for it in range(5000 if len(codes) > 1 else 1):
        old = M.copy()
        for g in codes:
            sw = np.bincount(g, w)
            for j in range(M.shape[1]):
                M[:, j] -= (np.bincount(g, w * M[:, j]) / sw)[g]
        if np.abs(M - old).max() <= 1e-12 * max(1.0, np.abs(M).max()):
            break
    return M


def _absorbed(codes):
    """Degrees of freedom used by the fixed effects: exact for one or two sets (connected groups), counted for more."""
    k = sum(g.max() + 1 for g in codes)
    if len(codes) < 2:
        return int(k)
    a, b = codes[0], codes[1]
    parent = list(range(a.max() + 1 + b.max() + 1))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i, j in set(zip(a.tolist(), (b + a.max() + 1).tolist())):
        parent[root(i)] = root(j)
    return int(k - len({root(i) for i in range(len(parent))}) - max(0, len(codes) - 2))


def _nested(fe, cl):
    """Fixed effects inside the clusters are not counted in the small-sample factor (Stata's areg/xtreg, reghdfe and fixest agree on this for xtreg)."""
    return pd.DataFrame({"f": fe, "c": cl}).groupby("f")["c"].nunique().max() == 1


# ------------------------------------------------------------------ the two routes for models
def _sandwich(A, X, u, w, n, k, kind, cl):
    if kind == "conventional":
        return A * float((w * u ** 2).sum() / (n - k))
    if kind == "cluster":
        S = np.zeros((cl.max() + 1, X.shape[1]))
        np.add.at(S, cl, X * (w * u)[:, None])
        G = len(S)
        return A @ (S.T @ S) @ A * (G / (G - 1)) * ((n - 1) / (n - k))
    h = np.einsum("ij,jk,ik->i", X, A, X) * w if kind in ("hc2", "hc3") else 0
    e2 = (w * u) ** 2 / ((1 - h) if kind == "hc2" else (1 - h) ** 2 if kind == "hc3" else 1)
    return A @ (X.T * e2) @ X @ A * (n / (n - k) if kind == "hc1" else 1)


def fit_model(df, spec) -> dict:
    import statsmodels.api as sm
    from scipy import stats as st

    m = spec["method"]
    kind = spec["vcov"]
    if kind not in VCOV[m]:
        raise SpecError(f"{VCOV_NAME.get(kind, kind)} standard errors are not available here for {METHODS[m][0].lower()}.")
    full, names, endog, inst, fes, info = design(df, spec)
    if fes and m != "ols":
        raise SpecError(f"Fixed effects are supported here for linear regression only. For {METHODS[m][0].lower()}, enter a small set of categories as a control, such as C(region).")
    if "_w" in full and m != "ols":
        raise SpecError(f"Weights are supported here for linear regression only, not for {METHODS[m][0].lower()}.")
    if kind == "hc2" and fes or kind == "hc3" and fes:
        raise SpecError("HC2 and HC3 need the leverage of the absorbed effects, which is not calculated here. Use HC1 or clustered errors, or say what the paper used.")
    y = full["_y"].to_numpy()
    w = full["_w"].astype(float).to_numpy() if "_w" in full else np.ones(len(y))
    cl = _group(full["_cl"]) if "_cl" in full else None
    if cl is not None and cl.max() < 1:
        raise SpecError("There is only one cluster in this sample.")
    X = full[names].to_numpy(float)
    n, lab, notes = len(y), list(names), []
    if fes:
        codes = [_group(full[f]) for f in fes]
        Z = _within(np.column_stack([y, X]), codes, w)
        yy, XX, used = Z[:, 0], Z[:, 1:], _absorbed(codes)
        drop = [j for j in range(XX.shape[1]) if np.abs(XX[:, j]).max() <= 1e-9 * max(1, np.abs(X[:, j]).max())]
        if drop:
            raise SpecError(f"{', '.join(lab[j] for j in drop)} does not vary within {' and '.join(f[4:] for f in fes)}, so its effect cannot be estimated with these fixed effects.")
        if cl is not None and len(fes) == 1 and _nested(codes[0], cl):
            used = 1
            notes.append("The fixed effects lie inside the clusters, so they are not counted in the small-sample factor of the clustered errors (as in Stata's xtreg, fe).")
    else:
        yy, XX, used, lab = y, np.column_stack([np.ones(n), X]), 0, ["(Intercept)", *lab]
    if np.linalg.matrix_rank(XX * np.sqrt(w)[:, None]) < XX.shape[1]:
        raise SpecError("Two or more variables carry the same information in this sample (perfect collinearity). Say which one the paper left out.")
    k = XX.shape[1] + used
    dfr, dist = n - k, "t"
    out = {}
    if m == "ols":
        # route 1: numpy, least squares by QR
        sw = np.sqrt(w)
        Q, R = np.linalg.qr(XX * sw[:, None])
        b = np.linalg.solve(R, Q.T @ (yy * sw))
        Ri = np.linalg.solve(R, np.eye(len(b)))
        A, u = Ri @ Ri.T, yy - XX @ b
        V = _sandwich(A, XX, u, w, n, k, kind, cl)
        # route 2: statsmodels on the same rows
        r = sm.WLS(yy, XX, weights=w).fit()
        b2 = r.params
        if kind == "cluster":
            V2 = r.get_robustcov_results("cluster", groups=cl, use_correction=False).cov_params() * ((cl.max() + 1) / cl.max()) * ((n - 1) / (n - k))
        elif kind == "conventional":
            V2 = r.cov_params() * r.df_resid / dfr
        else:
            V2 = r.get_robustcov_results({"hc0": "HC0", "hc1": "HC0", "hc2": "HC2", "hc3": "HC3"}[kind]).cov_params() * (n / (n - k) if kind == "hc1" else 1)
        tss = float((w * (y - np.average(y, weights=w)) ** 2).sum())
        out["r2"] = 1 - float((w * u ** 2).sum()) / tss if tss else None
        resid = u
    elif m == "iv":
        ex = [j for j, c in enumerate(lab) if c not in endog]
        Zm = np.column_stack([XX[:, ex], full[inst].to_numpy(float)])
        if len(inst) < len(endog):
            raise SpecError("There are fewer instruments than endogenous variables, so the model is not identified.")
        if np.linalg.matrix_rank(Zm) < Zm.shape[1]:
            raise SpecError("The instruments repeat each other or the controls.")
        P = Zm @ np.linalg.solve(Zm.T @ Zm, Zm.T @ XX)     # fitted values of every regressor
        A = np.linalg.inv(P.T @ XX)
        b = A @ (P.T @ yy)
        u, dist = yy - XX @ b, "z"
        V = _sandwich((A + A.T) / 2, P, u, w, n, k if kind != "conventional" or spec.get("small") else k, kind, cl)
        from statsmodels.sandbox.regression.gmm import IV2SLS
        r = IV2SLS(yy, XX, Zm).fit()
        b2, u2 = r.params, yy - XX @ r.params
        A2 = r.normalized_cov_params
        V2 = A2 * (u2 @ u2) / (n - k) if kind == "conventional" else None
        if V2 is None:                                      # meat from the statsmodels coefficients, bread from its own matrix
            Xh = Zm @ (np.linalg.pinv(Zm) @ XX)
            if kind == "cluster":
                S = pd.DataFrame(Xh * u2[:, None]).groupby(cl).sum().to_numpy()
                V2 = A2 @ (S.T @ S) @ A2 * (len(S) / (len(S) - 1)) * ((n - 1) / (n - k))
            else:
                V2 = A2 @ ((Xh * (u2 ** 2)[:, None]).T @ Xh) @ A2 * (n / (n - k) if kind == "hc1" else 1)
        # strength of the instruments, for one endogenous variable
        if len(endog) == 1:
            e1, x1 = XX[:, ex], XX[:, lab.index(endog[0])]
            ssr = lambda M: float(((x1 - M @ np.linalg.lstsq(M, x1, rcond=None)[0]) ** 2).sum())
            out["first_stage_F"] = (ssr(e1) - ssr(Zm)) / len(inst) / (ssr(Zm) / (n - Zm.shape[1]))
        notes.append("Small-sample factor n/(n-k) is used, as in Stata's ivregress with the small option. Without it the standard errors are a little smaller.")
        resid = u
    else:
        if m in ("logit", "probit") and set(np.unique(y)) - {0.0, 1.0}:
            raise SpecError(f"{spec['y']} must hold only 0 and 1 for this model.")
        if m == "poisson" and (y < 0).any():
            raise SpecError(f"{spec['y']} has negative values, which a Poisson model cannot have.")
        b, V, conv = _newton(m, y, XX, kind, cl)
        if not conv:
            raise SpecError("The estimation did not converge. A variable may predict the outcome perfectly (separation).")
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            try:
                r = {"logit": sm.Logit, "probit": sm.Probit, "poisson": sm.Poisson}[m](y, XX).fit(disp=0, maxiter=200)
            except Exception as e:   # perfect separation is raised as an error by some versions
                raise SpecError(f"The estimation did not finish: {type(e).__name__}. A variable may predict the outcome perfectly (separation).") from None
        b2, dist = r.params, "z"
        # the library reaches the maximum with its own optimiser; its scores and Hessian give the second covariance
        H = np.linalg.inv(-r.model.hessian(r.params))
        if kind == "conventional":
            V2 = H
        else:
            S = r.model.score_obs(r.params)
            if kind == "cluster":
                S = pd.DataFrame(S).groupby(cl).sum().to_numpy()
            V2 = H @ (S.T @ S) @ H * (len(S) / (len(S) - 1) if kind == "cluster" else 1)
        out["log_likelihood"], out["pseudo_r2"] = float(r.llf), float(r.prsquared)
        resid = y - np.asarray(r.predict())
        if kind == "cluster":
            notes.append("Clustered errors use the factor G/(G-1), as Stata does for this model.")
        elif kind == "hc0":
            notes.append("Stata's robust option for this model multiplies the variance by n/(n-1), which changes the standard error very little.")
    se, se2 = np.sqrt(np.diag(V)), np.sqrt(np.abs(np.diag(np.asarray(V2))))
    gap = max(np.max(np.abs(b - b2) / np.maximum(np.maximum(np.abs(b), se), 1e-300)), np.max(np.abs(se - se2) / np.maximum(se, 1e-300)))
    if not np.isfinite(gap) or gap > 1e-5:
        raise SpecError(f"The two calculations of this model do not agree (relative difference {gap:.2g}), so no result is given.")
    dfi = (cl.max() if cl is not None and dist == "t" else dfr)
    crit = st.t.ppf(.975, dfi) if dist == "t" else st.norm.ppf(.975)
    rows = []
    for j, c in enumerate(lab):
        t = b[j] / se[j]
        rows.append({"term": c, "b": float(b[j]), "se": float(se[j]), "stat": float(t), "p": float(2 * (st.t.sf(abs(t), dfi) if dist == "t" else st.norm.sf(abs(t)))),
                     "ci_low": float(b[j] - crit * se[j]), "ci_high": float(b[j] + crit * se[j])})
    fe_text = " + ".join(f[4:] for f in fes) or None
    return {**out, "method": m, "method_name": METHODS[m][0], "outcome": spec["y"], "rows": rows, "n": n, "df": int(dfi), "dist": dist, "vcov": VCOV_NAME[kind],
            "cluster": spec.get("cluster") if kind == "cluster" else None, "clusters": int(cl.max() + 1) if cl is not None else None, "fixed_effects": fe_text,
            "weights": spec.get("weights") if "_w" in full else None, "sample": spec.get("sample") or None, "info": info, "notes": notes, "twice": {"agree": True, "largest_relative_gap": float(gap), "routes": METHODS[m][1:]},
            "_resid": resid, "_X": XX, "_lab": lab, "_w": w, "_k": k, "_y": y, "_used": used}


def _newton(kind, y, X, vc, cl):
    from scipy.special import log_ndtr, ndtr
    n, k = X.shape
    s = np.abs(X).max(0)
    s[s == 0] = 1
    Z, b = X / s, np.zeros(k)
    if kind == "poisson":
        b[0] = math.log(max(y.mean(), 1e-8)) if np.ptp(Z[:, 0]) == 0 else 0

    def parts(b):
        e = Z @ b
        if kind == "logit":
            p = 1 / (1 + np.exp(-e))
            return y - p, p * (1 - p), float(-np.logaddexp(0, np.where(y > 0, -e, e)).sum())
        if kind == "poisson":
            mu = np.exp(np.clip(e, -700, 700))
            return y - mu, mu, float((y * e - mu).sum())
        q = 2 * y - 1
        lam = q * np.exp(-.5 * e * e - .5 * math.log(2 * math.pi) - log_ndtr(q * e))
        return lam, lam * (lam + e), float(log_ndtr(q * e).sum())
    ok, (g, h, ll) = False, parts(b)
    for _ in range(100):
        H = (Z.T * h) @ Z
        try:
            step = np.linalg.solve(H, Z.T @ g)
        except np.linalg.LinAlgError:
            return b / s, None, False
        t = 1.0
        while t > 1e-6 and not (parts(b + t * step)[2] >= ll - 1e-10):
            t /= 2
        b = b + t * step
        g, h, ll = parts(b)
        if np.abs(step).max() < 1e-10 * max(1, np.abs(b).max()):
            ok = True
            break
    if np.abs(b).max() > 1e3 and kind != "poisson" or not ok or kind != "poisson" and np.abs(Z @ b).min() > 15:
        return b / s, None, False
    A = np.linalg.inv((Z.T * h) @ Z)
    if vc == "conventional":
        V = A
    else:
        S = Z * g[:, None]
        if vc == "cluster":
            T = np.zeros((cl.max() + 1, k))
            np.add.at(T, cl, S)
            S = T
        V = A @ (S.T @ S) @ A * (len(S) / (len(S) - 1) if vc == "cluster" else 1)
    return b / s, V / np.outer(s, s), True


# ------------------------------------------------------------------ descriptive numbers and tests
def fit_simple(df, spec) -> dict:
    import statistics
    from fractions import Fraction

    from scipy import stats as st
    m, d = spec["method"], df.loc[sample_mask(df, spec.get("sample"))]
    ys, ycat, _ = _factor(d, spec["y"])
    info = {"rows_in_data": len(df), "rows_after_rule": len(d), "duplicate_rows": int(df.duplicated().sum())}

    def done(term, a, b, n, extra=None, se=None):
        info.update(rows_used=int(n), rows_left_out_missing=len(d) - int(n))
        if not (math.isfinite(a) and abs(a - b) <= 1e-9 * max(1, abs(a))):
            raise SpecError("The two calculations do not agree, or the value is not defined for these rows.")
        return {"method": m, "method_name": METHODS[m][0], "outcome": spec["y"], "rows": [{"term": term, "b": float(a), "se": se, **(extra or {})}], "n": int(n), "sample": spec.get("sample") or None,
                "info": info, "notes": [], "twice": {"agree": True, "routes": METHODS[m][1:]}, "vcov": None, "cluster": None, "fixed_effects": None, "weights": None, "df": (extra or {}).get("df"), "dist": None}
    if m in ("mean", "median", "sd"):
        if ycat:
            raise SpecError(f"{spec['y']} holds texts.")
        v = pd.to_numeric(ys, errors="coerce").dropna().to_numpy(float)
        if len(v) < 2:
            raise SpecError("There are fewer than two values.")
        L = v.tolist()
        a, b = {"mean": lambda: (np.mean(v), float(sum(map(Fraction, L)) / len(L))), "median": lambda: (np.median(v), statistics.median(L)), "sd": lambda: (np.std(v, ddof=1), statistics.stdev(L))}[m]()
        return done(spec["y"], a, b, len(v), se=float(np.std(v, ddof=1) / math.sqrt(len(v))) if m == "mean" else None)
    xs, xcat, _ = _factor(d, spec["x"])
    f = pd.DataFrame({"y": ys, "x": xs}).dropna()
    if m == "correlation":
        y, x = f["y"].astype(float).to_numpy(), f["x"].astype(float).to_numpy()
        r = st.pearsonr(x, y)
        u, v = x - x.mean(), y - y.mean()
        return done(spec["x"], r.statistic, (u @ v) / math.sqrt((u @ u) * (v @ v)), len(f), {"p": float(r.pvalue)})
    if m == "chi2":
        T = pd.crosstab(f["y"], f["x"]).to_numpy(float)
        E = np.outer(T.sum(1), T.sum(0)) / T.sum()
        r = st.chi2_contingency(T, correction=False)
        o = done(spec["x"], r.statistic, ((T - E) ** 2 / E).sum(), len(f), {"p": float(r.pvalue), "df": int(r.dof)})
        o["notes"] = ["No continuity correction."] + ([f"{int((E < 5).sum())} of {E.size} expected counts are below 5, where the approximation is weak."] if (E < 5).any() else [])
        return o
    groups = [g["y"].astype(float).to_numpy() for _, g in f.groupby("x")]
    if m == "ttest":
        if len(groups) != 2:
            raise SpecError(f"{spec['x']} has {len(groups)} groups in this sample. A t test compares two.")
        a, b = groups
        eq = bool(spec["equal_variances"])
        r = st.ttest_ind(b, a, equal_var=eq)
        va, vb = a.var(ddof=1), b.var(ddof=1)
        se = math.sqrt(((len(a) - 1) * va + (len(b) - 1) * vb) / (len(a) + len(b) - 2) * (1 / len(a) + 1 / len(b))) if eq else math.sqrt(va / len(a) + vb / len(b))
        o = done(spec["x"], b.mean() - a.mean(), float(r.statistic) * se, len(f), {"stat": float(r.statistic), "p": float(r.pvalue), "df": float(r.df)}, se)
        o["notes"] = [("Student's" if eq else "Welch's") + f" test. The difference is {sorted(f['x'].unique(), key=str)[1]} minus {sorted(f['x'].unique(), key=str)[0]}."]
        return o
    if len(groups) < 2:
        raise SpecError("There is only one group.")
    allv = np.concatenate(groups)
    ssb, ssw = sum(len(g) * (g.mean() - allv.mean()) ** 2 for g in groups), sum(((g - g.mean()) ** 2).sum() for g in groups)
    r = st.f_oneway(*groups)
    return done(spec["x"], r.statistic, ssb / (len(groups) - 1) / (ssw / (len(allv) - len(groups))), len(f), {"p": float(r.pvalue), "df": len(groups) - 1})


def fit(df, spec) -> dict:
    if spec.get("method") not in METHODS:
        raise SpecError(f"{spec.get('method') or 'This method'} is not available as an independent implementation.")
    q = missing(spec)
    if q:
        raise SpecError(" ".join(q))
    return fit_model(df, spec) if spec["method"] in MODELS else fit_simple(df, spec)


# ------------------------------------------------------------------ which standard error did the paper report?
def variance_table(df, spec) -> list[dict]:
    """The same coefficient under every variance estimator that is available. Descriptive: the person decides what the paper used."""
    out, tried = [], [(v, None) for v in VCOV[spec["method"]] if v != "cluster"]
    cands = dict.fromkeys([c for c in [spec.get("cluster"), *_split(spec.get("fixed_effects") or "")] if c and c in df.columns])
    for c in df.columns:                     # other columns that look like groups
        if len(cands) >= 6:
            break
        u = df[c].nunique()
        if 1 < u <= len(df) / 2 and (not pd.api.types.is_float_dtype(df[c]) or (df[c].dropna() % 1 == 0).all()) and c != spec["y"]:
            cands.setdefault(c, None)
    for v, c in tried + [("cluster", c) for c in cands]:
        try:
            r = fit_model(df, {**spec, "vcov": v, "cluster": c})
            out.append({"vcov": VCOV_NAME[v] + (f" by {c}" if c else ""), "key": v, "cluster": c, "clusters": r["clusters"], "n": r["n"], "rows": [{k: x[k] for k in ("term", "b", "se", "p")} for x in r["rows"]]})
        except SpecError as e:
            out.append({"vcov": VCOV_NAME[v] + (f" by {c}" if c else ""), "key": v, "cluster": c, "error": str(e)})
    return out


# ------------------------------------------------------------------ diagnostics
def diagnostics(r: dict) -> list[dict]:
    """Each entry: what was measured, on which assumption it bears, and what it cannot show. No pass mark."""
    from scipy import stats as st
    if r["method"] not in MODELS:
        return []
    out, X, e, n, lab = [], r["_X"], np.asarray(r["_resid"]), r["n"], r["_lab"]

    def add(name, value, text, about, limit, look=False):
        out.append({"name": name, "value": None if value is None else float(value), "text": text, "about": about, "limit": limit, "look": bool(look)})
    i = r["info"]
    if i["rows_left_out_missing"]:
        share = i["rows_left_out_missing"] / max(1, i["rows_after_rule"])
        add("Rows left out for missing values", i["rows_left_out_missing"], f"{i['rows_left_out_missing']:,} of {i['rows_after_rule']:,} rows ({share:.1%}).", "Rows are missing at random given the variables in the model.",
            "The data cannot show why a value is missing.", share > .05)
    if i["duplicate_rows"]:
        add("Repeated rows", i["duplicate_rows"], f"{i['duplicate_rows']:,} rows of the data exactly repeat an earlier row.", "Each row is a separate observation.", "Two real observations can be identical.", True)
    k0 = [j for j, c in enumerate(lab) if c != "(Intercept)"]
    if len(k0) > 1:
        v = []
        for j in k0:
            o = [q for q in range(X.shape[1]) if q != j]
            f = X[:, o] @ np.linalg.lstsq(X[:, o], X[:, j], rcond=None)[0]
            s, t = float(((X[:, j] - f) ** 2).sum()), float(((X[:, j] - X[:, j].mean()) ** 2).sum())
            v.append((t / s if s > 0 else math.inf, lab[j]))
        top = max(v)
        add("Shared information between variables (VIF)", top[0], f"Highest for {top[1]}: {top[0]:.3g}. Its standard error is {math.sqrt(top[0]):.2g} times what it would be if the variable were unrelated to the others.",
            "Coefficients are estimated precisely enough to be told apart.", "A high value is a loss of precision, not a bias or a mistake.", top[0] > 10)
    if r["method"] == "ols":
        Z = np.column_stack([np.ones(n), X[:, k0]])
        g = e ** 2 / np.mean(e ** 2)
        f = Z @ np.linalg.lstsq(Z, g, rcond=None)[0]
        lm = n * float(((f - g.mean()) ** 2).sum() / ((g - g.mean()) ** 2).sum())
        p = float(st.chi2.sf(lm, Z.shape[1] - 1))
        conv = r["vcov"] == "Conventional"
        add("Uneven error variance (Breusch-Pagan)", p, f"p = {p:.3g}. " + ("The model uses conventional standard errors, which assume an even variance." if conv else "The standard errors in this model do not assume an even variance."),
            "Conventional standard errors need the same error variance everywhere.", "In large samples small departures give small p-values.", conv and p < .05)
        h = np.einsum("ij,ji->i", X, np.linalg.pinv((X.T * r["_w"]) @ X) @ X.T) * r["_w"]
        s2 = float((r["_w"] * e ** 2).sum() / max(1, n - r["_k"]))
        cook = r["_w"] * e ** 2 * h / (X.shape[1] * s2 * (1 - np.minimum(h, 1 - 1e-12)) ** 2)
        t = int(np.argmax(cook))
        add("Most influential row (Cook's distance)", cook[t], f"Largest value {cook[t]:.3g}; {int((cook > 4 / n).sum())} of {n:,} rows are above 4/n.", "No single row decides the result.",
            "An influential row can be right. The usual cut-offs are conventions.", cook[t] > .5)
        sk = float(st.skew(e))
        add("Shape of the residuals", sk, f"Skewness {sk:.2f}, excess kurtosis {float(st.kurtosis(e)):.2f}.", "Only small samples need normal errors for the usual tests.", "With many rows the estimates are close to normal anyway.", n < 50 and abs(sk) > 1)
        if not r["cluster"]:
            dw = float((np.diff(e) ** 2).sum() / (e ** 2).sum())
            add("Neighbouring residuals (Durbin-Watson)", dw, f"{dw:.2f}, where 2 means that neighbouring rows are unrelated in the order of the file.", "Errors of different rows are independent.", "It says something only if the order of the rows means something, such as time.", dw < 1.2 or dw > 2.8)
    if r.get("clusters") and r["clusters"] < 40:
        add("Number of clusters", r["clusters"], f"{r['clusters']} clusters.", "Clustered standard errors rest on many clusters.", "How many are enough depends on how unequal they are. A wild bootstrap is the usual remedy and is not run here.", True)
    if r["method"] == "iv" and "first_stage_F" in r:
        F = r["first_stage_F"]
        add("Strength of the instruments (first-stage F)", F, f"F = {F:.3g}, calculated with conventional errors.", "The instruments move the variable of interest.", "It says nothing about the exclusion restriction, which cannot be tested when there are as many instruments as variables.", F < 10)
    if r["method"] in ("logit", "probit"):
        ev = int(min(r["_y"].sum(), n - r["_y"].sum()))
        add("Rows with the rarer outcome", ev, f"{ev:,}, or {ev / max(1, len(k0)):.0f} for each estimate.", "There are enough events for the approximation behind the tests.", "Rules such as ten events per variable are rough guides.", ev < 10 * len(k0))
    if r["method"] == "poisson":
        mu = r["_y"] - e
        phi = float((e ** 2 / np.maximum(mu, 1e-12)).sum() / (n - r["_k"]))
        add("Dispersion", phi, f"{phi:.2f}, where 1 is what a Poisson model assumes.", "Conventional standard errors need the variance to equal the mean.", "Robust errors allow for a different variance.", r["vcov"] == "Conventional" and (phi > 1.5 or phi < .67))
    return out


CAUSAL = {
    "ols": ["No variable that affects both the outcome and the variable of interest is missing from the model. This cannot be tested with the data."],
    "did": ["Without the treatment both groups would have changed alike (parallel trends). Earlier periods can make this plausible, not prove it.", "The treatment did not change behaviour before it started."],
    "iv": ["The instrument affects the outcome only through the variable of interest (exclusion). This cannot be tested when the model is exactly identified.", "The instrument moves the variable of interest (relevance). The first stage tests this."],
}


# ------------------------------------------------------------------ robustness: a fixed list, everything reported
def robustness(df, spec, term) -> dict:
    """A list that is fixed before any result is seen. Every variant is reported, including those that fail."""
    if spec["method"] not in MODELS:
        return {"variants": [], "plan": []}
    ctrl = [t for t in terms_of(spec.get("controls") or "") if t.lower() not in ("none", "no")]
    plan = [("As described", {}, None)]
    for v in VCOV[spec["method"]]:
        if v != spec["vcov"] and v != "cluster" and not (v in ("hc2", "hc3") and spec.get("fixed_effects")):
            plan.append((f"{VCOV_NAME[v]} standard errors", {"vcov": v, "cluster": None}, None))
    plan += [(f"Without {c}", {"controls": " + ".join(x for x in ctrl if x != c) or "none"}, None) for c in ctrl[:8]]
    if ctrl:
        plan.append(("Without any control", {"controls": "none"}, None))
    if spec.get("weights"):
        plan.append(("Without weights", {"weights": None}, None))
    if spec["method"] == "ols":
        plan += [("Outcome limited to its 1st and 99th percentile", {}, "winsor"), ("Without the 1% of rows with most influence", {}, "cook")]
    out = []
    for name, change, data in plan:
        row = {"name": name, "changes_sample_or_model": bool(data) or "controls" in change or "weights" in change}
        try:
            d = df
            if data == "winsor":
                y, _, lab = _factor(df, spec["y"])
                lo, hi = np.nanpercentile(pd.to_numeric(y, errors="coerce").astype(float), [1, 99])
                d = df.assign(**{"_limited": pd.to_numeric(y, errors="coerce").astype(float).clip(lo, hi)})
                change = {**change, "y": "_limited"}
            elif data == "cook":
                r0 = fit_model(df, spec)
                full, *_ = design(df, spec)
                X, e, w = r0["_X"], r0["_resid"], r0["_w"]
                h = np.einsum("ij,ji->i", X, np.linalg.pinv((X.T * w) @ X) @ X.T) * w
                c = w * e ** 2 * h / (1 - np.minimum(h, 1 - 1e-12)) ** 2
                d = df.drop(index=full.index[np.argsort(-c)[:max(1, len(c) // 100)]])
            r = fit_model(d, {**spec, **change})
            x = next((q for q in r["rows"] if q["term"] == term), None)
            row.update({k: x[k] for k in ("b", "se", "p", "ci_low", "ci_high")}, n=r["n"]) if x else row.update(error=f"{term} is not in this variant")
        except (SpecError, np.linalg.LinAlgError, ValueError) as ex:
            row["error"] = str(ex)[:300]
        out.append(row)
    return {"plan": [p[0] for p in plan], "variants": out, "note": "This list was fixed before any result was calculated. Variants that failed are shown too. There is no pass mark."}


def as_text(r: dict) -> str:
    """The fit in the tidy form that outputs.py reads, at full precision."""
    import csv
    import io
    b = io.StringIO()
    w = csv.writer(b)
    w.writerow(["term", "estimate", "std.error", "statistic", "p.value", "conf.low", "conf.high", "outcome", "n", "df", "estimator", "fixed_effects", "cluster", "subset"])
    est = {"ols": "OLS", "iv": "2SLS"}.get(r["method"], r["method"])
    for x in r["rows"]:
        w.writerow([x["term"], *(("" if x.get(k) is None else f"{x[k]:.10g}") for k in ("b", "se", "stat", "p", "ci_low", "ci_high")), r["outcome"], r["n"], "" if r.get("df") is None else r["df"], est,
                    r["fixed_effects"] or "", r["cluster"] or "", r["sample"] or ""])
    return b.getvalue()
