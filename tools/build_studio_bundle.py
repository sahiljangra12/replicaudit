"""Build the engine bundle that Data AI Studio loads in the browser.

    python tools/build_studio_bundle.py ../data-ai-studio/docs/vendor/replicaudit

Writes engine.zip (the Python package, without the parts that need a server), estimates.js (the PDF table reader of this
website) and bundle.json (versions, commit, a SHA-256 for each file). The bundle is a build product: change the source here,
never the copy. `--check DIR` says whether DIR was built from the present source.
"""
import hashlib
import io
import json
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
MODULES = ["__init__", "claims", "consistency", "evidence", "isolation", "match", "methods", "numeric", "outputs", "review", "runcode", "verdicts"]


def build() -> dict[str, bytes]:
    from replicaudit import __version__
    from replicaudit.studio import CONTRACT, OPS
    from replicaudit.verdicts import METHODOLOGY_VERSION
    src = [HERE / f"replicaudit/{m}.py" for m in MODULES] + sorted((HERE / "replicaudit/studio").glob("*.py"))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for p in src:       # fixed dates: the same source gives the same file
            i = zipfile.ZipInfo(p.relative_to(HERE).as_posix(), (2026, 1, 1, 0, 0, 0))
            i.compress_type, i.external_attr = zipfile.ZIP_DEFLATED, 0o644 << 16
            z.writestr(i, p.read_bytes())
    files = {"engine.zip": buf.getvalue(), "estimates.js": (HERE / "site_src/estimates.js").read_bytes(), "LICENSE": (HERE / "LICENSE").read_bytes()}
    source = hashlib.sha256(b"".join(p.read_bytes() for p in src) + files["estimates.js"]).hexdigest()
    meta = {"name": "replicaudit", "contract": CONTRACT, "engine": __version__, "methodology": METHODOLOGY_VERSION, "operations": sorted(OPS), "source_sha256": source,
            "repository": "https://github.com/sahiljangra12/replicaudit", "files": {k: hashlib.sha256(v).hexdigest() for k, v in files.items()}}
    return {**files, "bundle.json": (json.dumps(meta, indent=1) + "\n").encode()}


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--check"]
    if len(args) != 1:
        raise SystemExit(__doc__)
    out, files = Path(args[0]), build()
    if "--check" in sys.argv:
        # the zip is compared by its source, because zlib versions compress differently
        have = json.loads((out / "bundle.json").read_text())
        same = have["source_sha256"] == json.loads(files["bundle.json"])["source_sha256"] and all(hashlib.sha256((out / k).read_bytes()).hexdigest() == v for k, v in have["files"].items())
        print("the bundle matches this source" if same else "the bundle was built from another version of the source, or was edited")
        raise SystemExit(not same)
    out.mkdir(parents=True, exist_ok=True)
    for k, v in files.items():
        (out / k).write_bytes(v)
    head = subprocess.run(["git", "-C", str(HERE), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    print(f"{out}: engine {json.loads(files['bundle.json'])['engine']}, contract {json.loads(files['bundle.json'])['contract']}, at {head[:12]}")
