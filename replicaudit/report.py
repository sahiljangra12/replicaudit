"""A plain, self-contained HTML version of the findings (report.html), readable without the website."""
from __future__ import annotations

import html
import json
from pathlib import Path

from .evidence import LIMITS, counts, fmt, rows
from .review import load as load_review

E = html.escape
TONE = {"good": ("#1a7f37", "\u2713"), "mixed": ("#9a5b00", "?"), "bad": ("#b42318", "\u2260"), "none": ("#59636e", "\u2013")}
CSS = """
body{font:15px/1.55 -apple-system,Segoe UI,Roboto,sans-serif;color:#1f2328;max-width:1060px;margin:32px auto;padding:0 20px}
h1{font-size:26px;margin:0 0 4px} h2{font-size:19px;margin:36px 0 10px;border-bottom:1px solid #d8dee4;padding-bottom:6px}
.muted{color:#59636e}.tiles{display:flex;gap:12px;flex-wrap:wrap;margin:18px 0}
.tile{border:1px solid #d8dee4;border-radius:10px;padding:12px 16px;min-width:120px}.tile b{display:block;font-size:24px}
.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:14px}th,td{padding:6px 8px;border-bottom:1px solid #eaeef2;text-align:left;vertical-align:top}
th{background:#f6f8fa}td.num{font-variant-numeric:tabular-nums;text-align:right;white-space:nowrap}
pre{background:#f6f8fa;padding:10px;border-radius:8px;overflow:auto;font-size:12px;max-height:420px}
"""


def build_report(run_dir: str | Path) -> Path:
    run_dir = Path(run_dir)
    st = json.loads((run_dir / "audit.json").read_text())
    rs = rows(st, load_review(run_dir))
    n = counts(rs)
    title = st.get("title") or Path(st["package"]).name
    h = [f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>Replication audit \u2014 {E(title)}</title>",
         f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
         f"<meta name='description' content='Replication audit report for {E(title)}.'><meta property='og:title' content='Replication audit: {E(title)}'>"
         f"<meta property='og:description' content='What was checked, what matched the paper and what did not.'><meta property='og:image' content='https://sahillab.com/assets/social/projects/replicaudit.jpg'>"
         f"<meta name='twitter:card' content='summary_large_image'><style>{CSS}</style></head><body><main>",
         f"<h1>Replication audit</h1><div class='muted'>{E(title)} \u00b7 audit {E(st.get('audit_id') or 'v1')} \u00b7 methodology {E(st.get('methodology_version') or '1')}"
         f" \u00b7 AI: {E(st['backend'])} \u00b7 {E(st.get('started', ''))}</div>"]
    if st.get("note"):
        h.append(f"<p>{E(st['note'])}</p>")
    h.append("<div class='tiles'>" + "".join(f"<div class='tile'><b>{n[k]}</b>{t}</div>" for k, t in (
        ("total", "estimates"), ("evaluated", "evaluated"), ("reproduced", "reproduced"), ("discrepancies", "discrepancies"),
        ("ambiguous", "need a decision"), ("reconstructed", "reconstructions agree"), ("unsupported", "not supported"), ("unresolved", "unresolved"))) + "</div>")
    h.append("<h2>Estimates</h2><div class='scroll'><table><thead><tr>" + "".join(f"<th scope='col'>{t}</th>" for t in
             ("ID", "Estimate", "Paper", "Computed", "N paper / computed", "Finding", "Why")) + "</tr></thead><tbody>")
    for r in rs:
        col, mark = TONE[r["tone"]]
        g, x = r["got"], r["explanation"]
        h.append(f"<tr><td>{E(r['id'])}</td><td>{E(r['description'])}</td><td class='num'>{E(str(r['b']))}<br>({E(str(r['se'] or '\u2014'))})</td>"
                 f"<td class='num'>{fmt(g.get('b'), r['b'])}<br>({fmt(g.get('se'), r['se'])})</td><td class='num'>{E(str(r['n'] or '\u2014'))}<br>{E(str(g.get('n') or '\u2014'))}</td>"
                 f"<td style='color:{col}'><b>{mark} {E(r['label'])}</b></td><td>{E(x.get('observed', ''))} {E(x.get('differs', ''))}</td></tr>")
    h.append("</tbody></table></div>")
    if st.get("consistency"):
        h.append("<h2>The paper's own numbers</h2><ul>" + "".join(f"<li><b>{E(f['class_label'])}</b> ({E(', '.join(f['claims'][:6]))}): {E(f['finding'])} {E(f['evidence'])}</li>" for f in st["consistency"]) + "</ul>")
    h.append("<h2>Limitations</h2><ul>" + "".join(f"<li>{E(x)}</li>" for x in LIMITS) + "</ul>")
    code = [c for c in st["claims"] if c.get("code")]
    if code:
        h.append("<h2>Reconstruction scripts</h2>" + "".join(f"<details><summary>{E(c['id'])} \u2014 {E(c['script'])}</summary><pre>{E(c['code'])}</pre></details>" for c in code))
    h.append("</main></body></html>")
    out = run_dir / "report.html"
    out.write_text("\n".join(h), encoding="utf-8")
    return out
