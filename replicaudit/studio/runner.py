"""Run the scripts of a package inside this interpreter, for the browser, where there are no processes.

This module is meant for a disposable WebAssembly sandbox that holds nothing but the package: the page creates it for one
stage of one audit, gives it no network and no storage, and throws it away afterwards. It must never be used in a process
that has anything to protect. The server keeps using runcode.py with isolation.py.

The rules are those of runcode.py: calls that move to a folder of the authors' computer are disabled and recorded, nothing
else in a script is changed, and what a script prints and writes is collected as text.
"""
from __future__ import annotations

import contextlib
import gc
import io
import json
import os
import re
import runpy  # noqa: F401  (packages import it lazily; loaded before the script runs)
import sys
import time
import traceback
import types
from pathlib import Path

from ..runcode import TEXT_OUT, neutralise_paths, randomness, why_failed

MAX_OUT = 4_000_000          # characters kept of what one script prints
MAX_FILE = 5_000_000         # bytes of one written text file
MAX_TOTAL = 40_000_000


class _Tail(io.StringIO):
    """Output up to a limit; the rest is counted, not kept."""
    def __init__(self):
        super().__init__()
        self.left, self.lost = MAX_OUT, 0

    def write(self, s):
        if self.left > 0:
            super().write(s[:self.left])
        self.lost += max(0, len(s) - max(self.left, 0))
        self.left -= len(s)
        return len(s)

    def text(self):
        return self.getvalue() + (f"\n[{self.lost:,} more characters were printed and are not kept]\n" if self.lost else "")


def notebook_code(text: str) -> str:
    """The code cells in order. The last expression of a cell is printed, as a notebook shows it. Shell lines are left out."""
    import ast
    out = []
    for i, c in enumerate(json.loads(text).get("cells", []), 1):
        if c.get("cell_type") != "code":
            continue
        s = "".join(c.get("source", []))
        s = "\n".join(("pass  # not run: " if re.match(r"\s*[!%]", x) else "") + (x.strip() if re.match(r"\s*[!%]", x) else x) for x in s.split("\n"))
        try:
            t = ast.parse(s)
            if t.body and isinstance(t.body[-1], ast.Expr):
                e = t.body[-1]
                lines = s.split("\n")
                head, tail = lines[:e.lineno - 1], "\n".join(lines[e.lineno - 1:])
                if e.col_offset == 0 and not tail.rstrip().endswith(";"):
                    tail = ast.unparse(e.value)
                    s = "\n".join(head) + f"\n__shown__ = ({tail})\nif __shown__ is not None: print(__shown__)"
        except SyntaxError:
            pass
        out.append(f"# cell {i}\n{s}")
    return "\n\n".join(out)


def _state(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): (p.stat().st_size, p.stat().st_mtime_ns) for p in root.rglob("*") if p.is_file() and not p.is_symlink()}


def _name(rel):
    return re.sub(r"[^\w.-]+", "_", rel)


def _forget(root: Path, before: set):
    """Modules of the package are loaded afresh by the next script, as in a new process."""
    for k in list(sys.modules):
        f = getattr(sys.modules[k], "__file__", None) if k not in before else None
        if f and str(f).startswith(str(root)):
            del sys.modules[k]


def _fresh_rng():
    import random
    random.seed()
    if "numpy" in sys.modules:
        sys.modules["numpy"].random.seed()


def run_python(root, scripts: list[str], stop_at: float | None = None) -> dict:
    root = Path(root).resolve()
    os.environ["MPLBACKEND"] = "Agg"
    res = {"language": "Python", "ran": [], "texts": {}, "changes": neutralise_paths("Python", root, lambda m: None), "randomness": randomness("Python", root), "run_status": None, "reason": None}
    before = _state(root)
    keep = (os.getcwd(), list(sys.path), list(sys.argv), set(sys.modules))
    for rel in scripts:
        f, t0, out, err = root / rel, time.time(), _Tail(), _Tail()
        code = 0
        if stop_at and t0 > stop_at:
            res["ran"].append({"script": rel, "exit": "skipped (time limit)", "seconds": 0})
            continue
        try:
            src = f.read_text(encoding="utf-8", errors="replace")
            src = notebook_code(src) if f.suffix.lower() == ".ipynb" else src
            os.chdir(f.parent)
            sys.path[:] = [str(f.parent), *keep[1]]
            sys.argv[:] = [f.name]
            _fresh_rng()
            main = types.ModuleType("__main__")
            main.__file__ = str(f)
            was, sys.modules["__main__"] = sys.modules.get("__main__"), main
            try:
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    exec(compile(src, str(f), "exec"), main.__dict__)
            finally:
                if was is not None:
                    sys.modules["__main__"] = was
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else 0 if e.code is None else 1
            if isinstance(e.code, str):
                err.write(e.code)
        except BaseException as e:  # the script's own error: reported, never raised here
            code = 1
            tb = e.__traceback__
            while tb and tb.tb_frame.f_code.co_filename != str(f):
                tb = tb.tb_next
            err.write("".join(traceback.format_exception(type(e), e, tb))[-20_000:])
        finally:
            os.chdir(keep[0])
            sys.path[:], sys.argv[:] = keep[1], keep[2]
            _forget(root, keep[3])
            if "matplotlib.pyplot" in sys.modules:
                sys.modules["matplotlib.pyplot"].close("all")
            gc.collect()
        _done(res, rel, code, out.text(), err.text(), t0)
    res["execution"] = "B"      # the software is the browser's, so it is never "without changes"
    return _collect(res, root, before)


def _done(res, rel, code, out, err, t0):
    n = _name(rel)
    res["texts"][f"{n}.stdout.txt"], res["texts"][f"{n}.stderr.txt"] = out, err
    res["ran"].append({"script": rel, "exit": code, "seconds": round(time.time() - t0, 2)})
    if code != 0 and res["run_status"] is None:
        res["run_status"], res["reason"] = why_failed(err)
        res["reason"] += f" (script {rel})"


def _collect(res, root, before):
    after, total = _state(root), 0
    written = [f for f, v in after.items() if before.get(f) != v]
    res["written"], res["outputs"] = sorted(written), []
    res["inputs_changed"] = sorted(f for f in written if f in before)
    for f in sorted(written):
        p = root / f
        if p.suffix.lower() in TEXT_OUT and after[f][0] <= MAX_FILE and total + after[f][0] <= MAX_TOTAL and "__pycache__" not in f:
            total += after[f][0]
            res["texts"][f"files/{f}"] = p.read_text(encoding="utf-8", errors="replace")
            res["outputs"].append(f)
    res["status"] = "ran" if all(r["exit"] == 0 for r in res["ran"]) else "ran with errors"
    return res


# ------------------------------------------------------------------ R, which runs in a sandbox of its own (webR)
def r_code(text: str) -> str:
    """The R blocks of an R Markdown or Quarto file, in order. Blocks marked eval=FALSE are left out."""
    out = []
    for i, (opt, code) in enumerate(re.findall(r"(?ms)^```+\s*\{r([^}]*)\}\s*$\n(.*?)^```+\s*$", text), 1):
        if not re.search(r"eval\s*=\s*F(ALSE)?\b", opt) and not re.search(r"(?m)^#\|\s*eval:\s*false", code):
            out.append(f"# block {i}\n{code}")
    return "\n".join(out)


def prepare_r(root, scripts: list[str]) -> dict:
    import shutil
    import tempfile
    src = Path(root).resolve()
    root = Path(tempfile.mkdtemp(prefix="r_"))        # a copy: this box keeps the supplied files as they came
    for p in src.rglob("*"):
        if p.is_file() and p.suffix.lower() in (".r", ".rmd", ".qmd"):
            (root / p.relative_to(src)).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(p, root / p.relative_to(src))
    changes = neutralise_paths("R", root, lambda m: None)
    out = {}
    for rel in scripts:
        t = (root / rel).read_text(encoding="utf-8", errors="replace").lstrip("\ufeff")
        out[rel] = {"code": r_code(t) if rel.lower().endswith((".rmd", ".qmd")) else t, "dir": Path(rel).parent.as_posix().removeprefix(".")}
    res = {"scripts": out, "changes": changes, "randomness": randomness("R", root)}
    shutil.rmtree(root, ignore_errors=True)
    return res


def collect_r(ran: list[dict], written: dict[str, str], inputs: list[str]) -> dict:
    """What the R sandbox returned, in the same form as the other languages. `written`: text files that the code made."""
    res = {"language": "R", "ran": [], "texts": {}, "run_status": None, "reason": None, "execution": "B"}
    for x in ran:
        n = _name(x["script"])
        res["texts"][f"{n}.stdout.txt"], res["texts"][f"{n}.stderr.txt"] = x["out"][:MAX_OUT], x["err"][-200_000:]
        res["ran"].append({k: x[k] for k in ("script", "exit", "seconds")})
        if x["exit"] not in (0, "skipped (time limit)") and res["run_status"] is None:
            res["run_status"], why = why_failed(x["err"])
            res["reason"] = f"{why} (script {x['script']})"
    res["texts"].update({f"files/{f}": t for f, t in written.items()})
    res["outputs"], res["inputs_changed"] = sorted(written), sorted(inputs)
    res["status"] = "ran" if all(r["exit"] == 0 for r in res["ran"]) else "ran with errors"
    return res


# ------------------------------------------------------------------ Stata commands, by the studio's interpreter
def _delimit(text):
    """#delimit ; -> one command on one line"""
    out, semi, buf = [], False, ""
    for line in re.sub(r"/\*.*?\*/", " ", text, flags=re.S).split("\n"):
        m = re.match(r"^\s*#d(?:elimit|elim)?\s*(;|cr)", line)
        if m:
            semi = m.group(1) == ";"
            continue
        if not semi:
            out.append(line)
            continue
        buf += " " + line.strip()
        while ";" in buf:
            one, buf = buf.split(";", 1)
            out.append(one.strip())
    return "\n".join(out)


class StataFiles:
    """The commands that read, join and save files, which the interpreter itself does not have. Everything stays inside `root`."""
    def __init__(self, mod, root: Path):
        self.m, self.root, self.cwd, self.skipped, self.temp = mod, root, root, [], {}

    def path(self, name, exts=(".dta",)):
        name = name.strip().strip('"').replace("\\", "/")
        if name in self.temp:
            return self.temp[name]
        for base in (self.cwd, self.root):
            p = (base / name).resolve()
            for q in [p, *(Path(str(p) + e) for e in exts)]:
                if q.is_file() and self.root in q.parents:
                    return q
        same = [q for q in self.root.rglob("*") if q.is_file() and q.name.lower() in {Path(name).name.lower() + e for e in ("", *exts)}]
        if len(same) == 1:       # a path of the authors' computer; the file name is unique in the package
            self.m._note(f"{name} was found as {same[0].relative_to(self.root).as_posix()}")
            return same[0]
        raise self.m.StataError(f"file {name} not found", 601)

    def read(self, p: Path):
        import pandas as pd
        ext = p.suffix.lower()
        if ext == ".dta":
            d = pd.read_stata(p, convert_categoricals=False)     # codes, not labels: i.region means the numbers
        elif ext in (".csv", ".txt", ".tsv", ".raw"):
            d = pd.read_csv(p, sep=None if ext in (".txt", ".raw") else "\t" if ext == ".tsv" else ",", engine="python" if ext in (".txt", ".raw") else None)
            d.columns = [re.sub(r"[^0-9a-z_]+", "", str(c).lower()) or f"v{i + 1}" for i, c in enumerate(d.columns)]
        elif ext in (".xls", ".xlsx"):
            d = pd.read_excel(p)
        else:
            raise self.m.StataError(f"{ext} files cannot be opened by this command here", 610)
        return d

    def target(self, args):
        q = re.findall(r'"([^"]+)"', args)
        rest = re.sub(r"\b(delimited|excel|using|clear|firstrow|insheet)\b", " ", args).split()
        if not q and not rest:
            raise self.m.StataError("invalid file specification", 198)
        return q[0] if q else rest[-1]

    def use(self, c):
        p = self.path(self.target(c["args"]), (".dta", ".csv"))
        d = self.read(p)
        names = c["args"].split("using")[0].split() if "using" in c["args"] and c["cmd"] == "use" else []
        self.m.NS["df"] = d[names] if names else d
        if c.get("if"):
            self.m.c_keep({**c, "args": "", "cmd": "keep"})
        self.m._note(f"{p.relative_to(self.root).as_posix() if self.root in p.parents else 'temporary file'}: {len(d):,} observations, {d.shape[1]} variables")

    def save(self, c):
        name = self.target(c["args"]) if c["args"] else "data.dta"
        d = self.m.NS["df"]
        if name.startswith("__tmp_"):
            p = Path(self.root.parent / name)
            d.to_pickle(p)
            self.temp[name] = p
            return
        p = (self.cwd / name.replace("\\", "/")).resolve()
        if self.root not in p.parents and p != self.root:
            raise self.m.StataError("files can be saved only inside the package", 603)
        p.parent.mkdir(parents=True, exist_ok=True)
        if p.suffix.lower() == ".csv" or c["cmd"] in ("outsheet",) or c["args"].startswith("delimited"):
            d.to_csv(p if p.suffix else p.with_suffix(".csv"), index=False)
        else:
            d.to_stata(p if p.suffix else p.with_suffix(".dta"), write_index=False, version=118)
        self.m._note(f"file {name} saved")

    def other(self, args):
        name = self.target(args.split("using", 1)[1])
        if name in self.temp:
            import pandas as pd
            return pd.read_pickle(self.temp[name])
        return self.read(self.path(name, (".dta", ".csv")))

    def merge(self, c):
        import pandas as pd
        m = re.match(r"^(1:1|m:1|1:m)\s+(.+?)\s+using\s+(.+)$", c["args"])
        if not m:
            raise self.m.StataError("this form of merge is not supported here (m:m, merge on _n, or the syntax before Stata 11)", 198)
        kind, keys, d, o = m.group(1), m.group(2).split(), self.m.NS["df"], self.other(c["args"])
        for side, x, one in (("master", d, kind[0] == "1"), ("using", o, kind[2] == "1")):
            gone = [k for k in keys if k not in x.columns]
            if gone:
                raise self.m.StataError(f"variable {gone[0]} not found in the {side} data", 111)
            if one and x.duplicated(keys).any():
                raise self.m.StataError(f"variables {' '.join(keys)} do not uniquely identify observations in the {side} data", 459)
        opt = {k.lower(): (v or "") for k, v in re.findall(r"(\w+)(?:\(([^)]*)\))?", c["opts_text"])}
        if set(opt) & {"update", "replace"}:
            raise self.m.StataError("merge with update or replace is not supported here", 198)
        if opt.get("keepusing"):
            o = o[list(dict.fromkeys(keys + self.m._vars(opt["keepusing"], o)))]
        dup = [x for x in o.columns if x in d.columns and x not in keys]
        o = o.drop(columns=dup)                                   # Stata keeps the master's values
        j = d.merge(o, on=keys, how="outer", indicator="_merge")
        j["_merge"] = j["_merge"].map({"left_only": 1, "right_only": 2, "both": 3}).astype(int)
        self.m._say(f"    matched {int((j['_merge'] == 3).sum()):,}, only in master {int((j['_merge'] == 1).sum()):,}, only in using {int((j['_merge'] == 2).sum()):,}")
        want = {"1": 1, "master": 1, "mas": 1, "2": 2, "using": 2, "us": 2, "3": 3, "match": 3, "mat": 3, "matched": 3}
        if opt.get("keep"):
            j = j[j["_merge"].isin([want[w] for w in opt["keep"].split() if w in want])]
        self.m.NS["df"] = (j.drop(columns="_merge") if set(opt) & {"nogen", "nogenerate", "nogenerat"} else j).reset_index(drop=True)

    def append(self, c):
        import pandas as pd
        self.m.NS["df"] = pd.concat([self.m.NS["df"], self.other(" " + c["args"])], ignore_index=True)


def run_stata(root, scripts: list[str], module_source: str, stop_at: float | None = None) -> dict:
    """module_source: the text of the studio's stata.py. The output is that interpreter's, in Stata's layout."""
    import math

    import pandas as pd
    root = Path(root).resolve()
    res = {"language": "Stata", "ran": [], "texts": {}, "changes": [], "randomness": randomness("Stata", root), "run_status": None, "reason": None, "not_run_lines": []}
    before = _state(root)

    def finite(v):
        return {k: finite(x) for k, x in v.items()} if isinstance(v, dict) else [finite(x) for x in v] if isinstance(v, (list, tuple)) else None if isinstance(v, float) and not math.isfinite(v) else v

    def program(rel, depth=0):
        f = root / rel
        mod = types.ModuleType("stata")
        ns = {"df": None}
        mod.__dict__.update(NS=ns, STATE={}, _finger=lambda d: ((len(d), d.shape[1]),), _tidy=lambda d: d, _finite=finite)
        exec(compile(module_source, "stata.py", "exec"), mod.__dict__)
        fs = StataFiles(mod, root)
        fs.cwd = f.parent
        split = mod._split

        def with_opts(line):       # merge needs its options as written
            c = split(line)
            c["opts_text"] = line.split(",", 1)[1] if "," in line else ""
            return c
        mod._split = with_opts

        def skipped(c):
            res["not_run_lines"].append({"script": rel, "command": c["cmd"], "args": (c["args"] or "")[:160]})
            mod._note(f"{c['cmd']} is not available here, so this line was skipped")
        mod.CMDS.update({"use": fs.use, "import": fs.use, "insheet": fs.use, "save": fs.save, "saveold": fs.save, "outsheet": fs.save, "merge": fs.merge, "append": fs.append,
                         "export": lambda c: fs.save(c) if c["args"].startswith("delimited") else mod.c_noop(c), "compress": lambda c: None})
        mod.CMDS["tempfile"] = lambda c: mod._MAC.update({n: f"__tmp_{n}.pkl" for n in c["args"].split()})
        for k in ("eststo", "esttab", "estout", "outreg2", "putexcel", "ssc", "net", "estimates", "sysuse", "webuse", "infile", "program"):
            mod.CMDS[k] = skipped
        text = _delimit(f.read_text(encoding="utf-8", errors="replace"))
        text = re.sub(r"(?m)^(\s*(?:qui(?:etly)?\s+|cap(?:ture)?\s+)*)eststo\s*(?:\w+\s*)?(?:,[^:\n]*)?:\s*", r"\1", text)     # the stored model still has to be fitted
        do = re.search(r"(?m)^\s*(?:qui\w*\s+)?(?:do|run|include)\s+[\"']?([\w./\\ -]+?)(?:\.do)?[\"']?\s*$", text)
        if do:       # a master file: the files it names run in its order, each from the state the last one left on disk
            names, rest = [], []
            for line in text.split("\n"):
                m = re.match(r"^\s*(?:qui\w*\s+)?(?:do|run|include)\s+[\"']?([\w./\\ -]+?)(?:\.do)?[\"']?\s*$", line)
                (names if m else rest).append(m.group(1).replace("\\", "/") if m else line)
            hits = [next((q for q in root.rglob("*.do") if q.with_suffix("").as_posix().lower().endswith("/" + n.lower())), None) for n in names]
            if depth > 3 or any(h is None for h in hits):
                return "", f"file {names[hits.index(None)] if None in hits else rel}.do not found"
            logs = ""
            for h in hits:
                o, e = program(h.relative_to(root).as_posix(), depth + 1)
                logs += f"\n. do {h.name}\n{o}"
                if e:
                    return logs, e
            return logs, None
        ns["df"] = pd.DataFrame()
        r = json.loads(mod.stata_run(text))
        return r["out"], r["error"]

    for rel in scripts:
        t0 = time.time()
        if stop_at and t0 > stop_at:
            res["ran"].append({"script": rel, "exit": "skipped (time limit)", "seconds": 0})
            continue
        try:
            out, error = program(rel)
        except Exception as e:
            out, error = "", f"{type(e).__name__}: {e}"
        n = _name(rel)
        res["texts"][f"{n}.log"] = out[:MAX_OUT]
        res["ran"].append({"script": rel, "exit": 1 if error else 0, "seconds": round(time.time() - t0, 2)})
        if error and res["run_status"] is None:
            miss = re.search(r"file (.+) not found", error)
            res["run_status"] = "missing_data" if miss else "missing_dependency" if "unrecognized" in error else "execution_failed"
            res["reason"] = f"{'The code looks for a file that is not in the package: ' + miss.group(1) if miss else 'The interpreter stopped: ' + error[:300]} (script {rel})"
    res["execution"] = "G"
    return _collect(res, root, before)
