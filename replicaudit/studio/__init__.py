"""The part of ReplicAudit that Data AI Studio uses, behind one versioned contract.

The studio does not hold a copy of the rules: it loads a bundle built from this repository (tools/build_studio_bundle.py)
and talks to `call(op, json)`. Everything here is ordinary Python without network access, a database or an AI model.
docs/STUDIO_CONTRACT.md describes the operations; tests/test_studio.py checks them.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path

from .. import __version__
from ..claims import FIELDS, normalise
from ..consistency import check as check_consistency
from ..evidence import LIMITS
from ..match import decide, rejudge, second_run, shipped
from ..methods import REGISTRY
from ..numeric import DIFFER, parse
from ..outputs import read_all
from ..verdicts import DISCREPANT, EXECUTION, METHODOLOGY_VERSION, UNRESOLVED, VERDICTS, label, meaning

CONTRACT = "1.0.0"            # major: breaking, minor: additions, patch: fixes
ROOT = Path("/job")

# What the studio shows for one result. The verdict behind it is always kept beside it.
STATUS = {
    "original": ("Reproduced using original code", "good"), "independent": ("Reproduced through independent implementation", "good"),
    "numeric": ("Numerically consistent, specification unverified", "mixed"), "number_differs": ("Numerical discrepancy", "bad"),
    "spec_differs": ("Specification discrepancy", "bad"), "insufficient": ("Insufficient evidence", "none"), "no_data": ("Data unavailable", "none"),
    "failed": ("Execution failed", "none"), "unsupported": ("Unsupported method", "none"), "human": ("Human review required", "mixed"), "not_assessed": ("Not assessed", "none"),
}
_MAP = {"numeric_only": "numeric", "ambiguous": "human", "discrepancy": "number_differs", "direction_differs": "number_differs", "model_differs": "spec_differs", "sample_differs": "spec_differs",
        "insufficient": "insufficient", "missing_data": "no_data", "missing_dependency": "failed", "execution_failed": "failed", "unsupported": "unsupported", "human_review": "human"}


def status_of(compare: dict | None) -> str:
    c = compare or {}
    v, ex = c.get("verdict"), c.get("execution")
    if v in ("reproduced", "reproduced_tolerance"):
        return "original" if ex in ("A", "B") else "human"
    if v == "reconstruction_only":
        return "independent"
    if v == "partial":
        n = c.get("numbers") or {}
        return "number_differs" if DIFFER in (n.get("se"), n.get("ci")) and ex in ("A", "B") else "human"      # a refit that differs proves nothing about the paper
    return _MAP.get(v, "not_assessed")


def _now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def _hash(x) -> str:
    return hashlib.sha256(json.dumps(x, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


CLAIM_KEYS = [f for f in FIELDS if f not in ("extraction_notes", "confirmed_by", "evidence", "bbox", "paper_id", "paper_version", "doi")]


def fingerprint(files: list[dict], claims: list[dict], settings: dict, environment: dict) -> dict:
    """Any change to a file, a reported number, a setting or a version gives another code, and the finding is out of date."""
    base = {"files": sorted((f["path"], f["sha256"]) for f in files), "settings": settings, "engine": __version__, "methodology": METHODOLOGY_VERSION, "contract": CONTRACT.split(".")[0],
            "environment": {k: environment.get(k) for k in ("python", "r", "packages", "stata_module")}}
    b = _hash(base)
    return {"inputs": b, "claims": {c["id"]: _hash([b, {k: c.get(k) for k in CLAIM_KEYS}, settings.get("specs", {}).get(c["id"])]) for c in claims}}


# ------------------------------------------------------------------ operations
def info(_):
    from .package import ABILITIES, CAPABILITIES
    from .offered import METHODS, VCOV, VCOV_NAME
    return {"contract": CONTRACT, "engine": __version__, "methodology": METHODOLOGY_VERSION, "status": {k: {"label": v[0], "tone": v[1]} for k, v in STATUS.items()},
            "verdicts": {k: v[1] for k, v in VERDICTS.items()}, "execution": EXECUTION, "limits": LIMITS, "abilities": list(ABILITIES),
            "capabilities": [{"kind": k, "extensions": list(e), "abilities": [a for a in ABILITIES if ab[a]], "note": n} for k, (e, ab, n) in CAPABILITIES.items()],
            "methods": [{k: m[k] for k in ("key", "name", "level", "limitations", "reference")} for m in REGISTRY],
            "refit": {k: {"name": v[0], "routes": v[1:], "vcov": {x: VCOV_NAME[x] for x in VCOV.get(k, ())}} for k, v in METHODS.items()}, "claim_fields": FIELDS}


def unpack(a):
    from .package import unpack as go
    p = Path(a["zip"])
    notes = go(p.read_bytes(), Path(a.get("root") or ROOT))
    p.unlink()
    return {"notes": notes}


def inventory(a):
    from .package import inventory as go
    return go(Path(a.get("root") or ROOT))


def tables_op(a):
    """Estimates in the tables of files that are not PDFs."""
    from .tables import read
    root, out, bad = Path(a.get("root") or ROOT), [], []
    for f in a["paths"]:
        try:
            out += read(f, (root / f).read_bytes())
        except Exception as e:
            bad.append([f, str(e)[:200]])
    return {"found": out, "unread": bad}


def claims(a):
    """Rows as found or typed -> full claims. Nothing is filled in: what is not known stays empty."""
    from ..claims import unknown
    seen, out = {}, []
    for r in a["rows"]:
        r = {**r}
        if "col" in r and "column" not in r:
            r["column"] = r.get("col") if r.get("heads", True) else None
        if "label" in r and not r.get("variable"):
            r["variable"], r["variable_from"] = r.get("label"), "row label"
        if isinstance(r.get("warnings"), list):
            r["extraction_notes"] = "; ".join(r["warnings"])
        c = normalise(r)
        c["id"] = "".join(ch if ch.isalnum() or ch in "_.-" else "_" for ch in c["id"])[:60] or "claim"
        seen[c["id"]] = seen.get(c["id"], 0) + 1
        c["id"] += f"_{seen[c['id']]}" if seen[c["id"]] > 1 else ""
        for k in ("where", "row", "header", "source"):
            if r.get(k) is not None:
                c[k] = r[k]
        if r.get("variable_from"):
            c["variable_from"] = r["variable_from"]
        c["readable"] = parse(c["b"]) is not None
        c["unknown"] = unknown(c)
        out.append(c)
    return {"claims": out}


def consistency(a):
    return {"findings": check_consistency(a["claims"]) + _derived(a["claims"])}


def _derived(cs):
    """Intervals and p-values against the estimate and its standard error, for the usual 95% interval only."""
    out = []
    for c in cs:
        b, se, lo, hi, p = (parse(c.get(k)) for k in ("b", "se", "ci_low", "ci_high", "p"))
        if c.get("coefficient_type") in ("odds_ratio", "hazard_ratio", "risk_ratio", "incidence_rate_ratio") or not se or se.value <= 0:
            continue
        lvl = parse(c.get("ci_level"))
        if lo and hi and (lvl is None or float(lvl.value) in (95.0, .95)):
            half = (float(hi.lo - lo.hi) / 2, float(hi.hi - lo.lo) / 2)
            m = half[0] / float(se.hi), half[1] / float(max(se.lo, se.ulp / 1000))
            if m[1] < 1.9 or m[0] > 2.8:
                out.append({"class": "potential", "class_label": "Potential discrepancy", "claims": [c["id"]], "finding": "The width of the interval does not fit the standard error for a 95% interval.",
                            "evidence": f"half-width / se is between {m[0]:.2f} and {m[1]:.2f}; a 95% interval gives about 1.96, or more with few observations"})
        if b and p and not c.get("df"):
            import math
            z = (0.0 if b.lo <= 0 <= b.hi else min(abs(float(b.lo)), abs(float(b.hi)))) / float(se.hi), max(abs(float(b.lo)), abs(float(b.hi))) / float(max(se.lo, se.ulp / 1000))
            low = math.erfc(z[1] / math.sqrt(2))        # the normal distribution gives the smallest p, so only this side can be judged without degrees of freedom
            top = float(p.value) if p.inequality in ("<", "<=") else float(p.hi)
            if p.inequality not in (">", ">=") and low > top * 1.0001:
                out.append({"class": "potential", "class_label": "Potential discrepancy", "claims": [c["id"]], "finding": "The p-value is smaller than the estimate and its standard error allow (two-sided test against zero).",
                            "evidence": f"the smallest possible p is {low:.3g}; reported {c['p']}"})
        # marks that say p < 0.05 or better beside an estimate that is clearly not
        stars = len((c.get("stars") or "").replace("+", "").replace("\u2020", ""))
        if b and stars >= 2 and z_high(b, se) < 1.2:
            out.append({"class": "potential", "class_label": "Potential discrepancy", "claims": [c["id"]], "finding": "The significance marks do not fit the estimate and its standard error.",
                        "evidence": f"|estimate/se| is at most {z_high(b, se):.2f}, beside {c['stars']}"})
    return out


def z_high(b, se):
    return max(abs(float(b.lo)), abs(float(b.hi))) / float(max(se.lo, se.ulp / 1000))


def python_stage(a):
    from .runner import run_python
    return run_python(a.get("root") or ROOT, a["scripts"], a.get("stop_at"))


def stata_stage(a):
    from .runner import run_stata
    return run_stata(a.get("root") or ROOT, a["scripts"], Path(a["module"]).read_text(encoding="utf-8"), a.get("stop_at"))


def prepare_r(a):
    from .runner import prepare_r as go
    return go(a.get("root") or ROOT, a["scripts"])


def collect_r(a):
    from .runner import collect_r as go
    return go(a["ran"], a.get("written") or {}, a.get("inputs_changed") or [])


def spec_of(a):
    """A specification to start from, read in the output. The person confirms it before anything is fitted."""
    from .refit import missing
    from .spec import from_model
    s = from_model(a["model"])
    return {"spec": s, "ask": ([s.pop("ask")] if s and s.get("ask") else []) + missing(s) if s else []}


def script(a):
    from .spec import python
    return {"code": python(a["spec"], a["data"])}


def judge(a):
    """The findings. stages: what each language produced. Authors' code first; commands run by another program and output
    that only came with the package are looked at only for what is still open, and can never give "reproduced"."""
    cs, st = [dict(c) for c in a["claims"]], a.get("stages") or []
    native = [s for s in st if s["execution"] in ("A", "B")]
    other = [s for s in st if s["execution"] == "G"]
    texts = {f: t for s in native for f, t in s["texts"].items()}
    run = next(({"status": s["run_status"], "reason": s["reason"]} for s in native if s.get("run_status")), None)
    ests = read_all(texts)
    none = a.get("no_run") or {"status": "insufficient", "reason": "No code was run."}
    for c in cs:
        for k in ("compare", "original_run"):
            c.pop(k, None)
        c["compare"] = {**decide(c, ests, texts, native[0]["execution"] if native else "B", run or (None if native else none)), "method": "authors_code" if native else None}
    again = {f: t for s in native for f, t in (s.get("again") or {}).items()}
    unseeded, moved = any((s.get("randomness") or {}).get("unseeded") for s in native), None
    if unseeded and again:
        moved = second_run(cs, {**{f: t for s in native if not s.get("again") for f, t in s["texts"].items()}, **again}, native[0]["execution"])
    elif unseeded:
        for c in cs:
            if c["compare"].get("explanation"):
                c["compare"]["explanation"]["uncertainty"].append("The code draws random numbers without a seed and was run only once.")
    if other:
        t2 = {f: t for s in other for f, t in s["texts"].items()}
        e2, r2 = read_all(t2), next(({"status": s["run_status"], "reason": s["reason"]} for s in other if s.get("run_status")), None)
        for c in cs:
            here = c["compare"]["verdict"]
            if here in DISCREPANT:
                r = decide(c, e2, t2, "G", r2)
                agree = any(x["model_verified"] and x["numbers"]["b"] == "agrees" and x["numbers"]["se"] in ("agrees", "not reported") for x in r["candidates"])
                if r["verdict"] == "reconstruction_only" or agree:      # another stage fits the model whose numbers the paper prints: no discrepancy
                    r["explanation"]["uncertainty"] += ["A Stata-compatible interpreter ran the commands, not Stata itself.", "Code in another language of the package fits a different model for the same variable: " + c["compare"]["explanation"]["observed"]]
                    c["original_run"], c["compare"] = c["compare"], {**r, "method": "stata_interpreter"}
            elif here in UNRESOLVED:
                r = decide(c, e2, t2, "G", r2)
                if not native or r["verdict"] not in UNRESOLVED:
                    r["explanation"]["uncertainty"].append("A Stata-compatible interpreter ran the commands, not Stata itself.")
                    c["original_run"], c["compare"] = c["compare"], {**r, "method": "stata_interpreter"}
    shipped(cs, a.get("shipped") or {})
    for c in cs:
        _unconfirmed(c)
    terms, outcomes = sorted({e.term for e in ests}), sorted({e.model.outcome for e in ests if e.model.outcome})
    if other:
        terms, outcomes = sorted({*terms, *(e.term for e in e2)}), sorted({*outcomes, *(e.model.outcome for e in e2 if e.model.outcome)})
    return {"claims": [_with_status(c) for c in cs], "read": {"files": len(texts), "coefficients": len(ests), "models": len({id(e.model) for e in ests})}, "names": {"terms": terms[:400], "outcomes": outcomes[:200]}, "moved": moved}


def _unconfirmed(c):
    """Numbers that text recognition read from a picture, and that nobody has compared with the paper, decide nothing."""
    if "text recognition" in (c.get("extraction_notes") or "") and not c.get("confirmed_by") and c["compare"]["verdict"] not in UNRESOLVED:
        c["compare"]["verdict_before_confirmation"], c["compare"]["verdict"] = c["compare"]["verdict"], "human_review"
        c["compare"]["explanation"]["action"] = "Compare the reported number with the page: text recognition read it from a picture."


def _with_status(c):
    from .report import results
    r = results({"claims": [c]})[0]
    c["calculated"] = {"b": r["tb"], "se": r["tse"]} if r["cb"] is not None else None
    k = status_of(c.get("compare"))
    c["status"], c["status_label"] = k, STATUS[k][0]
    return c


def _table(a):
    """The person's data, from the job folder. Read here, in the sandbox, with the same readers for every operation."""
    import pandas as pd
    p = Path(a.get("root") or ROOT) / a["data"]
    ext = p.suffix.lower()
    if ext == ".dta":
        d = pd.read_stata(p, convert_categoricals=False)
    elif ext in (".csv", ".tsv", ".txt"):
        d = pd.read_csv(p, sep="\t" if ext == ".tsv" else ",")
    elif ext == ".parquet":
        d = pd.read_parquet(p)
    else:
        raise ValueError(f"{ext} files are opened as a table of the project first.")
    d.columns = [str(c) for c in d.columns]
    return d


def columns(a):
    d = _table(a)
    return {"n": len(d), "columns": [{"name": c, "numeric": bool(d[c].dtype.kind in "biuf"), "unique": int(d[c].nunique()), "missing": int(d[c].isna().sum())} for c in d.columns]}


def refit_op(a):
    """Fit the described model again and compare. spec: the specification as the person confirmed it; it is never completed here."""
    from . import refit as rf
    c, spec = dict(a["claim"]), dict(a["spec"])
    ask = rf.missing(spec)
    if ask:
        return {"ask": ask}
    d = _table(a)
    try:
        r = rf.fit(d, spec)
    except rf.SpecError as e:
        return {"refused": str(e)}
    term = spec.get("term") or (rf._columns(d, rf.terms_of(spec["x"])[-1])[0][0] if spec["method"] in rf.MODELS else r["rows"][0]["term"])
    row = next((x for x in r["rows"] if x["term"] == term), None)
    if row is None:
        return {"refused": f"{term} is not one of the estimates of this model: {', '.join(x['term'] for x in r['rows'][:20])}."}
    out = {"fit": {k: v for k, v in r.items() if not k.startswith("_")}, "term": term, "tidy": rf.as_text(r), "diagnostics": rf.diagnostics(r)}
    did = spec["method"] == "ols" and ":" in term and a.get("design") == "did"
    out["assumptions"] = rf.CAUSAL["iv" if spec["method"] == "iv" else "did" if did else "ols"] if spec["method"] in rf.MODELS else []
    if c.get("b"):
        lined = {**c, "outcome": r["outcome"], "variable": term, "specification": None, "table": None, "model_id": None}     # the person tied this number to this model
        for f in ("fixed_effects", "cluster", "sample"):
            lined[f] = r.get(f) if lined.get(f) else None
        x = decide(lined, read_all({"independent_fit.csv": out["tidy"]}), {}, "H")
        x["explanation"]["uncertainty"] = [u for u in x["explanation"]["uncertainty"]] + ["The specification was entered or confirmed by a person; the authors' own code was not used."]
        num = x.get("numbers") or {}
        if spec["method"] in rf.MODELS and num.get("b") == "agrees" and num.get("se") == DIFFER:
            from ..numeric import AGREE, compare
            tab = rf.variance_table(d, spec)
            fits = [v["vcov"] for v in tab for q in v.get("rows", []) if q["term"] == term and compare(c.get("se"), q["se"]) == AGREE]
            x["variance"] = {"tried": [{**{k: v.get(k) for k in ("vcov", "clusters", "error")}, "se": next((q["se"] for q in v.get("rows", []) if q["term"] == term), None)} for v in tab], "fits": fits}
            x["explanation"]["differs"] = "The coefficient agrees; the standard error does not." + (f" The reported one is what these give: {'; '.join(fits)}." if fits else " None of the variance estimators that were tried gives it.")
            x["explanation"]["action"] = "Check which standard errors the paper says it uses."
        from .spec import python
        c["refit"] = {**x, "method": "independent_fit", "spec": spec, "data": a["data"], "code": python(spec, a["data"])}
        if not c.get("compare") or c["compare"]["verdict"] in UNRESOLVED:
            if c.get("compare"):
                c["original_run"] = c["compare"]
            c["compare"] = c["refit"]
        out["claim"] = _with_status(c)
    if a.get("robustness"):
        out["robustness"] = rf.robustness(d, spec, term)
    return out


def variance(a):
    from . import refit as rf
    try:
        return {"rows": rf.variance_table(_table(a), a["spec"])}
    except rf.SpecError as e:
        return {"refused": str(e)}


def choose(a):
    """A person says which candidate is the paper's model, or records a decision. The automated finding is kept."""
    c, who = dict(a["claim"]), a.get("reviewer") or "Not named"
    auto = c.get("automated") or c["compare"]
    r = {"reviewer": who, "identity_verified": False, "at": _now(), "decision": a["decision"], "comment": (a.get("comment") or "")[:2000]}
    if a["decision"] == "candidate":
        new = rejudge(c, auto["candidates"][a["candidate"]], auto["execution"])
        c["compare"] = {**auto, **new, "method": auto.get("method")}
        r["candidate"] = a["candidate"]
    elif a["decision"] == "undo":
        c["compare"], r = auto, None
        c.pop("automated", None)
        c.pop("review", None)
        return {"claim": _with_status(c)}
    elif a["decision"] not in ("agree", "disagree"):
        raise ValueError("unknown decision")
    c["automated"], c["review"] = auto, r
    return {"claim": _with_status(c)}


PLURAL = {"original": "reproduced using original code", "independent": "reproduced through independent implementation", "numeric": "numerically consistent, specification unverified",
          "number_differs": "with a numerical discrepancy", "spec_differs": "with a specification discrepancy", "insufficient": "with insufficient evidence", "no_data": "without the data they need",
          "failed": "where the code did not finish", "unsupported": "from an unsupported method", "human": "that need a person to decide", "not_assessed": "not assessed"}


def coverage(cs: list[dict]) -> dict:
    """Counts beside each other. They are not combined into a score."""
    n = {k: sum(c.get("status") == k for c in cs) for k in STATUS}
    done = n["original"] + n["independent"] + n["number_differs"] + n["spec_differs"]
    lines = [f"{len(cs)} reported {'estimate' if len(cs) == 1 else 'estimates'} identified"] + [f"{v} {PLURAL[k]}" for k, v in n.items() if v]
    whole = "Every listed estimate was reproduced with the authors' code. Estimates that are not on the list were not checked." if cs and n["original"] == len(cs) else \
        "This paper is not classed as reproduced: some listed results are open, differ, or were reached in another way." if cs else "No estimate has been listed."
    return {"counts": n, "total": len(cs), "decided": done, "lines": lines, "whole_paper": whole}


def activities(job: dict) -> list[dict]:
    """The nine kinds of work, each with a state of its own. One never stands in for another."""
    cs, st = job.get("claims") or [], job.get("stages") or []
    native, tr = [s for s in st if s["execution"] in ("A", "B")], [s for s in st if s["execution"] == "G"]
    conf, fits = sum(bool(c.get("confirmed_by")) for c in cs), [c for c in cs if c.get("refit")]
    ver = sum((c.get("compare") or {}).get("specification") in ("verified", "confirmed by reviewer") for c in cs)
    rob, rev = [c for c in cs if c.get("robustness")], [c for c in cs if c.get("review")]
    f = lambda key, name, state, note: {"key": key, "name": name, "state": state, "note": note}
    part = lambda k: "done" if cs and k == len(cs) else "partly" if k else "not run"
    ran = native and all(s.get("status") == "ran" for s in native)
    return [
        f("arithmetic", "Internal arithmetic consistency", "done" if job.get("consistency") is not None else "not run", f"{len(job.get('consistency') or [])} findings in the paper's own numbers" if job.get("consistency") is not None else ""),
        f("extraction", "Document extraction", part(conf), f"{conf} of {len(cs)} reported numbers confirmed by a person"),
        f("matching", "Reported-result matching", "done" if st and cs else "not run", f"{sum(bool((c.get('compare') or {}).get('candidates')) for c in cs)} of {len(cs)} with at least one candidate in the output" if st else ""),
        f("original", "Original-code computational reproduction", "done" if ran else "partly" if native else "not run", "; ".join(f"{s['language']}: {s.get('status')}" for s in native) or ("Only Stata commands were found, and there is no Stata here" if tr else "")),
        f("independent", "Independent implementation", part(len(fits) + (len(cs) - len(fits) if tr and not fits else 0)) if not tr else "partly" if any(s.get("run_status") for s in tr) else "done", f"{len(fits)} models fitted again from their description" + ("; Stata commands run by another interpreter" if tr else "")),
        f("specification", "Statistical specification review", part(ver), f"{ver} of {len(cs)} with the model identified"),
        f("robustness", "Robustness and sensitivity analysis", part(len(rob)), f"{len(rob)} estimates, with a list fixed beforehand" if rob else ""),
        f("design", "Research design assessment", "needs a person", "Assumptions are listed where they apply. Whether they hold is a judgement."),
        f("human", "Human review", part(len(rev)), f"{len(rev)} of {len(cs)} decided by a person; names are not verified" if rev else ""),
    ]


def evidence(job: dict, c: dict) -> dict:
    """Everything behind one finding: claim, table, data, change, model, result, verdict."""
    f = c.get("compare") or {}
    s, num = f.get("selected") or {}, f.get("numbers") or (f.get("selected") or {}).get("numbers") or {}
    files = {x["path"]: x for x in job.get("files") or []}
    plan, src = (job.get("plan") or {}).get("scripts") or {}, (s.get("file") or "")
    script = next((r for r in plan if src.startswith("".join(ch if ch.isalnum() or ch in "_.-" else "_" for ch in r))), None)
    stage = next((x for x in job.get("stages") or [] if any(r["script"] == script for r in x["ran"])), None) or next((x for x in job.get("stages") or [] if src and src.removeprefix("files/") in (x.get("outputs") or [])), None)
    spec, b = (f.get("spec") or {}), parse(c.get("b"))
    by_name = {p.rsplit("/", 1)[-1].lower(): p for p in files}
    data = [f["data"]] if f.get("data") else sorted({by_name[n] for r in ([script] if script else [r["script"] for r in (stage or {}).get("ran", [])]) if r in plan for n in plan[r]["reads"] if n in by_name})
    diff = num.get("diff_b")
    env = job.get("environment") or {}
    return {
        "audit_id": job.get("id"), "project_id": job.get("project"), "claim_id": c["id"], "claim": c.get("description"),
        "source_document": c.get("source"), "location": {k: c.get(k) for k in ("page", "table", "panel", "column", "row", "where", "bbox") if c.get(k) is not None}, "extraction": {"notes": c.get("extraction_notes"), "confirmed_by": c.get("confirmed_by")},
        "reported": {k: c.get(k) for k in ("b", "se", "ci_low", "ci_high", "n", "p", "stars") if c.get(k)}, "computed": {"b": num.get("computed_b"), "se": num.get("computed_se"), "n": s.get("n")},
        "absolute_difference": diff, "relative_difference": diff / float(b.value) if diff is not None and b and b.informative else None,
        "code": {"script": script, "sha256": files.get(script, {}).get("sha256"), "output": src or None, "line": s.get("line"), "printed": s.get("snippet"), "changes_to_code": (stage or {}).get("changes") or []},
        "execution": {"key": f.get("execution"), "text": EXECUTION.get(f.get("execution")), "method": f.get("method")},
        "model": {k: s.get(k) for k in ("outcome", "term", "estimator", "formula", "fixed_effects", "variance", "cluster", "weights") if s.get(k)} | ({"entered_by_person": spec} if spec else {}),
        "data": [{"path": p, "sha256": files.get(p, {}).get("sha256")} for p in data], "observations": s.get("n"), "exclusion_rule": s.get("subset") or spec.get("sample"),
        "software": {"language": (stage or {}).get("language") or ("Python" if spec else None), "runtime": env.get("python") if (stage or {}).get("language") != "R" else env.get("r"), "packages": (stage or {}).get("packages") or env.get("packages")},
        "random": (stage or {}).get("randomness"), "tolerance": c.get("tolerance") and f"{c['tolerance']}: {c.get('tolerance_reason')}" or "The rounding interval of the printed number. No other tolerance.",
        "at": job.get("finished") or job.get("started"), "verdict": {"key": f.get("verdict"), "label": label(f.get("verdict")), "meaning": meaning(f.get("verdict")), "status": c.get("status_label")}, "findings": {k: f.get(k) for k in ("numeric", "specification", "evidence")},
        "explanation": f.get("explanation"), "review": c.get("review"), "automated": (c.get("automated") or {}).get("verdict"), "fingerprint": ((job.get("fingerprint") or {}).get("claims") or {}).get(c["id"]),
        "limitations": LIMITS[:2] + ((f.get("explanation") or {}).get("uncertainty") or []),
    }


def summary(a):
    job = a["job"]
    return {"coverage": coverage(job.get("claims") or []), "activities": activities(job), "evidence": {c["id"]: evidence(job, c) for c in job.get("claims") or []}}


def report_op(a):
    from .report import render
    return render(a["job"], a["format"], a.get("options") or {})


def prints(a):
    return fingerprint(a["files"], a["claims"], a.get("settings") or {}, a.get("environment") or {})


OPS = {"info": info, "unpack": unpack, "inventory": inventory, "tables": tables_op, "claims": claims, "consistency": consistency, "run_python": python_stage, "run_stata": stata_stage, "prepare_r": prepare_r, "collect_r": collect_r, "judge": judge, "spec_of": spec_of, "script": script,
       "columns": columns, "refit": refit_op, "variance": variance, "choose": choose, "summary": summary, "report": report_op, "fingerprint": prints}


def _plain(x):
    """NaN and infinity have no place in JSON."""
    import math
    if isinstance(x, dict):
        return {str(k): _plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple, set)):
        return [_plain(v) for v in x]
    if isinstance(x, float):
        return x if math.isfinite(x) else None
    if x is None or isinstance(x, (str, int, bool)):
        return x
    return _plain(x.item()) if hasattr(x, "item") else str(x)


def call(op: str, arg: str) -> str:
    """The one entry point. Always returns JSON: {"ok": true, "contract", "r"} or {"ok": false, "error"}."""
    try:
        if op not in OPS:
            raise ValueError(f"unknown operation {op}")
        return json.dumps({"ok": True, "contract": CONTRACT, "r": _plain(OPS[op](json.loads(arg or "{}")))}, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"ok": False, "contract": CONTRACT, "error": str(e)[:500] or type(e).__name__, "kind": type(e).__name__}, ensure_ascii=False)
