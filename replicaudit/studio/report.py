"""The audit report. One list of parts is written once and put into every format, so formats cannot disagree.

Raw data are never put into a file unless the person asked for them (`include_data`), and the report says which it is.
"""
from __future__ import annotations

import base64
import csv
import html
import io
import json
import re
import zipfile
from pathlib import Path

from ..evidence import LIMITS, _safe, fmt
from ..numeric import parse
from ..outputs import read_all
from . import CONTRACT, STATUS, activities, coverage, evidence
from .. import __version__
from ..verdicts import EXECUTION, METHODOLOGY_VERSION

TEXT_CODE = (".py", ".ipynb", ".r", ".rmd", ".qmd", ".do", ".ado", ".sps", ".sql", ".sas", ".jl", ".m")
D = "\u2014"
HEAD = ("Computational reproducibility only. This report says whether numbers could be calculated again. It does not say that a result is true, that an effect is causal, or that a study was well designed, "
        "and no finding in it is evidence of misconduct.")


def _v(x, like=None):
    return D if x in (None, "") else fmt(x, like) if isinstance(x, float) else str(x)


def shown(value, printed, like, scaled=False) -> str:
    """A calculated value with the digits that the output gave, and never more: 0.047 stays 0.047, not 0.04700."""
    if value is None:
        return D
    a, b = parse(printed), parse(like)
    if a and not scaled and (b is None or a.ulp >= b.ulp / 100):
        return a.text
    return fmt(value, like)


def results(job) -> list[dict]:
    out = []
    for c in job.get("claims") or []:
        f = c.get("compare") or {}
        num = f.get("numbers") or (f.get("selected") or {}).get("numbers") or {}
        b, sel = parse(c.get("b")), f.get("selected") or {}
        out.append({"tb": shown(num.get("computed_b"), sel.get("b"), c.get("b"), num.get("scale")), "tse": shown(num.get("computed_se"), sel.get("se"), c.get("se"), num.get("scale")), "id": c["id"], "what": c.get("description") or c["id"], "b": c.get("b"), "se": c.get("se"), "n": c.get("n"), "stars": c.get("stars") or "", "cb": num.get("computed_b"), "cse": num.get("computed_se"),
                    "cn": (f.get("selected") or {}).get("n"), "diff": num.get("diff_b"), "status": c.get("status") or "not_assessed", "label": c.get("status_label") or STATUS["not_assessed"][0], "verdict": f.get("verdict"),
                    "execution": f.get("execution"), "exp": f.get("explanation") or {}, "review": c.get("review"), "lo": b and float(b.lo), "hi": b and float(b.hi), "claim": c})
    return out


def parts(job) -> list[tuple]:
    cs, cov, st, env = job.get("claims") or [], coverage(job.get("claims") or []), job.get("stages") or [], job.get("environment") or {}
    files, plan, R, P = job.get("files") or [], job.get("plan") or {}, results(job), []
    h, p, ul = (lambda t: P.append(("h", t))), (lambda t: P.append(("p", t))), (lambda L: P.append(("ul", L)) if L else None)
    tb = lambda cap, head, rows, w=None: P.append(("table", cap, head, [[_v(x) for x in r] for r in rows], w))
    h("Executive summary")
    p(HEAD)
    ul(cov["lines"])
    p(cov["whole_paper"])
    if job.get("state") not in ("done", None):
        p(f"This audit is not finished (state: {job.get('state')}).")
    if job.get("stale"):
        p("Some inputs changed after this audit ran, so its findings are out of date: " + "; ".join(job["stale"]) + ".")
    h("Research question")
    p(job.get("question") or "No research question was entered for this audit.")
    if job.get("paper"):
        p(f"Paper: {job['paper'].get('title') or job['paper'].get('name')}" + (f", DOI {job['paper']['doi']}" if job["paper"].get("doi") else "") + ".")
    h("What was checked, and what was not")
    tb("Kinds of work. Each has a state of its own", ["Activity", "State", "Detail"], [[a["name"], a["state"], a["note"]] for a in activities(job)], (3, 1.2, 4))
    h("Data provenance")
    dat = [f for f in files if "metadata" in (f.get("abilities") or []) and not (f.get("kind") or "").startswith("Program")]
    if dat:
        tb("Data files", ["File", "Kind", "Bytes", "SHA-256"], [[f["path"], f["kind"], f"{f['bytes']:,}", f["sha256"][:16] + "\u2026"] for f in dat], (3, 1.6, 1, 2))
    else:
        p("The package holds no data file that could be identified.")
    if plan.get("files_not_found"):
        p("The scripts name files that are not in the package: " + ", ".join(plan["files_not_found"][:30]) + ".")
    h("Package inventory")
    if files:
        tb("Files and what was possible with each", ["File", "Kind", "Read", "Run"], [[f["path"], f["kind"], "yes" if "read" in f["abilities"] else "no", "yes" if "native" in f["abilities"] else "by another program" if "translated" in f["abilities"] else "no"] for f in files[:150]], (3, 2, .7, 1.4))
        if len(files) > 150:
            p(f"{len(files) - 150} more files are listed in the evidence file.")
    not_run = list(plan.get("not_run") or []) + [r["script"] for s in st for r in s["ran"] if str(r["exit"]).startswith("skipped")]
    if not_run:
        p("Scripts that were not run: " + ", ".join(not_run) + ".")
    h("Methods and specifications")
    rows = []
    for r in R:
        s, sp = (r["claim"].get("compare") or {}).get("selected") or {}, (r["claim"].get("compare") or {}).get("spec") or {}
        rows.append([r["id"], s.get("outcome") or r["claim"].get("outcome"), s.get("term") or r["claim"].get("variable"), s.get("estimator") or r["claim"].get("estimator") or sp.get("method"), s.get("variance") or sp.get("vcov") or s.get("cluster"), s.get("fixed_effects"), s.get("subset") or sp.get("sample")])
    if rows:
        tb("The model behind each estimate, as far as it could be identified", ["Estimate", "Outcome", "Variable", "Method", "Standard errors", "Fixed effects", "Sample rule"], rows)
    h("Reproduction coverage")
    tb("Findings by kind. These counts are not combined into a score", ["Finding", "Estimates"], [[STATUS[k][0], str(v)] for k, v in cov["counts"].items() if v] or [[D, "0"]], (4, 1))
    h("Reported and calculated results")
    if R:
        P.append(("figure", "Reported and calculated estimates. The bar is the rounding interval of the printed number"))
        tb("Every listed estimate", ["Estimate", "Reported (se)", "N", "Calculated (se)", "N", "Difference", "Finding"],
           [[r["id"], f"{r['b'] or D}{r['stars']}" + (f" ({r['se']})" if r["se"] else ""), r["n"], r["tb"] + (f" ({r['tse']})" if r["cse"] is not None else ""), r["cn"], _v(r["diff"], r["b"]), r["label"]] for r in R], (1.2, 1.6, .8, 1.8, .8, 1.2, 2.2))
    else:
        p("No estimate was listed.")
    h("Discrepancies and open results")
    bad = [r for r in R if r["status"] not in ("original", "independent")]
    if not bad:
        p("None among the listed estimates." if R else "Nothing was compared.")
    for r in bad:
        P.append(("h3", f"{r['id']}: {r['label']}"))
        e = r["exp"]
        p(" ".join(x for x in (e.get("tested"), f"Expected: {e['expected']}" if e.get("expected") else None, f"Found: {e['observed']}" if e.get("observed") else None, e.get("differs") if e.get("differs") != "Nothing that was checked." else None, f"Next step: {e['action']}" if e.get("action") else None) if x))
    con = job.get("consistency") or []
    if con:
        tb("The paper's numbers against each other", ["Kind", "Estimates", "Finding", "Evidence"], [[f["class_label"], ", ".join(f["claims"]), f["finding"], f["evidence"]] for f in con], (1.4, 1, 3, 3))
    h("Statistical diagnostics")
    any_ = False
    for c in cs:
        if c.get("diagnostics"):
            any_ = True
            tb(f"{c['id']}: measured on the model that was fitted again. A reason to look, never a verdict", ["What", "Result", "Bears on", "Cannot show"], [[d["name"], d["text"], d["about"], d["limit"]] for d in c["diagnostics"]], (1.6, 2.4, 2, 2))
        if c.get("assumptions"):
            p(f"{c['id']}: a causal reading also needs assumptions that the data cannot confirm. " + " ".join(c["assumptions"]))
    if not any_:
        p("None. Diagnostics are calculated only for models that are fitted again from their description.")
    h("Robustness checks")
    any_ = False
    for c in cs:
        if c.get("robustness"):
            any_ = True
            tb(f"{c['id']}: every variant of a list fixed before any result was seen, failures included", ["Variant", "Estimate", "Std. error", "p", "N", "Note"],
               [[v["name"], _v(v.get("b")), _v(v.get("se")), _v(v.get("p")), v.get("n"), v.get("error") or ("changes the model or the sample" if v.get("changes_sample_or_model") else "")] for v in c["robustness"]["variants"]], (2.6, 1, 1, 1, .8, 2.4))
    if not any_:
        p("None were run.")
    h("Unresolved questions")
    q = [f"{r['id']}: {r['exp'].get('action')}" for r in bad if r["exp"].get("action")] + [f"{c['id']}: {c['extraction_notes']}" for c in cs if c.get("extraction_notes") and not c.get("confirmed_by")]
    ul(q) if q else p("None recorded.")
    h("Limitations")
    ul([*LIMITS, "The code ran in Python or R compiled for the browser, with the package versions of that build, which can differ from the authors' versions."] + (["Stata commands were run by a Stata-compatible interpreter, not by Stata."] if any(s["execution"] == "G" for s in st) else []))
    h("Execution environment")
    tb("Software", ["Part", "Version"], [["ReplicAudit engine", __version__], ["Methodology", METHODOLOGY_VERSION], ["Contract", CONTRACT], ["Python", env.get("python")], ["R", env.get("r")], *sorted((env.get("packages") or {}).items())], (2, 3))
    for s in st:
        tb(f"{s['language']}: {EXECUTION[s['execution']]}", ["Script", "Exit", "Seconds"], [[r["script"], str(r["exit"]), str(r["seconds"])] for r in s["ran"]], (4, 1.4, 1))
        if s.get("changes"):
            tb("Lines switched off in the copy that ran, because they move to a folder of the authors' computer", ["File", "Line", "Before", "After"], [[x["file"], str(x["line"]), x["before"], x["after"]] for x in s["changes"]])
        if s.get("not_run_lines"):
            tb("Commands that were not run", ["Script", "Command", "Arguments"], [[x["script"], x["command"], x["args"]] for x in s["not_run_lines"]])
        if s.get("inputs_changed"):
            p("The code wrote over files of the package (in the copy only): " + ", ".join(s["inputs_changed"]) + ".")
    h("Evidence references")
    ev = [evidence(job, c) for c in cs]
    if ev:
        tb("Where each number was found", ["Estimate", "In the paper", "In the output", "Line", "Data"],
           [[e["claim_id"], ", ".join(f"{k} {v}" for k, v in e["location"].items() if k != "bbox") or D, e["code"]["output"], e["code"]["line"], ", ".join(d["path"] for d in e["data"])] for e in ev], (1, 2, 2.4, .7, 2.2))
    h("Reviewer status")
    rv = [c for c in cs if c.get("review")]
    if rv:
        tb("Decisions by a person. Names are as entered and were not verified", ["Estimate", "Reviewer", "Decision", "Automated finding", "Comment"], [[c["id"], c["review"]["reviewer"], c["review"]["decision"], (c.get("automated") or {}).get("verdict"), c["review"]["comment"]] for c in rv])
    p(f"{len(rv)} of {len(cs)} findings were reviewed by a person." + ("" if len(rv) == len(cs) and cs else " The rest are automated and unreviewed."))
    h("Reproduction instructions")
    ul(["Take the original package and check the files against the SHA-256 codes in manifest.json.", *[f"Run {', '.join(s['scripts'])} with {s['language']}." for s in plan.get("stages") or []],
        "Compare the output with results.csv. A number agrees when it lies in the rounding interval of the printed number.", "To repeat this audit, open the project in Data AI Studio and press Run again; manifest.json holds the settings."])
    P.append(("small", f"Audit {job.get('id')}, {job.get('finished') or job.get('started') or ''}. Made with Data AI Studio by Sahil Lab, with the ReplicAudit engine."))
    return P


# ------------------------------------------------------------------ the figure
COLOR = {"good": "#1a7f4b", "bad": "#b3261e", "mixed": "#8a5a00", "none": "#6b7280"}


def svg(job) -> str:
    """Each estimate on its own scale: the calculated value against the rounding interval, in standard errors of the paper."""
    R = [r for r in results(job) if r["cb"] is not None and r["b"] and parse(r["b"])]
    E = html.escape
    if not R:
        return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 720 60" width="720" height="60" role="img" aria-label="No calculated estimate to show"><rect width="720" height="60" fill="#ffffff"/><text x="16" y="35" font-family="Barlow, Helvetica, Arial, sans-serif" font-size="14" fill="#374151">No calculated estimate to show yet.</text></svg>'
    H, top, x0, W = 30, 46, 250, 330
    unit = lambda r: float(parse(r["se"]).value) if r["se"] and parse(r["se"]) and parse(r["se"]).value else max(abs(float(parse(r["b"]).value)) * .1, float(parse(r["b"]).ulp))
    zs = [(r["cb"] - float(parse(r["b"]).value)) / unit(r) for r in R]
    m = min(6.0, max(1.0, max(abs(z) for z in zs) * 1.15))
    px = lambda z: x0 + W / 2 + max(-m, min(m, z)) / m * W / 2
    h = top + H * len(R) + 40
    s = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 760 {h}" width="760" height="{h}" role="img" aria-label="Calculated minus reported estimate for {len(R)} results"><rect width="760" height="{h}" fill="#ffffff"/>',
         '<g font-family="Barlow, Helvetica, Arial, sans-serif" font-size="13" fill="#111827">', f'<text x="{x0 + W / 2}" y="20" text-anchor="middle" fill="#374151">Calculated minus reported, in reported standard errors</text>',
         f'<line x1="{px(0)}" x2="{px(0)}" y1="{top - 12}" y2="{h - 34}" stroke="#9ca3af"/>']
    for i, (r, z) in enumerate(zip(R, zs)):
        y, col = top + H * i + 8, COLOR[STATUS[r["status"]][1]]
        half = float(parse(r["b"]).ulp) / 2 / unit(r)
        name = r["what"] if len(r["what"]) < 34 else r["what"][:32] + "\u2026"
        a, b = px(-half), px(half)
        s.append(f'<text x="12" y="{y + 5}">{E(name)}</text><rect x="{a - 1:.1f}" y="{y - 5}" width="{max(2, b - a + 2):.1f}" height="10" fill="#cbd5e1"/>')
        s.append(f'<circle cx="{px(z):.1f}" cy="{y}" r="5" fill="{col}"/>' if abs(z) <= m else f'<path d="M{px(z) - (6 if z < 0 else -6):.1f} {y}l{8 if z < 0 else -8} -5v10z" fill="{col}"/>')
        s.append(f'<text x="{x0 + W + 14}" y="{y + 5}" fill="{col}">{E(_v(r["diff"], r["b"]))}</text>')
    for t in (-m, 0, m):
        s.append(f'<text x="{px(t):.1f}" y="{h - 14}" text-anchor="middle" fill="#6b7280" font-size="12">{t:.2g}</text>')
    return "".join(s) + "</g></svg>"


# ------------------------------------------------------------------ writers
CSS = """:root{color-scheme:light}body{font:16px/1.55 Barlow,Helvetica,Arial,sans-serif;color:#111827;background:#fff;max-width:920px;margin:0 auto;padding:40px 20px 80px}h1{font-size:30px;line-height:1.2;margin:0 0 6px}h2{font-size:20px;margin:38px 0 8px;border-top:1px solid #d1d5db;padding-top:18px}
h3{font-size:16px;margin:20px 0 4px}p{margin:8px 0;max-width:72ch}.mut{color:#4b5563}.first{border-left:3px solid #111827;padding-left:12px}.scroll{overflow-x:auto;margin:14px 0}table{border-collapse:collapse;width:100%;font-size:14px}caption{text-align:left;font-weight:600;padding:0 0 6px}th,td{text-align:left;vertical-align:top;padding:6px 10px 6px 0;border-bottom:1px solid #e5e7eb;overflow-wrap:anywhere;min-width:4.5em}th{border-bottom:1px solid #111827}svg{max-width:100%;height:auto}small{color:#4b5563}@media print{body{padding:0}h2{break-after:avoid}tr{break-inside:avoid}}"""


def to_html(job, title) -> str:
    E, out, first = html.escape, [], True
    for x in parts(job):
        k = x[0]
        if k == "h":
            out.append(f"<h2>{E(x[1])}</h2>")
        elif k == "h3":
            out.append(f"<h3>{E(x[1])}</h3>")
        elif k == "p":
            out.append(f"<p{' class=first' if first else ''}>{E(x[1])}</p>")
            first = False
        elif k == "small":
            out.append(f"<p><small>{E(x[1])}</small></p>")
        elif k == "ul":
            out.append("<ul>" + "".join(f"<li>{E(i)}</li>" for i in x[1]) + "</ul>")
        elif k == "figure":
            out.append(f"<figure style='margin:14px 0'>{svg(job)}<figcaption class=mut>{E(x[1])}</figcaption></figure>")
        else:
            out.append(f'<div class=scroll tabindex=0 role=region aria-label="{E(x[1], quote=True)}"><table><caption>{E(x[1])}</caption><thead><tr>' + "".join(f"<th scope=col>{E(c)}</th>" for c in x[2]) + "</tr></thead><tbody>" +
                       "".join("<tr>" + "".join(f"<td>{E(c)}</td>" for c in r) + "</tr>" for r in x[3]) + "</tbody></table></div>")
    return f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{E(title)}</title><style>{CSS}</style></head><body><h1>{E(title)}</h1><p class=mut>Research verification report</p>' + "\n".join(out) + "</body></html>"


_TEX = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_", "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}", "<": r"\textless{}", ">": r"\textgreater{}", "|": r"\textbar{}",
        "\u2014": "---", "\u2013": "--", "\u2026": r"\ldots{}", "\u2212": "$-$", "\u201c": "``", "\u201d": "''", "\u2019": "'", "\u2018": "`", "\u00d7": r"$\times$", "\u2020": r"\dag{}", "\"": "''"}


def _t(s):
    s = "".join(_TEX.get(ch, ch if ord(ch) < 0x250 else "?") for ch in str(s))
    return re.sub(r"(\S{18})(?=\S)", r"\1\\allowbreak{}", s) if re.search(r"\S{24}", s) and "\\" not in s else s


def to_latex(job, title) -> str:
    o = [r"% Data AI Studio by Sahil Lab, with the ReplicAudit engine. Compile with pdflatex or on Overleaf; keep figure.pdf or figure.png beside this file.", r"\documentclass[11pt]{article}", r"\usepackage[margin=1in]{geometry}", r"\usepackage[T1]{fontenc}", r"\usepackage[utf8]{inputenc}",
         r"\usepackage{lmodern,microtype,booktabs,longtable,array,enumitem,xcolor,graphicx,titlesec,fancyhdr,caption}", r"\usepackage[hidelinks]{hyperref}", r"\captionsetup{font=small,labelfont=bf,justification=raggedright,singlelinecheck=false}", r"\setlist{itemsep=2pt,topsep=3pt}",
         r"\setlength{\parindent}{0pt}\setlength{\parskip}{0.5em}", r"\pagestyle{fancy}\fancyhf{}\cfoot{\small\thepage}\renewcommand{\headrulewidth}{0pt}", r"\emergencystretch=3em", r"\title{" + _t(title) + r"\\[4pt]\large Research verification report}", r"\author{}", r"\date{" + _t((job.get("finished") or job.get("started") or "")[:10]) + "}", r"\begin{document}", r"\maketitle\thispagestyle{fancy}"]
    for x in parts(job):
        k = x[0]
        if k == "h":
            o.append(r"\section{" + _t(x[1]) + "}")
        elif k == "h3":
            o.append(r"\subsection*{" + _t(x[1]) + "}")
        elif k in ("p", "small"):
            o.append((r"{\small " if k == "small" else "") + _t(x[1]) + ("}" if k == "small" else "") + "\n")
        elif k == "ul":
            o += [r"\begin{itemize}", *(r"\item " + _t(i) for i in x[1]), r"\end{itemize}"]
        elif k == "figure":
            o.append(r"\IfFileExists{figure.pdf}{\begin{figure}[ht]\centering\includegraphics[width=\linewidth]{figure.pdf}\caption{" + _t(x[1]) + r"}\end{figure}}{\IfFileExists{figure.png}{\begin{figure}[ht]\centering\includegraphics[width=\linewidth]{figure.png}\caption{" + _t(x[1]) + r"}\end{figure}}{}}")
        else:
            w = x[4] or [1] * len(x[2])
            col = "".join(rf">{{\raggedright\arraybackslash}}p{{{(a / sum(w)) * .97 - .012 * 1:.3f}\linewidth}}" for a in w)
            o += [r"{\footnotesize\setlength{\tabcolsep}{2pt}\begin{longtable}{@{}" + col + r"@{}}", r"\caption{" + _t(x[1]) + r"}\\", r"\toprule", " & ".join(r"\textbf{" + _t(c) + "}" for c in x[2]) + r" \\ \midrule \endhead"]
            o += [" & ".join(_t(c) for c in r) + r" \\" for r in x[3]] + [r"\bottomrule", r"\end{longtable}}"]
    return "\n".join([*o, r"\end{document}", ""])


def to_typst(job, title) -> str:
    """For the studio's own typesetter and template (report.typ)."""
    q = lambda s: json.dumps(str(s), ensure_ascii=False)
    o = ['#import "/template.typ": *', "", f"#show: report.with(title: {q(title)}, subtitle: \"Research verification report\", date: {q((job.get('finished') or job.get('started') or '')[:10])}, short-title: {q(title[:70])}, brand: \"Data AI Studio \u00b7 Sahil Lab\", logo: \"/logo.png\")", ""]
    for x in parts(job):
        k = x[0]
        if k in ("h", "h3"):
            o.append(f"#heading(level: {1 if k == 'h' else 2}, {q(x[1])})")
        elif k == "p":
            o.append(f"#par(text({q(x[1])}))")
        elif k == "small":
            o.append(f"#text(size: 8.5pt, {q(x[1])})")
        elif k == "ul":
            o.append("#list(" + ", ".join(f"text({q(i)})" for i in x[1]) + ")")
        elif k == "figure":
            o.append(f'#figure(image("/figure.svg", width: 100%), caption: text({q(x[1])}))')
        else:
            w = x[4] or [1] * len(x[2])
            cell = lambda c, b="": f"text(size: 8pt, {b}{q(chr(0x200b).join(re.findall(r'.{1,14}', c)) if re.search(r'[^ ]{22}', c) else c)})"
            o.append(f"#block(above: 1.2em, below: 0.5em, text(size: 9.5pt, weight: \"bold\", {q(x[1])}))")
            o.append(f"#table(columns: ({', '.join(f'{a}fr' for a in w)}{',' if len(w) == 1 else ''}), align: left, stroke: none, inset: (x: 3pt, y: 3.5pt), table.hline(stroke: 0.8pt), table.header(" + ", ".join(cell(c, 'weight: "bold", ') for c in x[2]) + "), table.hline(stroke: 0.4pt), " +
                     "".join(cell(c) + ", " for r in x[3] for c in r) + "table.hline(stroke: 0.8pt))")
    return "\n".join(o) + "\n"


def to_docx(job, title) -> bytes:
    X = lambda s: html.escape(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(s)), quote=True)
    run = lambda t, pr="": f'<w:r>{f"<w:rPr>{pr}</w:rPr>" if pr else ""}<w:t xml:space="preserve">{X(t)}</w:t></w:r>'
    para = lambda t, st="", pr="", rp="": f'<w:p><w:pPr>{f"""<w:pStyle w:val="{st}"/>""" if st else ""}{pr}</w:pPr>{run(t, rp)}</w:p>'
    b = para(title, "Title") + para("Research verification report", "Subtitle")
    for x in parts(job):
        k = x[0]
        if k in ("h", "h3"):
            b += para(x[1], "Heading1" if k == "h" else "Heading2")
        elif k == "p":
            b += para(x[1])
        elif k == "small":
            b += para(x[1], rp='<w:sz w:val="17"/>')
        elif k == "ul":
            b += "".join(para(i, "ListParagraph", '<w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr>') for i in x[1])
        elif k == "table":
            w = x[4] or [1] * len(x[2])
            W = [round(9360 * a / sum(w)) for a in w]
            row = lambda cells, h=False: "<w:tr>" + ("<w:trPr><w:tblHeader/></w:trPr>" if h else "") + "".join(f'<w:tc><w:tcPr><w:tcW w:w="{W[j]}" w:type="dxa"/>' + ('<w:tcBorders><w:bottom w:val="single" w:sz="6" w:color="111827"/></w:tcBorders>' if h else "") + "</w:tcPr>" + para(c, pr='<w:spacing w:before="30" w:after="30"/>', rp=("<w:b/>" if h else "") + '<w:sz w:val="16"/>') + "</w:tc>" for j, c in enumerate(cells)) + "</w:tr>"
            b += para(x[1], "Caption", "<w:keepNext/>") + '<w:tbl><w:tblPr><w:tblW w:w="9360" w:type="dxa"/><w:tblBorders><w:top w:val="single" w:sz="8" w:color="111827"/><w:bottom w:val="single" w:sz="8" w:color="111827"/><w:insideH w:val="single" w:sz="2" w:color="D1D5DB"/></w:tblBorders><w:tblLayout w:type="fixed"/></w:tblPr><w:tblGrid>' + \
                "".join(f'<w:gridCol w:w="{a}"/>' for a in W) + "</w:tblGrid>" + row(x[2], True) + "".join(row(r) for r in x[3]) + "</w:tbl>" + para("")
    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    style = lambda i, n, pr, rp: f'<w:style w:type="paragraph" w:styleId="{i}"><w:name w:val="{n}"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/><w:pPr>{pr}</w:pPr><w:rPr>{rp}</w:rPr></w:style>'
    styles = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles {ns}><w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Calibri"/><w:sz w:val="22"/><w:lang w:val="en-US"/></w:rPr></w:rPrDefault><w:pPrDefault><w:pPr><w:spacing w:after="120" w:line="264" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>' \
             '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>' + style("Title", "Title", '<w:spacing w:after="40"/>', '<w:b/><w:sz w:val="40"/>') + style("Subtitle", "Subtitle", '<w:spacing w:after="240"/>', '<w:color w:val="4B5563"/><w:sz w:val="24"/>') + \
             style("Heading1", "heading 1", '<w:keepNext/><w:spacing w:before="320" w:after="80"/><w:outlineLvl w:val="0"/>', '<w:b/><w:sz w:val="28"/>') + style("Heading2", "heading 2", '<w:keepNext/><w:spacing w:before="200" w:after="60"/><w:outlineLvl w:val="1"/>', '<w:b/><w:sz w:val="23"/>') + \
             style("Caption", "caption", '<w:spacing w:before="160" w:after="60"/>', '<w:b/><w:sz w:val="19"/>') + style("ListParagraph", "List Paragraph", '<w:ind w:left="360"/>', "") + "</w:styles>"
    num = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:numbering {ns}><w:abstractNum w:abstractNumId="0"><w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="bullet"/><w:lvlText w:val="\u2022"/><w:lvlJc w:val="left"/><w:pPr><w:ind w:left="360" w:hanging="240"/></w:pPr></w:lvl></w:abstractNum><w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num></w:numbering>'
    doc = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {ns}><w:body>{b}<w:sectPr><w:pgSz w:w="12240" w:h="15840"/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" w:header="720" w:footer="720" w:gutter="0"/></w:sectPr></w:body></w:document>'
    P = "application/vnd.openxmlformats-officedocument.wordprocessingml."
    ct = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="{P}document.main+xml"/><Override PartName="/word/styles.xml" ContentType="{P}styles+xml"/><Override PartName="/word/numbering.xml" ContentType="{P}numbering+xml"/></Types>'
    R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    rel = lambda L: f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + "".join(f'<Relationship Id="rId{i}" Type="{R}/{t}" Target="{g}"/>' for i, (t, g) in enumerate(L, 1)) + "</Relationships>"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for n, t in (("[Content_Types].xml", ct), ("_rels/.rels", rel([("officeDocument", "word/document.xml")])), ("word/_rels/document.xml.rels", rel([("styles", "styles.xml"), ("numbering", "numbering.xml")])), ("word/document.xml", doc), ("word/styles.xml", styles), ("word/numbering.xml", num)):
            z.writestr(n, t)
    return buf.getvalue()


COLS = ["id", "description", "source", "page", "table", "column", "outcome", "variable", "reported_b", "reported_se", "reported_n", "calculated_b", "calculated_se", "calculated_n", "difference", "finding", "verdict", "execution", "output_file", "output_line", "confirmed_by", "reviewer", "decision", "comment"]


def rows(job):
    for r in results(job):
        c, s, v = r["claim"], (r["claim"].get("compare") or {}).get("selected") or {}, r["review"] or {}
        yield [r["id"], c.get("description"), c.get("source"), c.get("page"), c.get("table"), c.get("column"), c.get("outcome"), c.get("variable"), r["b"], r["se"], r["n"], r["cb"], r["cse"], r["cn"], r["diff"], r["label"], r["verdict"], r["execution"], s.get("file"), s.get("line"), c.get("confirmed_by"), v.get("reviewer"), v.get("decision"), v.get("comment")]


def to_csv(job) -> str:
    b = io.StringIO()
    w = csv.writer(b)
    w.writerow(COLS)
    w.writerows([[_safe(x) for x in r] for r in rows(job)])
    return b.getvalue()


def manifest(job) -> dict:
    """What is needed to run the same audit again and to notice that something changed."""
    keep = ("id", "project", "question", "paper", "started", "finished", "state", "settings", "environment", "fingerprint", "plan", "stale")
    return {"format": "sahil-lab-audit", "contract": CONTRACT, "engine": __version__, "methodology": METHODOLOGY_VERSION, **{k: job.get(k) for k in keep}, "files": job.get("files"),
            "claims": [{k: v for k, v in c.items() if k not in ("compare", "original_run", "automated", "refit", "diagnostics", "robustness", "assumptions", "review", "status", "status_label", "unknown")} for c in job.get("claims") or []],
            "specs": {c["id"]: c["refit"]["spec"] for c in job.get("claims") or [] if c.get("refit")}, "stages": [{k: v for k, v in s.items() if k not in ("texts", "again")} for s in job.get("stages") or []]}


def evidence_json(job) -> str:
    from . import _plain
    return json.dumps(_plain({"manifest": manifest(job), "coverage": coverage(job.get("claims") or []), "activities": activities(job), "consistency": job.get("consistency"), "evidence": [evidence(job, c) for c in job.get("claims") or []], "claims": job.get("claims")}), indent=1, ensure_ascii=False)


def to_zip(job, title, root: Path | None, include_data: bool) -> bytes:
    buf, left = io.BytesIO(), []
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        from . import _plain
        z.writestr("report.html", to_html(job, title))
        z.writestr("report.tex", to_latex(job, title))
        z.writestr("figure.svg", svg(job))
        z.writestr("results.csv", to_csv(job))
        z.writestr("evidence.json", evidence_json(job))
        z.writestr("manifest.json", json.dumps(_plain(manifest(job)), indent=1, ensure_ascii=False))
        for s in job.get("stages") or []:
            for f, t in s.get("texts", {}).items():
                # a table that the code wrote can hold rows of the data, so without the data only tables of estimates go in
                if f.startswith("files/") and not include_data and f.lower().endswith((".csv", ".tsv", ".json", ".txt")) and not read_all({f: t}):
                    left.append(f"output/{s['language']}/{f}")
                    continue
                z.writestr(f"output/{s['language']}/{f}", t)
        for f in job.get("files") or []:
            p = root / f["path"] if root else None
            code = f["path"].lower().endswith(TEXT_CODE)
            if p is not None and p.is_file() and (code or include_data):
                z.write(p, "package/" + f["path"])
            elif not code:
                left.append(f["path"])
        for c in job.get("claims") or []:
            if c.get("refit") and c["refit"].get("code"):
                z.writestr(f"independent/{c['id']}.py", c["refit"]["code"])
        z.writestr("README.txt", f"{title}\nResearch verification package, made with Data AI Studio by Sahil Lab (ReplicAudit engine {__version__}).\n\n{HEAD}\n\n" + ("The data files are included, as you chose. Check that you may share them.\n" if include_data else
                   "Data files are NOT included. These were left out:\n" + "\n".join("  " + x for x in left) + "\nTheir SHA-256 codes are in manifest.json, so a copy can be checked.\nWhat the code printed is included as it is. Look through output/ first if the code prints rows of the data.\n") + "\nreport.html     the report\nresults.csv     every estimate\nevidence.json   where each number was found\nmanifest.json   files, settings and versions\noutput/         what the code printed and wrote\npackage/        the code as it was supplied\n")
    return buf.getvalue()


def render(job, kind, opt) -> dict:
    title = (job.get("title") or "Research audit")[:200]
    text = {"html": to_html, "tex": to_latex, "typ": to_typst}
    if kind in text:
        return {"text": text[kind](job, title)}
    if kind in ("csv", "json", "svg"):
        return {"text": {"csv": to_csv, "json": evidence_json, "svg": svg}[kind](job)}
    if kind == "rows":
        return {"columns": COLS, "rows": list(rows(job))}
    if kind == "docx":
        return {"base64": base64.b64encode(to_docx(job, title)).decode()}
    if kind == "zip":
        root = Path(opt["root"]) if opt.get("root") else None
        return {"base64": base64.b64encode(to_zip(job, title, root, bool(opt.get("include_data")))).decode()}
    raise ValueError(f"unknown format {kind}")
