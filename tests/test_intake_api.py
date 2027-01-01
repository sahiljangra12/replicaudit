"""The Netlify function, run in Node with in-memory storage and a fake identity check."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "netlify/functions/intake.mts"
STUB = """
const mem: any = {}, meta: any = {}
const getStore = ({ name }) => { const m = mem[name] ??= new Map(); return {
  set: async (k, v, o) => { m.set(k, v); meta[name + k] = o?.metadata }, getMetadata: async k => m.has(k) ? { metadata: meta[name + k] || {} } : null, setJSON: async (k, v) => { m.set(k, JSON.stringify(v)) }, delete: async k => { m.delete(k) },
  get: async (k, o) => { const v = m.get(k); return v === undefined ? null : o?.type === "json" ? JSON.parse(v) : v },
  list: async (o = {}) => ({ blobs: [...m.keys()].filter(k => k.startsWith(o.prefix || "")).map(key => ({ key })) }) } }
const createRemoteJWKSet = () => null
const jwtVerify = async t => { if (!t.startsWith("wf:")) throw 1; return { payload: JSON.parse(t.slice(3)) } }
type Config = any; type Context = any
"""
TEST = """
const O = "https://sahillab.com", U = "https://x/api/", out = {}
const call = async (path, o = {}) => { const r = await h(new Request(U + path, { ...o, headers: { origin: O, ...(o.headers || {}) } }), {}); return [r.status, r.headers.get("access-control-allow-origin"), await r.json().catch(() => null)] }
const post = (p, b, hd) => call(p, { method: "POST", body: JSON.stringify(b), headers: { "content-type": "application/json", ...(hd || {}) } })
const id = "00112233aabbccdd", form = { title: "T", doi: "10.1000/x", package: "https://zenodo.org/records/1", rid: id }
out.health = await call("health")
out.old = (await h(new Request(U + "health", { headers: { origin: "https://sahiljangra12.github.io" } }), {})).headers.get("access-control-allow-origin")
out.other = (await h(new Request(U + "health", { headers: { origin: "https://evil.example" } }), {})).headers.get("access-control-allow-origin")
const up = n => call(`upload?rid=${id}&name=${n}&part=1&parts=1`, { method: "POST", body: "data" })
out.upload = await up("a.zip"); out.exe = await up("a.exe"); out.dots = await up("..%2F..%2Fx.zip")
out.submit = await post("submit", form)
process.env.GITHUB_DISPATCH_TOKEN = "t"; let seen: any = null
globalThis.fetch = (async (u: any, o: any) => { seen = [String(u), o.headers.Authorization, o.body]; return new Response(null, { status: 204 }) }) as any
out.woken = await post("submit", { ...form, rid: "aaaaaaaaaaaaaaaa" }); out.wake = seen
globalThis.fetch = (async () => { throw new Error("down") }) as any
out.asleep = await post("submit", { ...form, rid: "bbbbbbbbbbbbbbbb" })
out.replace = await up("a.zip"); out.again = await post("submit", form)
out.missing = await post("submit", { title: "T" }); out.long = await post("submit", { ...form, rid: "", claims: "x".repeat(50000) })
out.anon = await call("pending"); out.files = await call("files?rid=" + id)
const tok = p => ({ authorization: "Bearer wf:" + JSON.stringify(p) }), W = "sahiljangra12/replicaudit/.github/workflows/audit.yml@refs/heads/"
out.branch = await call("pending", { headers: tok({ repository: "sahiljangra12/replicaudit", ref: "refs/heads/dev", job_workflow_ref: W + "dev" }) })
const good = tok({ repository: "sahiljangra12/replicaudit", ref: "refs/heads/main", job_workflow_ref: W + "main" })
out.pending = await call("pending", { headers: good })
out.done = await post("done", { rid: id }, good); out.after = await call("files?rid=" + id, { headers: good })
// uploads that were never sent: old ones go; new, already sent and undated ones stay
const put = (rid, at) => getStore({ name: "uploads" }).set(rid + "/a.zip.part001", "x", at ? { metadata: { at } } : undefined), DAY = 86400000
await put("1".repeat(16), Date.now() - 2 * DAY); await put("2".repeat(16), Date.now() - 3600000); await put("3".repeat(16), 0); await put("a".repeat(16), Date.now() - 2 * DAY)
out.sweepAnon = await post("sweep", {}); out.sweep = await post("sweep", {}, good)
out.left = (await getStore({ name: "uploads" }).list()).blobs.map(b => b.key[0]).sort()
console.log(JSON.stringify(out))
"""


def test_intake(tmp_path):
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    s = re.sub(r"^import .*$", "", SRC.read_text(), flags=re.M).replace("export default async", "const h: any = async").replace("export const config", "const config")
    f = tmp_path / "t.mts"
    f.write_text(STUB + s + TEST)
    r = subprocess.run(["node", "--experimental-transform-types", "--no-warnings", str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-2000:]
    o = json.loads(r.stdout)
    assert o["health"][:2] == [200, "https://sahillab.com"]                      # the live site's own domain
    assert o["old"] == "https://sahiljangra12.github.io" and o["other"] != "https://evil.example"
    assert o["upload"][0] == 200 and o["exe"][0] == 400 and "/" not in o["dots"][2]["ref"].removeprefix("upload://00112233aabbccdd/")
    assert o["submit"][0] == 200 and o["replace"][0] == 409 and o["again"][0] == 409   # nothing changes after sending
    assert o["woken"][0] == 200 and o["wake"][0].endswith("/collect.yml/dispatches") and o["asleep"][0] == 200   # a failed wake-up loses nothing
    assert o["missing"][0] == 400 and o["long"][0] == 400
    assert o["anon"][0] == o["files"][0] == o["branch"][0] == 401                # uploads are readable by the main workflow only
    assert len(o["pending"][2]) == 3 and o["pending"][2][0]["title"] == "[Audit] T" and "External AI processing\n\nno" in o["pending"][2][0]["body"]
    assert o["done"][2]["deleted"] == 2 and o["after"][2] == []
    assert o["sweepAnon"][0] == 401 and o["sweep"][2] == {"ok": True, "deleted": 1, "undated": 1}
    assert o["left"] == ["2", "3", "a"]


def test_pdfs_cannot_run_code():
    """pdf.js before 4.2.67 can run code hidden in a PDF unless this is switched off."""
    js = (SRC.parents[2] / "site_src/estimates.js").read_text()
    assert js.count("getDocument(") == js.count("isEvalSupported: false") == 2
