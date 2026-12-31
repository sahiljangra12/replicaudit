"""The contract that Data AI Studio uses (replicaudit/studio). Numbers are held against other software, never against this code."""
import base64
import io
import json
import re
import subprocess
import sys
import textwrap
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from benchmarks.cases import NAMES, claim, data, printed
from replicaudit import studio as S
from replicaudit.outputs import read_all
from replicaudit.studio import package, refit, runner, tables


def r_output(seed, model):
    return printed(seed, model, "R")


def call(op, **a):
    r = json.loads(S.call(op, json.dumps(a, default=str)))
    assert r["ok"], r
    return r["r"]


@pytest.fixture
def root(tmp_path, monkeypatch):
    r = tmp_path / "job"
    r.mkdir()
    monkeypatch.setattr(S, "ROOT", r)
    return r


# ------------------------------------------------------------------ the independent implementation against other software
def one(spec, term, d=None, seed=1):
    r = refit.fit(data(seed) if d is None else d, spec)
    return next(x for x in r["rows"] if x["term"] == term), r


@pytest.mark.parametrize("seed", [1, 2, 3, 4, 11, 12, 13, 14])
def test_against_recorded_R(seed):
    """lm (also weighted, with a subset, a log, an interaction, group effects) and glm of real R 4, recorded in benchmarks/r_outputs."""
    y, y2, x, z, g, w, bn, ct = NAMES[seed]
    base = dict(method="ols", y=y, x=x, controls=z, vcov="conventional")
    for kind, spec in {"lm": base, "lm2": {**base, "y": y2}, "lmshort": {**base, "controls": "none"}, "wls": {**base, "weights": w}, "log": {**base, "y": f"log({y})"}, "sub": {**base, "sample": f"{g} <= 10"},
                       "fe": {**base, "fixed_effects": g}, "inter": {**base, "x": f"{x}*{z}"}, "logit": {**base, "method": "logit", "y": bn}, "poisson": {**base, "method": "poisson", "y": ct}}.items():
        e = next(e for e in read_all({"o.txt": r_output(seed, kind)}) if e.term.strip("`") == x)
        got, full = one(spec, x, seed=seed)
        slack = 2e-5 if kind in ("logit", "poisson") else 1e-9                      # R stops its iterations at 1e-8 of the deviance
        for mine, r in ((got["b"], e.b), (got["se"], e.se)):
            assert abs(mine - float(r)) <= float(r.ulp) / 2 + slack * abs(float(r)), (kind, mine, r.text)
        assert str(full["n"]) == e.model.n, kind


def test_fixed_effects_and_clusters_against_pyfixest():
    pf = pytest.importorskip("pyfixest")
    d = data(1).assign(yr=lambda t: t.index % 7)
    for fe, vc, spec in (("region", "hetero", dict(vcov="hc1")), ("region", {"CRV1": "yr"}, dict(vcov="cluster", cluster="yr")), ("region + yr", "iid", dict(vcov="conventional"))):
        m = pf.feols(f"wage ~ educ + tenure | {fe}", d, vcov=vc, weights="pweight", ssc=pf.ssc(k_adj=True, k_fixef="full", G_adj=True, G_df="min"))
        r, _ = one({**spec, "method": "ols", "y": "wage", "x": "educ", "controls": "tenure", "fixed_effects": fe, "weights": "pweight"}, "educ", d)
        assert r["b"] == pytest.approx(m.coef()["educ"], rel=1e-7)
        assert r["se"] == pytest.approx(m.se()["educ"], rel=1e-6), (fe, vc)


def test_instruments_against_linearmodels():
    iv = pytest.importorskip("linearmodels.iv")
    d = data(3).assign(one=1.0, inst2=lambda t: t["w"] ** 2)
    m = iv.IV2SLS(d["score"], d[["one", "age"]], d["tutoring"], d[["w", "inst2"]])
    n, k = len(d), 3
    for vc, kw, f in (("conventional", dict(cov_type="unadjusted", debiased=True), 1), ("hc0", dict(cov_type="robust"), 1), ("cluster", dict(cov_type="clustered", clusters=d["school"], debiased=True), None)):
        r, full = one(dict(method="iv", y="score", x="tutoring", controls="age", instruments="w + inst2", vcov=vc, cluster="school"), "tutoring", d)
        assert r["b"] == pytest.approx(m.fit(**kw).params["tutoring"], rel=1e-8)
        assert r["se"] == pytest.approx(m.fit(**kw).std_errors["tutoring"], rel=1e-6 if f else 2e-3), vc
    first = m.fit(cov_type="unadjusted", debiased=True).first_stage.diagnostics["f.stat"].iloc[0]
    assert full["first_stage_F"] == pytest.approx(first, rel=2e-2)


def test_robust_variances_against_a_direct_calculation():
    d = data(2)
    X = np.column_stack([np.ones(len(d)), d["rainfall"], d["slope"]])
    y = d["crop_yield"].to_numpy()
    A = np.linalg.inv(X.T @ X)
    e = y - X @ A @ X.T @ y
    h = np.diag(X @ A @ X.T)
    n, k = X.shape
    for vc, w in (("hc0", e**2), ("hc1", e**2 * n / (n - k)), ("hc2", e**2 / (1 - h)), ("hc3", e**2 / (1 - h) ** 2)):
        se = np.sqrt(np.diag(A @ X.T @ np.diag(w) @ X @ A))[1]
        assert one(dict(method="ols", y="crop_yield", x="rainfall", controls="slope", vcov=vc), "rainfall", d)[0]["se"] == pytest.approx(se, rel=1e-10)


def test_simple_statistics():
    d = pd.DataFrame({"a": [1.0, 2, 4, 8, None], "g": ["x", "x", "y", "y", "y"], "h": ["p", "q", "p", "q", "q"]})
    assert one(dict(method="mean", y="a"), "a", d)[0]["b"] == 3.75
    assert one(dict(method="median", y="a"), "a", d)[0]["b"] == 3
    assert one(dict(method="sd", y="a"), "a", d)[0]["b"] == pytest.approx(3.095695936834452)
    r = one(dict(method="ttest", y="a", x="g", equal_variances=True), "g", d)[0]
    assert (r["b"], r["df"]) == (4.5, 2) and r["stat"] == pytest.approx(4.5 / np.sqrt((0.5 + 8) / 2))


@pytest.mark.parametrize("change, says", [
    ({"vcov": None}, "Which standard errors"), ({"controls": None}, "Which controls"), ({"y": "wages"}, "not a column"), ({"method": "tobit"}, "not available"),
    ({"x": "log(educ)"}, "zero or negative"), ({"controls": "educ2"}, "same information"), ({"vcov": "cluster", "cluster": None}, "clustered by"), ({"sample": "__import__('os').system('x')"}, "sample rule"),
    ({"sample": "region > 500"}, "too few"), ({"controls": "g1", "fixed_effects": "region"}, "does not vary within")])
def test_a_gap_is_asked_about_and_never_filled(change, says):
    d = data(1).assign(educ2=lambda t: 2 * t["educ"], g1=lambda t: t["region"] % 3)
    with pytest.raises(refit.SpecError, match=re.escape(says)):
        refit.fit(d, {**dict(method="ols", y="wage", x="educ", controls="tenure", vcov="conventional"), **change})


def test_separation_is_refused():
    d = pd.DataFrame({"y": [0, 0, 0, 0, 1, 1, 1, 1], "x": [1.0, 2, 3, 4, 5, 6, 7, 8]})
    with pytest.raises(refit.SpecError, match="separation"):
        refit.fit(d, dict(method="logit", y="y", x="x", controls="none", vcov="conventional"))


def test_missing_values_never_satisfy_a_rule():
    d = pd.DataFrame({"v": [1.0, None, 3], "t": ["a", None, "b"]})
    assert refit.sample_mask(d, "v != 1").tolist() == [False, False, True]
    assert refit.sample_mask(d, 't != "a" | v <= 1').tolist() == [True, False, True]


def test_robustness_reports_every_variant():
    d = data(1)
    spec = dict(method="ols", y="wage", x="educ", controls="tenure", vcov="hc1")
    r = refit.robustness(d, spec, "educ")
    assert [v["name"] for v in r["variants"]] == r["plan"] and len(r["plan"]) == len(set(r["plan"])) > 6
    assert "p" in r["variants"][0] and "score" not in json.dumps(r).lower()


# ------------------------------------------------------------------ verdicts
def judge(claims, texts, execution="B", **k):
    return call("judge", claims=call("claims", rows=claims)["claims"], stages=[{"language": "R", "execution": execution, "texts": texts, "ran": [], **k}])["claims"]


def test_status_of_every_verdict():
    from replicaudit.verdicts import VERDICTS
    for v in VERDICTS:
        for ex in "ABCDEFGH":
            st = S.status_of({"verdict": v, "execution": ex, "numbers": {"se": "differs"}})
            assert st in S.STATUS
            assert st != "original" or (v in ("reproduced", "reproduced_tolerance") and ex in "AB")
    assert S.status_of(None) == "not_assessed"


def test_right_wrong_and_wrong_model():
    c = claim(1, "lm")
    t = {"o.txt": r_output(1, "lm")}
    good = {**c, "id": "good"}
    off = {**c, "id": "off", "b": f"{float(c['b']) + .02:.3f}"}
    other = {**c, "id": "other", "outcome": "hours"}
    got = {x["id"]: x for x in judge([good, off, other], {**t, "p.txt": r_output(1, "lm2")})}
    assert got["good"]["status"] == "original"
    assert got["off"]["status"] == "number_differs"
    assert got["other"]["status"] not in ("original", "independent")


def test_another_program_never_gives_original():
    c = claim(1, "lm")
    x = judge([c], {"o.txt": r_output(1, "lm")}, "G")[0]
    assert x["status"] == "independent" and x["compare"]["execution"] == "G" and "not by Stata" in S.EXECUTION["G"]
    bad = judge([{**c, "b": "0.999"}], {"o.txt": r_output(1, "lm")}, "G")[0]
    assert bad["status"] in ("human", "insufficient")


def test_numbers_from_a_picture_need_a_person():
    c = {**claim(1, "lm"), "extraction_notes": "text recognition read this from a picture"}
    t = {"o.txt": r_output(1, "lm")}
    assert judge([c], t)[0]["status"] == "human"
    assert judge([{**c, "confirmed_by": "Reader"}], t)[0]["status"] == "original"


def test_no_digits_are_added():
    x = judge([claim(1, "lm")], {"o.txt": r_output(1, "lm")})[0]
    e = next(e for e in read_all({"o.txt": r_output(1, "lm")}) if e.term == "educ")
    assert x["calculated"] == {"b": e.b.text, "se": e.se.text}


def test_no_code_and_failed_code():
    c = claim(1, "lm")
    assert call("judge", claims=[c], stages=[])["claims"][0]["status"] == "insufficient"
    assert judge([c], {}, run_status="missing_data", reason="d.csv is missing")[0]["status"] == "no_data"
    assert judge([c], {}, run_status="execution_failed", reason="error")[0]["status"] == "failed"


def test_unseeded_code_that_moves_goes_to_a_person():
    c, t = claim(1, "lm"), r_output(1, "lm")
    b = next(e for e in read_all({"o.txt": t}) if e.term == "educ").b.text
    again = {"o.txt": t.replace(b, b[:-1] + ("1" if b[-1] != "1" else "2"))}
    x = judge([c], {"o.txt": t}, randomness={"unseeded": True}, again=again)[0]
    assert x["status"] == "human" and x["compare"]["verdict_before_replay"] == "reproduced"


def test_refit_never_accuses(root):
    data(1).to_csv(root / "d.csv", index=False)
    c = call("claims", rows=[{**claim(1, "lm"), "b": "0.999"}])["claims"][0]
    r = call("refit", claim=c, data="d.csv", spec=dict(method="ols", y="wage", x="educ", controls="tenure", vcov="conventional"))
    assert r["claim"]["status"] == "human" and "reconstruction" in r["claim"]["compare"]["explanation"]["differs"]


def test_refit_names_the_standard_error_that_was_used(root):
    d = data(1)
    d.to_csv(root / "d.csv", index=False)
    x, _ = one(dict(method="ols", y="wage", x="educ", controls="tenure", vcov="cluster", cluster="region"), "educ")
    c = call("claims", rows=[{"id": "a", "b": f"{x['b']:.4f}", "se": f"{x['se']:.4f}", "n": len(d), "variable": "educ", "outcome": "wage"}])["claims"][0]
    r = call("refit", claim=c, data="d.csv", spec=dict(method="ols", y="wage", x="educ", controls="tenure", vcov="conventional"))["claim"]
    assert r["compare"]["variance"]["fits"] == ["Clustered by region"] and r["status"] == "human"


def test_choosing_a_candidate_keeps_the_automated_finding():
    c = claim(1, "lm")
    x = judge([{**c, "variable": None, "outcome": None}], {"o.txt": r_output(1, "lm")})[0]
    assert x["status"] != "original"
    y = call("choose", claim=x, decision="candidate", candidate=0, reviewer="R")["claim"]
    assert y["status"] == "original" and y["automated"]["verdict"] == x["compare"]["verdict"] and y["review"]["identity_verified"] is False
    assert call("choose", claim=y, decision="undo")["claim"]["status"] == x["status"]


def test_a_paper_with_open_results_is_not_reproduced():
    cs = [{"status": "original"}] * 30 + [{"status": "insufficient"}]
    assert "not classed as reproduced" in S.coverage(cs)["whole_paper"]
    assert "not checked" in S.coverage([{"status": "original"}])["whole_paper"]


def test_a_change_makes_only_the_affected_findings_stale():
    f, cs = [{"path": "d.csv", "sha256": "1"}], [{"id": "a", "b": "1"}, {"id": "b", "b": "2"}]
    p = S.fingerprint(f, cs, {}, {})
    q = S.fingerprint(f, [{"id": "a", "b": "1"}, {"id": "b", "b": "3"}], {}, {})
    assert p["claims"]["a"] == q["claims"]["a"] and p["claims"]["b"] != q["claims"]["b"]
    assert S.fingerprint([{"path": "d.csv", "sha256": "2"}], cs, {}, {})["claims"]["a"] != p["claims"]["a"]
    assert S.fingerprint(f, cs, {}, {"packages": {"pandas": "9"}})["inputs"] != p["inputs"]


# ------------------------------------------------------------------ the paper against itself
@pytest.mark.parametrize("c, n", [
    (dict(b="0.50", se="0.10", ci_low="0.30", ci_high="0.70"), 0), (dict(b="0.50", se="0.10", ci_low="0.40", ci_high="0.60"), 1), (dict(b="0.50", se="0.10", p="0.0001"), 0), (dict(b="0.10", se="0.10", p="0.001"), 1),
    (dict(b="0.10", se="0.10", p="< 0.001"), 1), (dict(b="0.50", se="0.10", p="< 0.001"), 0), (dict(b="0.05", se="0.10", stars="***"), 1), (dict(b="0.30", se="0.10", stars="***"), 0), (dict(b="0.0", se="0.0"), 0)])
def test_consistency(c, n):
    assert len(S._derived([{"id": "x", **c}])) == n


# ------------------------------------------------------------------ tables
WANT = [("Education", 1, "0.521", "0.042", "1204", "***"), ("Education", 2, "-0.498", "0.051", "987", "**"), ("Tenure", 2, "0.100", "0.020", "987", "")]
HTML = """<p>Table 3. Earnings</p><table><tr><th></th><th colspan=2>Dep. var</th></tr><tr><td></td><td>(1)</td><td>(2)</td></tr><tr><td>Education</td><td>0.521***</td><td>\u22120.498**</td></tr>
<tr><td></td><td>(0.042)</td><td>(0.051)</td></tr><tr><td>Tenure</td><td></td><td>0.100</td></tr><tr><td></td><td></td><td>(0.020)</td></tr><tr><td>Observations</td><td>1,204</td><td>987</td></tr><tr><td>R2</td><td>0.31</td><td>0.28</td></tr></table>"""
TEX = r"""\begin{table}\caption{Table 3: Earnings}\begin{tabular}{lcc}\toprule & (1) & (2) \\ \midrule Education & 0.521\sym{***} & $-$0.498$^{**}$ \\ & (0.042) & (0.051) \\ Tenure & & 0.100 \\ & & (0.020) \\ \midrule Observations & 1,204 & 987 \\ \(R^2\) & 0.31 & 0.28 \\ \bottomrule\end{tabular}\end{table}"""
MD = "Table 3. Earnings\n\n| | (1) | (2) |\n|---|---|---|\n| Education | 0.521*** | -0.498** |\n| | (0.042) | (0.051) |\n| Tenure | | 0.100 |\n| | | (0.020) |\n| Observations | 1,204 | 987 |\n"


def flat(found):
    return [(x["label"], x["col"], x["b"], x["se"], x["n"], x["stars"]) for x in found]


@pytest.mark.parametrize("name, text", [("a.html", HTML), ("a.tex", TEX), ("a.md", MD)])
def test_tables(name, text):
    got = tables.read(name, text.encode())
    assert flat(got) == WANT and {x["table"] for x in got} == {"3"}


def test_word_table():
    docx = pytest.importorskip("docx")
    d = docx.Document()
    d.add_paragraph("Table 3. Earnings")
    rows = [r.strip("|").split("|") for r in MD.splitlines() if r.startswith("|") and "---" not in r]
    t = d.add_table(len(rows), 3)
    for i, r in enumerate(rows):
        for j, c in enumerate(r):
            t.cell(i, j).text = c.strip()
    b = io.BytesIO()
    d.save(b)
    assert flat(tables.read("a.docx", b.getvalue())) == WANT


def test_table_layouts():
    f = tables.from_grid([["", "(1)", "(2)"], ["Dep. var.: wage", "", ""], ["x", "0.52*** (0.04)", "0.31 [0.10, 0.52]"], ["N", "10", "20"]])
    assert [(x["b"], x["se"], x["ci_low"], x["n"], x["outcome"]) for x in f] == [("0.52", "0.04", "", "10", "wage"), ("0.31", "", "0.10", "20", "wage")]
    assert tables.from_grid([["Mean", "3.2", "4.1"], ["SD", "1.0", "1.1"]]) == []            # no uncertainty beside it: not an estimate
    p = tables.from_grid([["", "(1)"], ["Panel A", ""], ["x", "0.5"], ["", "(0.1)"], ["N", "50"], ["Panel B", ""], ["x", "0.7"], ["", "(0.2)"], ["N", "60"]])
    assert [(x["panel"], x["n"]) for x in p] == [("A", "50"), ("B", "60")]


def test_hostile_word_file():
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("word/document.xml", '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><x>&a;</x>')
    with pytest.raises(ValueError):
        tables.read("a.docx", b.getvalue())


# ------------------------------------------------------------------ packages
def zipped(files):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for k, v in files.items():
            z.writestr(k, v)
    return b.getvalue()


def test_unpack(tmp_path):
    package.unpack(zipped({"pkg/a.py": "1", "pkg/d/x.csv": "a\n1", "__MACOSX/pkg/._a.py": ""}), tmp_path / "o")
    assert sorted(p.relative_to(tmp_path / "o").as_posix() for p in (tmp_path / "o").rglob("*") if p.is_file()) == ["a.py", "d/x.csv"]
    for bad in ({"../x.py": "1"}, {"/etc/x": "1"}, {"C:\\x.py": "1"}, {"a.bin": b"\0" * 30_000_000}):
        with pytest.raises(ValueError):
            package.unpack(zipped(bad), tmp_path / "bad")
    assert not (tmp_path / "x.py").exists()


def test_plan_follows_the_files(tmp_path):
    for n, t in {"z_clean.R": 'd <- read.csv("raw.csv"); write.csv(d, "clean.csv")', "a_model.py": 'import pandas as pd, helper\npd.read_csv("clean.csv").to_csv("est.csv")', "helper.py": "x = 1", "b_table.do": 'import delimited "est.csv", clear\nmerge 1:1 id using "gone.dta"', "raw.csv": "a\n1", "x.sas": ""}.items():
        (tmp_path / n).write_text(t)
    p = package.plan(tmp_path)
    assert [(s["language"], s["scripts"]) for s in p["stages"]] == [("R", ["z_clean.R"]), ("Python", ["a_model.py"]), ("Stata", ["b_table.do"])]
    assert p["files_not_found"] == ["gone.dta"] and p["not_run"] == ["x.sas"] and p["run_by_others"] == ["helper.py"] and p["packages"]["Python"] == ["pandas"]


def test_opening_is_not_running():
    for k, (_, a, _) in package.CAPABILITIES.items():
        assert not a["native"] or k in ("Python script", "Jupyter notebook", "R script", "R Markdown")
    assert package.CAPABILITIES["Stata do-file"][1]["translated"] and not package.CAPABILITIES["Stata do-file"][1]["native"]


# ------------------------------------------------------------------ the runner (in a process of its own: it changes the interpreter)
def run_scripts(tmp_path, files, scripts):
    r = tmp_path / "pkg"
    r.mkdir()
    for n, t in files.items():
        (r / n).write_text(t)
    code = f"import json,sys; sys.path.insert(0,{str(Path(__file__).parent.parent)!r}); from replicaudit.studio.runner import run_python; x=run_python({str(r)!r},{scripts!r}); print('\\n@@'+json.dumps(x))"
    return json.loads(subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120).stdout.split("\n@@")[1])


def test_runner(tmp_path):
    nb = json.dumps({"cells": [{"cell_type": "code", "source": ["%matplotlib inline\n", "x = 2\n", "x + 40"]}, {"cell_type": "markdown", "source": ["no"]}]})
    x = run_scripts(tmp_path, {"a.py": "import mod, os\nos.chdir('/Users/me')\nprint('one', mod.v)\nopen('out.txt','w').write('t')\nopen('in.csv','a').write('9')", "mod.py": "v = 7", "b.py": "raise ValueError('no')", "c.py": "import nothere",
                               "d.py": "open('gone.csv')", "e.ipynb": nb, "in.csv": "1"}, ["a.py", "b.py", "c.py", "d.py", "e.ipynb"])
    assert x["texts"]["a.py.stdout.txt"] == "one 7\n" and x["texts"]["e.ipynb.stdout.txt"] == "42\n"
    assert [r["exit"] for r in x["ran"]] == [0, 1, 1, 1, 0] and x["run_status"] == "execution_failed" and x["execution"] == "B"
    assert x["changes"][0]["file"] == "a.py" and x["inputs_changed"] == ["in.csv"] and x["outputs"] == ["in.csv", "out.txt"]
    assert "ValueError: no" in x["texts"]["b.py.stderr.txt"] and "runner.py" not in x["texts"]["b.py.stderr.txt"]


def test_runner_output_limit(tmp_path):
    x = run_scripts(tmp_path, {"a.py": "for i in range(60): print('x' * 100000)"}, ["a.py"])
    assert len(x["texts"]["a.py.stdout.txt"]) < runner.MAX_OUT + 200 and "not kept" in x["texts"]["a.py.stdout.txt"]


def test_delimit():
    assert runner._delimit("#delimit ;\nreg y x\n  z ;\nsum y ;\n#delimit cr\nlist").split("\n") == ["reg y x z", "sum y", "list"]


# ------------------------------------------------------------------ from output to a specification and to code
@pytest.mark.parametrize("kind", ["lm", "wls", "sub", "fe", "inter", "logit", "poisson"])
def test_a_model_that_was_read_can_be_fitted_again(kind):
    from replicaudit.studio.spec import from_model
    e = next(e for e in read_all({"o.txt": r_output(1, kind)}) if e.term == "educ")
    s = from_model(e.as_dict())
    assert not refit.missing(s), s
    got, full = one(s, "educ")
    assert abs(got["b"] - float(e.b)) <= float(e.b.ulp) / 2 + 1e-9 and str(full["n"]) == e.model.n


def test_a_formula_that_is_not_understood_gives_nothing():
    from replicaudit.studio.spec import from_model
    for f in ("y ~ poly(x, 2)", "y ~ x + I(x^2)", "y ~ x - 1"):
        assert from_model({"reader": "R", "estimator": "lm", "formula": f, "outcome": "y", "term": "x"}) is None
    s = from_model({"reader": "Stata", "estimator": "reg", "formula": "wage educ i.region if region<9 [aw=pweight], r", "term": "educ", "variance": "robust"})
    assert (s["controls"], s["sample"], s["weights"], s["vcov"]) == ("C(region)", "region<9", "pweight", "hc1")


@pytest.mark.parametrize("spec", [dict(method="ols", controls="tenure", vcov="cluster", cluster="region", fixed_effects="region", weights="pweight", sample="region < 15"), dict(method="ols", controls="log(jobs1) + C(region)", vcov="hc3"),
                                  dict(method="logit", y="employed", controls="none", vcov="conventional")])
def test_the_script_gives_the_same_numbers(spec, tmp_path):
    d = data(1).assign(jobs1=lambda t: t["jobs"] + 1)
    d.to_csv(tmp_path / "d.csv", index=False)
    spec = {"y": "wage", "x": "educ", **spec}
    got = one(spec, "educ", d)[0]
    r = subprocess.run([sys.executable, "-c", call("script", spec=spec, data="d.csv")["code"]], capture_output=True, text=True, cwd=tmp_path)
    e = next(e for e in read_all({"o.txt": r.stdout}) if e.term == "educ")
    assert abs(got["b"] - float(e.b)) <= float(e.b.ulp) / 2 + 1e-9
    if spec["vcov"] != "cluster":           # with fixed effects inside the clusters the packages count degrees of freedom differently
        assert abs(got["se"] - float(e.se)) <= float(e.se.ulp) / 2 + 1e-9


def test_preparing_r_leaves_the_supplied_files_alone(root):
    (root / "a.R").write_text('setwd("/Users/x")\nprint(1)')
    for _ in range(2):          # the second run has to find, and record, the same line
        x = call("prepare_r", scripts=["a.R"])
        assert len(x["changes"]) == 1 and x["scripts"]["a.R"]["code"].startswith("invisible(NULL)")
    assert (root / "a.R").read_text().startswith("setwd")


def test_r_markdown_and_collecting():
    t = "---\ntitle: x\n---\ntext\n```{r setup, include=FALSE}\na <- 1\n```\n```{r, eval=FALSE}\nstop()\n```\n```{python}\nno\n```\n```{r}\na\n```\n"
    assert re.findall(r"^\w.*$", runner.r_code(t), re.M) == ["a <- 1", "a"]
    x = call("collect_r", ran=[{"script": "a.R", "out": "1", "err": "Error in library(fixest) : there is no package called \u2018fixest\u2019", "exit": 1, "seconds": 1}], written={"t.csv": "x"})
    assert x["run_status"] == "missing_dependency" and "fixest" in x["reason"] and x["texts"]["files/t.csv"] == "x"


# ------------------------------------------------------------------ reports
def job(root):
    data(1).to_csv(root / "secret.csv", index=False)
    (root / "a.py").write_text("print(1)")
    inv = call("inventory")
    cs = judge([{**claim(1, "lm"), "id": "a", "description": "<script>x</script> & 5% _y"}, {**claim(1, "lm"), "id": "b", "b": "0.999"}], {"o.txt": r_output(1, "lm"), "files/rows.csv": "name,v\nAda,1\n"})
    st = [{"language": "R", "execution": "B", "texts": {"o.txt": r_output(1, "lm"), "files/rows.csv": "name,v\nAda,1\n"}, "ran": [{"script": "a.py", "exit": 0, "seconds": 1}], "status": "ran"}]
    return dict(id="A1", project="P", title="T & <b> 100%", claims=cs, stages=st, files=inv["files"], plan=inv["plan"], consistency=[], state="done", environment={"python": "3"})


def test_reports(root):
    j = job(root)
    h = call("report", job=j, format="html")["text"]
    assert "<script>" not in h and "Numerical discrepancy" in h and "not classed as reproduced" in h
    for word in ("Executive summary", "Research question", "Data provenance", "Package inventory", "Methods and specifications", "Reproduction coverage", "Reported and calculated results", "Discrepancies", "Statistical diagnostics",
                 "Robustness checks", "Unresolved questions", "Limitations", "Execution environment", "Evidence references", "Reviewer status", "Reproduction instructions"):
        assert word in h
    assert call("report", job=j, format="csv")["text"].count("\n") == 3
    x = json.loads(call("report", job=j, format="json")["text"])
    assert {"manifest", "coverage", "evidence"} <= set(x) and x["evidence"][0]["code"]["line"]
    names = zipfile.ZipFile(io.BytesIO(base64.b64decode(call("report", job=j, format="docx")["base64"]))).namelist()
    assert "word/document.xml" in names
    assert re.search(r"T \\& \\textless", call("report", job=j, format="tex")["text"])


def test_package_leaves_the_data_out_unless_asked(root):
    j = job(root)
    z = lambda **o: zipfile.ZipFile(io.BytesIO(base64.b64decode(call("report", job=j, format="zip", options={"root": str(root), **o})["base64"])))
    a, b = z(), z(include_data=True)
    assert "package/a.py" in a.namelist() and not [n for n in a.namelist() if "secret" in n or "rows.csv" in n]
    assert "secret.csv" in a.read("README.txt").decode() and "package/secret.csv" in b.namelist()


def test_no_forbidden_words(root):
    text = call("report", job=job(root), format="html")["text"].lower()
    assert "fraud" not in text and "accuracy score" not in text and re.search(r"no finding in it is evidence of misconduct", text)


# ------------------------------------------------------------------ the contract and the bundle
def test_contract():
    i = call("info")
    assert i["contract"] == S.CONTRACT and set(i["status"]) == set(S.STATUS) and len(S.STATUS) == 11
    assert json.loads(S.call("nope", "{}"))["ok"] is False and json.loads(S.call("judge", "{"))["ok"] is False
    assert call("fingerprint", files=[], claims=[])["inputs"]


def test_bundle_is_complete(tmp_path):
    """The zip imports by itself, without the rest of this repository."""
    subprocess.run([sys.executable, "tools/build_studio_bundle.py", str(tmp_path / "b")], check=True, cwd=Path(__file__).parent.parent)
    code = textwrap.dedent(f"""
        import sys, json
        sys.path[:] = [{str(tmp_path / 'b/engine.zip')!r}] + [p for p in sys.path if 'replicaudit' not in p and p]
        import replicaudit, replicaudit.studio as s
        assert 'engine.zip' in s.__file__
        import replicaudit.studio.package, replicaudit.studio.report, replicaudit.studio.refit, replicaudit.studio.runner, replicaudit.studio.tables
        print(json.loads(s.call('info', '{{}}'))['ok'])""")
    assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=tmp_path).stdout.strip() == "True"
    assert subprocess.run([sys.executable, "tools/build_studio_bundle.py", "--check", str(tmp_path / "b")], cwd=Path(__file__).parent.parent).returncode == 0


def test_real_paper_benchmark_scorer():
    from benchmarks.real.__main__ import problems, score
    c = lambda i, ref, res: {"id": i, "reported": "1", "reference": ref, "result": res}
    p = {"id": "x", "source": "s", "licence": "CC0", "sha256": "0", "split": "held_out", "languages": ["R"], "methods": ["ols"], "readers": ["a", "b"],
         "claims": [c("1", "original", "original"), c("2", "number_differs", "original"), c("3", "original", None)]}
    d = {"target": 50, "packages": [p]}
    s = score(d)
    assert not problems(d) and s["pending"]
    assert s["false_reproduction"]["count"] == 1 and s["false_reproduction"]["of"] == 1
    assert s["missed_reproduction"]["count"] == 1 and s["missed_reproduction"]["of"] == 2      # one that was not run is not left out
    assert problems({"target": 50, "packages": [{**p, "readers": ["a", "a"]}]})


def test_file_names_as_real_packages_write_them(tmp_path):
    """Seen in published packages: patterns, pieces of names, options and prose must not be reported as missing files."""
    from replicaudit.studio.package import plan
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg/__init__.py").write_text("")
    (tmp_path / "setup.py").write_text("from setuptools import setup\nsetup(name='x')\n")
    (tmp_path / "run.py").write_text("import glob, pandas as pd\nglob.glob('*.json')\nn = 'a' + '_full.json'\nopen(f'{n}.csv')\npd.read_csv('real_gap.csv')\npat = '\\\\d'\n")
    (tmp_path / "a.do").write_text("""/* use itself as control */
use $D/first.dta , clear
use id wage using "second.dta", clear
use third if year > 2000, clear
use "$D/$name.dta", clear
merge 1:1 id
merge m:1 firm using firms, keep(match) nogen // B1
append using "more.dta"
import excel using "sheet.xlsx", firstrow clear
import delimited fourth.csv, clear
save out, replace
""")
    p = plan(tmp_path)
    assert p["files_not_found"] == sorted(["$D/first.dta", "firms.dta", "fourth.csv", "more.dta", "real_gap.csv", "second.dta", "sheet.xlsx", "third.dta"])
    assert [x for s in p["stages"] for x in s["scripts"]] in (["a.do", "run.py"], ["run.py", "a.do"])
    assert set(p["run_by_others"]) == {"pkg/__init__.py", "setup.py"}
    assert any("put together while the code runs" in n for n in p["notes"])
    assert p["scripts"]["a.do"]["writes"] == ["out.dta"]
