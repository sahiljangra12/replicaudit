"""Registry of statistical methods: what ReplicAudit can check, and how well that has been tested.

ReplicAudit does not re-implement estimators. "Support" means: it can run code that uses the method, read the
result as a model (not as a loose number), and compare it with the paper. Levels:

  validated     output is read as a model, and the numbers were compared with a second, independent implementation
                on the same data (tests/test_reference.py)
  readable      output is read as a model in tests, but there is no independent comparison yet
  number_only   only a loose number search is possible, so the verdict can never be "reproduced"
  unsupported   the claim is returned as "Method not supported" and no number is produced
"""
from __future__ import annotations

import re

LEVELS = {"validated": "Validated", "readable": "Readable, not validated", "number_only": "Number search only", "unsupported": "Not supported"}

_LIN = r"\hat\beta=(X'X)^{-1}X'y"


def _m(key, name, level, definition, assumptions, inputs, limits, tools, reference=None, match=None):
    return {"key": key, "name": name, "level": level, "definition": definition, "assumptions": assumptions, "inputs": inputs,
            "limitations": limits, "implementations": tools, "reference": reference, "match": match}


REGISTRY = [
    _m("ols", "Linear and multiple regression", "validated", _LIN, "Linear in parameters; exogenous regressors for a causal reading.",
       "R lm; statsmodels OLS; pyfixest feols; Stata regress logs", "N is derived from the residual degrees of freedom for R's lm.",
       "R stats::lm, statsmodels OLS", "R lm against statsmodels OLS"),
    _m("wls", "Weighted regression", "validated", r"\hat\beta=(X'WX)^{-1}X'Wy", "Weights are known and correctly specified.",
       "R lm(weights=); statsmodels WLS", "Kinds of weights (frequency, analytic, probability) are not told apart.", "R stats::lm, statsmodels WLS", "R lm against statsmodels WLS"),
    _m("logit", "Logistic regression", "validated", r"\log\frac{p}{1-p}=x'\beta", "Independent observations; no complete separation.",
       "R glm(binomial); statsmodels Logit", "Odds ratios are compared as exp(b) only when the claim says it is an odds ratio.", "R stats::glm, statsmodels Logit", "R glm against statsmodels Logit"),
    _m("glm", "Poisson regression (GLM)", "validated", r"\log E[y|x]=x'\beta", "Correct conditional mean.",
       "R glm(poisson); statsmodels Poisson; pyfixest fepois", "Other GLM families are readable but not validated.", "R stats::glm, statsmodels Poisson", "R glm against statsmodels Poisson"),
    _m("fe", "Panel and fixed-effects models", "validated", r"y_{it}=\alpha_i+x_{it}'\beta+\varepsilon_{it}", "Strict exogeneity given the effects.",
       "R plm (within) and fixest; linearmodels PanelOLS; pyfixest", "Programs differ in how they count absorbed effects in the degrees of freedom.", "R plm, linearmodels PanelOLS", "R plm against linearmodels PanelOLS"),
    _m("did", "Difference-in-differences (interaction form)", "validated", r"y=\alpha+\beta_1 T+\beta_2 P+\delta\,TP+\varepsilon", "Parallel trends; no staggered timing.",
       "Any supported linear model with an interaction term", "Staggered-adoption estimators are not supported.", "R stats::lm, statsmodels OLS", "R lm against statsmodels OLS"),
    _m("hc", "Heteroskedasticity-robust standard errors", "validated", r"(X'X)^{-1}\Big(\sum_i \omega_i\hat e_i^2x_ix_i'\Big)(X'X)^{-1}", "Independent errors.",
       "R lmtest::coeftest with sandwich; statsmodels cov_type=HC0-HC3", "coeftest output carries no outcome name, so on its own it stays unverified.", "R sandwich, statsmodels", "R sandwich HC3 against statsmodels HC3"),
    _m("cluster", "Clustered standard errors", "validated", r"(X'X)^{-1}\Big(\sum_g X_g'\hat e_g\hat e_g'X_g\Big)(X'X)^{-1}", "Many clusters; independence between them.",
       "sandwich::vcovCL; statsmodels cluster; pyfixest CRV1", "Small-sample factors differ between programs and show up as a different standard error.", "R sandwich, statsmodels", "R vcovCL (HC1) against statsmodels cluster"),
    _m("cox", "Survival analysis (Cox model)", "validated", r"h(t|x)=h_0(t)e^{x'\beta}", "Proportional hazards.",
       "R survival::coxph", "Parametric survival models are not read. Ties must be handled the same way.", "R survival, statsmodels PHReg", "R coxph against statsmodels PHReg"),
    _m("iv", "Instrumental variables (2SLS)", "validated", r"\hat\beta=(X'P_ZX)^{-1}X'P_Zy", "Relevant and excluded instruments.",
       "pyfixest; linearmodels IV2SLS; fixest", "First stages are read as separate models.", "pyfixest, linearmodels", "pyfixest against linearmodels IV2SLS"),
    _m("rct", "Randomized experiments (regression form)", "validated", r"y=\alpha+\tau D+\varepsilon", "Random assignment; no interference.",
       "Any supported linear model with a treatment indicator", "Randomization inference is number search only.", "R stats::lm, statsmodels OLS", "R lm against statsmodels OLS"),
    _m("mixed", "Multilevel models", "readable", r"y=X\beta+Zu+\varepsilon", "Normal random effects.", "R lme4::lmer", "Fixed-effect rows only; the outcome is not printed next to them.", "R lme4", match=None),
    _m("probit", "Probit and negative binomial", "readable", r"P(y=1|x)=\Phi(x'\beta)", "Correct link.", "R glm; statsmodels", "No independent comparison yet.", "R stats::glm"),
    _m("descriptive", "Descriptive statistics", "number_only", r"\bar x=\tfrac1n\sum x_i", "None.", "Printed text", "Means and shares are found as numbers only.", "None"),
    _m("tests", "Hypothesis tests and correlation", "number_only", r"t=\frac{\bar x_1-\bar x_2}{se}", "Depends on the test.", "Printed text", "R htest output is not read as a model.", "None"),
    _m("timeseries", "Time series", "number_only", r"y_t=\phi y_{t-1}+\varepsilon_t", "Stationarity.", "Printed text", "ARIMA output is not read as a model.", "None"),
    _m("resampling", "Bootstrap and permutation inference", "number_only", r"\hat\theta^{*(b)}", "Exchangeability or independent draws.", "Printed text", "Results depend on the random seed. Unseeded code is run twice and flagged when it moves.", "None"),
    _m("ml", "Machine-learning metrics", "number_only", r"\text{accuracy}=\tfrac1n\sum 1[\hat y_i=y_i]", "Clean train/test split.", "Printed text", "Data leakage is not detected automatically.", "None"),
    _m("rdd", "Regression discontinuity", "unsupported", "", "", "", "", "None", match=r"regression.discontinuity|\brdd?\b|rdrobust"),
    _m("event", "Event studies and staggered difference-in-differences", "unsupported", "", "", "", "", "None", match=r"event.stud|callaway|sun.abraham|staggered"),
    _m("synth", "Synthetic control", "unsupported", "", "", "", "", "None", match=r"synthetic.control|\bsynth\b"),
    _m("bayes", "Bayesian estimation", "unsupported", "", "", "", "", "None", match=r"bayes|posterior|\bmcmc\b|\bstan\b|\bbrms?\b"),
    _m("quantile", "Quantile regression", "unsupported", "", "", "", "", "None", match=r"quantile|\bqreg\b|quantreg"),
    _m("mi", "Multiple imputation", "unsupported", "", "", "", "", "None", match=r"multiple.imputation|\bmice\b"),
    _m("survey", "Complex survey designs", "unsupported", "", "", "", "", "None", match=r"survey.design|svyglm|\bsvy\b"),
    _m("spatial", "Spatial econometrics", "unsupported", "", "", "", "", "None", match=r"spatial.(lag|error|autoreg|durbin)"),
    _m("meta", "Meta-analysis", "unsupported", "", "", "", "", "None", match=r"meta.?analy|metafor"),
]


def unsupported(claim: dict) -> str | None:
    """Name of the unsupported method the claim states, if any. Only stated fields count, not guesses."""
    text = " ".join(str(claim.get(k) or "") for k in ("estimator", "specification")).lower()
    for m in REGISTRY:
        if m["level"] == "unsupported" and m["match"] and re.search(m["match"], text):
            return m["name"]
    return None


def markdown() -> str:
    out = ["# Supported methods", "", "<!-- generated by: python -m replicaudit methods -->", ""]
    out += [__doc__.split("Levels:")[0].split("\n\n", 1)[1].strip(), ""]
    for lv, title in LEVELS.items():
        ms = [m for m in REGISTRY if m["level"] == lv]
        out += [f"## {title}", ""]
        if lv == "unsupported":
            out += [f"- {m['name']}" for m in ms] + ["", "A claim that names one of these gets the verdict \"Method not supported\". No number is produced.", ""]
            continue
        for m in ms:
            out += [f"### {m['name']}", "", f"$${m['definition']}$$", "", f"- **Assumptions:** {m['assumptions']}", f"- **Inputs read:** {m['inputs']}",
                    f"- **Limitations:** {m['limitations']}", f"- **Implementations:** {m['implementations']}",
                    f"- **Independent comparison:** {m['reference'] or 'none yet'}", ""]
    return "\n".join(out)
