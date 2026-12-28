"""Typeset the published audit as a LaTeX report (PDF), in the house style (latex/style.tex).

    python -m replicaudit report-pdf audits/<slug> --out build/<slug>
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from datetime import date
from pathlib import Path

from .evidence import LIMITS, count, fmt
from .figures import fig_comparison, fig_robustness
from .review import load as load_review
from .site import front_matter, summarize
from .suggest import auto_suggestions, reviewer_suggestions, strip_suggestions
from .verdicts import EXECUTION

STYLE = Path(__file__).resolve().parent.parent / "latex" / "style.tex"
SITE = "https://sahillab.com/replicaudit"
REPO = "https://github.com/sahiljangra12/replicaudit"

_TEX = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_", "{": r"\{",
        "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}", "<": r"\textless{}", ">": r"\textgreater{}"}


def tex(s) -> str:
    s = "" if s is None else str(s)
    s = s.replace("\u2212", "-").replace("\u2013", "--").replace("\u2014", "---").replace("\u00a0", " ")
    return "".join(_TEX.get(ch, ch) for ch in s)


def md(text: str) -> str:
    """Markdown subset to LaTeX: paragraphs, bullet lists, **bold**, *italic*, `code`, [links](url)."""
    out, para, items = [], [], []

    def inline(s):
        links = []

        def keep(m):
            links.append((m.group(1), m.group(2)))
            return f"\x00{len(links) - 1}\x00"
        s = re.sub(r"\[(.+?)\]\((https?://[^\s)]+)\)", keep, s)
        s = tex(s)
        s = re.sub(r"\*\*(.+?)\*\*", r"\\textbf{\1}", s)
        s = re.sub(r"\*(.+?)\*", r"\\emph{\1}", s)
        s = re.sub(r"`(.+?)`", r"\\texttt{\1}", s)
        return re.sub("\x00(\\d+)\x00", lambda m: f"\\href{{{links[int(m.group(1))][1]}}}{{{tex(links[int(m.group(1))][0])}}}", s)

    def flush():
        if para:
            out.append(inline(" ".join(para)) + "\n")
            para.clear()
        if items:
            out.append("\\begin{itemize}\n" + "".join(f"\\item {inline(i)}\n" for i in items) + "\\end{itemize}\n")
            items.clear()
    for line in (text or "").splitlines():
        s = line.strip()
        if not s:
            flush()
        elif s.startswith(("- ", "* ")):
            if para:
                flush()
            items.append(s[2:])
        elif s.startswith("#"):
            flush()
            out.append(f"\\subsection*{{{inline(s.lstrip('#').strip())}}}\n")
        else:
            para.append(s)
    flush()
    return "\n".join(out)


def _itemize(items):
    return r"\begin{itemize}" + "".join(r"\item " + x for x in items) + r"\end{itemize}"


def build_tex(adir: Path, out: Path) -> Path:
    adir, out = Path(adir), Path(out)
    out.mkdir(parents=True, exist_ok=True)
    sub, au = (json.loads((adir / f).read_text()) for f in ("submission.json", "audit.json"))
    rmeta, rbody = front_matter((adir / "review.md").read_text()) if (adir / "review.md").exists() else ({}, "")
    s = summarize({"dir": adir, "slug": adir.name, "sub": sub, "audit": au, "review": (rmeta, rbody), "response": ({}, ""), "decisions": load_review(adir)})
    rs, ac, pkg, env = s["rows"], au.get("authors_code") or {}, sub.get("package") or {}, au.get("environment") or {}
    doi = (sub.get("doi") or "").replace("https://doi.org/", "")
    shutil.copy(STYLE, out / "style.tex")
    published, assessment = sub.get("status") == "published", strip_suggestions(rbody).strip()
    auto, mine = auto_suggestions(au, sub, rs), reviewer_suggestions(rbody)
    private = str(pkg.get("source", "")).startswith("upload://")
    L = []
    w = L.append
    w(r"\documentclass[11pt]{article}\input{style.tex}\lhead{\small ReplicAudit --- replication audit}\rhead{\small " + tex(rmeta.get("reviewer", "ReplicAudit")) + r"}\begin{document}\begin{center}")
    w(r"{\LARGE\bfseries Replication audit of\\[3pt] ``" + tex(sub.get("title")) + r"''}\\[7pt]{\large " + tex(sub.get("authors")) + r" \quad$\cdot$\quad \emph{" + tex(sub.get("journal_year")) + r"}}\\[5pt]")
    if doi:
        w(r"\href{https://doi.org/" + doi.replace("%", r"\%").replace("#", r"\#") + r"}{doi:" + tex(doi) + r"}\\[8pt]")
    w(r"{\small Audit \texttt{" + tex(au.get("audit_id") or adir.name) + r"}, version " + tex(sub.get("version") or "draft") + r" \quad$\cdot$\quad " + tex(rmeta.get("date") or au.get("finished") or date.today().isoformat())
      + r" \quad$\cdot$\quad methodology " + tex(au.get("methodology_version") or "1") + r" \quad$\cdot$\quad reviewed by " + tex(rmeta.get("reviewer", "nobody yet")) + "}")
    if not published:
        w(r"\\[6pt]{\color{red}\bfseries DRAFT --- not yet reviewed. Do not cite.}")
    w(r"\end{center}")

    # summary: separate counts, no score
    w(r"\begin{summarybox}\small\begin{itemize}[leftmargin=12pt]")
    w(r"\item \textbf{Findings.} " + f"Of {s['total']} reported estimates, {s['evaluated']} could be evaluated. {s['reproduced']} were reproduced by the authors' code at the printed precision, "
      f"{s['discrepancies']} show a discrepancy, {s['ambiguous']} need a person's decision, {s['reconstructed']} agree only in an AI reconstruction, {s['unsupported']} use an unsupported method and {s['unresolved']} are unresolved.")
    if ac:
        w(r"\item \textbf{Code.} " + tex(EXECUTION.get(ac.get("execution")) or ac.get("reason") or "The code was not run") + ("." if ac.get("execution") else ""))
        if ac.get("execution") and ac.get("reason"):
            w(tex(ac["reason"]))
    if assessment:
        w(r"\item \textbf{Reviewer.} " + tex(re.split(r"(?<=[.!?])\s", assessment.split("\n\n")[0])[0]))
    w(r"\item \textbf{Scope.} " + tex(LIMITS[0]) + r"\end{itemize}\end{summarybox}")

    w(r"\section{Materials received}\begin{tabularx}{\textwidth}{@{}lX@{}}\toprule")
    src = {"pdf_tables": "the PDF table reader", "model": "a model, from the paper"}.get(rs[0]["claim"].get("source") if rs else None, "the submitter")
    for k, v in [("Paper", f"{sub.get('authors', '')}, {sub.get('journal_year', '')}"), ("Replication package", "uploaded file (kept private)" if private else pkg.get("source", "---")),
                 ("Version", pkg.get("version") or pkg.get("commit") or "not stated"), ("Files fingerprinted", f"{len(pkg.get('manifest', []))}" + (f"; SHA-256 of the list {pkg['package_sha256'][:24]}..." if pkg.get("package_sha256") else "")),
                 ("Supplementary files", ", ".join((x.get("file") or "link") for x in sub.get("supplement") or [] if isinstance(x, dict)) or "none"), ("Estimates listed by", src)]:
        w(r"\textbf{" + tex(k) + "} & " + tex(v) + r" \\")
    w(r"\bottomrule\end{tabularx}")

    w(r"\section{Computational environment}")
    w(tex(f"ReplicAudit {env.get('replicaudit', '')}, Python {env.get('python', '')}" + (f", {env['R']}" if env.get("R") else "") + f", on {env.get('platform', 'an unrecorded system')} ({env.get('cpu', '')}). ") +
      tex("AI model: " + (au.get("model") or "none") + ". ") + ("Submitted code ran without network access, as a user without privileges. " if ac.get("isolation") == "namespace" else "") + "The full list of package versions is in the manifest.")
    if ac.get("ran"):
        w(r"\par\medskip\noindent\begin{tabularx}{\textwidth}{@{}Xrr@{}}\toprule \textbf{Script} & \textbf{Exit code} & \textbf{Time (s)} \\ \midrule")
        for r in ac["ran"]:
            w(r"\file{" + tex(r["script"]) + "} & " + tex(r["exit"]) + " & " + tex(r["seconds"]) + r" \\")
        w(r"\bottomrule\end{tabularx}")
    if ac.get("changed_files"):
        w(r"\par\medskip\noindent Working-directory calls were switched off in " + ", ".join(r"\file{" + tex(f) + "}" for f in ac["changed_files"]) + ". Nothing else in the code was changed.")

    w(r"\section{Methods}")
    w(r"The authors' code is run and its output is read as models. An estimate is first tied to a model by its variable, outcome, labels, stated methods and sample size. "
      r"Only then are the numbers compared. A value printed with $d$ decimals as $r$ stands for the interval $r \pm \tfrac{1}{2}10^{-d}$, and the computed value has to lie in it; $N$ has to be equal. "
      r"Equal numbers from a model that cannot be identified are reported as unverified. An AI reconstruction is not shown the reported numbers and can never count as a reproduction. "
      r"The protocol is at \url{" + SITE + "/methods.html}.")

    w(r"\needspace{9\baselineskip}\section{Reported and computed estimates}{\small\begin{longtable}{@{}>{\raggedright\arraybackslash}p{1.45cm}>{\raggedright\arraybackslash}p{4.6cm}>{\raggedleft\arraybackslash}p{1.8cm}>{\raggedleft\arraybackslash}p{1.9cm}>{\raggedleft\arraybackslash}p{1.5cm}>{\raggedright\arraybackslash}p{2.9cm}@{}}")
    w(r"\toprule \textbf{ID} & \textbf{Estimate} & \textbf{Paper} & \textbf{Computed} & \textbf{$N$} & \textbf{Finding} \\ \midrule\endhead \bottomrule\endfoot")
    for r in rs:
        g = r["got"]
        w(r"\texttt{\footnotesize " + tex(r["id"]) + "} & " + tex(r["description"]) + (r" \textbf{(headline)}" if r["main"] else "") + " & " + tex(str(r["b"]) + r["stars"]) + (r"\newline{\footnotesize(" + tex(r["se"]) + ")}" if r["se"] else "")
          + " & " + (tex(fmt(g.get("b"), r["b"])) + r"\newline{\footnotesize(" + tex(fmt(g.get("se"), r["se"])) + ")}" if g.get("b") is not None else "---")
          + " & " + tex(count(r["n"])) + r"\newline{\footnotesize " + tex(count(g.get("n"))) + "} & " + tex(r["label"]) + r"\newline{\footnotesize " + tex(r["how"]) + r"} \\[3pt]")
    w(r"\end{longtable}}\noindent{\footnotesize Standard errors in parentheses. Under $N$: the paper's, then the computed one. Significance marks are the paper's own.}")
    if any(r["diff_in_se"] is not None for r in rs):
        fig_comparison(rs, out / "fig_estimates.pdf")
        w(r"\begin{figure}[H]\centering\includegraphics[width=0.92\textwidth]{fig_estimates.pdf}\caption{Computed minus reported estimate, in units of the paper's standard error. "
          r"Grey bars: the paper's estimate $\pm1.96$ standard errors. Points and lines: the computed estimate $\pm1.96$ standard errors. Green: reproduced; amber: needs a decision; red: differs.}\end{figure}")

    w(r"\needspace{9\baselineskip}\section{Model comparison}")
    sel = [r for r in rs if r["selected"]]
    if sel:
        w(r"{\small\begin{longtable}{@{}>{\raggedright\arraybackslash}p{1.45cm}>{\raggedright\arraybackslash}p{5.6cm}>{\raggedright\arraybackslash}p{4cm}>{\raggedright\arraybackslash}p{3.6cm}@{}}\toprule \textbf{ID} & \textbf{Model in the output} & \textbf{Confirmed} & \textbf{Location} \\ \midrule\endhead \bottomrule\endfoot")
        for r in sel:
            x = r["selected"]
            ok = [k.replace("_", " ") for k, v in (x.get("identity") or {}).items() if v == "match"]
            no = [k.replace("_", " ") for k, v in (x.get("identity") or {}).items() if v == "mismatch"]
            w(r"\texttt{\footnotesize " + tex(r["id"]) + "} & " + tex(x.get("formula") or f"{x.get('term')} on {x.get('outcome') or 'an unnamed outcome'}") + r"\newline{\footnotesize " + tex(x.get("estimator") or "method not printed") + "} & "
              + tex(", ".join(ok) or "nothing") + (tex("; differs: " + ", ".join(no)) if no else "") + r" & \file{" + tex(x["file"]) + "}, line " + tex(x["line"]) + r" \\")
        w(r"\end{longtable}}")
    else:
        w("No estimate could be tied to a model in the output.")

    for r in rs:
        R = r["claim"].get("robustness") or {}
        if not R.get("variants"):
            continue
        base = r["claim"].get("robust_base") or r["got"]
        w(r"\section{Sensitivity analysis}" + tex(f"{r['id']}: {r['description']}. The variants were proposed by an AI model after seeing the data, so they are exploratory. All of them are listed."))
        if base.get("se") and any(v.get("se") for v in R["variants"]):
            fig = f"fig_robustness_{rs.index(r)}.pdf"
            fig_robustness(base, R["variants"], out / fig)
            w(r"\begin{figure}[H]\centering\includegraphics[width=0.92\textwidth]{" + fig + r"}\caption{The estimate under alternative specifications, $\pm1.96$ standard errors. Blue: same sign; red: opposite sign.}\end{figure}")
        w(r"{\small\begin{longtable}{@{}>{\raggedright\arraybackslash}p{3.6cm}>{\raggedright\arraybackslash}p{7.4cm}rr@{}}\toprule \textbf{Specification} & \textbf{Why} & \textbf{b} & \textbf{se} \\ \midrule\endhead \bottomrule\endfoot")
        for v in R["variants"]:
            w(tex(v.get("name")) + " & " + tex(v.get("why") or "") + (r" \emph{Answers a different question.}" if v.get("changes_estimand") else "") + " & " + (tex(fmt(v.get("b"))) if v.get("b") is not None else "did not run") + " & " + tex(fmt(v.get("se"))) + r" \\")
        w(r"\end{longtable}}")

    w(r"\section{Discrepancies and their evidence}")
    bad = [r for r in rs if r["tone"] == "bad" or r["verdict"] == "partial"]
    w(_itemize(r"\textbf{" + tex(f"{r['id']}: {r['label']}.") + "} " + tex(f"{r['explanation'].get('observed', '')} {r['explanation'].get('differs', '')}") for r in bad) if bad else "None were found among the estimates that could be evaluated.")
    if au.get("consistency"):
        w(r"\subsection*{The paper's own numbers}" + _itemize(r"\textbf{" + tex(f["class_label"]) + "} (" + tex(", ".join(f["claims"][:6])) + "). " + tex(f"{f['finding']} {f['evidence']}") for f in au["consistency"]))
    w(r"\section{Unresolved issues}")
    left = [r for r in rs if r["verdict"] in ("ambiguous", "numeric_only", "human_review") or r["tone"] == "none"]
    w(_itemize(r"\textbf{" + tex(f"{r['id']}: {r['label']}.") + "} " + tex(f"{r['explanation'].get('differs', '')} {r['explanation'].get('action', '')}") for r in left) if left else "None.")
    w(r"\section{Limitations}" + _itemize(tex(x) for x in LIMITS))
    w(r"\section{Reviewer's assessment}" + (md(assessment) if assessment else "Not written yet."))
    decided = [r for r in rs if (r["reviewed"] or {}).get("comment")]
    if decided:
        w(_itemize(r"\textbf{" + tex(r["id"]) + "} " + tex(f"({r['reviewed']['reviewer']}, {r['reviewed']['date']}): {r['reviewed']['comment']}") for r in decided))

    if auto or mine:
        w(r"\section{Suggestions}")
    for area, name in (("Estimates", "Reported estimates"), ("Robustness", "Sensitivity"), ("Package", "Replication package"), ("Readers", "For readers")):
        xs = [x for x in auto if x["area"] == area]
        if xs:
            w(r"\subsection*{" + name + "}" + _itemize(tex(x["text"]) + r" {\footnotesize\color{gray}(" + tex(x["why"]) + ")}" for x in xs))
    if mine:
        w(r"\subsection*{From the reviewer}" + _itemize(md(x).strip() for x in mine))

    w(r"\section{Reproducibility manifest}")
    w(r"The manifest (\file{manifest.json}) lists checksums, software versions, limits, seeds, every change to the code and checksums of all results. "
      r"It is in the reproducibility bundle on the audit page, \url{" + SITE + "/audits/" + adir.name + r"/}. The public record is at \url{" + REPO + "/tree/main/audits/" + adir.name + "}.")
    w(r"\section*{References}" + tex(f"{sub.get('authors', '')} ({sub.get('journal_year', '')}). {sub.get('title', '')}.") + (r" \href{https://doi.org/" + doi + "}{doi:" + tex(doi) + "}." if doi else ""))
    w(r"\end{document}")
    (out / "report.tex").write_text("\n".join(L), encoding="utf-8")
    return out / "report.tex"


def compile_pdf(tex_path: Path) -> Path | None:
    tex_path = Path(tex_path)
    engines = [["tectonic", "--keep-logs", tex_path.name], ["latexmk", "-pdf", "-interaction=nonstopmode", tex_path.name],
               ["pdflatex", "-interaction=nonstopmode", tex_path.name]]
    for cmd in engines:
        if not shutil.which(cmd[0]):
            continue
        runs = 2 if cmd[0] == "pdflatex" else 1
        for _ in range(runs):
            subprocess.run(cmd, cwd=tex_path.parent, capture_output=True, text=True, timeout=600)
        pdf = tex_path.with_suffix(".pdf")
        if pdf.exists():
            return pdf
    return None
