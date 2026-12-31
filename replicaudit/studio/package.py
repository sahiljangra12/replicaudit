"""What is in a replication package, what each file can be used for, and the order in which its scripts have to run."""
from __future__ import annotations

import hashlib
import io
import re
import zipfile
from pathlib import Path, PurePosixPath

from ..runcode import ENTRY_RE, _natural_order, r_packages, randomness

MAX_FILES, MAX_UNPACKED, MAX_ONE, MAX_RATIO = 5_000, 600_000_000, 300_000_000, 200

# seven separate abilities; opening a file is never the same as running it
ABILITIES = ("recognised", "read", "metadata", "understood", "native", "translated", "verified")
_R = lambda *a: {k: k in a for k in ABILITIES}
_DATA = _R("recognised", "read", "metadata", "verified")
CAPABILITIES = {
    "PDF paper": ((".pdf",), _R("recognised", "read", "verified"), "Tables with a text layer are read by position. Scans go through on-device text recognition and need confirmation."),
    "Word document": ((".docx",), _R("recognised", "read", "verified"), "Regression tables only."),
    "LaTeX": ((".tex",), _R("recognised", "read", "verified"), "Regression tables only."),
    "Web page": ((".html", ".htm"), _R("recognised", "read", "verified"), "Regression tables only."),
    "Markdown or text": ((".md", ".txt"), _R("recognised", "read"), "Tables in Markdown are read."),
    "CSV or TSV data": ((".csv", ".tsv"), _DATA, ""), "Excel data": ((".xlsx", ".xls"), _DATA, "Read through the studio's own table."),
    "Stata data": ((".dta",), _DATA, "Extended missing values (.a to .z) are read as missing."), "SPSS data": ((".sav", ".por"), _DATA, "Read through the studio's own table."),
    "Parquet data": ((".parquet",), _DATA, ""), "JSON": ((".json",), _R("recognised", "read"), ""), "R data": ((".rds", ".rdata", ".rda"), _R("recognised", "read"), "Opened by R code only."),
    "Python script": ((".py",), _R("recognised", "read", "understood", "native", "verified"), "Runs in Python compiled for the browser, with that build's package versions."),
    "Jupyter notebook": ((".ipynb",), _R("recognised", "read", "understood", "native", "verified"), "Code cells run in order; shell and magic lines are left out and listed."),
    "R script": ((".r",), _R("recognised", "read", "understood", "native", "verified"), "Runs in R compiled for the browser. Packages without a browser build cannot be used."),
    "R Markdown": ((".rmd", ".qmd"), _R("recognised", "read", "understood", "native", "verified"), "The R code blocks run in order; the document is not rendered."),
    "Stata do-file": ((".do", ".ado"), _R("recognised", "read", "understood", "translated"), "No licensed Stata here. A Stata-compatible interpreter runs common commands, reported as an independent implementation."),
    "SPSS syntax": ((".sps",), _R("recognised", "read"), "Not run."), "SQL": ((".sql",), _R("recognised", "read"), "Not run in an audit."),
    "SAS program": ((".sas",), _R("recognised", "read"), "Not run."), "Julia script": ((".jl",), _R("recognised", "read"), "Not run."), "MATLAB script": ((".m",), _R("recognised", "read"), "Not run."),
    "Program output": ((".log", ".smcl", ".out", ".rout", ".lst"), _R("recognised", "read", "metadata"), "Shows what the authors obtained. It supports at most \u201cnumber found\u201d."),
}
_BY_EXT = {e: k for k, (ex, _, _) in CAPABILITIES.items() for e in ex}
LANG = {".py": "Python", ".ipynb": "Python", ".r": "R", ".rmd": "R", ".qmd": "R", ".do": "Stata"}


def unpack(data: bytes, root: Path) -> list[str]:
    """A zip, with limits on number, size and compression. Links and paths that leave the folder are refused."""
    root.mkdir(parents=True, exist_ok=True)
    notes = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        items = [i for i in z.infolist() if not i.is_dir()]
        if len(items) > MAX_FILES:
            raise ValueError(f"The archive holds {len(items):,} files; the limit is {MAX_FILES:,}.")
        if sum(i.file_size for i in items) > MAX_UNPACKED:
            raise ValueError(f"The archive would unpack to more than {MAX_UNPACKED // 1_000_000} MB.")
        tops = {PurePosixPath(i.filename.replace("\\", "/")).parts[0] for i in items if not i.filename.startswith("__MACOSX")}
        single = len(tops) == 1 and all(len(PurePosixPath(i.filename.replace("\\", "/")).parts) > 1 for i in items if not i.filename.startswith("__MACOSX"))
        for i in items:
            p = PurePosixPath(i.filename.replace("\\", "/"))
            if p.parts[0] == "__MACOSX" or p.name in (".DS_Store", "Thumbs.db"):
                continue
            if p.is_absolute() or ".." in p.parts or re.match(r"^[A-Za-z]:", str(p)):
                raise ValueError(f"The archive has an unsafe path: {str(p)[:120]}")
            if (i.external_attr >> 16) & 0o170000 == 0o120000:
                notes.append(f"{p}: a link, left out")
                continue
            if i.flag_bits & 1:
                notes.append(f"{p}: protected by a password, left out")
                continue
            if i.file_size > MAX_ONE or i.file_size > 1_000_000 and i.file_size > MAX_RATIO * max(1, i.compress_size):
                raise ValueError(f"{p} is too large or compressed suspiciously well.")
            q = root.joinpath(*(p.parts[1:] if single else p.parts))
            q.parent.mkdir(parents=True, exist_ok=True)
            with z.open(i) as fh:
                q.write_bytes(fh.read(i.file_size))
    return notes


def _text(p: Path, limit=400_000) -> str:
    from .runner import notebook_code
    t = p.read_text(encoding="utf-8", errors="replace")[:limit]
    if p.suffix.lower() == ".ipynb":
        try:
            return notebook_code(t)
        except ValueError:
            return ""
    return t


_EXT = r"(?:csv|tsv|tab|dta|sav|por|rds|rda|rdata|xlsx?|parquet|feather|json|txt|raw)"
_STR = re.compile(rf"""["']([^"'\n]*?\.{_EXT})["']""", re.I)
_WRITE = re.compile(r"(?:to_\w+|write[\w.]*|saveRDS|save|fwrite|dump|sink|outsheet|export)\s*[( ]", re.I)


_BUILT = re.compile(r"[*?{}$`%\[\]<>|]|^[._-]*\.\w+$|^[._-]")      # part of a name, or a pattern: the whole name exists only while the code runs
_HELPERS = {"__init__.py", "setup.py", "conftest.py"}                  # Python's own plumbing, never an analysis
_STATA_FILE = re.compile(rf"""^(?:"([^"]+)"|([\w$./\\:~-]+\.{_EXT})\b|([\w$./\\:~-]+))\s*(?:,|$|if\b|in\b|sheet|cellrange)""", re.I)


def _stata_file(cmd: str, rest: str) -> str | None:
    """The file of a Stata command. After merge, append and joinby it stands behind "using"; a bare word elsewhere is no file."""
    cmd, rest = cmd.lower(), re.sub(r"\s//.*$", "", rest).strip()
    m = re.search(r"\busing\s+(.*)$", rest, re.I)
    if m:
        rest = m.group(1)
    elif cmd in ("merge", "append", "joinby", "insheet", "outsheet"):
        return None
    elif cmd in ("import", "export"):
        rest = re.sub(r"^(?:delimited|excel|sas|spss|dbase)\s+", "", rest, flags=re.I)
    m = _STATA_FILE.match(rest)
    if not m:
        return None
    x = next(g for g in m.groups() if g)
    return x if re.search(rf"\.{_EXT}$", x, re.I) else x + ".dta"


def _io(text: str, lang: str):
    """File names that a script reads and writes, from its text. A name that is put together in code is not seen."""
    reads, writes = set(), set()
    if lang == "Stata":
        text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("#") or lang == "Stata" and s.startswith("*"):
            continue
        if lang == "Stata":
            m = re.match(rf"""^(?:qui\w*\s+)?(use|merge|append|import|insheet|joinby|save|export|outsheet)\b(.*)$""", s, re.I)
            if not m or m.group(1).lower() == "export" and "delimited" not in s:
                continue
            x = _stata_file(m.group(1), m.group(2))
            names = [x] if x else []
            (writes if m.group(1).lower() in ("save", "export", "outsheet") else reads).update(names)
        else:
            at = 0
            for m in _STR.finditer(s):          # what stands between the last file name and this one says what is done with it
                (writes if _WRITE.search(s[at:m.start()]) else reads).add(m.group(1))
                at = m.end()
    clean = lambda L: {PurePosixPath(x.replace("\\", "/")).name.lower() for x in L}
    return clean(reads), clean(writes), {PurePosixPath(x.replace("\\", "/")).name.lower(): x for x in reads}


def imports(texts: dict[str, str]) -> list[str]:
    """Modules that the scripts import, by name, as the code says it (import a, b.c as d; from e import f)."""
    import ast
    import sys
    import warnings
    out = set()
    for t in texts.values():
        try:
            with warnings.catch_warnings():        # what Python thinks of the authors' style is not our business
                warnings.simplefilter("ignore")
                tree = ast.parse(t)
            for n in ast.walk(tree):
                if isinstance(n, ast.Import):
                    out |= {a.name.split(".")[0] for a in n.names}
                elif isinstance(n, ast.ImportFrom) and n.module and not n.level:
                    out.add(n.module.split(".")[0])
        except SyntaxError:
            out |= set(re.findall(r"(?m)^\s*(?:import|from)\s+([A-Za-z_]\w*)", t))
        # readers that pandas loads by itself
        out |= {m for rx, m in ((r"\.read_excel\(|\.to_excel\(", "openpyxl"), (r"parquet\(|feather\(", "pyarrow"), (r"\.to_latex\(|\.style\b", "jinja2"), (r"statsmodels\.formula|\bsmf\.", "patsy")) if re.search(rx, t)}
    return sorted(m for m in out if m not in sys.stdlib_module_names)


def _calls(text, lang, names):
    """Scripts that a script runs itself."""
    rx = {"R": r"""source\s*\(\s*(?:here::here\(|here\(|file\.path\()?[^)]*?["']([^"']+\.[rR])["']""", "Stata": r"""(?m)^\s*(?:qui\w*\s+)?(?:do|run|include)\s+["']?([\w./\\ -]+?)(?:\.do)?["']?\s*$""",
          "Python": r"""(?:runpy\.run_path|exec\(open|os\.system|subprocess\.\w+)\s*\(+[^)\n]*?([\w./-]+\.py)"""}[lang]
    out = set()
    for x in re.findall(rx, text):
        n = PurePosixPath(x.replace("\\", "/")).name.lower()
        n = n if "." in n else n + ".do"
        out |= {f for f in names if PurePosixPath(f).name.lower() == n}
    return out


def plan(root: Path) -> dict:
    """The stages to run: scripts that make a file before those that read it, otherwise by name. One stage is a run of
    scripts in one language, because each language has its own sandbox."""
    paths = sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in LANG and not any(x.startswith((".", "_")) for x in p.relative_to(root).parts[:-1]))
    rel = {p.relative_to(root).as_posix(): p for p in _natural_order(paths)}
    text = {r: _text(p) for r, p in rel.items()}
    lang = {r: LANG[p.suffix.lower()] for r, p in rel.items()}
    has = {p.name.lower() for p in root.rglob("*") if p.is_file()}
    io_ = {r: _io(text[r], lang[r]) for r in rel}
    called = {r: _calls(text[r], lang[r], [q for q in rel if lang[q] == lang[r] and q != r]) for r in rel}
    inner = set().union(*called.values()) if called else set()
    notes, run = [], [r for r in rel if r not in inner]
    imported = {r for r in rel if lang[r] == "Python" and any(q != r and (PurePosixPath(r).stem in imports({q: text[q]}) or re.search(rf"(?m)^\s*(?:from|import)\s+(?:[\w.]*\.)?{re.escape(PurePosixPath(r).stem)}\b", text[q])) for q in rel if lang[q] == "Python")}
    helpers = {r for r in rel if PurePosixPath(r).name in _HELPERS}
    run = [r for r in run if r not in imported and r not in helpers]
    for L in sorted(set(lang.values())):       # a master script that calls nothing we can see still stands for its language
        entry = [r for r in run if lang[r] == L and ENTRY_RE.search(PurePosixPath(r).stem)]
        if len(entry) == 1 and not called[entry[0]] and len([r for r in run if lang[r] == L]) > 1 and re.search(r"\b(?:source|system2?|subprocess|run_path)\b", text[entry[0]]):
            notes.append(f"{entry[0]} starts other scripts in a way that cannot be read; every {L} script is run by itself instead")
    made = {f: r for r in run for x in [r, *called[r]] for f in io_[x][1]}
    reads = {r: set().union(*(io_[x][0] for x in [r, *called[r]])) for r in run}
    need = {r: {made[f] for f in reads[r] if f in made and made[f] != r} for r in run}
    order, left = [], list(run)
    while left:
        nxt = next((r for r in left if need[r] <= set(order) and (not order or lang[r] == lang[order[-1]])), None) or next((r for r in left if need[r] <= set(order)), None)
        if nxt is None:
            notes.append("These scripts need files from each other, so the order of their names is used: " + ", ".join(left))
            order += left
            break
        order.append(nxt)
        left.remove(nxt)
    stages = []
    for r in order:
        if not stages or stages[-1]["language"] != lang[r]:
            stages.append({"language": lang[r], "scripts": []})
        stages[-1]["scripts"].append(r)
    missing = sorted({io_[r][2].get(f, f) for r in rel for f in io_[r][0] if f not in has and f not in {x for q in rel for x in io_[q][1]}})
    built = [f for f in missing if _BUILT.search(PurePosixPath(f.replace("\\", "/")).name)]
    if built:
        missing = [f for f in missing if f not in built]
        notes.append(f"{len(built)} file name{'s are' if len(built) > 1 else ' is'} put together while the code runs, so it cannot be said beforehand whether the files are there")
    others = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and p.suffix.lower() in (".sps", ".sas", ".jl", ".m", ".sql", ".ado"))
    paths_ = [rel[r] for r in rel]
    return {"stages": stages, "run_by_others": sorted(inner | imported | helpers), "files_not_found": missing, "not_run": others, "notes": notes,
            "packages": {"Python": [m for m in imports({r: t for r, t in text.items() if lang[r] == "Python"}) if m not in {PurePosixPath(r).stem for r in rel} and not any(m in PurePosixPath(r).parts[:-1] for r in rel)], "R": r_packages(paths_, root) if "R" in lang.values() else []},
            "randomness": {L: randomness(L, root) for L in sorted(set(lang.values()))},
            "user_commands": sorted({c for r in rel if lang[r] == "Stata" for c in re.findall(r"(?m)^\s*ssc\s+install\s+(\w+)", text[r])}),
            "scripts": {r: {"language": lang[r], "reads": sorted(io_[r][0]), "writes": sorted(io_[r][1]), "needs": sorted(need.get(r, [])), "lines": text[r].count("\n") + 1} for r in rel}}


def inventory(root: Path) -> dict:
    files = []
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        kind = _BY_EXT.get(p.suffix.lower())
        files.append({"path": p.relative_to(root).as_posix(), "bytes": p.stat().st_size, "sha256": hashlib.sha256(p.read_bytes()).hexdigest(), "kind": kind or "Not recognised",
                      "abilities": [a for a in ABILITIES if CAPABILITIES[kind][1][a]] if kind else []})
    return {"files": files, "plan": plan(root)}
