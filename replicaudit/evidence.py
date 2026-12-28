"""One view of the findings, shared by the website, the PDF report and the exports, so they can never disagree."""
from __future__ import annotations

import csv
import io
from pathlib import Path

from .numeric import parse
from .review import final
from .verdicts import EXECUTION, label, meaning, tally, tone

METHOD = {"authors_code": "Authors' own code", "ai_rebuild": "AI reconstruction", "shipped_output": "Output supplied by the authors"}
CHECK = {"agrees": "agrees", "differs": "differs", "undetermined": "cannot be decided", "not reported": "not reported in the paper"}


def is_legacy(audit: dict) -> bool:
    return not audit.get("methodology_version")


def fmt(x, like=None) -> str:
    """Four decimals, or two more than the paper prints, never a rounded-to-zero value."""
    if x is None:
        return "\u2014"
    p = parse(like) if like is not None else None
    d = max(4, -p.ulp.adjusted() + 2) if p else 4
    if x and abs(x) < 10 ** -d:
        return f"{x:.3g}"
    return f"{x:,.{min(d, 10)}f}"


def count(n) -> str:
    """A sample size with thousands separators, or a dash."""
    p = parse(n)
    return "\u2014" if p is None else f"{int(p.value):,}" if p.value == p.value.to_integral_value() else str(n)


def rows(audit: dict, review: dict | None = None) -> list[dict]:
    out = []
    for c in audit.get("claims", []):
        f = final(c, review or {})
        v = f.get("verdict") or "pending"
        sel, num = f.get("selected") or {}, f.get("numbers") or (f.get("selected") or {}).get("numbers") or {}
        if f.get("selected") and (f.get("reviewed") or {}).get("finding"):
            got = {"b": num.get("computed_b"), "se": num.get("computed_se"), "n": sel.get("n")}
        else:
            got = c.get("rebuilt") or {}
        b, se = parse(c.get("b")), parse(c.get("se"))
        diff = got["b"] - float(b) if got.get("b") is not None and b else None
        out.append({"id": c["id"], "description": c.get("description") or "", "main": bool(c.get("main")), "claim": c, "finding": f,
                    "b": c.get("b"), "se": c.get("se"), "n": c.get("n"), "stars": c.get("stars") or "", "got": got, "diff": diff,
                    "diff_in_se": diff / float(se) if diff is not None and se and se.value else None,
                    "verdict": v, "label": label(v), "meaning": meaning(v), "tone": tone(v),
                    "how": METHOD.get(f.get("method") if f.get("method") else (c.get("compare") or {}).get("method"), "\u2014"),
                    "execution": f.get("execution"), "execution_text": EXECUTION.get(f.get("execution"), "\u2014"),
                    "selected": sel, "numbers": num, "explanation": f.get("explanation") or {}, "candidates": f.get("candidates") or [],
                    "reviewed": f.get("reviewed"), "automated": f.get("automated_verdict"), "disagreement": f.get("disagreement")})
    return out


def counts(rs: list[dict]) -> dict:
    return tally([{"compare": {"verdict": r["verdict"]}} for r in rs])


def differences(r: dict) -> str:
    return "" if r["diff"] is None else fmt(r["diff"], r["b"])


COLUMNS = ["id", "description", "headline", "table", "column", "page", "outcome", "variable", "paper_b", "paper_se", "paper_n", "computed_b", "computed_se",
           "computed_n", "difference", "verdict", "verdict_label", "automated_verdict", "reviewer", "review_comment", "execution", "evidence_file", "evidence_line"]


def table(rs: list[dict]) -> list[list]:
    out = []
    for r in rs:
        c, s, d = r["claim"], r["selected"], r["reviewed"] or {}
        out.append([r["id"], r["description"], "yes" if r["main"] else "", c.get("table"), c.get("column"), c.get("page"), c.get("outcome"), c.get("variable"),
                    r["b"], r["se"], r["n"], r["got"].get("b"), r["got"].get("se"), r["got"].get("n"), r["diff"], r["verdict"], r["label"], r["automated"],
                    d.get("reviewer"), d.get("comment"), r["execution"], s.get("file"), s.get("line")])
    return out


def _safe(x):
    """A spreadsheet must not run text that came from a submission as a formula."""
    return "'" + x if isinstance(x, str) and x[:1] in "=+-@\t\r" and parse(x) is None else x


def to_csv(rs) -> str:
    b = io.StringIO()
    w = csv.writer(b)
    w.writerow(COLUMNS)
    w.writerows([[_safe(x) for x in row] for row in table(rs)])
    return b.getvalue()


def to_xlsx(rs, consistency, path: Path) -> bool:
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
    except ImportError:
        return False
    wb = Workbook()
    ws = wb.active
    ws.title = "Estimates"
    sheets = [(ws, COLUMNS, table(rs))]
    if consistency:
        sheets.append((wb.create_sheet("Paper consistency"), ["class", "claims", "finding", "evidence"],
                       [[f["class_label"], ", ".join(f["claims"]), f["finding"], f["evidence"]] for f in consistency]))
    for s, head, body in sheets:
        s.append(head)
        for row in body:
            s.append([_safe(x) for x in row])
        for c in s[1]:
            c.font, c.fill = Font(bold=True), PatternFill("solid", fgColor="F5F5F7")
        s.freeze_panes = "B2"
        for col in s.columns:
            s.column_dimensions[col[0].column_letter].width = min(48, max(10, max(len(str(c.value or "")) for c in col) + 2))
            for c in col:
                c.alignment = Alignment(wrap_text=True, vertical="top")
    wb.save(path)
    return True


LIMITS = [
    "This audit checks computational reproducibility with the authors' data. It does not show whether a result is true, causal or free of misconduct.",
    "A number that was not found, or code that did not finish, is not evidence of an error in the paper.",
    "Models are identified by names, labels and sample sizes in the output. A person has to confirm that they are the ones the paper describes.",
]
