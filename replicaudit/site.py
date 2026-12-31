"""Static website (GitHub Pages) built from the audits/ folder.

    python -m replicaudit site --audits audits --out _site [--include-drafts]

Only audits whose submission.json status is "published" appear unless --include-drafts is given.
"""
from __future__ import annotations

import html
import json
import re
import shutil
from pathlib import Path

from . import __version__
from .evidence import LIMITS, count, counts as count_findings, fmt, is_legacy, rows as claim_rows, to_csv, to_xlsx
from .review import STATES, load as load_review
from .verdicts import EXECUTION, LEGACY, METHODOLOGY_VERSION, VERDICTS, label, meaning, tone

REPO = "https://github.com/sahiljangra12/replicaudit"
API = "https://replicaudit-intake.netlify.app"
SITE_URL = "https://sahillab.com/replicaudit"  # GitHub Pages redirects the older github.io address here
E = html.escape

LOGO = ('<svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><circle cx="12" cy="12" r="10.5" stroke="currentColor" '
        'stroke-width="1.6"/><path d="M7.2 12.4l3.1 3.1 6.5-7" stroke="var(--blue)" stroke-width="2.1" '
        'stroke-linecap="round" stroke-linejoin="round"/></svg>')
SUN = ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true">'
       '<circle cx="12" cy="12" r="4.2"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>')
ICONS = {
    "fetch": '<path d="M12 3v12m0 0l-4.5-4.5M12 15l4.5-4.5M4 17v2.5A1.5 1.5 0 005.5 21h13a1.5 1.5 0 001.5-1.5V17"/>',
    "check": '<path d="M9 11.5l2.5 2.5L16 9.5"/><rect x="3.5" y="3.5" width="17" height="17" rx="4"/>',
    "stress": '<path d="M3 17l5-6 4 4 8-9"/><path d="M15 6h5v5"/>',
    "open": '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5v5l3 2"/>',
    "review": '<path d="M16 3.5l4.5 4.5L9 19.5H4.5V15z"/>',
    "lock": '<rect x="5" y="10.5" width="14" height="10" rx="2"/><path d="M8 10.5V7.5a4 4 0 018 0v3"/>',
}


def icon(name):
    return (f'<div class="icon"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" '
            f'stroke-linecap="round" stroke-linejoin="round">{ICONS[name]}</svg></div>')


MARK = {"good": "\u2713", "mixed": "?", "bad": "\u2260", "none": "\u2013"}


def pill(kind, text=None):
    """Status with a symbol and words, so that color is never the only signal."""
    t = tone(kind) if kind in VERDICTS or kind in LEGACY else {"published": "info"}.get(kind, "none")
    sym = MARK.get(t)
    return (f'<span class="pill t-{t}" title="{E(meaning(kind) if kind in VERDICTS or kind in LEGACY else (text or kind))}">'
            + (f'<i aria-hidden="true">{sym}</i>' if sym else "") + f'{E(text or label(kind))}</span>')


def page(title, body, depth=0, active="", desc="", extra_js="", body_attrs=""):
    up = "../" * depth
    nav = [("index.html", "Registry"), ("submit.html", "Audit a paper"), ("status.html", "Track a request"),
           ("methods.html", "Methods"), ("policy.html", "Policy")]
    links = "".join(
        f'<a href="{h if h.startswith("http") else up + h}"{" aria-current=page" if h == active else ""}>{E(t)}</a>'
        for h, t in nav)
    d = E(desc or "Open, automated replication audits of published empirical research.")
    return f"""<!DOCTYPE html>
<html lang="en" data-theme="light"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>{E(title)} — ReplicAudit</title>
<meta name="description" content="{d}"><meta property="og:title" content="{E(title)} — ReplicAudit">
<meta property="og:description" content="{d}"><meta property="og:image" content="https://sahillab.com/assets/social/projects/replicaudit.jpg"><meta property="og:image:width" content="1200"><meta property="og:image:height" content="630"><meta name="twitter:card" content="summary_large_image"><meta name="twitter:image" content="https://sahillab.com/assets/social/projects/replicaudit.jpg"><meta name="theme-color" content="#f5f5f7">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E%3Ccircle cx='12' cy='12' r='10.5' fill='%231d1d1f'/%3E%3Cpath d='M7.2 12.4l3.1 3.1 6.5-7' stroke='%23fff' stroke-width='2.2' fill='none' stroke-linecap='round'/%3E%3C/svg%3E">
<link rel="stylesheet" href="{up}style.css?v=30"><script src="{up}site.js"></script>{extra_js}</head>
<body{body_attrs}>
<a class="skip" href="#main">Skip to the content</a>
<nav class="nav" aria-label="Main"><div class="wrap"><a class="brand" href="{up}index.html">{LOGO}ReplicAudit</a>
<div class="nav-links" id="nav-links">{links}</div>
<button class="theme" id="theme" type="button" aria-label="Switch between light and dark">{SUN}</button>
<button class="menu" id="menu" type="button" aria-label="Menu" aria-expanded="false" aria-controls="nav-links"><svg aria-hidden="true" width="18" height="18" viewBox="0 0 18 18" stroke="currentColor" stroke-width="1.6"><path d="M2 6h14M2 12h14"/></svg></button>
</div></nav>
<main id="main" tabindex="-1">{body}</main>
<footer><div class="wrap"><div class="cols">
<div>Audits are produced by an automated pipeline and checked by a person before publication.<br>
ReplicAudit checks computational reproducibility. It does not decide whether a result is true.</div>
<div class="links"><a href="{up}index.html">Registry</a><a href="{up}submit.html">Audit a paper</a><a href="{up}methods.html">Methods</a><a href="{up}policy.html">Policy</a><a href="{REPO}">Source code</a></div></div>
<div>ReplicAudit v{__version__} · Code MIT · Audit reports CC BY 4.0 · Maintained by Sahil, Johns Hopkins University</div></div></footer>
<script src="https://sahiljangra12.github.io/assets/lab/lab-bar.js" defer></script></body></html>"""


def front_matter(text):
    meta, body = {}, text
    m = re.match(r"^---\n(.*?)\n---\n?(.*)$", text, re.S)
    if m:
        for line in m.group(1).splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip()] = v.strip()
        body = m.group(2)
    return meta, body


def md_to_html(text):
    """Small, safe Markdown subset: paragraphs, bullet lists, **bold**, *italic*, `code`, [links](url)."""
    out, para, items = [], [], []

    def inline(s):
        s = E(s)
        s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
        s = re.sub(r"\*(.+?)\*", r"<i>\1</i>", s)
        s = re.sub(r"`(.+?)`", r"<code>\1</code>", s)
        s = re.sub(r"\[(.+?)\]\((https?://[^\s)]+)\)", r'<a href="\2">\1</a>', s)
        return s

    def flush():
        if para:
            out.append("<p>" + inline(" ".join(para)) + "</p>")
            para.clear()
        if items:
            out.append("<ul>" + "".join(f"<li>{inline(i)}</li>" for i in items) + "</ul>")
            items.clear()

    for line in text.splitlines():
        s = line.strip()
        if not s:
            flush()
        elif s.startswith(("- ", "* ")):
            if para:
                flush()
            items.append(s[2:])
        elif s.startswith("#"):
            flush()
            out.append(f"<h3>{inline(s.lstrip('#').strip())}</h3>")
        else:
            para.append(s)
    flush()
    return "\n".join(out)


def load_audits(root: Path, include_drafts=False):
    audits = []
    for d in sorted(Path(root).glob("*/")):
        sj = d / "submission.json"
        if not sj.exists():
            continue
        sub = json.loads(sj.read_text())
        if sub.get("status") in ("draft",) and not include_drafts:
            continue
        aj = d / "audit.json"
        audit = json.loads(aj.read_text()) if aj.exists() else {"claims": []}
        review = front_matter((d / "review.md").read_text()) if (d / "review.md").exists() else ({}, "")
        response = front_matter((d / "author_response.md").read_text()) if (d / "author_response.md").exists() else ({}, "")
        audits.append({"dir": d, "slug": d.name, "sub": sub, "audit": audit, "review": review, "response": response,
                       "decisions": load_review(d)})
    return audits


def summarize(a):
    rs = claim_rows(a["audit"], a.get("decisions"))
    head = next((r for r in rs if r["main"]), None)
    return {"rows": rs, "head": head, "legacy": is_legacy(a["audit"]), **count_findings(rs)}


def bibtex(a):
    sub = a["sub"]
    year = (a["review"][0] or {}).get("date", sub.get("submitted", ""))[:4]
    return (f"@misc{{replicaudit_{a['slug'].replace('-', '_')},\n"
            f"  title  = {{Replication audit of: {sub.get('title')}}},\n"
            f"  author = {{{(a['review'][0] or {}).get('reviewer', 'ReplicAudit')} and ReplicAudit}},\n"
            f"  year   = {{{year}}},\n  howpublished = {{\\url{{{SITE_URL}/audits/{a['slug']}/}}}},\n"
            f"  note   = {{Audit of doi:{sub.get('doi')}, version {sub.get('version', 1)}}}\n}}")



# ------------------------------------------------------------------ pages
FIELDS = ["Ecology & biodiversity", "Climate & energy", "Environmental economics & policy",
          "Environment & health", "Agriculture & land use", "Other"]


PUBLIC = ("published", "withdrawn", "superseded")


def index_page(audits, demo=False):
    audits = [a for a in audits if a["sub"].get("status") in PUBLIC or a.get("show_in_registry")]
    sums = [summarize(a) for a in audits]
    opt = lambda vals: "".join(f"<option>{E(v)}</option>" for v in vals)
    rows, years, methods, states = [], set(), set(), set()
    for a, s in zip(audits, sums):
        sub = a["sub"]
        st, ex = sub.get("status", ""), sorted({r["execution"] for r in s["rows"] if r["execution"] and r["verdict"] != "insufficient"})
        y = str(sub.get("published") or sub.get("submitted") or "")[:4]
        m = [EXECUTION[x] for x in ex]
        ver = f" (version {sub['version']})" if sub.get("version") else ""
        years.add(y)
        methods.update(m)
        states.add(STATES.get(st, st))
        text = " ".join(str(sub.get(k) or "") for k in ("title", "authors", "journal_year", "doi", "field")).lower()
        found = ", ".join(f"{s[k]} {t}" for k, t in (("discrepancies", "differ"), ("ambiguous", "need a decision"), ("unresolved", "unresolved"), ("unsupported", "not supported")) if s[k])
        rows.append(
            f'<a class="row" href="audits/{E(a["slug"])}/index.html" data-text="{E(text)}" data-field="{E(sub.get("field") or "Other")}" '
            f'data-status="{E(STATES.get(st, st))}" data-year="{E(y)}" data-method="{E("|".join(m))}">'
            f'<div><div class="t">{E(sub.get("title") or a["slug"])}</div>'
            f'<div class="m">{E(sub.get("authors") or "")} · {E(sub.get("journal_year") or "")} · {E(sub.get("field") or "")}</div></div>'
            f'<div><b style="font-size:20px">{s["reproduced"]}/{s["total"]}</b> <span class="small">reproduced</span><div class="small">{E(found)}</div></div>'
            f'<div style="display:flex;flex-direction:column;gap:6px;align-items:flex-start">{pill(st, STATES.get(st, st) + ver)}'
            f'<span class="small">{"Evidence available" if any(r["selected"] for r in s["rows"]) else "No located evidence"}</span></div>'
            f'<div class="chev" aria-hidden="true">›</div></a>')
    listing = "".join(rows) or ('<div class="empty"><div class="h3" style="margin-bottom:8px">No published audits yet.</div>'
                                'Audits appear here once they have been reviewed and published with their report.<br><br>'
                                '<a class="btn small" href="submit.html">Audit the first paper</a></div>')
    total = lambda k: sum(s[k] for s in sums)
    stats = f"""<section class="sec alt tight"><div class="wrap wide"><div class="grid g4">
<div class="card stat reveal"><div class="num">{len(audits)}</div><div class="lbl">papers audited</div></div>
<div class="card stat reveal"><div class="num">{total("total")}</div><div class="lbl">reported estimates submitted</div></div>
<div class="card stat reveal"><div class="num green">{total("reproduced")}</div><div class="lbl">reproduced by the authors' own code, at the printed precision</div></div>
<div class="card stat reveal"><div class="num">{total("unresolved") + total("unsupported") + total("ambiguous")}</div><div class="lbl">undecided: not located, not supported or in need of a decision</div></div>
</div></div></section>

""" if audits else ""
    more = "".join(f'<select class="field-in" data-filter="{k}" aria-label="{lab}"><option value="">{anyx}</option>{opt(sorted(v))}</select>'
                   for k, lab, anyx, v in (("status", "Filter by review status", "Any status", states), ("method", "Filter by how it was checked", "Any method", methods),
                                           ("year", "Filter by year", "Any year", years))) if audits else ""
    fields = sorted({a["sub"].get("field") or "Other" for a in audits})
    demo_link = '<p class="small reveal" style="margin-top:22px">New here? <a href="example/index.html">See an example audit</a>, made with simulated data.</p>' if demo else ""
    body = f"""
<section class="sec center" style="padding-top:110px"><div class="wrap">
<p class="eyebrow reveal">Open replication registry</p>
<h1 class="display reveal">Does the published<br>result hold up?</h1>
<p class="lead reveal">Paste a paper's DOI. ReplicAudit looks for its data and code, runs the authors' analysis, and checks whether the reported numbers come out of the same model, with the evidence for each one. Free and open.</p>
<div class="btns reveal"><a class="btn" href="submit.html">Audit a paper</a><a class="btn secondary" href="methods.html">Read the protocol</a></div>
{demo_link}
</div></section>

{stats}<section class="sec"><div class="wrap wide">
<div class="head-row"><div><p class="eyebrow">Registry</p><h2 class="h2">Every audit, in the open.</h2></div>
<a class="link-arrow" href="methods.html#verdicts">How verdicts are defined</a></div>
<div class="search"><input class="field-in" id="q" type="search" placeholder="Search by title, author, journal or DOI" aria-label="Search the registry">
<select class="field-in" data-filter="field" aria-label="Filter by field" style="max-width:280px"><option value="">All fields</option>{opt(fields)}</select>{more}</div>
<div class="list">{listing}<div class="empty" id="nomatch" role="status" style="display:none">No audits match your search.</div></div>
</div></section>

<section class="sec alt"><div class="wrap wide">
<div class="center" style="margin-bottom:48px"><p class="eyebrow">How it works</p><h2 class="h1">From paper to verdict.<br>Nothing hidden.</h2></div>
<div class="grid g3">
<div class="card reveal">{icon("fetch")}<h3>Fetch and fingerprint.</h3><p>The replication package is downloaded from its repository, archives are unpacked, and every file gets a SHA-256 checksum, so anyone can confirm they are auditing the same files.</p></div>
<div class="card reveal">{icon("check")}<h3>Check the model, then the number.</h3><p>The authors' own code is run. An estimate counts as reproduced only when it comes from the right variable and outcome, and its coefficient, standard error and sample size match what the paper prints.</p></div>
<div class="card reveal">{icon("stress")}<h3>See how the headline moves.</h3><p>The main estimate is re-computed under other defensible choices of controls, sample and standard errors. Every attempt is listed. There is no pass mark.</p></div>
<div class="card reveal">{icon("review")}<h3>Reviewed by a person.</h3><p>No audit is published automatically. A named reviewer checks the claims, the scripts and the robustness variants, and writes an assessment.</p></div>
<div class="card reveal">{icon("open")}<h3>A full report.</h3><p>Every published audit comes with its evidence, charts and a typeset PDF report, with concrete suggestions for the authors and for readers.</p></div>
<div class="card reveal">{icon("lock")}<h3>Open to checking.</h3><p>Each audit has a manifest with checksums, software versions and every change made to run the code. Uploaded files are never published.</p></div>
</div></div></section>

<section class="sec"><div class="wrap wide"><div class="grid g3">
<div class="card"><h3 style="margin-top:0">What it can check</h3><p>Regression results from R and Python code: linear, weighted, logit, Poisson, fixed effects, instrumental variables and Cox models. <a href="methods.html#support">The full list</a></p></div>
<div class="card"><h3 style="margin-top:0">What it cannot tell you</h3><p>Whether a finding is true, causal or honest. It cannot run Stata or SAS, or use data you do not have. A number it cannot find is not an error in the paper.</p></div>
<div class="card"><h3 style="margin-top:0">What happens to your files</h3><p>Uploads are used for the audit, then deleted. The results are public, so please do not send confidential or unpublished work. <a href="policy.html#data">More</a></p></div>
</div></div></section>

<section class="sec alt center"><div class="wrap">
<h2 class="h1 reveal">Have a paper in mind?</h2>
<p class="lead reveal">Authors, referees, students and readers can all request an audit. Usually the DOI is all it takes.</p>
<div class="btns reveal"><a class="btn" href="submit.html">Audit a paper</a></div>
</div></section>"""
    return page("Registry", body, 0, "index.html")


def _svg(W, H, label, parts):
    return f'<div class="scrollx" tabindex="0" role="group" aria-label="{E(label)}. Scrolls sideways on small screens."><svg viewBox="0 0 {W} {H}" width="100%" role="img" aria-label="{E(label)}">{"".join(parts)}</svg></div>'


def spec_chart(base, variants):
    ok = [v for v in variants if v.get("b") is not None and v.get("se")]
    if not ok or not base or base.get("b") is None or not base.get("se"):
        return ""
    rows = [("Starting specification", base["b"], base["se"], False)] + [(v["name"], v["b"], v["se"], v.get("changes_estimand")) for v in ok]
    lo = min(min(b - 1.96 * s for _, b, s, _ in rows), 0)
    hi = max(max(b + 1.96 * s for _, b, s, _ in rows), 0)
    pad = (hi - lo) * 0.08 or 0.01
    lo, hi = lo - pad, hi + pad
    W, L, R, rh = 900, 300, 24, 32
    H = rh * len(rows) + 58
    x = lambda v: L + (v - lo) / (hi - lo) * (W - L - R)
    p = [f'<line x1="{x(0):.1f}" y1="6" x2="{x(0):.1f}" y2="{H-46}" stroke="currentColor" opacity=".25" stroke-dasharray="3 4"/>']
    for i, (name, b, s, other) in enumerate(rows):
        y = 20 + i * rh
        same = (b > 0) == (base["b"] > 0)
        col = "var(--ink)" if i == 0 else ("var(--blue)" if same else "var(--red)")
        p.append(f'<g><title>{E(str(name))}: {fmt(b)}, standard error {fmt(s)}</title><text x="{L-16}" y="{y+5}" text-anchor="end" font-size="14" font-weight="{600 if i == 0 else 400}">{E(str(name))[:40]}</text>'
                 f'<line x1="{x(b-1.96*s):.1f}" y1="{y}" x2="{x(b+1.96*s):.1f}" y2="{y}" stroke="{col}" stroke-width="3" stroke-linecap="round" opacity=".85"/>'
                 f'<circle cx="{x(b):.1f}" cy="{y}" r="6" fill="{"var(--card)" if other else col}" stroke="{col if other else "var(--card)"}" stroke-width="2"/></g>')
    ticks = [lo + pad, hi - pad] + ([0] if min(x(0) - x(lo), x(hi) - x(0)) > 70 else [])
    p += [f'<text class="axis" x="{x(t):.1f}" y="{H-26}" text-anchor="middle" font-size="12">{t:.3g}</text>' for t in ticks]
    p.append(f'<text class="axis" x="{(L + W - R) / 2:.0f}" y="{H-6}" text-anchor="middle" font-size="12">Estimate, in the units of the outcome</text>')
    legend = ('<div class="legend"><span><i style="background:var(--ink)"></i>Starting specification</span>'
              '<span><i style="background:var(--blue)"></i>Same sign</span><span><i style="background:var(--red)"></i>Opposite sign</span>'
              '<span><i style="border:2px solid var(--blue);width:7px;height:7px"></i>Hollow: answers a different question</span><span>Lines: ±1.96 standard errors</span></div>')
    return '<div class="chart">' + legend + _svg(W, H, "Estimates under alternative specifications", p) + "</div>"


def comparison_chart(rs):
    """Every located estimate against the paper, on one scale: the paper's standard error."""
    from .figures import comparison_rows
    rows = comparison_rows(rs)
    if not any(r["dev"] is not None for r in rows):
        return ""
    ext = [abs(r["dev"]) + 1.96 * (r["ratio"] or 0) for r in rows if r["dev"] is not None] + [1.96]
    lim = min(8.0, max(ext) * 1.12)
    W, L, R, rh = 900, 130, 30, 30
    H = rh * len(rows) + 62
    x = lambda v: L + (max(-lim, min(lim, v)) + lim) / (2 * lim) * (W - L - R)
    col = {"good": "var(--green)", "mixed": "var(--amber)", "bad": "var(--red)", "none": "var(--ink-2)"}
    p = [f'<line x1="{x(0):.1f}" y1="6" x2="{x(0):.1f}" y2="{H - 46}" stroke="currentColor" opacity=".35"/>']
    for i, r in enumerate(rows):
        y = 24 + i * rh
        p.append(f'<text x="{L - 14}" y="{y + 5}" text-anchor="end" font-size="13" font-family="var(--mono)">{E(r["id"][:14])}</text>')
        if r["dev"] is None:
            p.append(f'<text x="{L + 6}" y="{y + 5}" font-size="13" class="axis" font-style="italic">no located value</text>')
            continue
        p.append(f'<g><title>{E(r["id"])}: computed minus paper is {r["dev"]:.3g} paper standard errors</title>'
                 f'<line x1="{x(-1.96):.1f}" y1="{y}" x2="{x(1.96):.1f}" y2="{y}" stroke="currentColor" opacity=".16" stroke-width="12"/>'
                 + (f'<line x1="{x(r["dev"] - 1.96 * r["ratio"]):.1f}" y1="{y}" x2="{x(r["dev"] + 1.96 * r["ratio"]):.1f}" y2="{y}" stroke="{col[r["tone"]]}" stroke-width="3" stroke-linecap="round"/>' if r["ratio"] else "")
                 + f'<circle cx="{x(r["dev"]):.1f}" cy="{y}" r="6" fill="{col[r["tone"]]}" stroke="var(--card)" stroke-width="2"/></g>')
    p += [f'<text class="axis" x="{x(t):.1f}" y="{H - 26}" text-anchor="middle" font-size="12">{t:+.3g}</text>' for t in (-lim, -1.96, 1.96, lim) if abs(t) == 1.96 or lim > 2.9]
    p.append(f'<text class="axis" x="{x(0):.1f}" y="{H - 26}" text-anchor="middle" font-size="12">paper</text>')
    p.append(f'<text class="axis" x="{(L + W - R) / 2:.0f}" y="{H - 6}" text-anchor="middle" font-size="12">Computed minus paper, in the paper\'s standard errors</text>')
    legend = ('<div class="legend"><span><i style="background:currentColor;opacity:.2;border-radius:2px"></i>Paper: ±1.96 standard errors</span>'
              '<span>Point and line: computed estimate ±1.96 standard errors</span></div>')
    return '<div class="chart" style="margin-top:20px">' + legend + _svg(W, H, "Computed estimates compared with the paper", p) + "</div>"


IDENT = {"variable": "Variable", "outcome": "Outcome", "estimator": "Estimation method", "label": "Table or model label", "specification": "Formula", "fixed_effects": "Fixed effects",
         "cluster": "Clustering", "sample": "Sample", "weights": "Weights"}
IDENT_TXT = {"match": "\u2713 confirmed in the output", "mismatch": "\u2260 differs", "unknown": "\u2013 could not be confirmed"}


def _kv(items):
    return '<dl class="ekv">' + "".join(f"<div><dt>{k}</dt><dd>{v}</dd></div>" for k, v in items if v not in (None, "")) + "</dl>"


def evidence_panel(a, r):
    """Everything behind one finding: where the paper prints it, what was computed, from which model, and why."""
    from .numeric import parse
    c, s, x, base = r["claim"], r["selected"], r["explanation"], f"{REPO}/blob/main/audits/{a['slug']}"
    if not x:
        return f'<p class="small" style="margin:0">{E(r["meaning"])} This audit was made under protocol v1, which did not record evidence for each estimate.</p>'
    where = ", ".join(f"{n} {E(str(c[k]))}" for k, n in (("table", "Table"), ("figure", "Figure"), ("panel", "panel"), ("column", "column"), ("page", "page")) if c.get(k)) or "Not stated"
    p = parse(r["b"])
    left = [("In the paper", where), ("Reported", E(f"{r['b']}{r['stars']}" + (f" (se {r['se']})" if r["se"] else "") + (f", N = {count(r['n'])}" if r["n"] else ""))),
            ("Which means", f"a value between {p.lo} and {p.hi}" if p and not p.inequality else None),
            ("Computed", E(f"{fmt(r['got'].get('b'), r['b'])} (se {fmt(r['got'].get('se'), r['se'])}), N = {count(r['got'].get('n'))}") if r["got"].get("b") is not None else "Not located"),
            ("Difference", (fmt(r["diff"], r["b"]) + (f" ({r['diff_in_se']:+.2g} paper standard errors)" if r["diff_in_se"] is not None else "")) if r["diff"] is not None else None),
            ("How", E(r["execution_text"])), ("Extraction notes", E(c.get("extraction_notes") or ""))]
    model = [("Outcome", E(s.get("outcome") or "")), ("Coefficient", E(s.get("term") or "")), ("Method", E(s.get("estimator") or "")), ("Formula", f"<code>{E(s['formula'])}</code>" if s.get("formula") else None),
             ("N", count(s.get("n")) + (f" <span class='sub'>({E(s['n_from'])})</span>" if s.get("n_from") not in (None, "printed") else "") if s.get("n") else None),
             ("Fixed effects", E(s.get("fixed_effects") or "")), ("Standard errors", E(s.get("variance") or "")), ("Weights", E(s.get("weights") or "")), ("Subset", E(s.get("subset") or "")),
             ("Location", E(f"{s.get('file')}, line {s.get('line')}") if s else None)] if s else []
    h = [f'<p class="ev-lead"><b>{E(r["label"])}.</b> {E(r["meaning"])}</p>']
    if r["reviewed"]:
        d = r["reviewed"]
        h.append(f'<div class="note blue" style="margin:0 0 14px"><b>Reviewer {E(d["reviewer"])}, {E(d["date"])}:</b> {E({"confirm": "agrees with the automated finding", "change": "changed the finding", "unresolved": "left it open"}[d["decision"]])}.'
                 + (f' Automated finding: {E(label(r["automated"]))}.' if r["automated"] and r["automated"] != r["verdict"] else "") + (f" {E(d['comment'])}" if d.get("comment") else "")
                 + (" Reviewers disagreed; every decision is in the audit record." if r["disagreement"] else "") + "</div>")
    h.append('<div class="ev-grid"><div><h4>Paper and result</h4>' + _kv(left) + "</div>")
    if model:
        h.append("<div><h4>Model in the output</h4>" + _kv(model) + "</div>")
    h.append("</div>")
    if s.get("identity"):
        h.append('<h4>Is it the same model?</h4><ul class="idents">' + "".join(f"<li><b>{IDENT.get(k, k)}</b> {IDENT_TXT[v]}</li>" for k, v in s["identity"].items() if v != "unknown" or k in ("variable", "outcome") or c.get(k)) + "</ul>")
    if s.get("snippet"):
        h.append(f"<h4>Line in the output</h4><pre tabindex='0'>{E(s['snippet'])}</pre>")
    for hit in (r["finding"].get("loose_hits") or [])[:5]:
        h.append(f"<h4>{E(hit['file'])}, line {hit['line']}</h4><pre tabindex='0'>{E(hit['snippet'])}</pre>")
    if not s and r["candidates"]:
        h.append(f"<h4>Candidates ({r['finding'].get('candidates_total', len(r['candidates']))})</h4><ol class='cand-list'>" + "".join(
            f"<li><b>{E(k['term'])} = {E(k['b'])}</b> (se {E(str(k['se']))}), outcome {E(k['outcome'] or 'not stated')}, {E(k['estimator'] or 'method not stated')}, N {count(k['n'])}"
            f"<div class='sub'>{E(k['file'])}, line {k['line']}{' · ' + E(k['formula']) if k.get('formula') else ''}</div></li>" for k in r["candidates"]) + "</ol>")
    h.append("<h4>Reasoning</h4>" + _kv([("Tested", E(x.get("tested", ""))), ("Expected", E(x.get("expected", ""))), ("Observed", E(x.get("observed", ""))), ("What differs", E(x.get("differs", ""))),
                                          ("Still uncertain", "<br>".join(E(u) for u in x.get("uncertainty") or [])), ("Next step", E(x.get("action", "")))]))
    rec = c.get("reconstruction")
    links = []
    if c.get("script"):
        links.append(f'<a href="{base}/scripts/{E(c["script"])}">Reconstruction script</a>')
    ac = a["audit"].get("authors_code") or {}
    if s.get("file") and not (a["audit"].get("published_without")) and (a["dir"] / "authors_run" / s["file"]).exists():
        links.append(f'<a href="{base}/authors_run/{E(s["file"])}#L{s.get("line")}">Full output</a>')
    if ac.get("ran"):
        links.append(f'<a href="{base}/authors_run/run_log.txt">Execution log</a>')
    links.append('<a href="../../methods.html#verdicts">Methodology</a>' if not a.get("demo") else '<a href="../methods.html#verdicts">Methodology</a>')
    if rec and r["finding"].get("method") != "ai_rebuild":
        h.append(f'<p class="small">A separate AI reconstruction: {E(label(rec["verdict"]).lower())}. It does not change the finding above.</p>')
    if a.get("demo"):
        links = [y for y in links if REPO not in y]
    return "".join(h) + f'<p class="small ev-links">{" · ".join(links)}</p>'


def audit_page(a):
    sub, au, demo = a["sub"], a["audit"], a.get("demo")
    s = summarize(a)
    rs, depth = s["rows"], 1 if demo else 2
    rmeta, rbody = a["review"]
    pkg, env = sub.get("package") or {}, au.get("environment") or {}
    doi = (sub.get("doi") or "").replace("https://doi.org/", "").replace("doi:", "")
    st = sub.get("status", "")
    ran = au.get("authors_code") or {}
    out = []
    state = {"published": "Replication audit", "withdrawn": "Replication audit · Withdrawn", "superseded": "Replication audit · Superseded"}.get(st, "Replication audit · Unreviewed")
    note = ""
    if demo:
        state, note = "Example audit", '<div class="note blue" style="max-width:680px;margin:26px auto 0"><b>This is a demonstration.</b> The paper does not exist and the data are simulated. The code was really run, and the findings below are what ReplicAudit reported.</div>'
    elif st in ("withdrawn", "superseded"):
        last = next((h for h in reversed(a["decisions"]["history"]) if h["to"] == st), {})
        new = f' <a href="../{E(sub["replaced_by"])}/index.html">See the newer audit.</a>' if sub.get("replaced_by") else ""
        note = f'<div class="note red-note" style="max-width:680px;margin:26px auto 0"><b>This audit was {st}</b> on {E(last.get("date", ""))}. {E(last.get("note", ""))}{new}</div>'
    elif st != "published" and rs:
        note = '<div class="note amber" style="max-width:680px;margin:26px auto 0"><b>Automated result, not yet reviewed.</b> A person checks every audit before it is published with its full report. Please do not cite it yet.</div>'
    elif sub.get("error"):
        note = f'<div class="note amber" style="max-width:680px;margin:26px auto 0;text-align:left"><b>This audit did not run: {E(st)}.</b> {E(sub["error"])}</div>'
    out.append(f"""<section class="sec center" style="padding-bottom:64px"><div class="wrap">
<p class="eyebrow">{state}</p>
<h1 class="h1">{E(sub.get("title") or a["slug"])}</h1>
<p class="lead" style="font-size:19px">{E(sub.get("authors") or "")} · <i>{E(sub.get("journal_year") or "")}</i>{'' if demo else f'<br><a href="https://doi.org/{E(doi)}">doi:{E(doi)}</a>'}</p>
{('<div class="btns"><a class="btn" href="report.pdf">Download the report (PDF)</a></div>' if a.get("has_pdf") else "")}{note}
</div></section>""")

    if rs:
        tiles = [("total", "", "estimates submitted"), ("evaluated", "", "could be evaluated"), ("reproduced", "green", "reproduced" + (" (protocol v1)" if s["legacy"] else " by the authors' code")),
                 ("discrepancies", "red", "discrepancies"), ("ambiguous", "", "need a person's decision"), ("reconstructed", "", "agree in an AI reconstruction"),
                 ("unsupported", "", "use a method that is not supported"), ("unresolved", "", "unresolved")]
        cards = "".join(f'<div class="card stat"><div class="num {c if s[k] else ""}">{s[k]}</div><div class="lbl">{t}</div></div>' for k, c, t in tiles)
        out.append(f'<section class="sec alt tight" id="summary"><div class="wrap wide"><h2 class="vh">Summary</h2><div class="grid g4 tiles">{cards}</div>'
                   '<p class="small" style="margin-top:14px">These counts are separate on purpose. They are not a score, and they say nothing about the quality of the research.</p>')
        from .suggest import strip_suggestions
        if strip_suggestions(rbody).strip():
            out.append(f'<div class="card" style="margin-top:20px"><p class="eyebrow muted" style="font-size:14px">Reviewer’s assessment</p>'
                       f'<div class="article" style="margin:0;max-width:none">{md_to_html(strip_suggestions(rbody))}</div>'
                       f'<p class="small" style="margin-top:14px">{E(rmeta.get("reviewer", "—"))} · {E(rmeta.get("date", ""))}</p></div>')
        ometa, obody = a["response"]
        if obody.strip():
            out.append(f'<div class="card" style="margin-top:20px"><p class="eyebrow muted" style="font-size:14px">Response from the authors</p>'
                       f'<div class="article" style="margin:0;max-width:none">{md_to_html(obody)}</div><p class="small" style="margin-top:14px">{E(ometa.get("author", ""))} · {E(ometa.get("date", ""))}</p></div>')
        for t in (au.get("note"), au.get("ai_withheld")):
            if t:
                out.append(f'<div class="note blue" style="margin-top:20px">{E(t)}</div>')
        out.append("</div></section>")

        body = []
        for i, r in enumerate(rs):
            g = r["got"]
            pb = f"{E(str(r['b']))}{E(r['stars'])}" + (f"<div class='sub'>({E(str(r['se']))})</div>" if r["se"] else "")
            mine = f"{fmt(g.get('b'), r['b'])}<div class='sub'>({fmt(g.get('se'), r['se'])})</div>" if g.get("b") is not None else "—"
            head = ' <span class="pill t-info" style="padding:2px 8px;font-size:11px">Headline</span>' if r["main"] else ""
            body.append(f"<tr id='{E(r['id'])}'><td class='mono'>{E(r['id'])}</td><td class='desc'>{E(r['description'])}{head}</td>"
                        f"<td class='n' data-l='Paper'>{pb}</td><td class='n' data-l='Computed'>{mine}</td><td class='n' data-l='N paper / computed'>{count(r['n'])}<div class='sub'>{count(g.get('n'))}</div></td>"
                        f"<td>{pill(r['verdict'])}<div class='sub'>{E(r['how'])}</div></td>"
                        f"<td><button class='btn small secondary ev-btn' type='button' aria-expanded='false' aria-controls='ev{i}'>Show evidence<span class='vh'> for {E(r['id'])}</span></button></td></tr>"
                        f"<tr class='ev' id='ev{i}'><td colspan='7'><div class='ev-in'>{evidence_panel(a, r)}</div></td></tr>")
        out.append(f"""<section class="sec" id="estimates"><div class="wrap wide">
<div class="head-row"><div><p class="eyebrow">Findings</p><h2 class="h2">Every estimate, with its evidence.</h2></div>
<a class="link-arrow" href="{"../" * depth}methods.html#verdicts">Verdict definitions</a></div>
<div class="table" tabindex="0" role="region" aria-label="Estimates"><table class="est"><thead><tr><th scope="col">ID</th><th scope="col">Estimate</th><th scope="col" class="n">Paper</th><th scope="col" class="n">Computed</th>
<th scope="col" class="n">N paper / computed</th><th scope="col">Finding</th><th scope="col"><span class="vh">Evidence</span></th></tr></thead><tbody>{"".join(body)}</tbody></table></div>
{comparison_chart(rs)}
<p class="small" style="margin-top:12px">Standard errors in parentheses. Marks such as *** are the paper's own. ReplicAudit adds none, because their meaning depends on the test the authors used.</p>
</div></section>""")

    if au.get("consistency"):
        items = "".join(f'<li><b>{E(f["class_label"])}</b> <span class="mono">{E(", ".join(f["claims"][:8]))}{" …" if len(f["claims"]) > 8 else ""}</span><br>{E(f["finding"])}<div class="small">{E(f["evidence"])}</div></li>' for f in au["consistency"])
        out.append(f"""<section class="sec alt" id="consistency"><div class="wrap wide"><p class="eyebrow">The paper's own numbers</p><h2 class="h2" style="margin-bottom:10px">Do they agree with each other?</h2>
<p class="sub" style="margin:0 0 24px;max-width:760px">These checks use only what the paper prints and allow for rounding. A flag is a question for the authors, not a judgement of them. It can also come from a misread table.</p>
<div class="card"><ul class="sugg">{items}</ul></div></div></section>""")

    if ran:
        logs = not au.get("published_without") and not demo
        trs = "".join(f"<tr><td class='mono'>{E(r['script'])}</td><td class='n'>{E(str(r['exit']))}</td><td class='n'>{E(str(r['seconds']))} s</td>"
                      + (f"<td><a href=\"{REPO}/blob/main/audits/{a['slug']}/authors_run/{E(r['stdout'])}\">output</a> · <a href=\"{REPO}/blob/main/audits/{a['slug']}/authors_run/{E(r['stderr'])}\">messages</a></td>"
                         if logs and r.get("stdout") else "<td class='sub'>" + ("kept private" if au.get("published_without") else "") + "</td>") + "</tr>" for r in ran.get("ran", []))
        status_txt = {"ran": "ran without errors", "ran with errors": "stopped with an error in at least one script", "needs translation": "is Stata, which this server cannot run",
                      "no code": "was not found in the package", "unsupported language": "is in a language this server cannot run"}.get(ran.get("status"), ran.get("status", ""))
        how = EXECUTION.get(ran.get("execution"))
        ch = "".join(f"<li><span class='mono'>{E(c['file'])}, line {c['line']}</span><pre>- {E(c['before'])}\n+ {E(c['after'])}</pre></li>" for c in ran.get("changes") or [])
        inst = ran.get("installed") or {}
        facts = [how, f"Installed first: {', '.join(inst['requested'])} ({inst.get('from')})." if inst.get("requested") else None,
                 "It ran without network access, under its own user with no privileges." if ran.get("isolation") == "namespace" else None,
                 "It draws random numbers without a seed." + (" A second run gave the same estimates." if (ran.get("replay") or {}).get("done") and not ran["replay"]["changed"] else "") if (ran.get("randomness") or {}).get("unseeded") else None,
                 "Not run, in other languages: " + ", ".join(f"{len(v)} {k} file{'' if len(v) == 1 else 's'}" for k, v in ran["not_run"].items()) + "." if ran.get("not_run") else None, ran.get("reason")]
        out.append(f"""<section class="sec" id="code"><div class="wrap wide">
<p class="eyebrow">Code and environment</p><h2 class="h2" style="margin-bottom:12px">What was run.</h2>
<p class="sub" style="max-width:760px;margin:0 0 14px">The authors' {E(ran.get("language") or "")} code {E(status_txt)}. {ran.get("found", 0)} of {len(rs)} reported estimates could be located in its output.</p>
<ul class="facts">{"".join(f"<li>{E(f if f.endswith('.') else f + '.')}</li>" for f in facts if f)}</ul>
{('<div class="table"><table><thead><tr><th scope="col">Script</th><th scope="col" class="n">Exit code</th><th scope="col" class="n">Time</th><th scope="col"><span class="vh">Logs</span></th></tr></thead><tbody>' + trs + "</tbody></table></div>") if trs else ""}
{f'<details class="more"><summary>Every change made to the code ({len(ran["changes"])})</summary><ul class="facts">{ch}</ul></details>' if ch else ""}
</div></section>""")

    for r in rs:
        R = r["claim"].get("robustness") or {}
        if not R.get("variants"):
            continue
        m, vs = R.get("summary") or {}, R["variants"]
        vr = "".join(
            f"<tr><td><b style='font-weight:600'>{E(str(v.get('name')))}</b><div class='sub'>{E(str(v.get('why') or ''))}</div></td>"
            f"<td class='sub'>{E(str(v.get('assumption') or '—'))}</td><td>{'Yes' if v.get('changes_estimand') else 'No'}</td>"
            + (f"<td class='n'>{fmt(v.get('b'))}</td><td class='n'>{fmt(v.get('se'))}</td><td class='n'>{E(str(v.get('n', '')))}</td></tr>" if v.get("b") is not None else "<td colspan='3' class='sub'>did not run</td></tr>") for v in vs)
        text = (f"{m['n']} of {len(vs)} variants ran. The estimate kept its sign in {m.get('n_same_sign', '—')} of them and ranged from {fmt(m['min_b'])} to {fmt(m['max_b'])}. "
                "This describes how much the number depends on these choices. It is not a pass or a fail.") if m.get("n") else "None of the variants ran."
        out.append(f"""<section class="sec alt" id="sensitivity"><div class="wrap wide">
<p class="eyebrow">Sensitivity</p><h2 class="h2" style="margin-bottom:10px">How much does it move?</h2>
<p class="sub" style="margin:0 0 28px;max-width:760px">{E(r['id'])}: {E(r['description'])}. {E(text)} The variants were written by an AI model after seeing the data, so they are exploratory.</p>
{spec_chart(r["claim"].get("robust_base") or r["got"], vs)}
<div class="table" tabindex="0" role="region" aria-label="Alternative specifications"><table><thead><tr><th scope="col">Alternative</th><th scope="col">Assumption tested</th><th scope="col">Different question?</th><th scope="col" class="n">b</th><th scope="col" class="n">se</th><th scope="col" class="n">N</th></tr></thead><tbody>{vr}</tbody></table></div>
</div></section>""")

    from .suggest import auto_suggestions, reviewer_suggestions
    auto, mine = auto_suggestions(au, sub, rs), reviewer_suggestions(rbody)
    area_name = {"Estimates": "Reported estimates", "Robustness": "Sensitivity", "Package": "Replication package", "Readers": "For readers"}
    cards = []
    for area in ("Estimates", "Robustness", "Package", "Readers"):
        items = [x for x in auto if x["area"] == area]
        if items:
            cards.append(f'<div class="card"><p class="eyebrow muted" style="font-size:14px">{area_name[area]}</p><ul class="sugg">'
                         + "".join(f'<li>{E(x["text"])}<div class="small">{E(x["why"])}</div></li>' for x in items) + "</ul></div>")
    if mine:
        cards.append('<div class="card"><p class="eyebrow muted" style="font-size:14px">From the reviewer</p><ul class="sugg">' + "".join(f"<li>{E(x)}</li>" for x in mine) + "</ul></div>")
    if cards and rs:
        out.append(f"""<section class="sec alt" id="suggestions"><div class="wrap wide">
<p class="eyebrow">Suggestions</p><h2 class="h2" style="margin-bottom:10px">What would make this easier to verify.</h2>
<p class="sub" style="margin:0 0 28px;max-width:760px">Each suggestion states the finding it rests on. Automatic suggestions come from fixed rules; the reviewer's are listed separately.</p>
<div class="grid g2" style="align-items:start">{"".join(cards)}</div></div></section>""")

    ext = au.get("extraction") or {}
    prov = [("Audit", E(f"{au.get('audit_id')} · methodology {au.get('methodology_version')}") if au.get("audit_id") else ("Protocol v1" if rs else None)),
            ("Paper", None if demo else f'<a href="https://doi.org/{E(doi)}">doi:{E(doi)}</a>'),
            ("Replication package", ("Uploaded file, kept private: " + E(pkg.get("file") or "")) if str(pkg.get("source", "")).startswith("upload://")
             else (f'<a href="{E(pkg.get("resolved_url") or pkg.get("source") or "")}">{E(pkg.get("source") or "—")}</a>' if str(pkg.get("resolved_url") or pkg.get("source")).startswith("http") else E(pkg.get("source") or "—"))),
            ("Version", f'<span class="mono">{E(str(pkg.get("version") or pkg.get("commit") or "—"))}</span>'),
            ("Files fingerprinted", f'{len(pkg.get("manifest", []))} files · SHA-256 of manifest <span class="mono">{E(pkg.get("package_sha256", "")[:20])}…</span>' if pkg.get("package_sha256") else None),
            ("Supplementary files", E(", ".join((x.get("file") or x.get("source", "")) for x in sub.get("supplement") or [] if isinstance(x, dict))) if isinstance(sub.get("supplement"), list) else None),
            ("Archives unpacked", E(", ".join(pkg.get("unpacked") or []))),
            ("Estimates listed by", {"pdf_tables": "the PDF table reader (no AI)", "model": "the model, from the paper"}.get(rs[0]["claim"].get("source"), "the submitter") if rs else None),
            ("Estimates in the PDFs", f"{ext['estimates_in_pdfs']} found, {ext['checked']} checked" + (f" (left out: {E(ext['left_out'])})" if ext.get("left_out") else "") if ext else None),
            ("AI model", E(au.get("model") or ("none" if au.get("backend") in (None, "none") else au.get("backend"))) if rs else None),
            ("Software", E(" · ".join(x for x in (f"ReplicAudit {env.get('replicaudit')}", f"Python {env.get('python')}", env.get("R"), env.get("platform")) if x)) if env else None),
            ("Run", E(f"{au.get('started', '')} · {au.get('llm_calls', 0)} model calls" + (f" · {au['resources']['wall_seconds']:.0f} s" if au.get("resources") else "")) if rs else None),
            ("Request", (f'<a href="{E(sub.get("issue_url") or "")}">#{sub["issue"]}</a>' if sub.get("issue") else "") + (" · " + E(sub["relationship"]) if sub.get("relationship") else "")),
            ("Public record", None if demo else f'<a href="{REPO}/tree/main/audits/{a["slug"]}">Files on GitHub</a>')]
    hist = "".join(f"<li>{E(h['date'])}: {E(STATES.get(h['to'], h['to']))}{(' as version ' + str(h['version'])) if h['to'] == 'published' else ''}, by {E(h['by'])}. {E(h.get('note') or '')}</li>" for h in a["decisions"]["history"])
    dl = [(f, t) for f, t in (("results.csv", "Estimates (CSV)"), ("results.xlsx", "Estimates (Excel)"), ("audit.json", "All findings (JSON)"), ("manifest.json", "Manifest (JSON)"), ("report.html", "Plain report (HTML)"),
                              ("report.tex", "Report (LaTeX)"), ("bundle.zip", "Reproducibility bundle (ZIP)")) if f in a.get("downloads", ())]
    out.append(f"""<section class="sec" id="provenance"><div class="wrap wide"><div class="grid g2" style="align-items:start">
<div><p class="eyebrow">Provenance</p><h2 class="h2" style="margin-bottom:24px">Exactly what was audited.</h2>
<dl class="kv">{"".join(f"<div><dt>{k}</dt><dd>{v}</dd></div>" for k, v in prov if v)}</dl></div>
<div><p class="eyebrow">Downloads</p><h2 class="h2" style="margin-bottom:24px">Take it with you.</h2>
<div class="card">{'<a class="btn" href="report.pdf">Download the report (PDF)</a>' if a.get("has_pdf") else '<p class="sub" style="margin:0">The PDF report is produced when the audit is published.</p>'}
{f'<ul class="dl">{"".join(f"""<li><a href="{f}" download>{t}</a></li>""" for f, t in dl)}</ul>' if dl else ""}</div>
<h2 class="h3" style="margin:40px 0 14px">Limitations</h2><ul class="facts">{"".join(f"<li>{E(x)}</li>" for x in LIMITS)}</ul>
{f'<h2 class="h3" style="margin:40px 0 14px">History</h2><ul class="facts">{hist}</ul>' if hist else ""}
{'' if demo or not rs else f'<h2 class="h3" style="margin:40px 0 14px">Cite this audit</h2><div class="card" style="padding:20px"><button class="btn small secondary copy" data-copy="bib" type="button">Copy</button><pre id="bib" tabindex="0" aria-label="BibTeX entry">{E(bibtex(a))}</pre></div>'}
</div></div></div></section>""")
    return page(sub.get("title") or a["slug"], "\n".join(out), depth, desc=f"Replication audit of {sub.get('title')}")


def article_page(eyebrow, title, lead, toc, html_body, active):
    t = "".join(f'<a href="#{i}">{E(n)}</a>' for i, n in toc)
    body = (f'<section class="sec center" style="padding-bottom:40px"><div class="wrap"><p class="eyebrow">{E(eyebrow)}</p>'
            f'<h1 class="h1">{title}</h1><p class="lead">{lead}</p><div class="toc">{t}</div></div></section>'
            f'<section class="sec" style="padding-top:20px"><div class="wrap"><div class="article">{html_body}</div></div></section>')
    return page(re.sub("<.*?>", " ", title), body, 0, active)


METHODS_TOC = [("scope", "Scope"), ("provenance", "Provenance"), ("claims", "Claims"), ("rebuild", "Running the code"), ("matching", "Matching"),
               ("verdicts", "Verdicts"), ("robustness", "Sensitivity"), ("support", "Supported methods"), ("accuracy", "Accuracy"), ("review", "Publication"),
               ("suggestions", "Suggestions"), ("limits", "Limitations"), ("changes", "Changes")]


def methods_body():
    from .methods import LEVELS, REGISTRY
    vs = "".join(f'<tr><td>{pill(k)}</td><td>{E(v[1])}</td></tr>' for k, v in VERDICTS.items())
    ex = "".join(f"<li><b>{k}.</b> {E(v)}.</li>" for k, v in EXECUTION.items() if k <= "F")  # G and H are used by Data AI Studio only
    sup = "".join(f'<tr><td><b style="font-weight:600">{E(LEVELS[lv])}</b></td><td>{E(", ".join(m["name"] for m in REGISTRY if m["level"] == lv))}</td></tr>' for lv in LEVELS)
    return METHODS.replace("%VERDICTS%", vs).replace("%EXECUTION%", ex).replace("%SUPPORT%", sup).replace("%REPO%", REPO)


METHODS = """
<h2 id="scope"><span class="num-h">1</span>Scope</h2>
<p>ReplicAudit checks quantitative empirical papers whose data and code, the <i>replication package</i>, are available. It tests <b>computational reproducibility</b>: do the same data and code give the numbers in the paper? It also describes how the headline estimate moves under other defensible choices. It collects no new data, so it cannot tell whether a finding is true, whether it is causal, or whether it would hold elsewhere.</p>
<h2 id="provenance"><span class="num-h">2</span>Inputs and provenance</h2>
<p>For each paper we record the DOI, the source and version of the package, when it was downloaded, and a SHA-256 checksum of every file. Each audit has a manifest with the software versions, processor, random seeds, limits, every change made to the code, and checksums of the results. Packages and papers are downloaded for the run and are never redistributed.</p>
<h2 id="claims"><span class="num-h">3</span>Claims</h2>
<p>A <i>claim</i> is one reported number with what is known about its model: table, column, variable, outcome, estimation method, fixed effects, sample size and so on. Claims are typed by the submitter, read from the PDF's tables, or listed by a model and kept only if the numbers are printed in the paper. Anything unknown is recorded as unknown. Doubts about reading the PDF are shown separately from the statistical finding.</p>
<h2 id="rebuild"><span class="num-h">4</span>Running the code</h2>
<p><b>The authors' own code.</b> R and Python code runs on a fresh server, as a user without privileges and without network access. Packages it loads are installed first. The only edit is to switch off calls such as <code>setwd("C:/Users/…")</code>, and each edit is shown on the audit page. Code that draws random numbers without a seed is run twice. This step uses no AI.</p>
<p><b>AI reconstruction.</b> Stata needs a licence that this server does not have. For Stata code, and for estimates the authors' code did not produce, a language model can write a Python version. It is never shown the reported numbers, and it is never told that its result does not match. It gets another attempt only when a script fails to run. The free model is small and often leaves out a control or a sample rule: in a check on five simulated packages it had not seen, one reconstruction was right, and none agreed with a wrong number. A reconstruction that disagrees is therefore no evidence against a paper. Scripts that type in the reported value, or read it from a log, are refused.</p>
<p>Every finding says how the number was obtained:</p><ul>%EXECUTION%</ul>
<p>Only A and B can lead to “Reproduced”.</p>
<h2 id="matching"><span class="num-h">5</span>Matching</h2>
<p>The output is read as models, not as loose numbers. The steps are always in this order:</p>
<ul><li><b>Which model?</b> The row must be for the claimed variable, in a model with the claimed outcome or table label. Stated methods, effects, samples and N are then used to tell models apart.</li>
<li><b>Which numbers?</b> Only then are the coefficient, standard error, interval and N compared. A paper that prints −0.042 is reporting some value between −0.0425 and −0.0415, and the computed value has to lie in that interval. N has to be equal. There is no percentage tolerance.</li>
<li><b>If it is unclear</b>, the finding says so. Equal numbers are only a candidate. When several models fit, all are listed and a person chooses. Picking the one that matches the paper would be choosing the answer by the answer.</li></ul>
<h2 id="verdicts"><span class="num-h">6</span>Verdicts</h2>
<div class="table" tabindex="0" role="region" aria-label="Verdicts"><table class="lvl"><tbody>%VERDICTS%</tbody></table></div>
<p style="margin-top:18px">No verdict says that a study is wrong. Code that stops, or a number that is not found, says nothing about whether the result is right.</p>
<h2 id="robustness"><span class="num-h">7</span>Sensitivity</h2>
<p>For the headline estimate, a model proposes other defensible specifications: controls, samples, fixed effects, clustering, measurement. Each one states which assumption it tests and whether it answers a different question. All attempts are listed, including failed ones. They were chosen after seeing the data, so they are exploratory. We report the range and the sign, and no pass mark: the share of significant specifications is not a measure of validity.</p>
<h2 id="support"><span class="num-h">8</span>Supported methods</h2>
<div class="table" tabindex="0" role="region" aria-label="Supported methods"><table class="lvl"><tbody>%SUPPORT%</tbody></table></div>
<p style="margin-top:18px"><b>Validated</b> means that results were compared with a second, independent program on the same data. <a href="%REPO%/blob/main/docs/SUPPORTED_METHODS.md">Definitions, assumptions and limits of each method</a></p>
<h2 id="accuracy"><span class="num-h">9</span>Accuracy</h2>
<p>The matching rules are tested on simulated cases with known answers, including traps such as the same number in two models. <a href="%REPO%/blob/main/docs/BENCHMARK_RESULTS.md">The measured results, with their uncertainty</a>, are published with the code. They describe simulated output. Accuracy on real papers has not been established yet, and AI reconstruction has not been measured.</p>
<h2 id="review"><span class="num-h">10</span>Review and publication</h2>
<p>Results are shown to the requester when the audit finishes, marked as unreviewed. An audit joins the registry only after a named reviewer has recorded a decision for every estimate and written an assessment. The automated finding stays visible when a reviewer changes it. Published audits have versions; they can be corrected, superseded or withdrawn, and earlier versions stay available.</p>
<h2 id="suggestions"><span class="num-h">11</span>Suggestions</h2>
<p>Reports end with suggestions. Automatic ones come from fixed rules, and each states the finding it rests on. The reviewer's are listed separately.</p>
<h2 id="limits"><span class="num-h">12</span>Limitations</h2>
<ul>
<li>Models are identified by names in the output. A paper that says “Schooling” where the code says <code>educ</code> needs a person to confirm the link.</li>
<li>Tables written to LaTeX or HTML are searched for numbers only, so they cannot lead to “Reproduced”.</li>
<li>Scanned PDFs are not read. Complex tables can be misread, so check the list before you send it.</li>
<li>Code that downloads its data will stop, because submitted code runs without network access.</li>
<li>Packages with restricted data, or that need a login, cannot be audited.</li>
</ul>
<h2 id="changes"><span class="num-h">13</span>Changes</h2>
<p><b>Protocol v2 (December 2026).</b> Version 1 called an estimate reproduced when its coefficient and standard error appeared near each other anywhere in the output. The same numbers can come from another model, so version 2 identifies the model first and checks N. It also drops the 5% “Close” rule, p-values from an assumed normal distribution, and the 75% “fragile” rule. Audits made under version 1 keep their record and are marked v1.</p>
<h2 id="related">Related work</h2>
<p>ReplicAudit builds on reproducibility benchmarks for AI agents (CORE-Bench, REPRO-Bench, ReplicatorBench, PaperBench, ReplicationBench) and on human efforts such as the Institute for Replication.</p>"""

POLICY_TOC = [("purpose", "Purpose"), ("language", "Language"), ("corrections", "Corrections"),
              ("ai", "Use of AI"), ("data", "Data and privacy"), ("contact", "Contact")]
POLICY = """
<h2 id="purpose">Purpose</h2>
<p>Audits exist to make published results easier to trust and to build on. They are not judgements of authors. Findings are reported in neutral terms, together with the evidence behind them, and suggestions are written to be constructive and specific.</p>
<h2 id="language">Language</h2>
<p>We describe what our code found under a stated protocol. We never label a study as wrong, fraudulent or invalid. When we cannot rebuild an estimate, we say so and attribute it to our pipeline unless the reviewer finds a specific cause.</p>
<h2 id="corrections">Corrections, responses and withdrawal</h2>
<p>Anyone, including a paper's authors, can point out a mistake in an audit through the contact details below. Authors can also send a response, which is shown on the audit page. A corrected audit gets a new version number, and earlier versions stay available. If an audit rests on the wrong files or a wrong reading of the paper, it is withdrawn, with the reason.</p>
<h2 id="ai">Use of AI</h2>
<p>Where the authors' own code can be run, no AI is involved in reproducing their numbers. AI may read a list of estimates from a paper, write a reconstruction, and propose sensitivity checks. It never decides a number: every number comes from code that was run or from the paper itself. The model is named on the audit page and its answers are published. By default it is an open-source model running on the audit server. Uploaded files are sent to an outside AI service only if you allow it when you submit.</p>
<h2 id="data">Data and privacy</h2>
<ul><li><b>Your request is public.</b> The paper, your notes and the results appear on this website and on GitHub.</li>
<li><b>Files you upload are not published.</b> They go to a private store, are encrypted on their way to the audit, and are deleted from the store once they are fetched. Program output and prompts that quote them are removed before results are saved. The results do show file names, checksums, variable names and the estimates themselves.</li>
<li><b>Please do not send confidential or unpublished work.</b> ReplicAudit runs on public infrastructure and has no private review mode yet.</li>
<li>We never redistribute authors' data or papers. Code is released under the MIT licence and audit reports under CC BY 4.0. Reviewers declare any relationship with the authors.</li></ul>
<h2 id="contact">Contact</h2>
<p>Maintainer: Sahil, Johns Hopkins University · <a href="mailto:sfnu1@jh.edu">sfnu1@jh.edu</a> · <a href="{repo}/issues">GitHub issues</a>. ReplicAudit is an independent project. It is not endorsed by the university, a journal or a publisher.</p>"""


def submit_page():
    body = """
<section class="sec center" style="padding:96px 0 36px"><div class="wrap">
<p class="eyebrow">Audit a paper</p>
<h1 class="display" style="font-size:clamp(40px,6vw,64px)">Paste a DOI.<br>We'll find the rest.</h1>
<p class="lead">Quantitative papers with regression results, from any field. The paper, its open-access PDF and its replication package are looked up automatically. Add files only if something can't be found.</p>
<div class="note amber" id="down" hidden style="max-width:640px;margin:24px auto 0;text-align:left"><b>Submissions are paused.</b> The submission service isn't reachable right now, so a request can't be sent. Please try again later.</div>
<div class="qbox"><input id="q" class="field-in q" placeholder="10.1126/science.abc1234 or a link to the paper" autocapitalize="off" spellcheck="false" autocomplete="off" autofocus aria-label="DOI or link to the paper">
<button class="btn" id="find" type="button">Find</button></div>
<div class="detect" id="q-msg" role="status" style="margin-top:10px"></div>
<div class="small" id="dup" role="status"></div>
</div></section>

<section class="sec alt" id="found" hidden style="padding-top:48px"><div class="wrap" style="max-width:820px">
<div class="card" style="padding:32px">
<p class="eyebrow muted" style="font-size:14px;margin-bottom:6px"><span class="step-n">1</span>The paper</p>
<h2 class="h3" id="paper-title" style="font-size:26px;line-height:1.2"></h2>
<p class="sub" id="paper-meta" style="margin:6px 0 0"></p>
<button type="button" class="linkbtn" id="edit">Edit details</button>
<div id="edit-box" hidden class="frow" style="margin-top:14px">
<div class="f full"><label for="title">Title</label><input class="field-in" id="title"></div>
<div class="f"><label for="authors">Authors</label><input class="field-in" id="authors"></div>
<div class="f"><label for="journal">Journal and year</label><input class="field-in" id="journal"></div></div>

<p class="eyebrow muted" style="font-size:14px;margin:30px 0 10px"><span class="step-n">2</span>Data and code</p>
<div class="mlist"><div id="m-data"></div><div id="m-paper"></div><div id="m-supp"></div></div>

<div class="f" style="margin-top:18px"><label for="link">Data and code link <span class="opt">— if it wasn't found, or a different one</span></label>
<input class="field-in" id="link" placeholder="https://doi.org/10.5281/zenodo… · Dataverse · OSF · GitHub · Dryad · openICPSR" autocapitalize="off" spellcheck="false"></div>

<div id="drop" class="drop big" style="margin-top:18px">
<div class="drop-t">Drop files or a whole folder here</div>
<div class="drop-s">The paper PDF, the supplement, and the data and code. Loose files and folders are zipped for you, up to 100 MB. Used for the audit, then deleted; never published.</div>
<div style="display:flex;gap:10px;justify-content:center;margin-top:12px;flex-wrap:wrap">
<label class="btn small secondary" style="cursor:pointer">Choose files<input type="file" id="pick-files" multiple hidden></label>
<label class="btn small secondary" style="cursor:pointer">Choose a folder<input type="file" id="pick-folder" webkitdirectory directory multiple hidden></label></div></div>
<div id="chips" class="items" style="margin-top:12px"></div>

<details class="more" id="est"><summary><span class="step-n">3</span>Choose which estimates to check <span class="opt">— optional, and the best way to get a clear answer</span></summary>
<p class="small" style="margin:10px 0">Leave this alone and the estimates are read from the paper's tables during the audit. If you add the paper PDF above, its tables are listed here so you can pick the ones that matter. For each one you pick, the variable and outcome names <b>as they appear in the code</b> let the audit confirm the model and not only the number.</p>
<div class="small" id="sugg-status"></div><div id="sugg" style="margin-top:8px"></div>
<label class="small" for="paste" style="display:block;margin-top:14px;font-weight:600">Or paste rows from a spreadsheet: ID, description, coefficient, standard error, N, headline (yes/no), outcome, variable</label>
<textarea class="field-in" id="paste" style="min-height:90px;font-family:var(--mono);font-size:13px;margin-top:6px" placeholder="T1c3, Table 1 col 3, -.042, .011, 1200, yes, log_wage, treated"></textarea>
</details>
<details class="more"><summary><span class="step-n">4</span>Notes and preferences <span class="opt">— optional</span></summary>
<textarea class="field-in" id="notes" style="margin-top:10px;min-height:80px" placeholder="For example: which script makes which table, or data that are restricted." aria-label="Notes for the auditor"></textarea>
<p class="tiny" style="margin:6px 0 0">Notes are public.</p>
<label class="check" style="margin-top:10px"><input type="checkbox" id="ext-ai"><span>An outside AI service may read the files I upload<span class="small" style="display:block">Leave this off and only a model running on the audit server is used.</span></span></label>
</details>
<input type="text" id="website" tabindex="-1" autocomplete="off" aria-hidden="true" style="position:absolute;left:-9999px;width:1px;height:1px">

<label class="check" style="margin-top:18px"><input type="checkbox" id="mine"><span>I'm one of the paper's authors</span></label>
<p class="eyebrow muted" style="font-size:14px;margin:22px 0 6px"><span class="step-n">5</span>Check and send</p>
<p class="small" id="sum" aria-live="polite"></p>
<ul id="why" class="small" role="alert" style="color:var(--red);margin:10px 0 0;padding-left:20px"></ul>
<div class="btns" style="margin-top:18px"><button class="btn" type="button" id="go" style="font-size:19px;padding:14px 30px">Start the audit</button></div>
<div id="send-box" hidden style="margin-top:18px"><div style="height:6px;background:var(--gray-soft);border-radius:99px;overflow:hidden"><div id="send-bar" style="height:100%;width:0;background:var(--blue);transition:width .3s"></div></div>
<div class="small" id="send-label" role="status" style="margin-top:8px"></div></div>
<p class="small" id="send-error" role="alert" style="color:var(--red)"></p>
<p class="tiny" style="margin-top:14px">No account needed. Your request and the results are public. Uploaded files are not published. <b>Please do not send confidential or unpublished work.</b> <a href="policy.html#data">How files are handled</a>. You'll get a page to follow the audit. It takes about 5 to 20 minutes once it starts, and can wait a few hours before that.</p>
</div></div></section>

<section class="sec"><div class="wrap wide">
<div class="grid g3">
<div class="card">{i1}<h3>Found for you.</h3><p>The paper's details come from Crossref, an open-access PDF from Unpaywall, and the replication package from the data repositories that link to the paper.</p></div>
<div class="card">{i2}<h3>Run as published.</h3><p>R and Python code runs as the authors shipped it. Stata cannot run here. A small AI model tries to rebuild it, which often fails, and a rebuilt result is always labelled.</p></div>
<div class="card">{i3}<h3>Reviewed, then published.</h3><p>Results appear on your page straight away. After review they're published with tables, charts, suggestions and a PDF report.</p></div>
</div></div></section>""".format(i1=icon("fetch"), i2=icon("check"), i3=icon("review"))
    return page("Audit a paper", body, 0, "submit.html",
                extra_js=('<script src="vendor/pdfjs/pdf.min.js" defer></script><script src="vendor/jszip/jszip.min.js" defer></script>'
                          '<script src="estimates.js" defer></script><script src="submit.js" defer></script>'),
                body_attrs=f' data-api="{API}"')


def status_page():
    body = """
<section class="sec center" style="padding-bottom:40px"><div class="wrap">
<p class="eyebrow">Track a request</p><h1 class="h1" id="t-title">Your audit</h1><p class="lead" id="t-meta" style="font-size:17px"></p>
<p class="small" id="t-err" role="alert" style="color:var(--red)"></p></div></section>
<section class="sec alt" style="padding-top:48px"><div class="wrap">
<div id="ask" hidden class="card" style="max-width:520px;margin:0 auto"><h3 class="h3" style="margin-bottom:12px">Enter your request number</h3>
<div style="display:flex;gap:10px"><input class="field-in" id="rnum" placeholder="Request number or code" aria-label="Request number or code"><button class="btn" id="go-track" type="button">Track</button></div></div>
<div id="track" hidden>
<div class="card pbar" id="pbar"><div class="pbar-top"><span id="p-label" role="status">Checking the status…</span><b id="p-pct">0%</b></div>
<div class="pbar-track" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="0" aria-label="Progress of the audit" id="p-track"><div id="p-fill"></div></div>
<p class="tiny" id="p-note" style="margin:10px 0 0"></p><ol class="stages" id="stages" aria-label="Stages"></ol></div>
<div class="grid g3 steps3">
<div class="card st" id="s1"><div class="st-n">1</div><h3>Received</h3><p class="st-s"></p></div>
<div class="card st" id="s2"><div class="st-n">2</div><h3>Running</h3><p class="st-s"></p></div>
<div class="card st" id="s3"><div class="st-n">3</div><h3>Results</h3><p class="st-s">Will appear here when the audit finishes. You can close this page and come back later.</p></div>
</div>
<div id="results" style="margin-top:28px"></div>
<p class="tiny" style="margin-top:20px">Bookmark this page to come back. It refreshes itself while the audit runs.</p>
</div></div></section>"""
    return page("Track a request", body, 0, "status.html", extra_js='<script src="status.js" defer></script>')


def write_downloads(a, d: Path):
    """Exports next to an audit page. Everything here is already public in the audit folder."""
    from .provenance import bundle
    rs = summarize(a)["rows"]
    if rs:
        (d / "results.csv").write_text(to_csv(rs), encoding="utf-8")
        to_xlsx(rs, a["audit"].get("consistency"), d / "results.xlsx")
    for f in ("audit.json", "report.html", "manifest.json"):
        if (a["dir"] / f).exists():
            shutil.copy(a["dir"] / f, d / f)
    if rs:
        bundle(a["dir"], d / "bundle.zip")
    a["downloads"] = {p.name for p in d.iterdir()}


def version_assets(out: Path):
    """Give every script and style address a mark of its content, so a page never runs with files cached from an older release."""
    import hashlib
    tag = {f: hashlib.sha256((out / f).read_bytes()).hexdigest()[:10] for f in ("style.css", "site.js", "submit.js", "estimates.js", "status.js")}
    for p in out.rglob("*.html"):
        t = p.read_text(encoding="utf-8")
        new = re.sub(r'((?:src|href)="(?:\.\./)*)(style\.css|site\.js|submit\.js|estimates\.js|status\.js)(?:\?v=[^"]*)?"', lambda m: f'{m[1]}{m[2]}?v={tag[m[2]]}"', t)
        if new != t:
            p.write_text(new, encoding="utf-8")


def write_search_metadata(out, audits):
    """Use the same public status policy as the audit registry."""
    from urllib.parse import quote

    pages = ["index.html", "methods.html", "policy.html", "submit.html"]
    pages.extend(f"audits/{a['slug']}/index.html" for a in audits
                 if a["sub"].get("status") in PUBLIC)
    locations = []
    for rel in sorted(set(pages)):
        url = E(SITE_URL + "/" + quote(rel.removesuffix("index.html")))
        path = out / rel
        tags = (f'<link rel="canonical" href="{url}">\n'
                f'<meta property="og:url" content="{url}">\n'
                '<meta property="og:type" content="website">\n')
        page_html = path.read_text(encoding="utf-8")
        path.write_text(page_html.replace("</head>", tags + "</head>", 1), encoding="utf-8")
        locations.append(f"  <url><loc>{url}</loc></url>")
    (out / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(locations) + "\n</urlset>\n", encoding="utf-8")


def build_site(audits_dir="audits", out="_site", include_drafts=False, static_dir=None, pdf=True, demo_dir=None):
    out = Path(out)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    static = Path(static_dir) if static_dir else Path(__file__).resolve().parent.parent / "site_src"
    for f in ("style.css", "site.js", "submit.js", "estimates.js", "status.js"):
        shutil.copy(static / f, out / f)
    words = json.dumps({k: [v[0], v[2]] for k, v in {**LEGACY, **VERDICTS}.items()}, ensure_ascii=False)
    (out / "status.js").write_text((static / "status.js").read_text(encoding="utf-8").replace("/*VERDICTS*/{}", words), encoding="utf-8")
    shutil.copytree(static / "vendor", out / "vendor")
    audits = load_audits(audits_dir, include_drafts)
    (out / "submit.html").write_text(submit_page(), encoding="utf-8")
    (out / "status.html").write_text(status_page(), encoding="utf-8")
    (out / "methods.html").write_text(article_page(
        f"Protocol v{METHODOLOGY_VERSION} · ReplicAudit {__version__}", "Methods",
        "One fixed, published procedure, applied the same way to every paper. Any change to it gets a new version number, and every audit records the version it used.",
        METHODS_TOC, methods_body(), "methods.html"), encoding="utf-8")
    (out / "policy.html").write_text(article_page(
        "Policy", "Fair to authors.<br>Open to everyone.",
        "How audits are written, corrected and disclosed.", POLICY_TOC, POLICY.format(repo=REPO), "policy.html"), encoding="utf-8")
    for a in audits:
        d = out / "audits" / a["slug"]
        d.mkdir(parents=True)
        if a["sub"].get("status") == "published" and pdf:
            try:
                from .latex import build_tex, compile_pdf
                import tempfile
                tmpd = Path(tempfile.mkdtemp(prefix="report_"))
                got = compile_pdf(build_tex(a["dir"], tmpd))
                if got:
                    shutil.copy(got, d / "report.pdf")
                    shutil.copy(tmpd / "report.tex", d / "report.tex")
                    a["has_pdf"] = True
                else:
                    print(f"LaTeX failed for {a['slug']}; see {tmpd / 'report.log'}")
            except Exception as e:  # one report must not stop the site, but it must be visible
                print(f"::warning::report for {a['slug']} not built: {e}")
        write_downloads(a, d)
        (d / "index.html").write_text(audit_page(a), encoding="utf-8")
    demo = Path(demo_dir) if demo_dir else Path(__file__).resolve().parent.parent / "examples" / "demo-audit"
    if (demo / "audit.json").exists():
        x = load_audits(demo.parent, True)
        x = next(y for y in x if y["slug"] == demo.name)
        x["demo"] = True
        (out / "example").mkdir()
        write_downloads(x, out / "example")
        (out / "example" / "index.html").write_text(audit_page(x), encoding="utf-8")
    # used by the submission page to say when a paper has already been audited
    (out / "audits.json").write_text(json.dumps([{"doi": (x["sub"].get("doi") or "").lower().replace("https://doi.org/", ""), "slug": x["slug"], "title": x["sub"].get("title"),
                                                  "status": x["sub"].get("status")} for x in audits if x["sub"].get("status") in PUBLIC]))
    (out / "index.html").write_text(index_page(audits, (demo / "audit.json").exists()), encoding="utf-8")
    write_search_metadata(out, audits)
    version_assets(out)
    (out / ".nojekyll").write_text("")
    return out
