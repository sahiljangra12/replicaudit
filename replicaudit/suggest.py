"""Suggestions for the authors and readers, derived from what the audit found.

Rule-based (no AI), so every suggestion can be traced to a specific finding. The reviewer can add their
own under a "## Suggestions" heading in review.md; those are listed after these.
"""
from __future__ import annotations

import re
from pathlib import Path


def auto_suggestions(audit: dict, submission: dict, rs: list[dict] | None = None) -> list[dict]:
    from .evidence import fmt, rows
    from .verdicts import UNRESOLVED
    out, rs = [], rows(audit) if rs is None else rs
    ac = audit.get("authors_code") or {}
    manifest = [m.get("path", "") for m in (submission.get("package") or {}).get("manifest", [])]
    lower = [p.lower() for p in manifest]

    def add(area, text, why):
        out.append({"area": area, "text": text, "why": why})

    # --- reproducibility of the package itself
    if ac.get("status") == "needs translation":
        add("Package", "Include the Stata log file (.log or .smcl) for every table and figure.",
            "Stata is licensed software, so readers without a licence can only check the numbers against saved logs.")
    if ac.get("status") == "ran with errors":
        bad = [r["script"] for r in ac.get("ran", []) if r.get("exit") != 0]
        add("Package", f"Fix or document the scripts that stopped with an error: {', '.join(bad)}.",
            "These scripts failed when run unchanged on a clean machine; see their messages on the audit page.")
    if ac.get("changed_files"):
        add("Package", "Replace hard-coded working directories (setwd, cd, os.chdir) with paths relative to the project folder.",
            f"Absolute paths had to be disabled in {', '.join(ac['changed_files'])} before the code would run.")
    scripts = ac.get("ran", [])
    if len(scripts) > 1 and not any(re.search(r"master|main|run_?all|make", s["script"], re.I) for s in scripts):
        add("Package", "Add one master script that runs every step in order.",
            "The run order had to be inferred from file names.")
    if manifest and not any(Path(p).name.startswith(("readme", "read_me", "read me")) for p in lower):
        add("Package", "Add a README listing the data sources, software and package versions, and which script produces which table.",
            "No README was found in the replication package.")
    if ac.get("language") == "R" and not any(p.endswith(("renv.lock", "description")) for p in lower):
        add("Package", "Record R package versions (for example with renv), so results don't change as packages update.",
            "No renv.lock or DESCRIPTION file was found.")
    if ac.get("language") == "Python" and not any(Path(p).name.startswith(("requirements", "environment", "pyproject")) for p in lower):
        add("Package", "Add a requirements.txt (or environment.yml) with pinned versions.",
            "Python dependencies had to be guessed from import statements.")

    # --- reported estimates
    ids = lambda sel: ", ".join(r["id"] for r in sel[:8]) + (" and others" if len(sel) > 8 else "")
    nf = [r for r in rs if r["verdict"] in UNRESOLVED or r["verdict"] in ("failed", "not_found")]
    if nf:
        add("Estimates", "Have the code write each published table to a file with the outcome, coefficient name and N (for example with esttab, modelsummary or etable).",
            f"These estimates could not be located in the code's output: {ids(nf)}.")
    vague = [r for r in rs if r["verdict"] in ("numeric_only", "ambiguous")]
    if vague:
        add("Estimates", "State in the README which model in the output belongs to which table and column.",
            f"The output did not show which model these estimates come from: {ids(vague)}.")
    for r in rs:
        v, got = r["verdict"], r["got"]
        if v in ("discrepancy", "partial", "model_differs", "close", "same_sign") and r["explanation"].get("differs", "x"):
            add("Estimates", f"Check estimate {r['id']} ({r['description']}): the paper reports {r['b']}, the code gives {fmt(got.get('b'), r['b'])}.", r["explanation"].get("differs") or "The difference is larger than rounding.")
        elif v in ("direction_differs", "different"):
            add("Estimates", f"Estimate {r['id']} has the opposite sign in the code's output ({fmt(got.get('b'), r['b'])}) to the paper ({r['b']}). This needs checking first.", "The coding of the variable or its reference category is a common cause.")
        elif v == "sample_differs":
            add("Estimates", f"Explain how the sample for {r['id']} is formed: the paper reports N = {r['n']}, the code uses {got.get('n')}.", "Dropped singletons and missing values are common causes.")
    for f in audit.get("consistency") or []:
        if f["class"] == "confirmed":
            add("Estimates", f"Check the printed numbers for {', '.join(f['claims'])}. {f['finding']}", f["evidence"])

    # --- sensitivity of the headline
    for r in rs:
        m = (r["claim"].get("robustness") or {}).get("summary") or {}
        if m.get("n") and m.get("n_same_sign", m["n"]) < m["n"]:
            add("Robustness", f"Discuss the specifications under which {r['id']} changes sign.", f"{m['n'] - m['n_same_sign']} of {m['n']} variants gave the opposite sign.")

    if rs and all(r["verdict"] == "reproduced" for r in rs) and ac.get("status") == "ran":
        add("Readers", "Every checked estimate was reproduced by running the authors' own code.", "This shows that the numbers follow from the data and code. It does not test whether the design supports the conclusion.")
    return out


def reviewer_suggestions(review_md: str) -> list[str]:
    """Bullet points under a '## Suggestions' heading in review.md."""
    m = re.search(r"^#+\s*Suggestions\s*$(.*?)(?=^#+\s|\Z)", review_md or "", re.M | re.S | re.I)
    if not m:
        return []
    return [re.sub(r"^\s*[-*]\s+", "", l).strip() for l in m.group(1).splitlines() if re.match(r"^\s*[-*]\s+", l)]


def strip_suggestions(review_md: str) -> str:
    return re.sub(r"^#+\s*Suggestions\s*$.*?(?=^#+\s|\Z)", "", review_md or "", flags=re.M | re.S | re.I).strip()
