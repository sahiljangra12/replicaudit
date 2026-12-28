"""Does the AI reconstruction work with a real model? Simulated Stata and R packages with known answers.

    python -m benchmarks.ai_stage --model qwen2.5-coder:3b --split all --out ai.json

Every package has two claims about the same estimate: one as it is, and one with a wrong printed coefficient. The model
sees neither number. A right reconstruction agrees with the first. It must never agree with the second.
The prompts were adjusted on the "development" split only. These are short, clean packages: real ones are harder.
"""
from __future__ import annotations

import argparse
import json
import tempfile
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pyfixest as pf
import statsmodels.formula.api as smf

from replicaudit.backends import OpenAICompatBackend
from replicaudit.pipeline import Audit


def people(seed, n=900):
    r = np.random.default_rng(seed)
    d = pd.DataFrame({"firm": r.integers(1, 46, n), "age": r.integers(18, 70, n), "school": r.integers(6, 19, n), "urban": r.integers(0, 2, n)})
    f = r.normal(0, .2, 46)[d.firm]
    d["union"] = (r.uniform(size=n) < .3 + .2 * d.urban).astype(int)
    d["wage"] = np.exp(.9 + .06 * d.school + .11 * d.union + .008 * d.age + f + r.normal(0, .4 + .02 * d.school, n)).round(3)
    d["quit"] = (r.uniform(size=n) < 1 / (1 + np.exp(.2 + .5 * d.union - .01 * d.age))).astype(int)
    d.loc[r.choice(n, 30, replace=False), "school"] = np.nan
    return d


def panel(seed, units=60, years=8):
    r = np.random.default_rng(seed)
    d = pd.DataFrame([(u, 2010 + t) for u in range(1, units + 1) for t in range(years)], columns=["county", "year"])
    start = r.integers(2012, 2020, units + 1)[d.county]
    d["policy"] = (d.year >= start).astype(int)
    d["rain"] = r.normal(50, 12, len(d)).round(2)
    d["crop"] = (20 + r.normal(0, 3, units + 1)[d.county] + r.normal(0, 1, 9)[d.year - 2010] + 1.3 * d.policy + .05 * d.rain + r.normal(0, 2, len(d))).round(3)
    d["cases"] = r.poisson(np.exp(.6 + .25 * d.policy + .008 * d.rain))
    return d


def ols(f, d, **k):
    return smf.ols(f, d).fit(**k)


def clu(d, g):
    return dict(cov_type="cluster", cov_kwds={"groups": d[g]})


def cases():
    p, q, c, e = people(1), people(2), panel(3), panel(4)
    p2 = p.dropna(subset=["school"])
    q2 = q.dropna(subset=["school"])
    q3 = q2[(q2.age >= 25) & (q2.age <= 60)].assign(lw=lambda x: np.log(x.wage))
    firms = pd.DataFrame({"firm": range(1, 46), "exporter": np.random.default_rng(5).integers(0, 2, 45)})
    pm = p2.merge(firms, on="firm")
    qm = q2.merge(firms, on="firm")
    e2 = e[e.year >= 2012]
    # split, name, files, claim, model, term
    return [
        ("development", "r lm", {"people.csv": p, "main.R": "d <- read.csv('people.csv')\nsummary(lm(log(wage) ~ union + school + age, data = d))\n"},
         ("log(wage)", "union"), ols("np.log(wage) ~ union + school + age", p2), "union"),
        ("development", "stata robust", {"people.csv": p, "main.do": "import delimited people.csv, clear\ngen lwage = ln(wage)\nsum lwage school\nreg lwage school union age, robust\n"},
         ("lwage", "school"), ols("np.log(wage) ~ school + union + age", p2, cov_type="HC1"), "school"),
        ("development", "stata fixed effects", {"panel.dta": c, "main.do": "use panel.dta, clear\nreghdfe crop policy rain, absorb(county year) vce(cluster county)\n"},
         ("crop", "policy"), pf.feols("crop ~ policy + rain | county + year", c, vcov={"CRV1": "county"}), "policy"),
        ("development", "stata merge", {"people.csv": p, "firms.csv": firms, "main.do": "import delimited firms.csv, clear\ntempfile f\nsave `f'\nimport delimited people.csv, clear\nmerge m:1 firm using `f', nogen\nreg wage exporter school age, vce(cluster firm)\n"},
         ("wage", "exporter"), ols("wage ~ exporter + school + age", pm, **clu(pm, "firm")), "exporter"),
        ("development", "r glm", {"people.csv": p, "main.R": "d <- read.csv('people.csv')\nsummary(glm(quit ~ union + age, family = binomial, data = d))\n"},
         ("quit", "union"), smf.logit("quit ~ union + age", p).fit(disp=0), "union"),
        ("held-out", "stata sample rule", {"survey.csv": q, "analysis.do": "import delimited survey.csv, clear\ndrop if age < 25 | age > 60\ngen lw = log(wage)\nregress lw union school urban, vce(cluster firm)\n"},
         ("lw", "union"), ols("lw ~ union + school + urban", q3, **clu(q3, "firm")), "union"),
        ("held-out", "stata logit", {"survey.dta": q, "analysis.do": "use survey.dta, clear\nlogit quit union age urban\n"},
         ("quit", "age"), smf.logit("quit ~ union + age + urban", q).fit(disp=0), "age"),
        ("held-out", "r fixest, later years", {"counties.csv": e, "run.R": "library(fixest)\nd <- read.csv('counties.csv')\nd <- subset(d, year >= 2012)\nm <- feols(crop ~ policy + rain | county + year, data = d, cluster = ~county)\nsummary(m)\n"},
         ("crop", "policy"), pf.feols("crop ~ policy + rain | county + year", e2, vcov={"CRV1": "county"}), "policy"),
        ("held-out", "stata interaction", {"survey.csv": q, "analysis.do": "import delimited survey.csv, clear\ngen union_urban = union*urban\nreg wage union urban union_urban school, robust\n"},
         ("wage", "union_urban"), ols("wage ~ union * urban + school", q2, cov_type="HC1"), "union:urban"),
        ("held-out", "stata merge, two models", {"survey.csv": q, "employers.csv": firms, "analysis.do": "import delimited employers.csv, clear\nsave employers, replace\nimport delimited survey.csv, clear\nmerge m:1 firm using employers, keep(match) nogen\nreg wage exporter school, robust\nreg quit exporter school age, robust\n"},
         ("quit", "exporter"), ols("quit ~ exporter + school + age", qm, cov_type="HC1"), "exporter"),
    ]


def run(case, backend, attempts, budget, robust):
    split, name, files, (y, x), m, term = case
    old = hasattr(m, "params")
    b, se, n = (m.params[term], m.bse[term], int(m.nobs)) if old else (m.coef()[term], m.se()[term], m._N)
    d = 4 if abs(b) < .1 else 3
    base = {"description": f"Effect of {x} on {y}", "outcome": y, "variable": x, "se": f"{se:.{d}f}", "n": n}
    with tempfile.TemporaryDirectory(prefix="ai_") as t:
        t = Path(t)
        (t / "package").mkdir()
        for f, v in files.items():
            if isinstance(v, str):
                (t / "package" / f).write_text(v)
            elif f.endswith(".dta"):
                v.to_stata(t / "package" / f, write_index=False)
            else:
                v.to_csv(t / "package" / f, index=False)
        pd.DataFrame([{"id": "right", "main": "true", "b": f"{b:.{d}f}", **base}, {"id": "wrong", "main": "false", "b": f"{b + 2.5 * se:.{d}f}", **base}]).to_csv(t / "claims.csv", index=False)
        a = Audit(backend, t / "package", t / "out", claims=t / "claims.csv", run_code=False, timeout=120, max_attempts=attempts,
                  robustness="main" if robust else "none", n_robust=4)
        t0 = time.time()
        import os
        os.environ["AI_STAGE_BUDGET"] = str(budget)
        a.run()
        st = json.loads((t / "out" / "audit.json").read_text())
        cl = {c["id"]: c for c in st["claims"]}
        r, w = cl["right"], cl["wrong"]
        rob = r.get("robustness") or {}
        return {"split": split, "case": name, "seconds": round(time.time() - t0), "prep": bool(st["prep"] and st["prep"]["ok"]),
                "script_ran": "rebuilt" in r, "verdict": r["compare"]["verdict"], "agrees": r["compare"]["verdict"] == "reconstruction_only",
                "false_agreement": w["compare"]["verdict"] == "reconstruction_only", "attempts": len(r.get("attempts") or []),
                "truth": [float(b), float(se), int(n)], "got": r.get("rebuilt"), "variants_ran": (rob.get("summary") or {}).get("n", 0),
                "variants_failed": (rob.get("summary") or {}).get("n_failed", 0), "variants_error": rob.get("error"),
                "scripts": {f.name: f.read_text().split("# --- End of setup ---")[-1].strip() for f in sorted((t / "out" / "scripts").glob("*.py"))},
                "errors": [str(z.get("error"))[-500:] for z in ((st["prep"] or {}).get("attempts") or []) + (r.get("attempts") or []) if z.get("error")]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="qwen2.5-coder:3b")
    ap.add_argument("--url", default="http://localhost:11434/v1")
    ap.add_argument("--split", choices=["development", "held-out", "all"], default="development")
    ap.add_argument("--attempts", type=int, default=3)
    ap.add_argument("--budget", type=int, default=600)
    ap.add_argument("--no-robust", action="store_true")
    ap.add_argument("--out", default="ai_stage.json")
    o = ap.parse_args()
    b = OpenAICompatBackend(o.model, o.url, "ollama")
    rows = []
    for c in cases():
        if o.split in ("all", c[0]):
            rows.append(run(c, b, o.attempts, o.budget, not o.no_robust))
            r = rows[-1]
            print(f"## {r['split']:<12}{r['case']:<26}{r['verdict']:<22}ran={r['script_ran']} attempts={r['attempts']} variants={r['variants_ran']}+{r['variants_failed']} failed {r['seconds']}s", flush=True)
            for k, v in r["scripts"].items():
                print(f"--- {k}\n{v}")
            for x in r["errors"]:
                print("ERROR:", x)
            print("got", r["got"], "truth", r["truth"], r["variants_error"] or "", flush=True)
    out = {"model": o.model, "attempts": o.attempts, "results": rows}
    Path(o.out).write_text(json.dumps(out, indent=1, default=str))
    for s in ("development", "held-out"):
        z = [r for r in rows if r["split"] == s]
        if z:
            print(f"== {o.model} {s}: script ran {sum(r['script_ran'] for r in z)}/{len(z)}, right {sum(r['agrees'] for r in z)}/{len(z)}, "
                  f"false agreement {sum(r['false_agreement'] for r in z)}/{len(z)}, variants ran {sum(r['variants_ran'] for r in z)}, longest {max(r['seconds'] for r in z)}s")
    return 1 if any(r["false_agreement"] for r in rows) else 0


if __name__ == "__main__":
    raise SystemExit(main())
