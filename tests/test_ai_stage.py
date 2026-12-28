"""The setup code, prompts and error messages of the AI stage, with scripted answers instead of a model."""
import re

import pytest

from benchmarks import ai_stage
from replicaudit import prompts
from replicaudit.backends import Backend
from replicaudit.compare import outcome_as_control
from replicaudit.inspect_pkg import created_variables, relevant_code
from replicaudit.pipeline import parse_variants, short_error

FE = 'import pyfixest as pf\nm = pf.feols("crop ~ policy + rain | county + year", data=df, vcov={"CRV1": "county"})\nreport(m, "policy")'
MERGE = 'd = df.dropna(subset=["school"])\nm = smf.ols("wage ~ exporter + school + age", d).fit(cov_type="cluster", cov_kwds={"groups": d["firm"]})\nreport(m, "exporter")'
# reads a package file from the wrong folder, as the free model did on the live site
PREP = 'd = pd.read_csv(os.path.join(os.environ["WORK_DIR"], "people.csv")).merge(read("firms.csv"), on="firm")\nsave(d)'


class Scripted(Backend):
    model = "scripted"
    variant = None

    def __init__(self, good, first=None):
        self.good, self.first, self.seen = good, first, []

    def complete(self, key, system, user):
        self.seen.append((key, user))
        if key.startswith("prep"):
            return f"```python\n{PREP}\n```"
        if key.startswith("robust"):
            return f"```python\n# name: same model\n# why: a check\n# changes_estimand: false\n{self.variant or self.good}\n```\n```python\n# name: other coefficient\n{self.good}\nreport(m, 'rain')\n```\ntext\n```python\n# name: broken\nreport(m, 'x')\n```"
        return f"```python\n{self.first if self.first and key.endswith('attempt1') else self.good}\n```"


def case(name):
    return next(c for c in ai_stage.cases() if c[1] == name)


def test_one_file_package_needs_no_model_for_the_data_step():
    b = Scripted(FE, "m = smf.ols('nope ~ 1', df).fit()\nreport(m, 'x')")
    b.variant = FE.replace("policy + rain", "policy")
    r = ai_stage.run(case("stata fixed effects"), b, 2, 300, True)
    assert not [k for k, _ in b.seen if k.startswith("prep")]
    assert r["agrees"] and not r["false_agreement"] and r["attempts"] == 2
    assert (r["variants_ran"], r["variants_failed"]) == (1, 2)
    retry = next(u for k, u in b.seen if k == "rebuild/right/attempt2")
    assert "name 'nope' is not defined" in retry and "site-packages" not in retry
    said = " ".join(u for _, u in b.seen)
    for v in r["truth"][:2]:  # the model never sees a reported number
        assert f"{v:.3f}" not in said and f"{v:.2f}" not in said


def test_files_are_found_in_either_folder():
    r = ai_stage.run(case("stata merge"), Scripted(MERGE), 1, 300, False)
    assert r["prep"] and r["agrees"] and not r["false_agreement"]


def test_report_names_the_coefficients_it_has():
    r = ai_stage.run(case("stata merge"), Scripted(MERGE.replace('"exporter")', '"export")')), 1, 300, False)
    assert not r["script_ran"] and "Intercept, exporter, school, age" in r["errors"][-1]


def test_variants_in_json_still_work():
    assert parse_variants('```json\n[{"name": "a", "code": "x"}]\n```') == [{"name": "a", "code": "x"}]
    with pytest.raises(ValueError):
        parse_variants("I cannot do that")


def test_code_is_chosen_for_the_claim():
    text = "===== big.do =====\n" + "gen q = 1\n" * 300 + "\n\n===== main.do =====\nreg wage union\n\n===== README.md =====\nwage union"
    out = relevant_code(text, [{"variable": "union", "outcome": "wage"}], 600)
    assert out.startswith("===== main.do =====") and "[cut here" in out and len(out) < 700
    assert relevant_code(text, [], 10**6) == text


def test_error_is_short():
    t = 'script failed:\nTraceback (most recent call last):\n  File "/tmp/a/scripts/x.py", line 7, in <module>\n    m = f(d)\n  File "/lib/pandas/a.py", line 1, in g\n    raise K\nKeyError: \'wage\''
    assert short_error(t) == "At the line: m = f(d)\nKeyError: 'wage'"
    assert short_error("timed out after 5s") == "timed out after 5s"


def test_setup_code_is_in_the_prompts_promise():
    for name in ("read", "save", "report"):
        assert re.search(rf"^def {name}\(", prompts.PRELUDE, re.M)


def test_variables_the_authors_create_are_listed():
    code = 'gen lwage = ln(wage)\nbysort firm: egen double m_w = mean(wage)\nd$big <- d$n > 5\nd["late"] = d.year >= 3\nd <- mutate(d, z = x + 1)\ngen age = 3\nreg lwage age if x == 3'
    assert [n for n, _ in created_variables(code, ["age", "wage"])] == ["lwage", "m_w", "big", "late", "z"]
    b = Scripted('df["lwage"] = np.log(df["wage"])\nd = df.dropna(subset=["school"])\nm = smf.ols("log(wage) ~ school + union + age", d).fit(cov_type="HC1")\nreport(m, "school")')
    r = ai_stage.run(case("stata robust"), b, 1, 300, False)
    assert r["agrees"] and "- lwage   made by:  gen lwage = ln(wage)" in b.seen[0][1]


def test_outcome_cannot_be_its_own_control():
    assert outcome_as_control('smf.ols("crop ~ policy + log(crop)", d)')
    assert outcome_as_control("pf.feols('log(wage) ~ union + wage | firm', d)")
    assert not outcome_as_control('smf.ols("log(wage) ~ union + wage_cap", d)')


def test_a_model_is_not_a_dataset():
    b = Scripted(MERGE)
    b.complete = lambda k, s, u: "```python\nsave(smf.ols('wage ~ age', read('people.csv')).fit())\n```"
    r = ai_stage.run(case("stata merge"), b, 1, 300, False)
    assert not r["prep"] and "needs the DataFrame" in r["errors"][0]


def test_repeated_variants_do_not_count():
    r = ai_stage.run(case("stata fixed effects"), Scripted(FE), 1, 300, True)
    assert r["agrees"] and (r["variants_ran"], r["variants_failed"]) == (0, 3)


def test_no_variants_of_a_script_that_misses_the_paper():
    r = ai_stage.run(case("stata fixed effects"), Scripted(FE.replace("policy + rain", "policy")), 1, 300, True)
    assert not r["agrees"] and r["script_ran"] and r["variants_error"].startswith("not run")


SPEC = {"r lm": 'fit("log(wage) ~ union + school + age", df)', "stata robust": 'fit("log(wage) ~ school + union + age", df, se="robust")',
        "stata fixed effects": 'fit("crop ~ policy + rain", df, fe=["county", "year"], se="cluster:county")',
        "stata merge": 'fit("wage ~ exporter + school + age", df, se="cluster:firm")', "r glm": 'fit("quit ~ union + age", df, kind="logit")'}


@pytest.mark.parametrize("name", SPEC)
def test_fit_equals_the_direct_calls(name):
    """The helper against statsmodels and pyfixest called directly (those are checked against R in test_reference.py)."""
    c = case(name)
    ns = {}
    import os
    os.environ.setdefault("PACKAGE_DIR", "/tmp"), os.environ.setdefault("WORK_DIR", "/tmp")
    exec(prompts.PRELUDE, ns)
    files = [v for k, v in c[2].items() if not isinstance(v, str)]
    ns["df"] = files[0] if len(files) == 1 else files[0].merge(files[1], on="firm")
    m, t = eval(SPEC[name], ns), c[4]
    get = lambda x: (x.params[c[5]], x.bse[c[5]], x.nobs) if hasattr(x, "params") else (x.coef()[c[5]], x.se()[c[5]], x._N)
    assert get(m) == pytest.approx(get(t), rel=1e-9)
    with pytest.raises(KeyError):
        ns["fit"]("wage ~ age", files[0], se="cluster:nope")


def test_retry_names_the_line_that_creates_a_missing_variable():
    good = 'df["lwage"] = np.log(df["wage"])\nm = fit("lwage ~ school + union + age", df, se="robust")\nreport(m, "school")'
    b = Scripted(good, 'm = fit("lwage ~ school + union + age", df, se="robust")\nreport(m, "school")')
    r = ai_stage.run(case("stata robust"), b, 2, 300, False)
    retry = next(u for k, u in b.seen if k == "rebuild/right/attempt2")
    assert r["agrees"] and "df has no column named lwage" in retry and retry.count("made by:  gen lwage = ln(wage)") == 2


def test_variants_in_one_block():
    a = "```python\n# name: a\nm = 1\nreport(m, 'x')\n# name: b\n# changes_estimand: true\nm = 2\nreport(m, 'x')\n```"
    assert [(v["name"], v["changes_estimand"]) for v in parse_variants(a)] == [("a", False), ("b", True)]
