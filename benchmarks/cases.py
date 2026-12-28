"""Synthetic benchmark cases with known answers.

The "paper" numbers are computed here with plain numpy linear algebra. The outputs the engine has to read are
printed by real software: R 4 (recorded in r_outputs/) and statsmodels (run on the spot). So the expected verdict
follows from how each case was built, not from what the engine says.

Split: seeds 1-4 are development cases. Seeds 11-14 are held out: other data, other variable names, other sample
sizes. The engine and its rules were written against the development seeds only.
"""
from __future__ import annotations

import argparse
import functools
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
DEV, HELD = (1, 2, 3, 4), (11, 12, 13, 14)
#         outcome     outcome2   x            z           group      weight   binary      count
NAMES = {1: ["wage", "hours", "educ", "tenure", "region", "pweight", "employed", "jobs"],
         2: ["crop_yield", "area", "rainfall", "slope", "district", "wt", "adopted", "plots"],
         3: ["score", "attendance", "tutoring", "age", "school", "w", "passed", "absences"],
         4: ["price", "sales", "tax", "income", "county", "popw", "exporter", "stores"],
         11: ["mortality", "admissions", "pm25", "humidity", "city", "expo", "died", "visits"],
         12: ["gdp_growth", "inflation", "trade_share", "polity2", "continent", "gdpw", "crisis", "conflicts"],
         13: ["bmi", "bp", "dose", "baseline_age", "site", "ipw", "relapse", "seizures"],
         14: ["richness", "abundance", "forest.cover", "elevation", "ecoregion", "effort", "detected", "calls"]}


@functools.lru_cache(maxsize=None)
def data(seed: int) -> pd.DataFrame:
    r, n = np.random.default_rng(seed), 180 + 37 * seed
    y, y2, x, z, g, w, bn, ct = NAMES[seed]
    d = pd.DataFrame({x: r.normal(size=n), z: r.normal(size=n)})
    d[g], d[w] = r.integers(1, 21, n), r.uniform(.5, 2, n)
    s = 1 if seed % 2 else -1
    d[y] = 8 + s * .42 * d[x] - .3 * d[z] + .05 * d[g] + r.normal(size=n)
    d[y2] = 3 - s * .15 * d[x] + .1 * d[z] + r.normal(size=n)
    d[bn] = (r.uniform(size=n) < 1 / (1 + np.exp(-s * .5 * d[x]))).astype(int)
    d[ct] = r.poisson(np.exp(.3 + s * .2 * d[x]))
    return d.round(6)


def _ls(X, y, w=None, cluster=None):
    w = np.ones(len(y)) if w is None else w
    A = np.linalg.inv(X.T @ (X * w[:, None]))
    b = A @ (X.T @ (w * y))
    e = y - X @ b
    if cluster is not None:
        G = np.unique(cluster)
        S = np.array([(X[cluster == k] * e[cluster == k, None]).sum(0) for k in G])
        n, k, m = len(y), X.shape[1], len(G)
        V = A @ (S.T @ S) @ A * m / (m - 1) * (n - 1) / (n - k)
    else:
        V = A * (w * e ** 2).sum() / (len(y) - X.shape[1])
    return b, np.sqrt(np.diag(V)), len(y)


def _glm(X, y, kind):
    b = np.zeros(X.shape[1])
    for _ in range(60):
        eta = X @ b
        mu = 1 / (1 + np.exp(-eta)) if kind == "logit" else np.exp(eta)
        W = mu * (1 - mu) if kind == "logit" else mu
        H = X.T @ (X * W[:, None])
        b = b + np.linalg.solve(H, X.T @ (y - mu))
    return b, np.sqrt(np.diag(np.linalg.inv(H))), len(y)


@functools.lru_cache(maxsize=None)
def truth(seed: int, model: str, which: int = 1):
    """(b, se, n) of x (which=1) or z (which=2), from first principles."""
    d = data(seed)
    y, y2, x, z, g, w, bn, ct = NAMES[seed]
    one = np.ones(len(d))
    X = np.column_stack([one, d[x], d[z]])
    if model == "sub":
        k = (d[g] <= 10).to_numpy()
        b, s, n = _ls(X[k], d[y].to_numpy()[k])
    elif model == "fe":
        D = pd.get_dummies(d[g], drop_first=True).to_numpy(float)
        b, s, n = _ls(np.column_stack([X, D]), d[y].to_numpy())
    elif model == "inter":
        b, s, n = _ls(np.column_stack([X, d[x] * d[z]]), d[y].to_numpy())
    elif model == "lmshort":
        b, s, n = _ls(X[:, :2], d[y].to_numpy())
    elif model in ("logit", "poisson"):
        b, s, n = _glm(X, d[bn if model == "logit" else ct].to_numpy(float), model)
    else:
        yy = {"lm2": d[y2], "log": np.log(d[y])}.get(model, d[y]).to_numpy()
        b, s, n = _ls(X, yy, d[w].to_numpy() if model == "wls" else None, d[g].to_numpy() if model == "cluster" else None)
    return float(b[which]), float(s[which]), n


@functools.lru_cache(maxsize=None)
def printed(seed: int, model: str, tool: str) -> str:
    if tool == "R":
        return (HERE / "r_outputs" / f"s{seed}_{model}.txt").read_text()
    import statsmodels.api as sm
    import statsmodels.formula.api as smf
    d = data(seed)
    y, y2, x, z, g, w, bn, ct = NAMES[seed]
    d = d.rename(columns={c: c.replace(".", "_") for c in d})
    y, y2, x, z, g, w, bn, ct = (c.replace(".", "_") for c in NAMES[seed])
    f = f"{y} ~ {x} + {z}"
    m = {"lm": lambda: smf.ols(f, d).fit(), "lm2": lambda: smf.ols(f"{y2} ~ {x} + {z}", d).fit(), "lmshort": lambda: smf.ols(f"{y} ~ {x}", d).fit(),
         "wls": lambda: smf.wls(f, d, weights=d[w]).fit(), "logit": lambda: smf.logit(f"{bn} ~ {x} + {z}", d).fit(disp=0),
         "poisson": lambda: smf.poisson(f"{ct} ~ {x} + {z}", d).fit(disp=0), "fe": lambda: smf.ols(f"{f} + C({g})", d).fit(),
         "cluster": lambda: smf.ols(f, d).fit(cov_type="cluster", cov_kwds={"groups": d[g]}),
         "sub": lambda: smf.ols(f, d[d[g] <= 10]).fit(), "inter": lambda: smf.ols(f"{f} + {x}:{z}", d).fit()}[model]
    assert sm
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return str(m().summary()) + "\n\n"


def fmt(v, d=3):
    return f"{v:.{d}f}"


def claim(seed, model, which=1, d=3, **over):
    y, y2, x, z, g, w, bn, ct = NAMES[seed]
    b, s, n = truth(seed, model, which)
    est = {"logit": "logit", "poisson": "Poisson"}.get(model, "OLS")
    c = {"id": "c", "description": f"Table 2, {model}", "b": fmt(b, d), "se": fmt(s, d), "n": str(n), "estimator": est,
         "outcome": {"lm2": y2, "logit": bn, "poisson": ct, "log": f"log({y})"}.get(model, y), "variable": (x, z)[which - 1]}
    c.update(over)
    return c


def cases(seeds=DEV + HELD) -> list[dict]:
    out = []

    def add(seed, cat, c, texts, expect, true_repro):
        """expect: acceptable verdicts. true_repro: would "reproduced" be a correct statement?"""
        out.append({"id": f"{cat.replace(' ', '-')}-{seed}-{len(out)}", "seed": seed, "split": "dev" if seed in DEV else "held-out", "category": cat,
                    "claim": c, "texts": texts, "expect": set(expect), "true_reproduction": true_repro})
    for s in seeds:
        y, y2, x, z, g, w, bn, ct = NAMES[s]
        P = lambda *ms, tool="R": {f"{m}.txt": printed(s, m, tool) for m in ms}   # each model in its own file
        One = lambda *ms, tool="R": {"all.txt": "\n".join(printed(s, m, tool) for m in ms)}  # all models in one log
        tool2 = "Python" if s % 2 else "R"
        ok, wrong = ["reproduced"], lambda *v: list(v)
        b, se, n = truth(s, "lm")
        add(s, "exact reproduction", claim(s, "lm"), One("lm", "lm2"), ok, True)
        add(s, "exact reproduction", claim(s, "lm2", 2), One("lm", "lm2", "logit", tool="Python"), ok, True)
        add(s, "exact reproduction", claim(s, "logit"), One("lm", "logit", "poisson"), ok, True)
        add(s, "exact reproduction", claim(s, "poisson"), One("poisson", "logit", tool="Python"), ok, True)
        add(s, "rounded coefficients", claim(s, "lm", d=2), One("lm", "lm2"), ok, True)
        add(s, "rounded coefficients", claim(s, "lm", b=fmt(b).replace("0.", ".").replace("-", "\u2212") + "***"), One("lm", tool=tool2), ok, True)
        add(s, "incorrect coefficient", claim(s, "lm", b=fmt(b + .004)), One("lm", "lm2"), wrong("discrepancy"), False)
        add(s, "incorrect coefficient", claim(s, "lm", b=fmt(b * 1.03 + .002)), One("lm", "lm2", tool="Python"), wrong("discrepancy"), False)
        add(s, "incorrect standard error", claim(s, "lm", se=fmt(se * 1.2)), One("lm", "lm2"), wrong("partial"), False)
        add(s, "incorrect sample size", claim(s, "lm", n=str(n + 7)), One("lm", "lm2"), wrong("sample_differs"), False)
        add(s, "incorrect sample size", claim(s, "logit", n=str(n - 1)), One("logit", tool="Python"), wrong("sample_differs"), False)
        add(s, "incorrect outcome", claim(s, "lm", outcome=y2), One("lm", "lm2"), wrong("discrepancy", "direction_differs", "partial"), False)
        add(s, "incorrect outcome", claim(s, "lm", outcome=y2), One("lm"), wrong("numeric_only", "model_differs"), False)
        add(s, "incorrect model", claim(s, "logit", estimator="OLS"), One("logit"), wrong("model_differs"), False)
        add(s, "incorrect model", claim(s, "lm", estimator="Poisson"), One("lm", "lm2", tool=tool2), wrong("model_differs"), False)
        add(s, "reversed sign", claim(s, "lm", b=fmt(-b)), One("lm", "lm2"), wrong("direction_differs"), False)
        # the right numbers, printed under another variable's name in another model
        fake = f"\nCall:\nlm(formula = {y2} ~ {z}, data = other)\n\nCoefficients:\n            Estimate Std. Error t value Pr(>|t|)\n{z:<12}{b:.5f}    {se:.5f}   {b / se:.3f}    0.001\n\nResidual standard error: 1 on {n - 2} degrees of freedom\n"
        add(s, "duplicate numerical values", claim(s, "lm2", b=fmt(b), se=fmt(se)), {"a.txt": printed(s, "lm2", "R") + fake}, wrong("discrepancy", "direction_differs"), False)
        add(s, "duplicate numerical values", claim(s, "lm"), {"a.txt": printed(s, "lm", "R") + fake}, ok, True)
        twin = printed(s, "lm", "R").replace("data = d)", "data = women)")
        add(s, "identical estimates in two models", claim(s, "lm"), {"a.txt": printed(s, "lm", "R"), "b.txt": twin.replace("lm(formula", "lm(subset = female == 1, formula")}, wrong("ambiguous"), False)
        add(s, "near-zero coefficients", claim(s, "lm", b="0.000", se="0.000"), {"a.csv": f"term,estimate,std.error,outcome,nobs,method\n{x},0.0001234,0.0000412,{y},{n},ols\n"}, wrong("human_review"), False)
        add(s, "near-zero coefficients", claim(s, "lm", b="0.00012", se="0.00004"), {"a.csv": f"term,estimate,std.error,outcome,nobs,method\n{x},0.0001234,0.0000412,{y},{n},ols\n"}, ok, True)
        add(s, "incorrect transformation", claim(s, "log", outcome=y), One("log"), wrong("model_differs"), False)
        add(s, "correct transformation", claim(s, "log", outcome=f"ln {y}"), One("log", "lm"), ok, True)
        ob = np.exp(truth(s, "logit")[0])
        add(s, "odds ratios", claim(s, "logit", b=fmt(ob), se=fmt(ob * truth(s, "logit")[1]), coefficient_type="odds ratio"), One("logit"), ok, True)
        add(s, "odds ratios", claim(s, "logit", b=fmt(ob), se=fmt(ob * truth(s, "logit")[1])), One("logit"), wrong("discrepancy", "direction_differs"), False)
        add(s, "percentages", claim(s, "lm", b=fmt(100 * b, 1), se=fmt(100 * se, 1)), One("lm"), wrong("human_review"), False)
        add(s, "fixed effects", claim(s, "fe", fixed_effects=None), One("fe"), ok, True)
        add(s, "fixed effects", claim(s, "fe", fixed_effects=f"{g}, year"), One("fe", tool=tool2), wrong("numeric_only"), False)
        add(s, "clustered inference", claim(s, "cluster"), One("cluster", tool="Python"), ok, True)
        add(s, "clustered inference", claim(s, "cluster"), One("lm", tool="Python"), wrong("partial"), False)
        add(s, "weighted estimates", claim(s, "wls"), One("wls"), ok, True)
        add(s, "weighted estimates", claim(s, "wls", weights="unweighted"), One("wls"), wrong("model_differs"), False)
        # several specifications of the same regression: the matching one must not be picked because it matches
        add(s, "several reasonable models", claim(s, "lm"), One("lmshort", "lm", "inter"), wrong("ambiguous"), False)
        add(s, "several reasonable models", claim(s, "lm"), One("lmshort", "lm", "fe", tool="Python"), wrong("ambiguous"), False)
        add(s, "subgroups", claim(s, "sub"), One("lm", "sub"), ok, True)   # told apart by N
        add(s, "subgroups", claim(s, "sub", n=None), One("lm", "sub"), wrong("ambiguous"), False)
        add(s, "missing information", {"id": "c", "description": "Table 2 col 1: Treatment", "b": fmt(b), "se": fmt(se)}, One("lm"), wrong("numeric_only"), False)
        add(s, "missing information", claim(s, "lm", se=None, n=None), One("lm"), wrong("numeric_only"), False)
        add(s, "missing information", claim(s, "lm"), {"t.tex": f"{x} & {b:.3f} & 0.1 \\\\\n & ({se:.3f}) & (0.2) \\\\\n"}, wrong("numeric_only"), False)
        add(s, "missing information", claim(s, "lm"), {"a.txt": "\nt test of coefficients:\n" + printed(s, "lm", "R").split("Coefficients:")[1].split("---")[0]}, wrong("numeric_only"), False)
        add(s, "estimate absent", claim(s, "lm"), One("logit"), wrong("insufficient"), False)
        add(s, "estimate absent", claim(s, "lm", b="NA"), One("lm"), wrong("insufficient"), False)
        add(s, "unsupported method", claim(s, "lm", estimator="Bayesian MCMC"), One("lm"), wrong("unsupported"), False)
        add(s, "unsupported method", claim(s, "lm", estimator="regression discontinuity"), One("lm"), wrong("unsupported"), False)
        add(s, "coarse output", claim(s, "lm", d=4), {"a.csv": f"term,estimate,std.error,outcome,nobs\n{x},{b:.2f},{se:.2f},{y},{n}\n"}, wrong("human_review"), False)
    return out


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--write-data", required=True)
    o = Path(a.parse_args().write_data)
    o.mkdir(parents=True, exist_ok=True)
    for s in DEV + HELD:
        data(s).to_csv(o / f"s{s}.csv", index=False)
        (o / f"s{s}.names").write_text("\n".join(NAMES[s]) + "\n")
    sys.stdout.write(f"data for {len(DEV + HELD)} seeds written to {o}\n")
