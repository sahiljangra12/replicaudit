import json

import pytest

from replicaudit import cli, review
from replicaudit.claims import normalise
from replicaudit.consistency import check


def _run(tmp_path):
    from replicaudit.pipeline import Audit
    from replicaudit.report import build_report
    p = tmp_path / "pkg"
    p.mkdir()
    (p / "main.py").write_text("import csv\nw=csv.writer(open('t.csv','w'))\nw.writerows([['term','estimate','std.error','outcome','nobs'],['x',0.0501,0.0119,'y',500],['z',0.2079,0.0120,'y',500]])\n")
    (tmp_path / "c.csv").write_text("id,description,b,se,n,main,outcome,variable\nA,Effect of x,.050,.012,500,yes,y,x\nB,Effect of schooling,.208,.012,500,,y,Schooling\n")
    d = tmp_path / "audits" / "doe-2020-test"
    a = Audit(None, p, d, claims=tmp_path / "c.csv")
    a.state["title"] = "Test"
    a.run()
    build_report(d)
    (d / "submission.json").write_text(json.dumps({"title": "Test", "authors": "Doe, J.", "journal_year": "J 2020", "doi": "10.1/x", "status": "unreviewed", "field": "Economics"}))
    return d


@pytest.fixture(scope="module")
def adir(tmp_path_factory):
    return _run(tmp_path_factory.mktemp("rev"))


def test_publication_needs_a_person(adir):
    v = {c["id"]: c["compare"]["verdict"] for c in json.loads((adir / "audit.json").read_text())["claims"]}
    assert v == {"A": "reproduced", "B": "numeric_only"}
    with pytest.raises(SystemExit, match="no reviewer decision"):
        cli.main(["publish", str(adir), "--reviewer", "R"])
    with pytest.raises(review.ReviewError, match="name"):
        review.decide(adir, "A", "confirm", "")
    with pytest.raises(review.ReviewError, match="reason"):
        review.decide(adir, "B", "change", "R", verdict="insufficient")
    with pytest.raises(review.ReviewError, match="candidate"):
        review.decide(adir, "B", "change", "R", "looks right", verdict="direction_differs", candidate=1)
    cli.main(["review", str(adir), "--claim", "A", "--decision", "confirm", "--reviewer", "R"])
    cli.main(["review", str(adir), "--claim", "B", "--decision", "change", "--candidate", "1", "--comment", "z is years of schooling, see main.py", "--reviewer", "R"])
    with pytest.raises(SystemExit, match="assessment"):
        cli.main(["publish", str(adir), "--reviewer", "R"])
    f = (adir / "review.md").read_text()
    (adir / "review.md").write_text(f.replace(cli.REVIEW_STUB, "Both estimates come from the authors' script."))
    cli.main(["publish", str(adir), "--reviewer", "R"])
    sub, r = json.loads((adir / "submission.json").read_text()), review.load(adir)
    assert sub["status"] == "published" and sub["version"] == 1 and r["history"][-1]["to"] == "published"
    b = next(c for c in json.loads((adir / "audit.json").read_text())["claims"] if c["id"] == "B")
    got = review.final(b, r)
    assert got["verdict"] == "reproduced" and got["automated_verdict"] == "numeric_only" and b["compare"]["verdict"] == "numeric_only"


def test_history_is_kept(adir):
    if json.loads((adir / "submission.json").read_text())["status"] != "published":
        pytest.skip("runs after the publication test")
    with pytest.raises(SystemExit, match="reason"):
        cli.main(["status", str(adir), "--set", "withdrawn", "--by", "R"])
    cli.main(["review", str(adir), "--claim", "A", "--decision", "unresolved", "--comment", "second look", "--reviewer", "S"])
    assert (adir / "versions" / "v1" / "audit.json").exists()
    assert len(review.load(adir)["claims"]["A"]) == 2
    cli.main(["status", str(adir), "--set", "withdrawn", "--by", "R", "--note", "wrong package"])
    assert json.loads((adir / "submission.json").read_text())["status"] == "withdrawn"


def _c(i, **k):
    return normalise({"id": i, "table": "1", "column": "1", **k})


def test_consistency_findings():
    kinds = lambda *cs: [(f["class"], tuple(f["claims"])) for f in check(list(cs))]
    assert kinds(_c("a", b="0.50", se="0.10", statistic="5.0", variable="x", n="100")) == []
    assert kinds(_c("a", b="0.50", se="0.10", statistic="4.0")) == [("confirmed", ("a",))]
    assert kinds(_c("a", b="0.50", ci_low="0.60", ci_high="0.90")) == [("confirmed", ("a",))]
    assert kinds(_c("a", b="0.50", ci_low="0.30", ci_high="0.90")) == [("potential", ("a",))]
    assert kinds(_c("a", b="1.50", ci_low="1.10", ci_high="2.05", coefficient_type="odds ratio")) == []
    assert kinds(_c("a", b="0.5", statistic="2.50", df="20", p="0.021")) == []
    assert kinds(_c("a", b="0.5", statistic="2.50", df="20", p="0.001")) == [("potential", ("a",))]
    assert kinds(_c("a", b="0.5", n="100", variable="x"), _c("b", b="0.6", n="120", variable="z")) == [("potential", ("a", "b"))]
    assert kinds(_c("a", b="0.5", variable="x"), _c("b", b="0.6", variable="x")) == [("ambiguity", ("a", "b"))]
    assert kinds(_c("a", b="0.5**", se="0.40", variable="x"), _c("b", b="0.5*", se="0.10", variable="z", stars="*")) == [("potential", ("a", "b"))]


def test_rounding_alone_never_raises_a_flag():
    import random
    r, cs = random.Random(5), []
    for i in range(400):
        b, se, d = r.uniform(-1, 1), r.uniform(.05, .5), r.choice([2, 3])
        cs.append(normalise({"id": str(i), "b": f"{b:.{d}f}", "se": f"{se:.{d}f}", "statistic": f"{b / se:.2f}", "ci_low": f"{b - 1.96 * se:.{d}f}", "ci_high": f"{b + 1.96 * se:.{d}f}"}))
    assert check(cs) == []
