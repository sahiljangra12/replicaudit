"""Independent comparisons behind the "validated" level in replicaudit/methods.py: the same model, two programs, one dataset.
Each comparison goes through the output reader, so it also tests that the numbers are attached to the right model."""
import shutil
import subprocess
import warnings

import numpy as np
import pytest

from benchmarks.cases import NAMES, data, printed, truth
from replicaudit.methods import REGISTRY
from replicaudit.outputs import parse_text

warnings.filterwarnings("ignore")
SEEDS = (1, 2, 3, 4, 11, 12, 13, 14)


def close(e, b, se):
    assert abs(float(e.b.value) - b) <= float(e.b.ulp) * .5001 and abs(float(e.se.value) - se) <= float(e.se.ulp) * .5001, (e.b.text, b, e.se.text, se)


@pytest.mark.parametrize("model", ["lm", "lm2", "lmshort", "wls", "logit", "poisson", "log", "fe", "sub", "inter"])
@pytest.mark.parametrize("seed", SEEDS)
def test_r_output_against_linear_algebra(seed, model):
    es = {e.term: e for e in parse_text(printed(seed, model, "R"))}
    b, se, n = truth(seed, model)
    e = es[NAMES[seed][2]]
    close(e, b, se)
    assert e.model.n == str(n)


@pytest.mark.parametrize("model", ["lm", "wls", "logit", "poisson", "fe", "cluster", "sub", "inter"])
@pytest.mark.parametrize("seed", (1, 14))
def test_statsmodels_output_against_linear_algebra(seed, model):
    es = {e.term: e for e in parse_text(printed(seed, model, "Python"))}
    b, se, n = truth(seed, model)
    e = es[NAMES[seed][2].replace(".", "_")]
    close(e, b, se)
    assert e.model.n == str(n)


def r(code, tmp_path, pkgs=()):
    if not shutil.which("Rscript"):
        pytest.skip("R is not installed")
    for p in pkgs:
        if subprocess.run(["Rscript", "-e", f"quit(status=!requireNamespace('{p}',quietly=TRUE))"], capture_output=True).returncode:
            pytest.skip(f"R package {p} is not installed")
    data(1).to_csv(tmp_path / "d.csv", index=False)
    x = subprocess.run(["Rscript", "-e", "d<-read.csv('d.csv');" + code], cwd=tmp_path, capture_output=True, text=True)
    assert x.returncode == 0, x.stderr
    return {e.term: e for e in parse_text(x.stdout)}


def test_robust_errors(tmp_path):
    import statsmodels.formula.api as smf
    e = r("print(lmtest::coeftest(lm(wage~educ+tenure,d),vcov=sandwich::vcovHC))", tmp_path, ["lmtest", "sandwich"])["educ"]
    m = smf.ols("wage~educ+tenure", data(1)).fit(cov_type="HC3")
    close(e, m.params["educ"], m.bse["educ"])
    assert e.model.outcome is None


def test_clustered_errors(tmp_path):
    e = r("print(lmtest::coeftest(lm(wage~educ+tenure,d),vcov=sandwich::vcovCL(lm(wage~educ+tenure,d),cluster=d$region,type='HC1')))", tmp_path, ["lmtest", "sandwich"])["educ"]
    close(e, *truth(1, "cluster")[:2])


def test_cox(tmp_path):
    import statsmodels.api as sm
    d = data(1)
    t = np.exp(-.4 * d.educ + .3 * d.tenure) * d.wage
    m = sm.PHReg(t, d[["educ"]], status=d.employed, ties="efron").fit()
    e = r("d$t<-exp(-.4*d$educ+.3*d$tenure)*d$wage;print(summary(survival::coxph(survival::Surv(t,employed)~educ,d)))", tmp_path, ["survival"])["educ"]
    close(e, m.params[0], m.bse[0])
    assert e.model.n == str(len(d)) and e.model.dist == "z"


def _panel():
    d = data(1).copy()
    return d.assign(unit=np.arange(len(d)) // 7, time=np.arange(len(d)) % 7)


def test_panel_within(tmp_path):
    from linearmodels.panel import PanelOLS
    e = r("d$unit<-(seq_len(nrow(d))-1)%/%7;d$time<-(seq_len(nrow(d))-1)%%7;print(summary(plm::plm(wage~educ+tenure,d,index=c('unit','time'),model='within')))", tmp_path, ["plm"])["educ"]
    p = _panel().set_index(["unit", "time"])
    m = PanelOLS.from_formula("wage~educ+tenure+EntityEffects", p).fit()
    close(e, m.params["educ"], m.std_errors["educ"])
    lm = {x.term: x for x in parse_text(str(m.summary))}["educ"]
    close(lm, m.params["educ"], m.std_errors["educ"])
    assert lm.model.outcome == "wage" and lm.model.n == e.model.n


def test_fixest(tmp_path):
    import pyfixest as pf
    e = r("d$unit<-(seq_len(nrow(d))-1)%/%7;print(summary(fixest::feols(wage~educ+tenure|unit,d,cluster=~unit)))", tmp_path, ["fixest"])["educ"]
    m = pf.feols("wage~educ+tenure|unit", _panel(), vcov={"CRV1": "unit"})
    close(e, m.coef()["educ"], m.se()["educ"])
    assert e.model.outcome == "wage" and e.model.n == str(len(data(1))) and e.model.cluster == "unit" and "unit" in e.model.fixed_effects


def test_instrumental_variables(capsys):
    import pyfixest as pf
    from linearmodels.iv import IV2SLS
    d = data(1).assign(inst=lambda x: x.educ + .7 * x.tenure + np.sin(np.arange(len(x))))
    capsys.readouterr()
    pf.feols("wage ~ tenure | educ ~ inst", d).summary(digits=6)
    e = {x.term: x for x in parse_text(capsys.readouterr().out)}["educ"]
    m = IV2SLS.from_formula("wage ~ 1 + tenure + [educ ~ inst]", d).fit(cov_type="unadjusted", debiased=True)
    close(e, m.params["educ"], m.std_errors["educ"])


def test_registry_is_honest():
    for m in REGISTRY:
        assert (m["level"] == "validated") == bool(m["reference"])
        if m["level"] != "unsupported":
            assert m["definition"] and m["assumptions"] and m["limitations"] and m["implementations"]
