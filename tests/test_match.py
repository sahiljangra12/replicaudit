"""Identical numbers in different models, tables, subgroups and outcomes must never pass as a reproduction."""
import pytest

from benchmarks.cases import DEV, HELD, cases
from benchmarks.legacy_v1 import v1_authors_code
from replicaudit.claims import blind_description, estimator_family, normalise, same_name
from replicaudit.match import decide, rejudge
from replicaudit.outputs import parse_text, read_all
from replicaudit.verdicts import REPRODUCED

R = """
Call:
lm(formula = {y} ~ x + z, data = {d}{sub})

Coefficients:
            Estimate Std. Error t value Pr(>|t|)
(Intercept)  0.10000    0.05000   2.000   0.0460
x            0.05011    0.01185   4.229 2.9e-05 ***
z            0.20789    0.01196  17.386  < 2e-16 ***

Residual standard error: 1 on {df} degrees of freedom
"""


def run(texts, execution="A", run_info=None, **claim):
    c = normalise({"id": "c", "description": "x", "b": ".050", "se": ".012", "n": "500", **claim})
    return decide(c, read_all(texts), texts, execution, run_info)


def out(y="wage", d="d", sub="", df=497):
    return R.format(y=y, d=d, sub=sub, df=df)


def test_identified_model_is_reproduced():
    r = run({"a.txt": out()}, outcome="wage", variable="x")
    assert r["verdict"] == "reproduced" and r["selected"]["line"] == 8 and r["selected"]["n"] == "500"


def test_v1_accepted_any_matching_number():
    c = {"b": ".050", "se": ".012"}
    assert v1_authors_code(c, {"a.txt": out(y="hours")}) == "exact"           # the old engine
    assert run({"a.txt": out(y="hours")}, outcome="wage", variable="x")["verdict"] == "numeric_only"


def test_identical_coefficients_in_different_outcomes():
    t = {"a.txt": out("wage") + out("hours")}
    r = run(t, outcome="hours", variable="x")
    assert r["verdict"] == "reproduced" and r["selected"]["outcome"] == "hours"
    assert run(t, variable="x")["verdict"] == "ambiguous"                      # the outcome was not stated


def test_identical_coefficients_in_different_subgroups():
    t = {"a.txt": out(), "b.txt": out(sub=", subset = female == 1")}
    r = run(t, outcome="wage", variable="x")
    assert r["verdict"] == "ambiguous" and r["candidates_total"] == 2


def test_identical_coefficients_in_different_tables():
    t = {"t.csv": "table,column,term,estimate,std.error,nobs\n1,1,x,0.0501,0.0119,500\n4,2,x,0.0501,0.0119,500\n"}
    assert run(t, variable="x")["verdict"] == "ambiguous"
    r = run(t, variable="x", table="Table 4", column="2")
    assert r["verdict"] == "reproduced" and r["selected"]["table"] == "4"


def test_identical_coefficients_for_different_variables():
    t = {"a.txt": out().replace("z            0.20789    0.01196", "z            0.05011    0.01185")}
    assert run(t, outcome="wage", variable="z")["selected"]["term"] == "z"
    assert run(t, outcome="wage", variable="rainfall")["verdict"] == "ambiguous"


def test_n_is_checked_and_can_tell_models_apart():
    assert run({"a.txt": out(df=490)}, outcome="wage", variable="x")["verdict"] == "sample_differs"
    r = run({"a.txt": out(df=490) + out(df=497)}, outcome="wage", variable="x")
    assert r["verdict"] == "reproduced" and r["selected"]["n"] == "500"


def test_matching_number_never_picks_the_model():
    """Two specifications, one of which prints the reported number: that is a candidate, not a finding."""
    other = out().replace("0.05011    0.01185", "0.09000    0.01300").replace("x + z", "x + z + q")
    r = run({"a.txt": other + out()}, outcome="wage", variable="x")
    assert r["verdict"] == "ambiguous" and "1 of them" in r["explanation"]["observed"]


def test_stated_formula_tells_specifications_apart():
    t = {"a.txt": out().replace("x + z", "x * z") + out()}
    assert run(t, outcome="wage", variable="x")["verdict"] == "ambiguous"
    r = run(t, outcome="wage", variable="x", specification="wage ~ z + x")
    assert r["verdict"] == "reproduced" and r["selected"]["formula"] == "wage ~ x + z"
    assert run(t, outcome="wage", variable="x", specification="wage ~ x + age")["verdict"] == "model_differs"


def test_same_fit_printed_twice_is_one_model():
    csv = "term,estimate,std.error,outcome,nobs\nx,0.050113,0.011848,wage,500\n"
    r = run({"a.txt": out(), "b.csv": csv}, outcome="wage", variable="x")
    assert r["verdict"] == "reproduced" and r["selected"]["also_printed_in"] == ["b.csv, line 2"]


@pytest.mark.parametrize("execution", list("CDEF"))
def test_only_the_original_code_can_reproduce(execution):
    assert run({"a.txt": out()}, execution, outcome="wage", variable="x")["verdict"] not in REPRODUCED
    r = run({"a.txt": out()}, execution, outcome="wage", variable="x", b=".070")
    assert r["verdict"] == "human_review"      # a rebuilt analysis cannot show a discrepancy of the paper


def test_tolerance_needs_a_reason():
    k = dict(outcome="wage", variable="x", b=".052")
    assert run({"a.txt": out()}, **k)["verdict"] == "discrepancy"
    assert run({"a.txt": out()}, tolerance="0.003", **k)["verdict"] == "discrepancy"
    assert run({"a.txt": out()}, tolerance="0.003", tolerance_reason="simulation error, 200 draws", **k)["verdict"] == "reproduced_tolerance"


def test_failed_run_is_not_evidence_against_the_paper():
    r = run({}, run_info={"status": "execution_failed", "reason": "stopped"})
    assert r["verdict"] == "execution_failed" and "nothing about whether" in r["explanation"]["uncertainty"][0]


def test_reviewer_can_identify_the_model():
    c = normalise({"id": "c", "description": "x", "b": ".050", "se": ".012", "n": "500", "variable": "Schooling"})
    r = decide(c, read_all({"a.txt": out()}), {"a.txt": out()})
    assert r["verdict"] == "numeric_only"
    assert rejudge(c, r["candidates"][0], "A")["verdict"] == "reproduced"
    assert rejudge(c, r["candidates"][0], "E")["verdict"] == "reconstruction_only"


@pytest.mark.parametrize("a,b,want", [("log(Wage)", "ln_wage", "match"), ("Wage (log)", "log(wage)", "match"), ("wage", "log(wage)", "transform"),
                                      ("Post x Treated", "treated:post", "match"), ("Post", "treated:post", "different"), ("forest.cover", "forest_cover", "match"),
                                      ("factor(year)2002", "year2002", "different"), (None, "x", "unknown"), ("logistics", "istics", "different")])
def test_names(a, b, want):
    assert same_name(a, b) == want


def test_estimator_names():
    assert estimator_family("Logistic regression") == estimator_family("glm (binomial)") == "logit"
    assert estimator_family("OLS") == estimator_family("lm") == estimator_family("feols") == "ols"
    assert estimator_family("2SLS") == estimator_family("IV") == "iv" and estimator_family("novel thing") is None


def test_reconstruction_is_blind():
    c = normalise({"id": "c", "description": "Table 2 col 1: effect is -0.042 (0.011)", "b": "-.042", "se": ".011", "n": "1200", "outcome": "wage"})
    t = blind_description(c)
    assert "0.042" not in t and "0.011" not in t and "1200" not in t and "wage" in t


FIXEST = """OLS estimation, Dep. Var.: log(wage)
Observations: 1,234
Weights: pop
Fixed-effects: id: 80,  year: 5
Standard-errors: Clustered (id) 
   Estimate Std. Error  t value   Pr(>|t|)    
x  0.323959   0.061012  5.30976 9.7131e-07 ***
z -0.187758   0.053902 -3.48331 8.0745e-04 ***
---
Signif. codes:  0 '***' 0.001 '**' 0.01 '*' 0.05 '.' 0.1 ' ' 1
TSLS estimation, Dep. Var.: y, Endo.: x, Instr.: q
Second stage: Dep. Var.: y
Observations: 400
      Estimate Std. Error t value Pr(>|t|)
fit_x  0.51000   0.200000 2.55000 0.011139 *
"""  # typed from fixest's documented layout; the live package is checked in the workflow (tests/test_reference.py)
STATA = """. use data, clear
. reghdfe y x z [aw=pop] if year > 2000, absorb(id year) cluster(id)

HDFE Linear regression                            Number of obs   =     12,345
------------------------------------------------------------------------------
             |               Robust
           y | Coefficient  std. err.      t    P>|t|     [95% conf. interval]
-------------+----------------------------------------------------------------
           x |   .3239594   .0561091     5.77   0.000     .2135655    .4343533
        year |
       2002  |   .1000000   .0500000     2.00   0.046     .0020000    .1980000
------------------------------------------------------------------------------
. summarize y
"""


def test_reads_fixest_and_stata():
    a, b, c = parse_text(FIXEST)
    assert (a.model.outcome, a.model.n, a.model.fixed_effects, a.model.cluster, a.model.weights) == ("log(wage)", "1234", "id,  year", "id", "pop")
    assert c.model.outcome == "y" and c.model.n == "400" and c.model.estimator == "TSLS"
    s = parse_text(STATA)[0]
    assert (s.term, s.b.text, s.model.outcome, s.model.n, s.model.cluster, s.model.fixed_effects) == ("x", ".3239594", "y", "12345", "id", "id year")
    assert s.model.weights == "aw=pop" and s.model.subset == "if year > 2000"


@pytest.mark.parametrize("split", [DEV, HELD], ids=["development", "held-out"])
def test_no_false_reproductions(split):
    """Release gate: not one incorrect "reproduced" on the deterministic suite, and every verdict as constructed."""
    wrong = []
    for c in cases(split):
        r = decide(normalise(c["claim"]), read_all(c["texts"]), c["texts"])
        if r["verdict"] not in c["expect"] or (r["verdict"] in REPRODUCED and not c["true_reproduction"]):
            wrong.append((c["id"], r["verdict"]))
    assert not wrong
