"""Pilot: do ReplicAudit's robustness verdicts agree with independent human analysts?

Ground truth: Multi100 (Aczel et al.), where about five independent analysts re-analysed the
main claim of each of 100 social-science papers. For each paper we take the share of analysts
who reached the same conclusion as the original authors.

ReplicAudit side: for each paper we rebuild the headline estimate (base), then run 8
referee-grade alternative specifications fixed in advance (VARIANTS below, written before any
variant was run). We apply ReplicAudit's own rule: the headline result is *fragile* when fewer
than 75% of variants keep its sign and 5% significance.

Data: the 5 Multi100 papers whose data is public on GitHub in
CenterForOpenScience/llm-benchmarking (robustness/data). Usage:

    python run_pilot.py --data /path/to/llm-benchmarking/robustness/data \
                        --multi100 /path/to/multi100/data/processed/multi100_processed_data.csv
"""
from __future__ import annotations

import argparse
import glob
import json
import os

import numpy as np
import pandas as pd
import statsmodels.api as sm
import statsmodels.formula.api as smf
from scipy import stats

ROBUST_SHARE = 0.75  # ReplicAudit's threshold (README, "Verdicts")


def res(b, p, n, note=""):
    return {"b": float(b), "p": float(p), "n": int(n), "note": note}


def ols(formula, d, coef, cov="HC1", groups=None):
    if groups is not None:
        m = smf.ols(formula, d).fit(cov_type="cluster", cov_kwds={"groups": groups(d, formula)})
    else:
        m = smf.ols(formula, d).fit(cov_type=cov)
    return res(m.params[coef], m.pvalues[coef], m.nobs)


def _used(d, formula):
    cols = [c.strip() for c in formula.replace("~", "+").split("+") if c.strip() and "(" not in c]
    return d.dropna(subset=cols)


# ----------------------------------------------------------------------------- Adida et al. 2016
def adida(root):
    d = pd.read_csv(glob.glob(f"{root}/Adida_*/*/data/Benin2012survey.csv")[0])
    d = d[d.passage.isin(["Control", "Femme", "FonFemme"])].copy()
    d["fw"] = (d.passage == "FonFemme").astype(int)
    d["fem"] = (d.passage == "Femme").astype(int)
    fon = d[d.ethnie == "Fon"].dropna(subset=["BoniVote"])
    base = "BoniVote ~ fw + fem"
    out = {"paper": "Adida_CompPolitStu_2016_G0Kb", "paper_b": 0.22, "paper_se": 0.08,
           "base": ols(base, fon, "fw", cov="nonrobust")}
    v = {}
    lg = smf.logit(base, fon).fit(disp=0)
    v["logit"] = res(lg.params["fw"], lg.pvalues["fw"], lg.nobs)
    s = fon[fon.passage != "Femme"]
    v["control_vs_fonwife_only"] = ols("BoniVote ~ fw", s, "fw")
    v["add_demographics"] = ols(base + " + male + age + Education", fon.dropna(subset=["male", "age", "Education"]), "fw")
    v["robust_se"] = ols(base, fon, "fw", cov="HC1")
    v["men_only"] = ols(base, fon[fon.male == 1], "fw")
    v["women_only"] = ols(base, fon[fon.male == 0], "fw")
    v["fon_gbe_coethnics"] = ols(base, d[d.ethnie.isin(["Fon", "Goun"])].dropna(subset=["BoniVote"]), "fw")
    f2 = fon.dropna(subset=["commune"])
    m = smf.ols(base, f2).fit(cov_type="cluster", cov_kwds={"groups": pd.factorize(f2.commune)[0]})
    v["cluster_commune"] = res(m.params["fw"], m.pvalues["fw"], m.nobs)
    out["variants"] = v
    return out


# ----------------------------------------------------------------------------- Anderson 2011
def anderson(root):
    d = pd.read_stata(glob.glob(f"{root}/Anderson_*/*/data/AEJApp-2009-0289-data/household.dta")[0])
    ctrl = "literate + totland + bihar + caste4 + caste5"
    base = f"cropincacre ~ {ctrl} + domlow"

    def cl(formula, data, cols_extra=()):
        cols = ["cropincacre", "literate", "totland", "bihar", "caste4", "caste5", "domlow", *cols_extra]
        s = data.dropna(subset=cols)
        m = smf.ols(formula, s).fit(cov_type="cluster", cov_kwds={"groups": s.village})
        return res(m.params["domlow"], m.pvalues["domlow"], m.nobs)

    out = {"paper": "Anderson_AmEcoJourn_2011_bLe8", "paper_b": 566.5, "paper_se": 209, "base": cl(base, d)}
    dists = [c for c in d.columns if c.startswith("dist") and c not in ("dist7", "dist15")]
    crops = ["paddy", "wheat", "cereal", "pulse", "bulb", "seed", "cash"]
    v = {}
    v["district_dummies"] = cl(base + " + " + " + ".join(dists), d, dists)
    v["crop_controls"] = cl(base + " + " + " + ".join(crops), d, crops)
    pos = d[d.cropincacre > 0].copy()
    pos["lc"] = np.log(pos.cropincacre)
    s = pos.dropna(subset=["lc", "literate", "totland", "bihar", "caste4", "caste5", "domlow"])
    m = smf.ols(f"lc ~ {ctrl} + domlow", s).fit(cov_type="cluster", cov_kwds={"groups": s.village})
    v["log_outcome"] = res(m.params["domlow"], m.pvalues["domlow"], m.nobs)
    v["drop_top1pct"] = cl(base, d[d.cropincacre < d.cropincacre.quantile(0.99)])
    v["no_controls"] = cl("cropincacre ~ domlow", d)
    v["bihar_only"] = cl(f"cropincacre ~ literate + totland + caste4 + caste5 + domlow", d[d.bihar == 1])
    v["up_only"] = cl(f"cropincacre ~ literate + totland + caste4 + caste5 + domlow", d[d.bihar == 0])
    w = d.copy()
    lo, hi = w.cropincacre.quantile([0.05, 0.95])
    w["cropincacre"] = w.cropincacre.clip(lo, hi)
    v["winsorize_5pct"] = cl(base, w)
    out["variants"] = v
    return out


# ----------------------------------------------------------------------------- Hurst & Kavanagh 2017
def hurst(root):
    d = pd.read_csv(glob.glob(f"{root}/Hurst_*/*/data/*mmc1.csv")[0]).dropna(subset=["MiniK_Total", "DSM5_Total"])
    r, p = stats.pearsonr(d.MiniK_Total, d.DSM5_Total)
    out = {"paper": "Hurst_EvoHumanBehavior_2017_yypJ", "paper_b": -0.51, "paper_se": None,
           "base": res(r, p, len(d), "Pearson r")}
    v = {}
    v["spearman"] = res(*stats.spearmanr(d.MiniK_Total, d.DSM5_Total), len(d))
    v["kendall"] = res(*stats.kendalltau(d.MiniK_Total, d.DSM5_Total), len(d))
    s = d.dropna(subset=["Age", "Sex"])
    v["ols_age_sex"] = ols("DSM5_Total ~ MiniK_Total + Age + C(Sex)", s, "MiniK_Total")
    z = np.abs(stats.zscore(d[["MiniK_Total", "DSM5_Total"]]))
    t = d[(z < 3).all(axis=1)]
    v["drop_outliers_3sd"] = res(*stats.pearsonr(t.MiniK_Total, t.DSM5_Total), len(t))
    v["log1p_outcome"] = res(*stats.pearsonr(d.MiniK_Total, np.log1p(d.DSM5_Total)), len(d))
    for code, name in ((d.Sex.mode()[0], "largest_sex_group"),):
        g = d[d.Sex == code]
        v[name] = res(*stats.pearsonr(g.MiniK_Total, g.DSM5_Total), len(g))
    g = d[d.Sex != d.Sex.mode()[0]]
    v["other_sex_group"] = res(*stats.pearsonr(g.MiniK_Total, g.DSM5_Total), len(g))
    v["ols_hc3"] = ols("DSM5_Total ~ MiniK_Total", d, "MiniK_Total", cov="HC3")
    out["variants"] = v
    return out


# ----------------------------------------------------------------------------- McDevitt 2014
def mcdevitt(root):
    d = pd.read_stata(glob.glob(f"{root}/McDevitt_*/*/data/final_data.dta")[0]).dropna(subset=["complaints_2008", "first_A"])
    a, b = d[d.first_A == 1].complaints_2008, d[d.first_A == 0].complaints_2008
    t, p = stats.ttest_ind(a, b)
    out = {"paper": "McDevitt_JournPoliEco_2014_yQeR", "paper_b": 1.339 - 0.248, "paper_se": None,
           "base": res(a.mean() - b.mean(), p, len(d), f"difference in means, t={t:.2f}")}
    ctrl = "ad_spend_k + firm_age + chicago + emp_size + multiple_names"
    v = {}

    def glm(formula, data, fam):
        m = smf.glm(formula, data, family=fam).fit(cov_type="HC1")
        return res(m.params["first_A"], m.pvalues["first_A"], m.nobs)

    v["poisson"] = glm("complaints_2008 ~ first_A", d, sm.families.Poisson())
    nb = smf.negativebinomial("complaints_2008 ~ first_A", d).fit(method="nm", maxiter=5000, disp=0)
    nb = smf.negativebinomial("complaints_2008 ~ first_A", d).fit(start_params=nb.params, method="bfgs", maxiter=1000, disp=0)
    v["negative_binomial"] = res(nb.params["first_A"], nb.pvalues["first_A"], nb.nobs,
                                 f"alpha={nb.params['alpha']:.2f}, converged={nb.mle_retvals['converged']}")
    d["any"] = (d.complaints_2008 > 0).astype(int)
    lg = smf.logit("any ~ first_A", d).fit(disp=0)
    v["logit_any_complaint"] = res(lg.params["first_A"], lg.pvalues["first_A"], lg.nobs)
    s = d.dropna(subset=["ad_spend_k", "firm_age", "chicago", "emp_size", "multiple_names"])
    v["poisson_controls"] = glm(f"complaints_2008 ~ first_A + {ctrl}", s, sm.families.Poisson())
    a2, b2 = d[d.first_A == 1].deflated_complaints.dropna(), d[d.first_A == 0].deflated_complaints.dropna()
    v["deflated_complaints"] = res(a2.mean() - b2.mean(), stats.ttest_ind(a2, b2).pvalue, len(a2) + len(b2))
    for flag, name in ((1, "chicago_only"), (0, "outside_chicago")):
        g = d[d.chicago == flag]
        x, y = g[g.first_A == 1].complaints_2008, g[g.first_A == 0].complaints_2008
        v[name] = res(x.mean() - y.mean(), stats.ttest_ind(x, y).pvalue, len(g))
    g = d[d.complaints_2008 < d.complaints_2008.quantile(0.99)]
    x, y = g[g.first_A == 1].complaints_2008, g[g.first_A == 0].complaints_2008
    v["drop_top1pct"] = res(x.mean() - y.mean(), stats.ttest_ind(x, y).pvalue, len(g))
    out["variants"] = v
    return out


# ----------------------------------------------------------------------------- Hendricks & Schoellman 2018
def hendricks(root):
    """Base only: our rebuild does not reach the paper's 0.599, so no robustness verdict is made."""
    h = pd.read_excel(glob.glob(f"{root}/Hendricks_*/*/data/wage_gain_table.xlsx")[0])
    h = h[(h.lastHomeWageAdjusted > 0) & (h.lastUsWageAdjusted > 0)].copy()
    h["g"] = np.log(h.lastUsWageAdjusted) - np.log(h.lastHomeWageAdjusted)
    h["ed"] = pd.cut(h.edyrs, [-1, 8, 11, 12, 15, 99], labels=["nohs", "somehs", "hs", "somecol", "col"])
    m = smf.ols('g ~ C(ed, Treatment("col")) + C(country)', h).fit(cov_type="HC1")
    k = [x for x in m.params.index if "nohs" in x][0]
    return {"paper": "Hendricks_QuartJournEco_2018_wNKW", "paper_b": 0.599, "paper_se": 0.073,
            "base": res(m.params[k], m.pvalues[k], m.nobs, "rebuild differs from paper"),
            "variants": {}, "excluded": "base estimate not reproduced (0.20 vs 0.599)"}


def summarise(r):
    base = r["base"]["b"]
    v = list(r["variants"].values())
    if not v:
        return None, None
    keep = [x for x in v if np.sign(x["b"]) == np.sign(base) and x["p"] < 0.05]
    share = len(keep) / len(v)
    return share, ("robust" if share >= ROBUST_SHARE else "fragile")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--multi100", required=True)
    ap.add_argument("--out", default=os.path.dirname(os.path.abspath(__file__)))
    a = ap.parse_args()

    m100 = pd.read_csv(a.multi100)
    human = m100.groupby("paper_id").agg(
        analysts=("analyst_id", "size"),
        human_same_share=("task1_categorisation_plotting", lambda x: (x == "Same conclusion").mean()))

    results, rows = [], []
    for fn in (adida, anderson, hurst, mcdevitt, hendricks):
        r = fn(a.data)
        share, verdict = summarise(r)
        r["ai_robust_share"], r["ai_verdict"] = share, verdict
        results.append(r)
        hs = human.loc[r["paper"]]
        rows.append({"paper": r["paper"], "paper_b": r["paper_b"], "rebuilt_b": round(r["base"]["b"], 4),
                     "rebuilt_p": r["base"]["p"], "n_variants": len(r["variants"]),
                     "ai_robust_share": share, "ai_verdict": verdict or r.get("excluded"),
                     "analysts": int(hs.analysts), "human_same_share": round(float(hs.human_same_share), 3),
                     "human_majority_same": bool(hs.human_same_share > 0.5)})
        for name, x in r["variants"].items():
            print(f"{r['paper'][:22]:22s} {name:26s} b={x['b']:+.4f} p={x['p']:.4f} n={x['n']}")

    df = pd.DataFrame(rows)
    df.to_csv(os.path.join(a.out, "results.csv"), index=False)
    with open(os.path.join(a.out, "results.json"), "w") as fh:
        json.dump(results, fh, indent=2, default=float)
    print()
    print(df.to_string(index=False))


if __name__ == "__main__":
    main()
