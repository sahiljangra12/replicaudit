"""Run the authors' own code as shipped (no AI), and collect what it prints and writes.

R and Python run directly. Stata runs only if a licensed `stata`/`stata-mp`/`stata-se` binary is on PATH;
otherwise the package is marked for translation by the AI stage. Every change made to the authors' files
(only: disabling hard-coded working-directory calls) is recorded.

Everything here runs through isolation.run: installing packages has network access, the scripts do not.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

from . import isolation

LANG_EXT = {"R": (".r", ".rmd"), "Python": (".py", ".ipynb"), "Stata": (".do",), "Julia": (".jl",), "MATLAB": (".m",)}
ENTRY_RE = re.compile(r"(^|[_\-\s])(master|main|run_?all|runall|make|replicate|replication|run)([_\-\s.]|$)", re.I)
TEXT_OUT = {".txt", ".log", ".csv", ".tsv", ".tex", ".md", ".html", ".out", ".smcl", ".json", ".rout"}
PY_MAP = {"sklearn": "scikit-learn", "cv2": "opencv-python", "PIL": "pillow", "yaml": "pyyaml", "bs4": "beautifulsoup4",
          "skimage": "scikit-image", "Bio": "biopython", "dateutil": "python-dateutil", "pyfixest": "pyfixest",
          "linearmodels": "linearmodels", "geopandas": "geopandas", "docx": "python-docx", "fitz": "pymupdf"}


def _scripts(root: Path, exts) -> list[Path]:
    return sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in exts
                  and not any(part.startswith((".", "_")) or part == "__MACOSX" for part in p.relative_to(root).parts[:-1]))


def detect(root: Path) -> dict:
    counts = {lang: _scripts(root, ext) for lang, ext in LANG_EXT.items()}
    counts = {k: v for k, v in counts.items() if v}
    if not counts:
        return {"language": None, "scripts": [], "all": {}}
    lang = max(counts, key=lambda k: (len(counts[k]), k == "R"))
    scripts = counts[lang]
    entries = [s for s in scripts if ENTRY_RE.search(s.stem)]
    order = entries[:1] if entries else _natural_order(scripts)
    return {"language": lang, "scripts": order, "all": {k: [str(p.relative_to(root)) for p in v] for k, v in counts.items()}}


def _natural_order(scripts: list[Path]) -> list[Path]:
    def key(p):
        return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", str(p))]
    return sorted(scripts, key=key)


# ------------------------------------------------------------------ dependencies
def r_packages(scripts: list[Path], root: Path) -> list[str]:
    pk = set()
    for f in _scripts(root, LANG_EXT["R"]):
        t = f.read_text(errors="replace")
        pk |= set(re.findall(r"(?:library|require|requireNamespace)\(\s*['\"]?([A-Za-z][\w.]*)", t))
        pk |= set(re.findall(r"\b([A-Za-z][\w.]*)::", t))
        for m in re.findall(r"p_load\(([^)]*)\)", t):
            pk |= set(re.findall(r"[A-Za-z][\w.]*", m))
    base = {"base", "stats", "utils", "methods", "graphics", "grDevices", "datasets", "tools", "parallel", "grid",
            "splines", "stats4", "tcltk", "compiler", "character.only", "TRUE", "FALSE", "T", "F"}
    return sorted(pk - base)


def py_packages(root: Path) -> list[str]:
    mods = set()
    local = {p.stem for p in root.rglob("*.py")} | {p.name for p in root.rglob("*") if p.is_dir()}
    for f in _scripts(root, LANG_EXT["Python"]):
        t = f.read_text(errors="replace")
        if f.suffix == ".ipynb":
            try:
                t = "\n".join("".join(c.get("source", [])) for c in json.loads(t).get("cells", []) if c.get("cell_type") == "code")
            except Exception:
                pass
        mods |= set(re.findall(r"^\s*import\s+([A-Za-z_][\w]*)", t, re.M))
        mods |= set(re.findall(r"^\s*from\s+([A-Za-z_][\w]*)", t, re.M))
    std = set(getattr(sys, "stdlib_module_names", ()))
    return sorted(PY_MAP.get(m, m) for m in mods if m not in std and m not in local and m != "__future__")


def install(lang: str, root: Path, scripts, log, lib: Path) -> dict:
    """Install what the scripts load into `lib`, a folder used by this job only.
    Returns {"requested": [...], "from": "lockfile" | "requirements" | "guessed from the code", "exit": ...}."""
    if lang == "R":
        pk = r_packages(scripts, root)
        if not pk:
            return {"requested": []}
        log(f"installing R packages: {', '.join(pk)}")
        code = ("options(repos=c(CRAN=Sys.getenv('R_REPO','https://packagemanager.posit.co/cran/__linux__/noble/latest')), "
                "HTTPUserAgent=sprintf('R/%s R (%s)', getRversion(), paste(getRversion(), R.version$platform, R.version$arch, R.version$os)));"
                f"pk <- c({','.join(repr(p) for p in pk)}); need <- pk[!pk %in% rownames(installed.packages())];"
                "if (length(need)) install.packages(need, lib=Sys.getenv('R_LIBS_USER'), Ncpus=4, quiet=TRUE)")
        r = isolation.run(["Rscript", "-e", code], lib, [lib], _lib_env(lib), _install_limit(), network=True)
        log(f"R install exit {r.returncode}" + (": " + r.stderr[-600:] if r.returncode else ""))
        return {"requested": pk, "from": "guessed from the code", "exit": r.returncode}
    if lang == "Python":
        stop, pip = time.time() + _install_limit(), [sys.executable, "-m", "pip", "install", "-q", "--no-input", "--target", str(lib)]
        req = next(iter(sorted(root.rglob("requirements*.txt"))), None)
        if req:
            log(f"installing {req.relative_to(root)}")
            r = isolation.run([*pip, "-r", str(req)], lib, [lib], {}, _install_limit(), network=True)
            log(f"pip exit {r.returncode}" + (": " + r.stderr[-600:] if r.returncode else ""))
            return {"requested": [str(req.relative_to(root))], "from": "requirements", "exit": r.returncode}
        import importlib.util
        back = {v: k for k, v in PY_MAP.items()}
        need = [p for p in py_packages(root) if not importlib.util.find_spec(back.get(p, p))]
        failed = []
        for p in need:  # one at a time, so one unknown name doesn't block the rest
            left = int(stop - time.time())
            if left < 5 or isolation.run([*pip, p], lib, [lib], {}, left, network=True).returncode != 0:
                failed.append(p)
        if need:
            log(f"Python packages requested: {', '.join(need)}" + (f"; not installed: {', '.join(failed)}" if failed else ""))
        return {"requested": need, "from": "guessed from the code", "failed": failed, "exit": 1 if failed else 0}
    return {"requested": []}


def _lib_env(lib: Path) -> dict:
    return {"R_LIBS_USER": f"{lib}", "R_LIBS": os.pathsep.join(x for x in (str(lib), os.environ.get("R_LIBS_USER"), os.environ.get("R_LIBS")) if x),
            "PYTHONPATH": str(lib), "MPLBACKEND": "Agg", "PYTHONDONTWRITEBYTECODE": "1"}


def _install_limit() -> int:
    return int(os.environ.get("INSTALL_TIMEOUT", 1800))


# ------------------------------------------------------------------ path fixes
_ARG = r"\((?:[^()\n]|\([^()\n]*\))*\)"
PATH_FIXES = {
    "R": [(re.compile(r"(?<![\w.#])setwd\s*" + _ARG), "invisible(NULL)")],
    "Python": [(re.compile(r"(?<![\w.#])os\.chdir\s*" + _ARG), "None")],
    "Stata": [(re.compile(r"^(\s*)(cd\s+[\"'`]?[A-Za-z]:|cd\s+[\"']?/(Users|home)/)", re.M | re.I), r"\1* \2")],
}


def neutralise_paths(lang: str, root: Path, log) -> list[dict]:
    """Disable calls that move to a folder on the authors' computer. Returns every changed line, before and after."""
    changed = []
    for f in _scripts(root, LANG_EXT.get(lang, ())):
        if f.suffix == ".ipynb":
            continue
        t = f.read_bytes().decode("latin-1")  # every byte survives the round trip, whatever the encoding
        new = t
        for rx, rep in PATH_FIXES.get(lang, []):
            new = rx.sub(rep, new)
        if new != t:
            f.write_bytes(new.encode("latin-1"))
            rel = str(f.relative_to(root))
            changed += [{"file": rel, "line": i, "before": x.strip()[:200], "after": y.strip()[:200]}
                        for i, (x, y) in enumerate(zip(t.split("\n"), new.split("\n")), 1) if x != y]
    if changed:
        log("disabled hard-coded working-directory calls in: " + ", ".join(sorted({c["file"] for c in changed})))
    return changed


# ------------------------------------------------------------------ randomness and failures
_RNG = {"R": (r"\b(?:rnorm|runif|rbinom|rpois|rexp|sample|sample_n|slice_sample|boot|createDataPartition|randomForest|ranger)\s*\(", r"\bset\.seed\s*\(|\bseed\s*="),
        "Python": (r"\b(?:np\.random\.|numpy\.random\.|random\.|default_rng\(\)|\.sample\(|train_test_split\(|RandomForest)", r"\bseed\s*\(|random_state\s*=|default_rng\(\s*\d"),
        "Stata": (r"\b(?:runiform|rnormal|bootstrap|bsample|permute)\b", r"\bset\s+seed\b|\bseed\(")}


def randomness(lang: str, root: Path) -> dict:
    uses, seeds = [], []
    rx = _RNG.get(lang)
    for f in _scripts(root, LANG_EXT.get(lang, ())) if rx else []:
        t = f.read_text(errors="replace")
        if re.search(rx[0], t):
            uses.append(str(f.relative_to(root)))
        if re.search(rx[1], t):
            seeds.append(str(f.relative_to(root)))
    return {"uses_random_numbers": uses, "sets_seed": seeds, "unseeded": bool(uses) and not seeds}


_FAIL = [("missing_data", r"Could not resolve host|name resolution|cannot open URL|URLError|ConnectionError|Network is unreachable|Failed to connect",
          "The code tries to download something. Submitted code runs without network access, so the file has to be in the package."),
         ("missing_dependency", r"there is no package called ['\u2018]?([\w.]+)|No module named ['\"]?([\w.]+)|could not find function \"([\w.]+)\"|cannot open shared object file",
          "The code needs software that is not installed: {}."),
         ("missing_data", r"cannot open file ['\u2018]([^'\u2019]+)|No such file or directory: ['\"]([^'\"]+)|FileNotFoundError|does not exist in current working directory|No such file or directory",
          "The code looks for a file that is not in the package: {}."),
         ("execution_failed", r"cannot allocate vector|MemoryError|Killed", "The code ran out of memory.")]


def why_failed(stderr: str) -> tuple[str, str]:
    for kind, rx, text in _FAIL:
        m = re.search(rx, stderr or "")
        if m:
            name = next((g for g in m.groups() if g), None) if m.groups() else None
            return kind, text.format(name or "see the error message")
    tail = [x for x in (stderr or "").strip().splitlines() if x.strip()]
    return "execution_failed", "The code stopped with an error" + (": " + tail[-1].strip()[:200] if tail else ".")


# ------------------------------------------------------------------ run
def _cmd(lang, script: Path):
    if lang == "R":
        if script.suffix.lower() == ".rmd":
            return ["Rscript", "-e", f"rmarkdown::render('{script.name}')"]
        return ["Rscript", script.name]
    if lang == "Python":
        if script.suffix == ".ipynb":
            return [sys.executable, "-m", "jupyter", "nbconvert", "--to", "notebook", "--execute", "--inplace",
                    "--ExecutePreprocessor.timeout=3600", script.name]
        return [sys.executable, script.name]
    if lang == "Stata":
        exe = next((shutil.which(x) for x in ("stata-mp", "stata-se", "stata") if shutil.which(x)), None)
        return [exe, "-b", "do", script.name] if exe else None
    return None


def snapshot(root: Path) -> dict:
    return {str(p): p.stat().st_mtime for p in root.rglob("*") if p.is_file() and not p.is_symlink()}


def run_package(root: Path, out_dir: Path, timeout: int = 3 * 3600, do_install: bool = True) -> dict:
    root, out_dir = Path(root).resolve(), Path(out_dir)
    lib = root.parent / "lib"
    lib.mkdir(exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    lines = []

    def log(m):
        lines.append(time.strftime("%H:%M:%S ") + m)
        print("[authors-code]", m, flush=True)

    info = detect(root)
    others = {k: v for k, v in info["all"].items() if k != info["language"]}
    res = {"language": info["language"], "scripts_found": info["all"], "ran": [], "changed_files": [], "changes": [], "outputs": [],
           "not_run": others, "isolation": isolation.level(), "network": False, "randomness": {}, "installed": {}, "run_status": None, "reason": None}
    lang = info["language"]
    if not lang:
        log("no R, Python or Stata scripts found")
        res.update(status="no code", run_status="insufficient", reason="The package has no R, Python or Stata scripts.")
        (out_dir / "run_log.txt").write_text("\n".join(lines))
        return res
    log(f"language: {lang}; running: {', '.join(str(s.relative_to(root)) for s in info['scripts'])}")
    if lang == "Stata" and not _cmd("Stata", info["scripts"][0]):
        log("Stata is not installed on this server; the analysis will be translated to Python by the AI stage")
        res.update(status="needs translation", run_status="missing_dependency", reason="The code is Stata, which needs a licence this server does not have.")
        (out_dir / "run_log.txt").write_text("\n".join(lines))
        return res
    if lang in ("Julia", "MATLAB"):
        res.update(status="unsupported language", run_status="missing_dependency", reason=f"{lang} code cannot be run here.")
        log(f"{lang} is not supported yet")
        (out_dir / "run_log.txt").write_text("\n".join(lines))
        return res

    if others:
        log("not run (other languages): " + ", ".join(f"{len(v)} {k}" for k, v in others.items()))
    res["changes"] = neutralise_paths(lang, root, log)
    res["changed_files"] = sorted({c["file"] for c in res["changes"]})
    res["randomness"] = randomness(lang, root)
    t_end = time.time() + timeout  # one budget for installing packages and running every script
    if do_install:
        res["installed"] = install(lang, root, info["scripts"], log, lib)
    before = snapshot(root)
    ok_all = True
    for s in info["scripts"]:
        cmd = _cmd(lang, s)
        left = int(t_end - time.time())
        if left < 10:
            res["ran"].append({"script": str(s.relative_to(root)), "exit": "skipped (time limit)", "seconds": 0})
            res["time_limit_reached"] = True
            ok_all = False
            log(f"{s.relative_to(root)}: skipped, the time limit was reached")
            continue
        t0 = time.time()
        r = isolation.run(cmd, s.parent, [root], _lib_env(lib), left)
        code, so, se = r.returncode, r.stdout, r.stderr
        if r.timed_out:
            res["time_limit_reached"] = True
        rel = str(s.relative_to(root))
        name = re.sub(r"[^\w.-]+", "_", rel)
        (out_dir / f"{name}.stdout.txt").write_text(so or "")
        (out_dir / f"{name}.stderr.txt").write_text(se or "")
        res["ran"].append({"script": rel, "exit": code, "seconds": round(time.time() - t0, 1),
                           "stdout": f"{name}.stdout.txt", "stderr": f"{name}.stderr.txt"})
        log(f"{rel}: exit {code} after {time.time() - t0:.0f}s")
        if code != 0:
            ok_all = False
            if res["run_status"] is None:
                res["run_status"], res["reason"] = ("execution_failed", "The code was stopped at the time limit.") if code == "timeout" else why_failed(se)
                res["reason"] += f" (script {rel})"
            log("error tail: " + (se or "")[-800:].replace("\n", " | "))
    after = snapshot(root)
    for f, m in after.items():
        p = Path(f)
        if (f not in before or before[f] != m) and p.suffix.lower() in TEXT_OUT and p.stat().st_size < 5_000_000:
            rel = str(p.relative_to(root))
            dest = out_dir / "files" / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(p, dest)
            res["outputs"].append(rel)
    log(f"{len(res['outputs'])} text output files written by the code")
    res["status"] = "ran" if ok_all else "ran with errors"
    # A: nothing touched. B: only paths or software were changed. Never C, because the analysis itself is never edited.
    res["execution"] = "B" if res["changes"] or (res["installed"] or {}).get("requested") else "A"
    (out_dir / "run_log.txt").write_text("\n".join(lines))
    return res
