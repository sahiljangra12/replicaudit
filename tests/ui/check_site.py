"""Browser checks of the built website: layout at eleven widths, accessibility (axe, WCAG 2.2 AA), and the submission, status,
evidence and registry flows against a stand-in for the intake API.

    python -m replicaudit site --audits audits --out _site && python tests/ui/check_site.py _site
"""
import functools
import http.server
import json
import sys
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
SITE = Path(sys.argv[1])
CHROME = sys.argv[2] if len(sys.argv) > 2 else None
WIDTHS = [320, 375, 390, 430, 768, 820, 1024, 1280, 1440, 1920, 2560]
AXE = (ROOT / "tools/node_modules/axe-core/axe.min.js").read_text()
fails, done = [], 0


def ok(cond, what):
    global done
    done += 1
    if not cond:
        fails.append(what)
        print("FAIL", what)


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(SITE)))
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{srv.server_port}/"
PAGES = ["index.html", "submit.html", "status.html", "methods.html", "policy.html", "example/index.html"] + [p.relative_to(SITE).as_posix() for p in SITE.glob("audits/*/index.html")]
sent, uploads = [], []
api = {"up": True}
DEMO = json.loads((ROOT / "examples/demo-audit/audit.json").read_text())


def route(r):
    u, q = r.request.url, r.request
    js = lambda b, s=200: r.fulfill(status=s, content_type="application/json", headers={"access-control-allow-origin": "*", "access-control-allow-headers": "content-type"}, body=json.dumps(b))
    if u.startswith(BASE) or u.startswith(("data:", "blob:")):
        return r.continue_()
    if "netlify.app" in u:
        if q.method == "OPTIONS":
            return js({}, 200)
        if not api["up"]:
            return r.abort()
        if "/api/upload" in u:
            uploads.append(u)
            return js({"ok": True})
        if "/api/submit" in u:
            sent.append(json.loads(q.post_data))
            return js({"ok": True, "id": "00112233aabbccdd"})
        if "/api/status" in u:
            return js({"status": "queued", "issue": None, "title": "[Audit] T", "created": "2026-12-01T00:00:00Z"})
        return js({"ok": True})
    if "crossref.org" in u:
        return js({"message": {"title": ["A paper"], "author": [{"family": "Doe", "given": "Jane"}], "container-title": ["Journal"], "issued": {"date-parts": [[2025]]}}})
    if "datacite.org" in u:
        return js({"data": []})
    if "api.github.com" in u:
        if "/comments" in u:
            return js([{"body": "done <!-- slug:demo -->"}])
        if "/runs/" in u:
            steps = [{"name": "Install tools", "number": 1, "status": "completed", "conclusion": "success"},
                     {"name": "Step 2 — run the audit", "number": 2, "status": "in_progress", "started_at": "2026-12-01T00:00:00Z"}]
            return js({"jobs": [{"name": "fetch", "status": "completed", "conclusion": "success", "steps": []}, {"name": "audit", "status": "in_progress", "steps": steps}]})
        if "/runs" in u:
            return js({"workflow_runs": [{"id": 5, "display_title": "Audit request #8"}]})
        n = u.rsplit("/", 1)[1]
        lab = {"7": ["results-ready"], "8": ["running"], "9": ["audit-failed"]}.get(n, [])
        return js({"title": "[Audit] T", "created_at": "2026-12-01T00:00:00Z", "labels": [{"name": x} for x in lab], "comments_url": f"https://api.github.com/repos/x/issues/{n}/comments"})
    if "raw.githubusercontent.com" in u:
        return js({"status": "unreviewed", "title": "T"} if "submission" in u else DEMO)
    return r.abort()


with sync_playwright() as p:
    b = p.chromium.launch(**({"executable_path": CHROME} if CHROME else {}), args=["--no-sandbox"])

    def new(w=1280, h=900, **k):
        c = b.new_context(viewport={"width": w, "height": h}, reduced_motion="reduce", accept_downloads=True, **k)
        g = c.new_page()
        g.errors = []
        g.on("pageerror", lambda e: g.errors.append(str(e)))
        g.route("**/*", route)
        return g

    # ---- layout
    for w in WIDTHS:
        g = new(w)
        for name in PAGES:
            g.goto(BASE + name)
            g.wait_for_timeout(120)
            for btn in g.locator(".ev-btn").all()[:3]:
                btn.click()
            ok(g.evaluate("document.documentElement.scrollWidth <= innerWidth"), f"{name} scrolls sideways at {w}px")
            small = g.evaluate("""[...document.querySelectorAll('button,a.btn,input:not([type=checkbox]):not([type=radio]):not([type=file]),select')].filter(e=>{const r=e.getBoundingClientRect();return r.width&&r.left>=0&&(r.width<24||r.height<24)}).length""")
            ok(small == 0, f"{name}: {small} controls under 24px at {w}px")
        ok(not g.errors, f"script errors at {w}px: {g.errors}")
        g.context.close()
    g = new(844, 390, is_mobile=True, has_touch=True)
    g.goto(BASE + "submit.html")
    ok(g.evaluate("document.documentElement.scrollWidth <= innerWidth"), "landscape phone")

    # ---- accessibility
    for theme in ("light", "dark"):
        g = new(color_scheme=theme)
        for name in PAGES:
            g.goto(BASE + name)
            g.wait_for_timeout(200)
            for btn in g.locator(".ev-btn").all()[:8]:
                btn.click()
            if name == "submit.html":
                g.fill("#q", "10.1000/xyz123")
                g.wait_for_selector("#found:not([hidden])")
                g.evaluate("document.querySelectorAll('details').forEach(d=>d.open=true)")
                g.wait_for_timeout(700)
            g.evaluate(AXE)
            v = g.evaluate("axe.run(document,{runOnly:['wcag2a','wcag2aa','wcag21a','wcag21aa','wcag22aa']}).then(r=>r.violations.map(v=>v.id+': '+v.nodes.slice(0,3).map(n=>n.target+' '+(n.any[0]||{}).message).join(' | ')))")
            ok(not v, f"axe {theme} {name}: {v}")
    # ---- keyboard
    g = new(390)
    g.goto(BASE + "index.html")
    g.keyboard.press("Tab")
    ok(g.evaluate("document.activeElement.className") == "skip", "skip link comes first")
    g.click("#menu")
    ok(g.get_attribute("#menu", "aria-expanded") == "true", "menu opens")
    g.keyboard.press("Escape")
    ok(g.get_attribute("#menu", "aria-expanded") == "false", "menu closes with Escape")
    g.click("#theme")
    ok(g.get_attribute("html", "data-theme") == "dark", "theme switch")

    # ---- submission
    g = new()
    g.goto(BASE + "submit.html")
    g.fill("#q", "not a doi")
    g.wait_for_timeout(600)
    ok("doesn't contain a DOI" in g.inner_text("#q-msg"), "bad DOI is explained")
    g.fill("#q", "https://doi.org/10.1000/xyz123")
    g.wait_for_function("document.getElementById('paper-title').textContent==='A paper'")
    g.click("#go")
    ok("Add the data and code" in g.inner_text("#why"), "missing data is explained")
    pdf = ROOT / "benchmarks/pdfs/booktabs.pdf"
    g.set_input_files("#pick-files", [pdf, ROOT / "examples/demo-package/farms.csv", ROOT / "examples/demo-package/main.R"])
    g.wait_for_function("document.querySelectorAll('#sugg .sg').length===12", timeout=20000)
    g.set_input_files("#pick-files", [pdf])
    ok("already added" in g.inner_text("#sum") and g.locator("#chips .item").count() == 3, "duplicates are skipped")
    g.evaluate("document.getElementById('est').open=true")
    first = g.locator("#sugg input[type=checkbox]").first
    if not first.is_checked():
        first.check()
    g.locator("#sugg [data-e=outcome]").first.type("log_wage")
    g.locator("#sugg [data-e=variable]").first.type("treated")
    ok(g.locator("#sugg [data-e=variable]").first.input_value() == "treated", "typing in the list is not interrupted")
    g.click("#go")
    g.wait_for_url("**/status.html?q=00112233aabbccdd")
    body = sent[0]
    head, *rows = body["claims"].split("\n")
    ok(head.startswith("id,description,b,se,n,main,outcome,variable") and any("log_wage,treated" in x for x in rows), "names reach the request")
    ok(len(uploads) == 2 and body["package"].startswith("upload://") and body["paper"].startswith("upload://") and body["external_ai"] == "no", "files are sent, outside AI is off")
    sys.path.insert(0, str(ROOT))
    from replicaudit.claims import load_claims
    from replicaudit.intake import claims_from_csv_text
    tmp = SITE.parent / "_claims_test.csv"
    c = load_claims(claims_from_csv_text(body["claims"], tmp))[0]
    tmp.unlink()
    ok(c["outcome"] == "log_wage" and c["variable"] == "treated" and c["table"] == "1" and c["n"], "the pipeline reads what the form sends")
    api["up"] = False
    g = new()
    g.goto(BASE + "submit.html")
    g.wait_for_timeout(400)
    ok(g.is_visible("#down"), "an unreachable service is announced")
    api["up"] = True

    # ---- status page
    for n, want in (("7", "Material discrepancy"), ("8", "does not report from inside"), ("9", "couldn't be completed")):
        g = new()
        g.goto(BASE + f"status.html?r={n}")
        g.wait_for_timeout(900)
        t = g.inner_text("#track")
        ok(want in t, f"status {n}: {want}")
        if n == "8":
            ok(g.inner_text("#p-pct") == "50%" and g.locator("#stages .now").count() == 1, "progress shows only finished steps")
        ok(not g.errors, f"status {n} errors {g.errors}")

    # ---- evidence and downloads
    g = new()
    g.goto(BASE + "example/index.html")
    e = g.locator(".ev-btn").nth(4)
    ok(not g.locator("#ev4").is_visible(), "evidence starts closed")
    e.focus()
    g.keyboard.press("Enter")
    t = g.inner_text("#ev4")
    ok(all(x in t for x in ("Table 2, column 1, page 9", "0.364", "0.34614", "log(income)", "line 37", "which rounding cannot explain")), "evidence is complete")
    with g.expect_download() as d:
        g.locator(".chart-dl").first.click()
    ok(d.value.suggested_filename.endswith(".svg"), "chart download")
    for f in ("results.csv", "results.xlsx", "audit.json", "manifest.json", "report.html", "bundle.zip"):
        ok(g.locator(f"a[href='{f}']").count() == 1 and (SITE / "example" / f).stat().st_size > 200, f"download {f}")
    b.close()
print(f"{done - len(fails)} of {done} checks passed")
sys.exit(bool(fails))
