from replicaudit.compare import robustness_summary, script_problem, target_literals
from replicaudit.sandbox import extract_code


def test_hardcode_guard():
    lits = target_literals("-.042")
    assert "-0.042" in lits and "-.042" in lits
    assert target_literals("0.1") == []  # too short to police


def test_extract_code():
    assert extract_code("text\n```python\nprint(1)\n```\nnotes").strip() == "print(1)"
    assert extract_code("no code here") is None


def test_robustness_summary_has_no_pass_mark():
    s = robustness_summary(-1.0, [{"b": -1, "p": 0.01}, {"b": 0.5, "p": 0.3, "changes_estimand": True}, {"b": -2}, {"error": "x"}])
    assert (s["n"], s["n_failed"], s["n_same_sign"], s["n_with_p"], s["n_p_below_05"], s["n_comparable"]) == (3, 1, 2, 2, 1, 2)
    assert "fragile" not in s


def test_scripts_may_not_contain_or_read_the_answer():
    assert script_problem("b = -0.042", "-.042")
    assert script_problem("t = open('results/table1.log').read()", "-.042")
    assert script_problem("d = pd.read_csv('d.csv')", "-.042") is None


def test_issue_form_parsing():
    from replicaudit.intake import claims_from_csv_text, first_link, parse_issue_form, slugify
    body = ("### Paper title\n\nA study of wetlands\n\n### Authors\n\nRivera, A.; Okafor, B.\n\n"
            "### Journal and year\n\nScience 2026\n\n### Paper DOI\n\n10.1/abc\n\n"
            "### Replication package\n\nsee [pkg.zip](https://github.com/user-attachments/files/1/pkg.zip)\n\n"
            "### Supplementary materials\n\n_No response_\n")
    s = parse_issue_form(body)
    assert s["title"] == "A study of wetlands" and s["supplement"] is None
    assert first_link(s["package"]) == "https://github.com/user-attachments/files/1/pkg.zip"
    assert first_link("10.7910/DVN/ABC") == "10.7910/DVN/ABC"
    assert slugify(s) == "rivera-2026-study-wetlands"


def test_claims_csv(tmp_path):
    from replicaudit.claims import load_claims
    from replicaudit.intake import claims_from_csv_text
    p = claims_from_csv_text("```csv\nT1,\"x\",-.01,.002,10,true\n```", tmp_path / "c.csv")
    c = load_claims(p)
    assert c[0]["b"] == "-.01" and c[0]["main"] is True


def test_all_links():
    from replicaudit.intake import all_links
    txt = ("https://a.org/s1.pdf\n📎 Attach s2.pdf here\n[s2.pdf](https://github.com/user-attachments/files/9/s2.pdf)\n"
           "10.5281/zenodo.123\nhttps://a.org/s1.pdf")
    assert all_links(txt) == ["https://a.org/s1.pdf", "https://github.com/user-attachments/files/9/s2.pdf", "10.5281/zenodo.123"]


def test_detect_language_and_order(tmp_path):
    from replicaudit.runcode import detect, r_packages
    (tmp_path / "code").mkdir()
    (tmp_path / "code" / "02_models.R").write_text("library(fixest)\nx <- dplyr::filter(d)\n")
    (tmp_path / "code" / "01_clean.R").write_text("require('data.table')\n")
    (tmp_path / "plot.py").write_text("import numpy")
    d = detect(tmp_path)
    assert d["language"] == "R" and [p.name for p in d["scripts"]] == ["01_clean.R", "02_models.R"]
    assert r_packages(d["scripts"], tmp_path) == ["data.table", "dplyr", "fixest"]


def test_upload_reference_links():
    from replicaudit.intake import all_links, first_link
    assert first_link("upload://0123456789abcdef/paper.pdf") == "upload://0123456789abcdef/paper.pdf"
    assert all_links("upload://0123456789abcdef/S1.csv\nhttps://j.org/sm.pdf") == ["upload://0123456789abcdef/S1.csv", "https://j.org/sm.pdf"]


def test_check_material():
    from replicaudit.intake import check_material
    assert check_material([], True, False)[0]
    assert "No data or analysis code" in check_material(["README.md", "paper.pdf"], True, False)[0][0]
    assert "no data files" in check_material(["main.do"], True, False)[0][0]
    p, notes = check_material(["data/d.csv"], True, False)
    assert not p and notes
    assert not check_material(["d.dta", "main.R"], False, True)[0]
    assert "nothing to compare" in check_material(["d.dta", "main.R"], False, False)[0][0]


def test_authors_code_time_limit(tmp_path):
    from replicaudit.runcode import run_package
    pkg = tmp_path / "pkg"; pkg.mkdir()
    (pkg / "a_slow.py").write_text("import time; time.sleep(30)")
    (pkg / "b_next.py").write_text("print('hi')")
    res = run_package(pkg, tmp_path / "out", timeout=12)
    assert res.get("time_limit_reached")
    assert any(r["exit"] in ("timeout", "skipped (time limit)") for r in res["ran"])


def test_github_clone_command_with_branch(monkeypatch, tmp_path):
    import subprocess
    from replicaudit import fetch
    seen = {}

    def fake_run(cmd, **kw):
        if cmd[:2] == ["git", "clone"]:
            seen["cmd"] = cmd
            (tmp_path / "package" / "_gh" / "sub" / ".keep").parent.mkdir(parents=True)
            (tmp_path / "package" / "_gh" / ".git").mkdir()
            (tmp_path / "package" / "_gh" / "sub" / "a.R").write_text("1")
        return subprocess.CompletedProcess(cmd, 0, "abc", "")
    monkeypatch.setattr(fetch.subprocess, "run", fake_run)
    fetch.fetch_package("https://github.com/o/r/tree/dev/sub", tmp_path / "package")
    assert seen["cmd"][:6] == ["git", "clone", "--branch", "dev", "--depth", "1"]
    assert (tmp_path / "package" / "a.R").exists()


def test_planned_features_are_off(monkeypatch):
    from replicaudit.features import FLAGS, allowed, enabled
    assert not any(enabled(f) for f in FLAGS)
    monkeypatch.setenv("REPLICAUDIT_FEATURE_BILLING", "1")
    monkeypatch.setenv("REPLICAUDIT_FEATURE_PRIVATE_REVIEW", "1")
    assert not enabled("billing") and not enabled("private_review")
    assert allowed("reviewer", "decide_claim") and not allowed("researcher", "publish") and not allowed("nobody", "publish")


def test_scripts_carry_a_mark_of_their_content(tmp_path):
    import re
    from replicaudit.site import build_site
    out = build_site("audits", tmp_path / "s", pdf=False)
    for page in out.rglob("*.html"):
        if page.name != "report.html":
            found = re.findall(r'(?:src|href)="(?:\.\./)*(?:style\.css|site\.js|submit\.js|estimates\.js|status\.js)([^"]*)"', page.read_text())
            assert found and all(re.fullmatch(r"\?v=[0-9a-f]{10}", x) for x in found), page


def test_promised_packages_are_installed():
    """The prompt tells the model what it can import; a missing one makes every script fail."""
    import importlib.util
    import re
    from replicaudit.prompts import SYSTEM
    names = re.search(r"\(([^)]*) are installed\)", SYSTEM).group(1)
    for n in re.split(r",\s*", names):
        assert importlib.util.find_spec(n), n


def test_damaged_archive_is_named(tmp_path, monkeypatch):
    import json
    from replicaudit import fetch, intake
    monkeypatch.setattr(fetch, "delete_uploads", lambda r: 0)

    def damaged(ref, dest):
        p = dest / "data.zip"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"PK not a zip")
        return p
    monkeypatch.setattr(fetch, "fetch_upload", damaged)
    body = "### Paper title\n\nT\n\n### Paper DOI\n\n10.5555/x\n\n### Replication package\n\nupload://0123456789abcdef/data.zip\n"
    d = intake.fetch_materials(body, tmp_path / "a", tmp_path / "m")
    assert "data.zip could not be opened" in json.loads((d / "submission.json").read_text())["error"]
