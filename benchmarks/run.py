"""Runs the benchmark and writes the measured results.

    python -m benchmarks.run [--out results.json] [--docs docs/BENCHMARK_RESULTS.md]

Exits with an error if any case is wrongly called "reproduced" by the current engine.
"""
import argparse
import datetime as dt
import json
import math
import shutil
import subprocess
from pathlib import Path

from replicaudit import __version__
from replicaudit.claims import normalise
from replicaudit.match import decide
from replicaudit.outputs import read_all
from replicaudit.verdicts import METHODOLOGY_VERSION, REPRODUCED

from .cases import cases
from .legacy_v1 import v1_authors_code
from .packages import PACKAGES, run as run_package

HERE = Path(__file__).resolve().parent
IDENTIFIED = {"reproduced", "partial", "discrepancy", "direction_differs", "sample_differs", "human_review"}


def rate(k, n):
    """k of n with a 95% Wilson interval."""
    if not n:
        return {"k": 0, "n": 0, "rate": None, "low": None, "high": None}
    z, p = 1.959964, k / n
    m, h, d = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)), 1 + z * z / n
    return {"k": k, "n": n, "rate": p, "low": max(0.0, (m - h) / d), "high": min(1.0, (m + h) / d)}


def matching(cs):
    rows = []
    for c in cs:
        r = decide(normalise(c["claim"]), read_all(c["texts"]), c["texts"])
        rows.append({"id": c["id"], "category": c["category"], "verdict": r["verdict"], "ok": r["verdict"] in c["expect"], "truth": c["true_reproduction"],
                     "rep": r["verdict"] in REPRODUCED, "v1": v1_authors_code(c["claim"], c["texts"]) == "exact" if c["claim"].get("b") else False,
                     "ident": r.get("specification") == "verified", "should": bool(c["expect"] & IDENTIFIED), "amb": "ambiguous" in c["expect"], "unsup": "unsupported" in c["expect"],
                     "dev": abs(r["numbers"]["diff_b"]) if r["verdict"] == "reproduced" else None})
    f = lambda a, b: rate(sum(1 for r in rows if a(r) and b(r)), sum(1 for r in rows if b(r)))
    cat = {}
    for r in rows:
        x = cat.setdefault(r["category"], [0, 0])
        x[0] += r["ok"]
        x[1] += 1
    return {"cases": len(rows), "as_expected": f(lambda r: r["ok"], lambda r: True),
            "false_reproduction": f(lambda r: r["rep"], lambda r: not r["truth"]), "missed_reproduction": f(lambda r: not r["rep"], lambda r: r["truth"]),
            "v1_false_reproduction": f(lambda r: r["v1"], lambda r: not r["truth"]), "v1_missed_reproduction": f(lambda r: not r["v1"], lambda r: r["truth"]),
            "model_precision": f(lambda r: r["should"], lambda r: r["ident"]), "model_recall": f(lambda r: r["ident"], lambda r: r["should"]),
            "ambiguity_detected": f(lambda r: r["verdict"] == "ambiguous", lambda r: r["amb"]), "unsupported_detected": f(lambda r: r["verdict"] == "unsupported", lambda r: r["unsup"]),
            "largest_deviation": max((r["dev"] for r in rows if r["dev"] is not None), default=None), "by_category": cat, "wrong": [r["id"] for r in rows if not r["ok"]]}


def extraction(split):
    tool = HERE.parent / "tools/extract_estimates.js"
    if not shutil.which("node") or not (HERE.parent / "tools/node_modules").exists():
        return None
    ans = [a for a in json.loads((HERE / "pdfs/answers.json").read_text()) if a["split"] == split]
    k = lambda a: (str(a["table"]), int(a["col"]), a["label"].lower(), a["b"], a.get("se") or "", a.get("ci_low") or "")
    hit = got = want = nok = 0
    for f in sorted({a["file"] for a in ans}):
        g = json.loads(subprocess.run(["node", str(tool), str(HERE / f"pdfs/{f}.pdf")], capture_output=True, text=True).stdout or "[]")
        w, g = {k(a): a for a in ans if a["file"] == f}, {k(x): x for x in g}
        both = set(w) & set(g)
        hit, got, want, nok = hit + len(both), got + len(g), want + len(w), nok + sum(w[x]["n"] == g[x]["n"] for x in both)
    return {"pdfs": len({a["file"] for a in ans}), "precision": rate(hit, got), "recall": rate(hit, want), "n_correct": rate(nok, hit)}


def end_to_end():
    rows = []
    for p in PACKAGES:
        if p[6] and not shutil.which("Rscript"):
            continue
        st = run_package(p)
        rows.append({"name": p[0], "category": p[1], "verdict": st["claims"][0]["compare"]["verdict"], "ok": st["claims"][0]["compare"]["verdict"] in p[4], "truth": p[5],
                     "finished": (st.get("authors_code") or {}).get("status") == "ran", "should_finish": p[1] in ("exact reproduction", "non-deterministic analyses")})
    return {"packages": rows, "as_expected": rate(sum(r["ok"] for r in rows), len(rows)),
            "completion": rate(sum(r["finished"] for r in rows if r["should_finish"]), sum(r["should_finish"] for r in rows)),
            "false_reproduction": rate(sum(r["verdict"] in REPRODUCED for r in rows if not r["truth"]), sum(not r["truth"] for r in rows))}


def pct(r):
    return "not measured" if not r or r["rate"] is None else f"{100 * r['rate']:.1f}% ({r['k']}/{r['n']}; {100 * r['low']:.1f}\u2013{100 * r['high']:.1f}%)"


def markdown(x):
    d, h = x["development"], x["held_out"]
    ed, eh, e = x["extraction"]["development"], x["extraction"]["held_out"], x["end_to_end"]
    L = ["# Benchmark results", "", "<!-- generated by: python -m benchmarks.run --docs docs/BENCHMARK_RESULTS.md -->", "",
         f"Engine {x['engine']}, methodology {x['methodology']}, measured {x['date']}. Each cell gives the rate, the count and a 95% Wilson interval.", "",
         "## What these numbers do and do not show", "",
         "- The cases are **simulated**. The paper's numbers come from plain linear algebra, the output from real R and statsmodels runs, and the traps are built on purpose.",
         "- Held-out cases use other data, names and sample sizes, but the **same kinds of case** as the development set. They test overfitting to particular numbers, not to unforeseen formats.",
         "- A result of 0 errors is not 0%. The interval shows how large the true rate could still be on cases like these.",
         "- **No accuracy on real papers has been measured.** The mix of cases is not the mix found in practice, so none of these rates should be quoted as ReplicAudit's accuracy.", "",
         "## Matching reported estimates to output", "", "| Measure | Development | Held out |", "|---|---|---|"]
    for k, t in (("as_expected", "Verdict as constructed"), ("false_reproduction", "Wrongly called reproduced (v2)"), ("v1_false_reproduction", "Wrongly called reproduced (old engine, v1)"),
                 ("missed_reproduction", "True reproduction missed (v2)"), ("v1_missed_reproduction", "True reproduction missed (v1)"), ("model_precision", "Model matching, precision"),
                 ("model_recall", "Model matching, recall"), ("ambiguity_detected", "Ambiguity recognised"), ("unsupported_detected", "Unsupported method recognised")):
        L.append(f"| {t} | {pct(d[k])} | {pct(h[k])} |")
    L += ["", f"Largest difference between a value called reproduced and the printed value: {max(d['largest_deviation'], h['largest_deviation']):.2g} (always inside the rounding interval).", "",
          "### By kind of case", "", "| Kind | Development | Held out |", "|---|---|---|"]
    L += [f"| {k} | {v[0]}/{v[1]} | {h['by_category'][k][0]}/{h['by_category'][k][1]} |" for k, v in sorted(d["by_category"].items())]
    L += ["", "## Reading tables from PDFs", "", "Tables typeset with LaTeX in ten layouts: standard errors below, beside or in square brackets, confidence intervals, two-column pages, two tables on a page, empty cells and thousands separators.", "",
          "| Measure | Development | Held out |", "|---|---|---|"]
    for k, t in (("precision", "Estimates read correctly, precision"), ("recall", "Estimates read correctly, recall"), ("n_correct", "Sample size attached correctly")):
        L.append(f"| {t} | {pct((ed or {}).get(k))} | {pct((eh or {}).get(k))} |")
    L += ["", "These are clean, computer-made PDFs. Journal PDFs, tables that run over several pages, merged headers and scans are harder and were not measured.", "",
          "## Whole packages, run for real", "", f"- Finding as expected: {pct(e['as_expected'])}", f"- Code that should finish did finish: {pct(e['completion'])}", f"- Wrongly called reproduced: {pct(e['false_reproduction'])}", "",
          "| Package | Kind | Finding | As expected |", "|---|---|---|---|"]
    L += [f"| {r['name']} | {r['category']} | {r['verdict']} | {'yes' if r['ok'] else 'NO'} |" for r in e["packages"]]
    L += ["", "The AI translation rows replay saved scripts. They test how a right, a wrong and a cheating script are handled, not how good a model is at writing them.", "",
          "## Not measured", "", "- Accuracy of AI reconstruction with a live model.", "- Agreement with human replicators.", "- Accuracy on published papers and their packages.",
          "- Extraction of claims from a paper's text by a model.", "- Stata, SAS, SPSS and MATLAB execution: there is no licensed installation.", "",
          "## Acceptance rules", "", "- Release needs 0 wrongly reproduced cases here; the automated tests enforce it.",
          "- Before any claim of accuracy on real papers: at least 100 estimates from 20 or more published packages, chosen before the audits are run, judged by two people without seeing ReplicAudit's findings. "
          "The upper end of the 95% interval for wrongly reproduced estimates should be below 5%.", ""]
    return "\n".join(L)


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--out")
    a.add_argument("--docs")
    a = a.parse_args()
    cs = cases()
    x = {"engine": __version__, "methodology": METHODOLOGY_VERSION, "date": dt.date.today().isoformat(), "development": matching([c for c in cs if c["split"] == "dev"]),
         "held_out": matching([c for c in cs if c["split"] != "dev"]), "extraction": {"development": extraction("dev"), "held_out": extraction("held-out")}, "end_to_end": end_to_end()}
    if a.out:
        Path(a.out).write_text(json.dumps(x, indent=1))
    if a.docs:
        Path(a.docs).write_text(markdown(x), encoding="utf-8")
    print(markdown(x).split("### By kind")[0])
    bad = x["development"]["false_reproduction"]["k"] + x["held_out"]["false_reproduction"]["k"] + x["end_to_end"]["false_reproduction"]["k"]
    wrong = x["development"]["wrong"] + x["held_out"]["wrong"] + [r["name"] for r in x["end_to_end"]["packages"] if not r["ok"]]
    if bad or wrong:
        raise SystemExit(f"{bad} incorrect reproductions; not as expected: {wrong}")


if __name__ == "__main__":
    main()
