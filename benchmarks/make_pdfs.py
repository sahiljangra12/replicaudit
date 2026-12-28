"""Writes regression tables with known contents as PDFs (needs pdflatex). The answers go to answers.json."""
import json
import random
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent / "pdfs"
#            name          split      cols rows  se style    stars numbers-in-header two-column n-row label extra
LAYOUTS = [("booktabs", "dev", 4, 3, "below", True, True, False, "Observations", ""), ("inline", "dev", 2, 4, "beside", False, True, False, "N", ""),
           ("nohead", "dev", 3, 3, "below", True, False, False, "Observations", ""), ("ci", "dev", 3, 3, "ci", False, True, False, "Observations", ""),
           ("twocol", "dev", 3, 3, "below", True, True, True, "N", "small"),
           ("grid", "held-out", 5, 4, "below", True, True, False, "No. of observations", "small"), ("brackets", "held-out", 3, 5, "brackets", True, True, False, "Observations", ""),
           ("twotables", "held-out", 4, 3, "below", False, True, False, "N", "two"), ("ci2", "held-out", 4, 2, "ci", True, True, False, "Sample size", ""),
           ("bigsmall", "held-out", 3, 4, "below", True, True, False, "Observations", "scale")]
LABELS = ["Treatment", "Rainfall", "Log income", "Age", "Share of women", "Distance to road", "Post x Treated", "Education"]


def table(r, num, spec, out):
    name, split, C, R, style, st, heads, two, nlab, extra = spec
    dep, ns = r.choice(["Wages", "Crop yield", "Test score"]), [r.randint(300, 90000) for _ in range(C)]
    L = [r"\begin{table}[h]\centering" + (r"\small" if extra == "small" else ""), rf"\caption{{Effects on {dep.lower()}}}",
         rf"\begin{{tabular}}{{l{'c' * C}}}\hline", rf"\multicolumn{{{C + 1}}}{{l}}{{Dependent variable: {dep}}}\\"]
    L.append(" & " + " & ".join(f"({i + 1})" if heads else f"Model {chr(65 + i)}" for i in range(C)) + r"\\ \hline")
    for lab in r.sample(LABELS, R):
        cells, below = [], []
        for c in range(C):
            if c < C - 1 and r.random() < .12:
                cells.append("")
                below.append("")
                continue
            mag = r.choice([.01, 1, 40, 2500]) if extra == "scale" else 1
            b, se = r.uniform(-1, 1) * mag, r.uniform(.02, .4) * mag
            bs, ss = f"{b:,.3f}", f"{se:,.3f}"
            star = r.choice(["", "*", "**", "***"]) if st else ""
            a = {"file": name, "split": split, "table": str(num), "col": c + 1, "label": lab, "b": bs, "se": ss, "n": str(ns[c]), "stars": star, "outcome": dep}
            tb = "$" + bs.replace(",", "{,}") + (f"^{{{star}}}" if star else "") + "$"
            if style == "ci":
                lo, hi = f"{b - 1.96 * se:.3f}", f"{b + 1.96 * se:.3f}"
                a.update(se="", ci_low=lo, ci_high=hi)
                below.append(f"[${lo}$, ${hi}$]")
            else:
                below.append(("[{}]" if style == "brackets" else "({})").format(ss.replace(",", "{,}")))
            cells.append(tb + (" " + below[-1] if style == "beside" else ""))
            out.append(a)
        L.append(lab.replace("%", r"\%") + " & " + " & ".join(cells) + r"\\")
        if style != "beside":
            L.append(" & " + " & ".join(below) + r"\\")
    L += [r"\hline " + nlab + " & " + " & ".join(f"{n:,}" for n in ns) + r"\\", "R$^2$ & " + " & ".join(f"{r.uniform(.05, .8):.3f}" for _ in ns) + r"\\ \hline", r"\end{tabular}\end{table}"]
    return "\n".join(L)


def main():
    HERE.mkdir(exist_ok=True)
    ans = []
    for i, spec in enumerate(LAYOUTS):
        r = random.Random(100 + i)
        text = "In 2019 we surveyed 1,204 farms (see Section 2). The mean was 3.42 (s.d. 1.10) and grew by 0.05 per year. " * 3
        body = [table(r, k + 1, spec, ans) for k in range(2 if spec[9] == "two" else 1)]
        tex = "\\documentclass" + ("[twocolumn]" if spec[7] else "") + "{article}\\usepackage[margin=2cm]{geometry}\\pagestyle{empty}\\begin{document}\n" + text + "\n\n" + "\n\n".join(body) + "\n\n" + text + "\n\\end{document}"
        (HERE / f"{spec[0]}.tex").write_text(tex)
        subprocess.run(["pdflatex", "-interaction=batchmode", f"{spec[0]}.tex"], cwd=HERE, capture_output=True)
        for e in ("aux", "log", "tex"):
            (HERE / f"{spec[0]}.{e}").unlink(missing_ok=True)
    (HERE / "answers.json").write_text(json.dumps(ans, indent=1))
    print(len(ans), "estimates in", len(LAYOUTS), "PDFs")


if __name__ == "__main__":
    main()
