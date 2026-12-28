"""What may leave the machine that ran an audit.

Files sent through the website are private: the paper, the data and the authors' code are used for the audit and
then deleted. Anything derived from them that still contains their content must not be published either: program
output, file profiles, and the prompts that quoted the authors' code. `prepare_for_publication` removes these and
leaves the findings, checksums and ReplicAudit's own scripts.

Private review of unpublished manuscripts is a different thing and is switched off (features.py): this service
runs on a public repository, where results are public by design.
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

SECRETS = re.compile(r"(sk-ant-[\w-]{10,}|sk-[A-Za-z0-9]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|AKIA[0-9A-Z]{16}|AIza[\w-]{30,}|"
                     r"xox[abprs]-[\w-]{10,}|eyJ[\w-]{15,}\.[\w-]{15,}\.[\w-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----)")
_KEYED = re.compile(r"(?i)\b(password|passwd|secret|api[_-]?key|token)(\s*(?:=|:|<-)\s*)(['\"])([^'\"\n]{6,})\3")
TEXT = {".txt", ".log", ".csv", ".tsv", ".json", ".md", ".py", ".html", ".tex", ".out", ".rout", ".smcl"}


def redact(text: str) -> str:
    return _KEYED.sub(r"\1\2\3[removed]\3", SECRETS.sub("[removed]", text))


def is_private(submission: dict) -> bool:
    src = [(submission.get("package") or {}).get("source"), (submission.get("paper") or {}).get("source")]
    src += [s.get("source") for s in submission.get("supplement") or [] if isinstance(s, dict)]
    return any(str(s or "").startswith("upload://") for s in src)


def prepare_for_publication(adir: Path, private: bool) -> list[str]:
    adir, removed = Path(adir), []

    def drop(p: Path):
        if p.exists() or p.is_symlink():
            removed.append(p.relative_to(adir).as_posix())
            shutil.rmtree(p) if p.is_dir() and not p.is_symlink() else p.unlink()

    drop(adir / "work")
    for p in list(adir.rglob("*")):
        if p.is_symlink():
            drop(p)
    if private:
        for d in ("authors_run", "authors_run_2"):
            for p in sorted((adir / d).glob("*")) if (adir / d).exists() else []:
                if p.name != "run_log.txt":
                    drop(p)
            log = adir / d / "run_log.txt"
            if log.exists():  # error tails quote the authors' files
                log.write_text("\n".join(x.split("error tail:")[0] + ("error tail: [withheld, private upload]" if "error tail:" in x else "")
                                         for x in log.read_text().split("\n")))
        for name in ("package_profile.md", "analysis_dataset.md"):
            drop(adir / name)
        for p in sorted((adir / "llm_log").glob("PROMPT__*")) if (adir / "llm_log").exists() else []:
            drop(p)
        aj = adir / "audit.json"
        if aj.exists():
            st = json.loads(aj.read_text())
            ac = st.get("authors_code") or {}
            for ch in ac.get("changes", []):
                ch["before"] = ch["after"] = "[withheld, private upload]"
            for c in st.get("claims", []):
                for a in c.get("attempts") or []:
                    if a.get("error"):
                        a["error"] = a["error"].strip().splitlines()[0][:120]
                for v in (c.get("robustness") or {}).get("variants", []):
                    if v.get("error"):
                        v["error"] = v["error"].strip().splitlines()[0][:120]
            st["published_without"] = removed
            aj.write_text(json.dumps(st, indent=2, ensure_ascii=False))
    for p in adir.rglob("*"):
        if p.is_file() and p.suffix.lower() in TEXT and p.stat().st_size < 20_000_000:
            t = p.read_bytes().decode("utf-8", errors="surrogateescape")
            r = redact(t)
            if r != t:
                p.write_bytes(r.encode("utf-8", errors="surrogateescape"))
    return removed
