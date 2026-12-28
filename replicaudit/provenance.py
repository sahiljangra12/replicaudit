"""The reproducibility manifest: everything needed to know what was run, on what, and with what."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import uuid
import zipfile
from pathlib import Path

from . import __version__, prompts
from .verdicts import METHODOLOGY_VERSION


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        while b := fh.read(1 << 20):
            h.update(b)
    return h.hexdigest()


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def _cmd(*a, timeout=60):
    try:
        r = subprocess.run(a, capture_output=True, text=True, timeout=timeout)
        return r.stdout.strip() if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def python_packages() -> dict:
    from importlib.metadata import distributions
    return dict(sorted({d.metadata["Name"]: d.version for d in distributions() if d.metadata["Name"]}.items(), key=lambda x: x[0].lower()))


def environment(language: str | None = None) -> dict:
    e = {"replicaudit": __version__, "methodology": METHODOLOGY_VERSION, "prompts": prompts.VERSION, "python": sys.version.split()[0],
         "platform": platform.platform(), "cpu": platform.machine(), "cores": os.cpu_count(), "packages": python_packages()}
    for m in ("pandas", "numpy", "pyfixest", "statsmodels"):
        if m in e["packages"]:
            e[m] = e["packages"][m]
    if language == "R":
        e["R"] = _cmd("Rscript", "-e", "cat(R.version.string)")
        t = _cmd("Rscript", "-e", "i<-installed.packages();cat(paste(i[,1],i[,3],sep='='),sep='\\n')") or ""
        e["R_packages"] = dict(x.split("=", 1) for x in t.splitlines() if "=" in x)
        t = _cmd("Rscript", "-e", "s<-sessionInfo();cat(s$BLAS,s$LAPACK,sep='\\n')") or ""
        e["R_numerical_libraries"] = [x for x in t.splitlines() if x]
    return e


def new_id() -> str:
    return "ra-" + uuid.uuid4().hex[:16]


def build(adir: Path, state: dict, submission: dict | None = None) -> dict:
    adir, sub = Path(adir), submission or {}
    pkg, ac = sub.get("package") or {}, state.get("authors_code") or {}
    src = lambda s: None if not s else "private upload" if str(s).startswith("upload://") else s
    skip = {"manifest.json", "audit.json", "submission.json", "review.json", "review.md"}  # these change after the run
    return {
        "audit_id": state.get("audit_id"), "methodology_version": state.get("methodology_version"), "engine_version": __version__,
        "created": now(), "started": state.get("started_utc"), "finished": state.get("finished_utc"),
        "paper": {"title": sub.get("title"), "doi": sub.get("doi"), "source": src((sub.get("paper") or {}).get("source")),
                  "sha256": (sub.get("paper") or {}).get("sha256"), "version": sub.get("paper_version")},
        "package": {"source": src(pkg.get("source")), "resolved_url": pkg.get("resolved_url"), "kind": pkg.get("kind"),
                    "revision": pkg.get("commit") or pkg.get("version"), "retrieved": pkg.get("retrieved"),
                    "sha256_of_manifest": pkg.get("package_sha256"), "files": pkg.get("manifest", [])},
        "execution": {k: ac.get(k) for k in ("language", "status", "execution", "ran", "changes", "installed", "randomness", "not_run",
                                             "isolation", "network", "replay")},
        "environment": state.get("environment"), "settings": state.get("settings"), "resources": state.get("resources"),
        "ai": {"backend": state.get("backend"), "model": state.get("model"), "calls": state.get("llm_calls"), "usage": state.get("llm_usage"),
               "prompts_and_answers": "llm_log/" if (adir / "llm_log").exists() else None},
        "nondeterminism": nondeterminism(ac, state),
        "outputs": [{"path": p.relative_to(adir).as_posix(), "bytes": p.stat().st_size, "sha256": _sha(p)}
                    for p in sorted(adir.rglob("*")) if p.is_file() and not p.is_symlink() and p.name not in skip]}


def nondeterminism(ac: dict, state: dict) -> list[str]:
    out = []
    r = ac.get("randomness") or {}
    if r.get("unseeded"):
        out.append("The authors' code draws random numbers without setting a seed.")
    if (ac.get("replay") or {}).get("changed"):
        out.append("A second run of the same code gave different estimates.")
    if state.get("llm_calls"):
        out.append("Model answers can differ between runs. The saved answers replay exactly.")
    out.append("Results can differ in the last digits on other processors and numerical libraries.")
    return out


def write(adir: Path, state: dict, submission: dict | None = None) -> Path:
    from .privacy import redact
    p = Path(adir) / "manifest.json"
    p.write_text(redact(json.dumps(build(adir, state, submission), indent=2, ensure_ascii=False, default=str)), encoding="utf-8")
    return p


def verify(adir: Path) -> list[str]:
    """Problems with the saved outputs of an audit; an empty list means every checksum still matches."""
    adir = Path(adir)
    m, bad = json.loads((adir / "manifest.json").read_text()), []
    for o in m["outputs"]:
        p = adir / o["path"]
        if not p.exists():
            bad.append(f"{o['path']} is missing")
        elif _sha(p) != o["sha256"]:
            bad.append(f"{o['path']} has changed")
    return bad


def bundle(adir: Path, out: Path) -> Path:
    """Everything that is already public about one audit, in a single zip. Contains no authors' data."""
    adir, out = Path(adir), Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(adir.rglob("*")):
            if p.is_file() and not p.is_symlink() and not re.search(r"(^|/)(work|_report)/", p.relative_to(adir).as_posix()) and p.resolve() != out.resolve():
                info = zipfile.ZipInfo(f"{adir.name}/{p.relative_to(adir).as_posix()}", (2026, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(info, p.read_bytes())
    return out
