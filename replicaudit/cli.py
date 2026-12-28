"""Command line:  python -m replicaudit run|batch|report|review|publish|status|reaudit|verify|bundle|methods|site ..."""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

from . import provenance
from .backends import make_backend
from .pipeline import Audit
from .report import build_report
from .verdicts import METHODOLOGY_VERSION


def _common(p):
    p.add_argument("--backend", default="auto", choices=["auto", "anthropic", "openai", "replay", "none"],
                   help="auto: Claude if ANTHROPIC_API_KEY is set, else a local Ollama model if running, else no AI")
    p.add_argument("--model", help="model name (anthropic default: claude-sonnet-5-5)")
    p.add_argument("--base-url", help="for --backend openai, e.g. http://localhost:11434/v1 (Ollama)")
    p.add_argument("--fixtures", help="for --backend replay: folder of saved answers (a run's llm_log/)")
    p.add_argument("--max-attempts", type=int, default=4)
    p.add_argument("--robustness", default="main", choices=["main", "all", "none"])
    p.add_argument("--n-robust", type=int, default=8)
    p.add_argument("--timeout", type=int, default=900, help="seconds per script")


def _review(a, review):
    from .verdicts import label
    d = Path(a.audit_dir)
    if a.cmd == "review":
        if a.claim:
            if not a.decision:
                raise review.ReviewError("--decision is required")
            review.snapshot(d)
            e = review.decide(d, a.claim, a.decision, a.reviewer, a.comment, a.verdict, a.candidate)
            print(f"{a.claim}: {e['decision']}" + (f", {label(e['verdict'])}" if e.get("verdict") else ""))
            return
        r = review.load(d)
        for c in json.loads((d / "audit.json").read_text()).get("claims", []):
            f = review.final(c, r)
            print(f"{c['id']:<14}{label(f.get('verdict')):<34}{'reviewed' if f['reviewed'] else 'OPEN'}")
            for i, k in enumerate(f.get("candidates") or [], 1):
                print(f"    {i}. {k['term']} = {k['b']} (se {k['se']}), outcome {k['outcome']}, N {k['n']}; {k['file']}:{k['line']}")
        return
    if a.cmd == "status":
        review.snapshot(d)
        print(f"{d.name} is now {review.set_status(d, a.to, a.by, a.note, a.replaced_by)['status']}.")
        return
    rv = d / "review.md"
    if review.missing(d):
        raise review.ReviewError("these claims have no reviewer decision yet: " + ", ".join(review.missing(d)) + ". Use the review command.")
    if not rv.exists():
        import time
        rv.write_text(f"---\nreviewer: {a.reviewer}\ndate: {time.strftime('%Y-%m-%d')}\n---\n{REVIEW_STUB}\n\n## Suggestions\n")
    if REVIEW_STUB in rv.read_text():
        raise review.ReviewError(f"write the assessment in {rv} first, then publish again")
    review.snapshot(d)
    s = review.set_status(d, "published", a.reviewer, a.note)
    print(f"{d.name} marked as published (version {s['version']}). Commit and push; the website and PDF report rebuild automatically.")


REVIEW_STUB = "Write your assessment here in plain language."


def _reaudit(a):
    """A new audit folder with the same claims. The earlier audit, its verdicts and its methodology stay untouched."""
    old = Path(a.audit_dir)
    sub = json.loads((old / "submission.json").read_text())
    new = old.parent / f"{old.name}-v{METHODOLOGY_VERSION.split('.')[0]}"
    if new.exists():
        raise SystemExit(f"{new} already exists")
    claims = next((old / f for f in ("claims_submitted.csv", "claims_extracted.json") if (old / f).exists()), None)
    if claims is None:
        raise SystemExit("the earlier audit has no saved list of claims")
    new.mkdir()
    (new / claims.name).write_bytes(claims.read_bytes())
    sub.update(slug=new.name, status="unreviewed", reaudit_of=old.name, methodology_version=METHODOLOGY_VERSION)
    for k in ("published", "error", "version"):
        sub.pop(k, None)
    (new / "submission.json").write_text(json.dumps(sub, indent=2, ensure_ascii=False))
    audit = Audit(make_backend(a.backend, a.model, a.fixtures, a.base_url), a.package, new, claims=new / claims.name,
                  max_attempts=a.max_attempts, robustness=a.robustness, n_robust=a.n_robust, timeout=a.timeout)
    audit.state["title"] = sub.get("title")
    audit.run()
    build_report(new)
    provenance.write(new, audit.state, sub)
    print(new)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="replicaudit", description="Automated replication audits of empirical papers.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="audit one paper")
    r.add_argument("--package", required=True, help="folder with the authors' data and code")
    r.add_argument("--paper", help="paper PDF/TeX/text (used to extract claims if --claims is not given)")
    r.add_argument("--claims", help="CSV/JSON of claims: id,description,b,se,n,main")
    r.add_argument("--out", required=True)
    r.add_argument("--title")
    r.add_argument("--note", help="note printed at the top of the report")
    _common(r)

    b = sub.add_parser("batch", help="audit many papers listed in a CSV (columns: name,package,paper,claims)")
    b.add_argument("list_csv")
    b.add_argument("--out", required=True)
    _common(b)

    rp = sub.add_parser("report", help="rebuild report.html for a run folder")
    rp.add_argument("run_dir")

    it = sub.add_parser("intake", help="run an audit from a submission form (GitHub issue body)")
    it.add_argument("--issue-body", help="file holding the issue body (markdown)")
    it.add_argument("--issue", type=int)
    it.add_argument("--issue-url")
    it.add_argument("--audits", default="audits")
    it.add_argument("--materials", help="two-step mode: folder for downloaded materials")
    it.add_argument("--step", choices=["all", "fetch", "audit"], default="all",
                    help="fetch: download only (may use private-upload credentials); audit: run on downloaded materials")
    _common(it)

    rv = sub.add_parser("review", help="record a reviewer's decision for one claim, or list what is open")
    rv.add_argument("audit_dir")
    rv.add_argument("--claim", help="claim ID; leave out to list all claims")
    rv.add_argument("--decision", choices=["confirm", "change", "unresolved"])
    rv.add_argument("--verdict", help="new verdict (with --decision change)")
    rv.add_argument("--candidate", type=int, help="number of the candidate that is the paper's model (with --decision change)")
    rv.add_argument("--comment", default="")
    rv.add_argument("--reviewer")

    ss = sub.add_parser("status", help="withdraw a published audit, or mark it as superseded")
    ss.add_argument("audit_dir")
    ss.add_argument("--set", required=True, choices=["unreviewed", "withdrawn", "superseded"], dest="to")
    ss.add_argument("--by", required=True)
    ss.add_argument("--note", default="")
    ss.add_argument("--replaced-by")

    ra = sub.add_parser("reaudit", help="audit again with the current engine; the old audit is kept as it is")
    ra.add_argument("audit_dir")
    ra.add_argument("--package", required=True)
    _common(ra)

    vf = sub.add_parser("verify", help="check the saved outputs of an audit against its manifest")
    vf.add_argument("audit_dir")
    bd = sub.add_parser("bundle", help="zip everything public about one audit")
    bd.add_argument("audit_dir")
    bd.add_argument("--out")
    cl = sub.add_parser("clean", help="remove everything from an audit folder that must not be published")
    cl.add_argument("audit_dir")
    sub.add_parser("methods", help="print the registry of supported methods")

    pb = sub.add_parser("publish", help="publish an audit once every claim has a reviewer's decision (writes review.md if missing)")
    pb.add_argument("audit_dir")
    pb.add_argument("--reviewer", required=True)
    pb.add_argument("--note", default="")

    rp2 = sub.add_parser("report-pdf", help="typeset the LaTeX/PDF report for one audit")
    rp2.add_argument("audit_dir")
    rp2.add_argument("--out", help="build folder (default: <audit_dir>/_report)")

    st = sub.add_parser("site", help="build the static website from audits/")
    st.add_argument("--audits", default="audits")
    st.add_argument("--out", default="_site")
    st.add_argument("--include-drafts", action="store_true")

    a = ap.parse_args(argv)
    if a.cmd == "report":
        print(build_report(a.run_dir))
        return
    if a.cmd == "site":
        from .site import build_site
        print(build_site(a.audits, a.out, a.include_drafts))
        return
    if a.cmd == "report-pdf":
        from .latex import build_tex, compile_pdf
        t = build_tex(Path(a.audit_dir), Path(a.out or Path(a.audit_dir) / "_report"))
        pdf = compile_pdf(t)
        print(pdf or f"LaTeX source written to {t}; no TeX engine found or compilation failed")
        return
    if a.cmd == "methods":
        from .methods import markdown
        print(markdown())
        return
    if a.cmd == "clean":
        from . import privacy
        d = Path(a.audit_dir)
        sub = json.loads((d / "submission.json").read_text())
        gone = privacy.prepare_for_publication(d, privacy.is_private(sub))
        if (d / "audit.json").exists() and (gone or not (d / "manifest.json").exists()):
            provenance.write(d, json.loads((d / "audit.json").read_text()), sub)
        print(f"removed {len(gone)} files")
        return
    if a.cmd == "verify":
        from .provenance import verify
        bad = verify(a.audit_dir)
        print("\n".join(bad) or "All checksums match.")
        raise SystemExit(1 if bad else 0)
    if a.cmd == "bundle":
        from .provenance import bundle
        print(bundle(Path(a.audit_dir), Path(a.out or f"{Path(a.audit_dir).name}.zip")))
        return
    if a.cmd in ("review", "status", "publish"):
        from . import review
        try:
            _review(a, review)
        except review.ReviewError as e:
            raise SystemExit(f"Not done: {e}")
        return
    if a.cmd == "reaudit":
        _reaudit(a)
        return

    opts = dict(max_attempts=a.max_attempts, robustness=a.robustness, n_robust=a.n_robust, timeout=a.timeout)

    if a.cmd == "intake" and a.step == "fetch":
        from .intake import fetch_materials
        adir = fetch_materials(Path(a.issue_body).read_text(encoding="utf-8"), Path(a.audits), Path(a.materials),
                               a.issue, a.issue_url)
        print(f"AUDIT_DIR={adir}")
        return

    backend = make_backend(a.backend, a.model, a.fixtures, a.base_url)
    print(f"model backend: {backend.name if backend else 'none (authors code and PDF tables only)'}")

    if a.cmd == "intake":
        from .intake import audit_materials, run_intake
        if a.step == "audit":
            adir = audit_materials(Path(a.materials), backend, **opts)
        else:
            adir = run_intake(Path(a.issue_body).read_text(encoding="utf-8"), Path(a.audits), backend,
                              a.issue, a.issue_url, **opts)
        print(f"AUDIT_DIR={adir}")
        return

    if a.cmd == "run":
        pdfs = [a.paper] if a.paper and a.paper.lower().endswith(".pdf") else []
        audit = Audit(backend, a.package, a.out, paper=a.paper, claims=a.claims, pdfs=pdfs, **opts)
        audit.state["title"] = a.title
        audit.state["note"] = a.note
        audit.run()
        report = build_report(a.out)
        provenance.write(Path(a.out), audit.state)
        print("report:", report)
        return

    # batch
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    summary = []
    with open(a.list_csv, newline="", encoding="utf-8") as fh:
        papers = list(csv.DictReader(fh))
    for row in papers:
        name = row["name"]
        run_dir = out / name
        if a.backend == "replay":
            backend = make_backend("replay", fixtures=str(Path(a.fixtures) / name))
        try:
            audit = Audit(backend, row["package"], run_dir, paper=row.get("paper") or None,
                          claims=row.get("claims") or None, **opts)
            audit.state["title"] = name
            st = audit.run()
            build_report(run_dir)
            verdicts = [(c.get("compare") or {}).get("verdict", "failed") for c in st["claims"]]
            summary.append({"paper": name, "claims": len(verdicts), **{v: verdicts.count(v) for v in sorted(set(verdicts))}})
        except Exception as e:  # one broken paper must not stop the batch
            summary.append({"paper": name, "claims": 0, "error": str(e)[:300]})
        with open(out / "batch_summary.json", "w") as fh:
            json.dump(summary, fh, indent=2)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
