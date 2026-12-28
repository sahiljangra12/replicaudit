"""The audit pipeline (methodology v2).

inspect -> claims -> paper consistency -> authors' code -> match -> shipped output -> AI reconstruction -> sensitivity.

The findings from the authors' own code always stand on their own. An AI reconstruction is stored next to them and is
only shown as the overall result when the authors' code gave none, and then never as "reproduced".
"""
from __future__ import annotations

import csv
import json
import os
import re
import resource
import shutil
import tempfile
import time
from pathlib import Path

from . import prompts
from .backends import Backend, LoggingBackend, MissingFixture
from . import provenance
from .claims import blind_description, load_claims, normalise
from .compare import outcome_as_control, robustness_summary, script_problem
from .consistency import check as check_consistency
from .inspect_pkg import created_variables, describe_frame, profile_package, profile_to_markdown, relevant_code
from .numeric import AGREE, DIFFER, compare, compare_count, parse
from .sandbox import extract_code, run_script
from .verdicts import EXECUTION, METHODOLOGY_VERSION, UNRESOLVED

JSON_RE = re.compile(r"```json\s*\n(.*?)```", re.S)


def _log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def read_paper(path: str | Path | None) -> str:
    if not path:
        return ""
    path = Path(path)
    if path.suffix.lower() == ".pdf":
        from pypdf import PdfReader

        return "\n".join((pg.extract_text() or "") for pg in PdfReader(str(path)).pages)
    return path.read_text(encoding="utf-8", errors="replace")


def _parse_json_block(answer: str):
    m = JSON_RE.findall(answer)
    return json.loads(m[-1] if m else answer)


LOADED = prompts.PRELUDE + 'df = pd.read_parquet(WORK_DIR / "analysis.parquet")\n\n'


def short_error(text: str) -> str:
    """What a model needs from a traceback: its own line and the message, not the libraries' internals."""
    if 'File "' not in text:
        return text[-1500:]
    lines = text.splitlines()
    own = [f"{lines[i + 1].strip()}" for i, x in enumerate(lines[:-1]) if "/scripts/" in x and x.lstrip().startswith("File")]
    if "FileNotFoundError" in text:
        own.append((own.pop() if own else "") + "\n(If the task says that df is already loaded, do not read any file: use df.)")
    last = next((i for i in range(len(lines) - 1, -1, -1) if re.match(r"[A-Za-z_][\w.]*(Error|Exception|Exit|Interrupt|Iteration)\b", lines[i])), len(lines) - 1)
    return ("At the line: " + own[-1] + "\n" if own else "") + "\n".join(lines[last:])[:1200]


def parse_variants(answer: str) -> list[dict]:
    """Variants as separate code blocks with comment lines on top, or as one JSON list."""
    from .sandbox import CODE_RE
    out = []
    blocks = [b for code in CODE_RE.findall(answer) for b in re.split(r"(?mi)^(?=#\s*name:)", code)]  # also several in one block
    for code in blocks:
        head = {k.lower(): v.strip() for k, v in re.findall(r"(?mi)^#\s*(name|why|assumption|changes_estimand):\s*(.+)$", code)}
        if "report(" in code or "RESULT_JSON" in code:
            out.append({"name": "unnamed variant", **head, "code": code.strip() + "\n",
                        "changes_estimand": head.get("changes_estimand", "").lower().startswith("true")})
    if out:
        return out
    found = _parse_json_block(answer)
    return found if isinstance(found, list) else []


class Audit:
    def __init__(self, backend: Backend | None, package_dir, out_dir, paper=None, claims=None,
                 max_attempts=4, robustness="main", n_robust=8, timeout=900, pdfs=None, run_code=True):
        self.out = Path(out_dir).resolve()
        self.out.mkdir(parents=True, exist_ok=True)
        # The isolated user cannot reach a private home folder such as /home/runner, so scripts run from /tmp.
        self.tmp = Path(tempfile.mkdtemp(prefix="audit_"))
        self.work = self.tmp / "work"
        self.work.mkdir()
        self.scripts = self.out / "scripts"
        self.scripts.mkdir(exist_ok=True)
        self.backend = LoggingBackend(backend, self.out / "llm_log") if backend else None
        self.pdfs = [Path(p) for p in (pdfs or [])]
        self.run_code = run_code
        self.package_dir = Path(package_dir).resolve()
        self.paper, self.claims_path = paper, claims
        self.max_attempts, self.robustness, self.n_robust = max_attempts, robustness, n_robust
        self.timeout = timeout
        self.state = {"package": str(self.package_dir), "paper": str(paper) if paper else None,
                      "backend": backend.name if backend else "none", "model": getattr(backend, "model", None),
                      "started": time.strftime("%Y-%m-%d %H:%M"), "environment": provenance.environment(),
                      "settings": {"max_attempts": max_attempts, "robustness": robustness,
                                   "n_robust": n_robust, "timeout_s": timeout},
                      "claims": [], "prep": None, "audit_id": provenance.new_id(),
                      "methodology_version": METHODOLOGY_VERSION, "started_utc": provenance.now()}

    # ---------------------------------------------------------------- helpers
    created = ()     # (name, line of code) of variables that the authors create and the prepared data lack
    deadline = None  # time.time() after which the AI stage starts nothing new (AI_STAGE_BUDGET seconds)

    def out_of_time(self):
        return self.deadline is not None and time.time() > self.deadline

    def _ask_and_run(self, key_prefix, build_prompt, target_b=None, check=None, setup=prompts.PRELUDE):
        """Ask for a script, run it, feed errors back; returns (RunResult|None, attempts list)."""
        attempts, feedback = [], ""
        for i in range(1, self.max_attempts + 1):
            if self.out_of_time():
                attempts.append({"attempt": i, "error": "stopped: the AI stage's time limit was reached"})
                break
            key = f"{key_prefix}/attempt{i}"
            try:
                answer = self.backend.complete(key, prompts.SYSTEM, build_prompt(feedback))
            except MissingFixture:
                attempts.append({"attempt": i, "error": "no saved answer for " + key})
                break
            code = extract_code(answer)
            if not code:
                problem = "Your reply had no ```python code block."
                attempts.append({"attempt": i, "error": problem})
                feedback = prompts.FEEDBACK.format(attempt=i, problem=problem, script="(none)")
                continue
            script = self.scripts / (key.replace("/", "__") + ".py")
            script.write_text(setup + code, encoding="utf-8")
            problem = script_problem(code, target_b) or outcome_as_control(code) if target_b is not None else None
            if problem:
                attempts.append({"attempt": i, "script": script.name, "error": problem})
                feedback = prompts.FEEDBACK.format(attempt=i, problem=problem, script=code)
                continue
            r = self._run_script(script)
            att = {"attempt": i, "script": script.name, "seconds": round(r.seconds, 1)}
            if not r.ok:
                att["error"] = r.error[-3000:]
                attempts.append(att)
                feedback = prompts.FEEDBACK.format(attempt=i, problem=short_error(r.error) + self.hint(r.error), script=code)
                continue
            att["result"] = r.result
            problem = check(r.result) if check else None
            attempts.append(att)
            if problem and i < self.max_attempts:
                att["note"] = problem
                feedback = prompts.FEEDBACK.format(attempt=i, problem=problem, script=code)
                continue
            return r, attempts, code
        return None, attempts, None

    def hint(self, error: str) -> str:
        """The authors' line that creates a variable the script could not find."""
        last = short_error(error)
        lines = [f"- {n}   made by:  {line}" for n, line in self.created if re.search(rf"(?<![\w.]){re.escape(n)}(?![\w.])", last)]
        return "\nThe authors' code creates it. Do the same in Python before using it:\n" + "\n".join(lines) if lines else ""

    def _run_script(self, script):
        pkg = self.tmp / "package"
        if not pkg.exists():
            shutil.copytree(self.package_dir, pkg, symlinks=True)
            for f in self.data_files:  # the same files, also where a model tends to look for them
                link = self.work / Path(f).name
                if not os.path.lexists(link):
                    link.symlink_to(pkg / f)
        here = self.tmp / "scripts"
        here.mkdir(exist_ok=True)
        return run_script(Path(shutil.copy(script, here)), self.work, {"PACKAGE_DIR": pkg, "WORK_DIR": self.work}, self.timeout)

    # ----------------------------------------------------------------- stages
    def run(self):
        try:
            return self._run()
        finally:
            shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self):
        self.t0 = time.time()
        _log(f"inspecting package {self.package_dir}")
        profile = profile_package(self.package_dir)
        self.profile_md = profile_to_markdown(profile)
        (self.out / "package_profile.md").write_text(self.profile_md, encoding="utf-8")
        self.code_text = profile["code_text"]
        self.data_files = [d["path"] for d in profile["data_files"]]
        self.profile = profile

        self.claims = self.get_claims()
        self.state["claims"] = self.claims
        _log(f"{len(self.claims)} claims to check")
        if not self.claims:
            self.state["finished"] = time.strftime("%Y-%m-%d %H:%M")
            self.state["problem"] = "No estimates to check: none were listed and none could be found in the PDF."
            self.save()
            return self.state

        self.state["consistency"] = check_consistency(self.claims)

        # Stage A — run the authors' own code (no AI) and identify each estimate in its output
        for c in self.claims:
            c["compare"] = {"verdict": "insufficient", "execution": "F", "method": None}
        if self.run_code:
            self.run_authors_code()
            if self.state["authors_code"].get("language") == "R":
                self.state["environment"] = provenance.environment("R")
        self.shipped_output()
        self.save()

        # Stage B — AI reconstruction of what is still open, and sensitivity checks, if a model is available
        if self.backend:
            budget = int(os.environ.get("AI_STAGE_BUDGET", 0) or 0)
            if budget:
                self.deadline = time.time() + budget
                self.state["ai_stage_budget_s"] = budget
            todo = [c for c in self.claims if c["compare"]["verdict"] in UNRESOLVED]
            todo += [c for c in self.claims if c.get("main") and c not in todo and self.robustness != "none"]
            if todo and self.prepare():
                for c in todo:
                    if self.out_of_time():
                        self.state["time_limit_reached"] = True
                        break
                    self.rebuild(c)
                    self.save()
                for c in self.claims:
                    if self.out_of_time():
                        self.state["time_limit_reached"] = True
                        break
                    if c.get("code") and (self.robustness == "all" or (self.robustness == "main" and c["main"])):
                        self.robust(c)
                        self.save()
        for c in self.claims:
            sel = c["compare"].get("selected")
            if sel and not c.get("rebuilt"):
                num = sel["numbers"]
                c["rebuilt"] = {"b": num.get("computed_b"), "se": num.get("computed_se"), "n": sel.get("n")}
        self.state["finished"] = time.strftime("%Y-%m-%d %H:%M")
        self.state["finished_utc"] = provenance.now()
        self.state["ai_scripts_ran"] = sum("result" in a for c in self.claims for a in c.get("attempts") or [])
        self.state["llm_calls"] = self.backend.calls if self.backend else 0
        self.state["llm_usage"] = self.backend.usage if self.backend else None
        u = resource.getrusage(resource.RUSAGE_CHILDREN)
        self.state["resources"] = {"cpu_seconds": round(u.ru_utime + u.ru_stime, 1), "peak_memory_mb": u.ru_maxrss // 1024,
                                   "wall_seconds": round(time.time() - self.t0, 1)}
        self.save()
        return self.state

    def run_authors_code(self):
        from .match import match_claims
        from .runcode import run_package

        limit = int(os.environ.get("AUTHORS_CODE_TIMEOUT", 4 * 3600))
        t_end = time.time() + limit
        tmp = Path(tempfile.mkdtemp(prefix="authors_"))
        try:
            shutil.copytree(self.package_dir, tmp / "pkg", symlinks=True)
            run_dir = self.out / "authors_run"
            res = run_package(tmp / "pkg", run_dir, timeout=limit)
            if res["ran"]:
                res["read"] = match_claims(self.claims, run_dir, res.get("execution", "A"),
                                           {"status": res["run_status"], "reason": res["reason"]})
            else:
                for c in self.claims:
                    c["compare"] = no_run(c, res["run_status"], res["reason"])
            if res["randomness"].get("unseeded") and any(c["compare"].get("selected") for c in self.claims):
                self.replay(res, tmp, t_end)
            self.prune(run_dir, res)
            res["found"] = sum(1 for c in self.claims if c["compare"].get("selected"))
            self.state["authors_code"] = res
            _log(f"authors' code: {res.get('status')}; {res['found']} of {len(self.claims)} estimates located in its output")
        except Exception as e:
            self.state["authors_code"] = {"status": "error", "error": str(e)[:500], "ran": []}
            for c in self.claims:
                c["compare"] = no_run(c, "execution_failed", str(e)[:300])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def replay(self, res, tmp, t_end):
        """Code that draws random numbers without a seed is run a second time, to see whether its estimates move."""
        from .match import decide
        from .outputs import load_texts, read_all
        from .runcode import run_package

        first = sum(r.get("seconds") or 0 for r in res["ran"])
        if t_end - time.time() < first * 1.5 + 15:
            res["replay"] = {"done": False, "why": "not enough time left"}
        else:
            shutil.rmtree(tmp / "pkg")
            shutil.copytree(self.package_dir, tmp / "pkg", symlinks=True)
            again = self.out / "authors_run_2"
            run_package(tmp / "pkg", again, timeout=int(t_end - time.time()), do_install=False)
            texts = load_texts(again)
            ests, moved = read_all(texts), []
            for c in self.claims:
                sel = c["compare"].get("selected")
                if not sel:
                    continue
                new = decide(c, ests, texts, res.get("execution", "A")).get("selected") or {}
                if (sel.get("b"), sel.get("se")) != (new.get("b"), new.get("se")):
                    moved.append(c["id"])
                    c["compare"]["second_run"] = {"b": new.get("b"), "se": new.get("se")}
                    if c["compare"]["verdict"] in ("reproduced", "reproduced_tolerance", "discrepancy", "direction_differs", "partial"):
                        c["compare"]["verdict_before_replay"] = c["compare"]["verdict"]
                        c["compare"]["verdict"] = "human_review"
                        c["compare"]["explanation"].update(
                            differs="The code draws random numbers without a seed, and a second run gave a different estimate.",
                            action="Judge whether the reported value lies within the spread of repeated runs.")
            shutil.rmtree(again, ignore_errors=True)
            res["replay"] = {"done": True, "changed": moved}
        if not res["replay"]["done"]:
            for c in self.claims:
                if c["compare"].get("explanation"):
                    c["compare"]["explanation"]["uncertainty"].append("The code draws random numbers without a seed and was run only once.")

    @staticmethod
    def prune(run_dir, res):
        """Keep logs and small outputs only (derived data files are not committed)."""
        pruned = []
        for f in (run_dir / "files").rglob("*") if (run_dir / "files").exists() else []:
            if f.is_file() and (f.stat().st_size > 300_000 or (f.suffix.lower() in (".csv", ".tsv", ".json", ".txt") and f.stat().st_size > 50_000)):
                pruned.append(str(f.relative_to(run_dir)))
                f.unlink()
        res["pruned_large_outputs"] = pruned

    def shipped_output(self):
        """Logs that came with the package. They show what the authors obtained, but nothing was run, so the most
        they can support is "number found"."""
        from .match import decide
        from .outputs import read_all

        open_claims = [c for c in self.claims if c["compare"]["verdict"] in UNRESOLVED]
        texts = {}
        for p in sorted(self.package_dir.rglob("*")) if open_claims else []:
            if p.is_file() and not p.is_symlink() and p.suffix.lower() in (".log", ".smcl", ".out", ".rout", ".lst") and p.stat().st_size < 5_000_000:
                t = p.read_text(errors="replace")
                texts[p.relative_to(self.package_dir).as_posix()] = re.sub(r"\{[^{}\n]*\}", "", t) if p.suffix.lower() == ".smcl" else t
        if not texts:
            return
        ests = read_all({f + ("" if f.endswith((".log", ".out", ".rout")) else ".log"): t for f, t in texts.items()})
        for c in open_claims:
            r = decide(c, ests, texts, "F")
            if r["verdict"] not in UNRESOLVED:
                r["explanation"]["uncertainty"].append("This comes from output the authors supplied. " + (c["compare"].get("explanation") or {}).get("observed", ""))
                c["original_run"], c["compare"] = c["compare"], {**r, "method": "shipped_output"}

    def get_claims(self):
        if self.claims_path:
            return load_claims(self.claims_path)
        claims = self.claims_from_pdfs()
        if claims:
            return claims
        text = read_paper(self.paper)
        if not text or not self.backend:
            return []
        answer = self.backend.complete("claims/extract", prompts.SYSTEM,
                                       prompts.CLAIMS.format(max_claims=15, paper=text[:150000]))
        try:
            rows = _parse_json_block(answer)
        except Exception:
            return []
        printed = _printed_numbers(text)
        claims, dropped = [], []
        for r in rows if isinstance(rows, list) else []:
            if not isinstance(r, dict) or r.get("b") in (None, ""):
                continue
            c = normalise({**{k: v for k, v in r.items() if v is not None}, "source": "model"})
            missing = [f for f in ("b", "se", "n") if c.get(f) and not _printed_numbers(c[f]) <= printed]
            if "b" in missing or "se" in missing:  # a number that is not printed in the paper is not a claim
                dropped.append({"id": c["id"], "b": c["b"], "se": c["se"], "why": "not printed in the paper"})
                continue
            if missing:
                c["n"] = None
            c["id"] = re.sub(r"[^\w.-]+", "_", c["id"])[:60]
            claims.append(c)
        self.state["claims_rejected"] = dropped
        self._write_claims(claims)
        return claims

    def _write_claims(self, claims):
        with open(self.out / "claims_extracted.json", "w", encoding="utf-8") as fh:
            json.dump(claims, fh, indent=2, ensure_ascii=False)

    def claims_from_pdfs(self, limit=20):
        """Same table reader as the website, run with Node. No AI involved."""
        import subprocess

        pdfs = [p for p in self.pdfs if p.exists() and p.suffix.lower() == ".pdf"]
        tool = Path(__file__).resolve().parent.parent / "tools" / "extract_estimates.js"
        if not pdfs or not tool.exists():
            return []
        try:
            r = subprocess.run(["node", str(tool), *map(str, pdfs)], capture_output=True, text=True, timeout=600)
            found = json.loads(r.stdout or "[]")
        except Exception as e:
            _log(f"PDF table reader failed: {e}")
            return []
        main_tables = [s for s in found if s.get("table") and not str(s["table"]).startswith("S")]
        pick = (main_tables or found)[:limit]
        claims = [normalise({**{k: s.get(k) for k in ("id", "description", "b", "se", "n", "stars", "table", "page", "outcome", "bbox", "ci_low", "ci_high")},
                             "column": s.get("col") if s.get("heads") else None, "variable": s.get("label"),
                             "extraction_notes": "; ".join(s.get("warnings") or []), "main": bool(s.get("suggestedMain")), "source": "pdf_tables"})
                  for s in pick]
        self.state["extraction"] = {"estimates_in_pdfs": len(found), "checked": len(claims),
                                    "left_out": "estimates in supplementary tables, and any beyond the first 20" if len(found) > len(claims) else None}
        self._write_claims(claims)
        _log(f"{len(found)} estimates found in the PDF tables; checking {len(claims)}")
        return claims

    def _claims_text(self):
        return "\n".join(f"- {c['id']}: {blind_description(c)}" for c in self.claims)

    def prepare(self):
        """One dataset for all reconstructions. A package with a single data file needs no model for this: the file is
        used as shipped, and each reconstruction applies the authors' own data steps."""
        _log("preparing analysis dataset")
        target = self.work / "analysis.parquet"
        attempts, r = [], None
        self.frame_origin = "The authors' data steps are already done."
        readable = [d["path"] for d in self.profile["data_files"] if d.get("columns")]
        if len(self.data_files) == 1 and readable:
            script = self.scripts / "prep__as_shipped.py"
            script.write_text(f"{prompts.PRELUDE}save(read({readable[0]!r}))\n", encoding="utf-8")
            r = self._run_script(script)
            attempts = [{"attempt": 0, "script": script.name, "seconds": round(r.seconds, 1), "by": "ReplicAudit",
                         **({"result": r.result} if r.ok else {"error": r.error[-3000:]})}]
            r = r if r.ok else None
        if r is not None:
            self.frame_origin = "It is the authors' data file as shipped: no data step of their code has been applied yet."
        else:
            room = self.backend.code_chars
            profile = profile_to_markdown({**self.profile, "code_text": relevant_code(self.code_text, self.claims, room)})

            def prompt(feedback):
                return prompts.PREP.format(claims=self._claims_text(), profile=profile, feedback=feedback,
                                           files=", ".join(readable) or "none could be read")

            def check(res):
                return None if target.exists() else "The dataset was not saved. End the script with save(df)."

            r, more, code = self._ask_and_run("prep", prompt, check=check)
            attempts += more
        ok = r is not None and target.exists()
        self.state["prep"] = {"ok": ok, "attempts": attempts, "result": r.result if r else None,
                              "source": "as_shipped" if ok and len(attempts) == 1 and attempts[0].get("by") else "model"}
        if ok:
            self.frame_md = describe_frame(target)
            (self.out / "analysis_dataset.md").write_text(self.frame_md, encoding="utf-8")
            new = self.created = created_variables(self.code_text, re.findall(r"^- (.+?) \(", self.frame_md, re.M))[:25]
            self.missing = "" if not new else ("\nNOT IN df YET. The authors' code creates these; create the ones the claim needs, first:\n" +
                                               "\n".join(f"- {n}   made by:  {line}" for n, line in new) + "\n")
        _log(f"prep {'ok' if ok else 'FAILED'} after {len(attempts)} attempt(s)")
        return ok

    def rebuild(self, c):
        cid = c["id"]

        def prompt(feedback):
            return prompts.REBUILD.format(cid=cid, description=blind_description(c), frame=self.frame_md, origin=self.frame_origin, missing=self.missing,
                                          recipes=prompts.RECIPES, code=relevant_code(self.code_text, [c], self.backend.code_chars),
                                          feedback=feedback)

        r, attempts, code = self._ask_and_run(f"rebuild/{cid}", prompt, target_b=c["b"], setup=LOADED)
        c["attempts"] = attempts
        good = [a for a in attempts if "result" in a]
        if r is None:
            rec = {"verdict": "execution_failed", "note": "No working script within the attempt limit. This describes the pipeline, not the paper."}
        else:
            c["script"] = good[-1]["script"]
            c["code"] = code
            rec = judge_reconstruction(c, r.result, self.state)
        c["reconstruction"] = rec
        if c["compare"]["verdict"] in UNRESOLVED and r is not None:
            c["original_run"] = c["compare"]
            c["compare"] = {**rec, "method": "ai_rebuild"}
            c["rebuilt"] = rec["values"]
        _log(f"{cid}: reconstruction {rec['verdict']} ({len(attempts)} attempt(s))")

    def robust(self, c):
        cid = c["id"]
        key = f"robust/{cid}"
        if c["reconstruction"]["verdict"] != "reconstruction_only":
            c["robustness"] = {"error": "not run: the reconstruction does not arrive at the reported numbers, so variants of it would say nothing about the paper"}
            return
        term = c["reconstruction"]["stated_model"].get("term")
        seen = [tuple(c["reconstruction"]["values"].get(k) for k in ("b", "se", "n"))]
        try:
            answer = self.backend.complete(key, prompts.SYSTEM, prompts.ROBUST.format(
                cid=cid, description=blind_description(c), script=c["code"], k=self.n_robust, term=term,
                frame=self.frame_md, recipes=prompts.RECIPES))
            variants = parse_variants(answer)[:self.n_robust]
        except MissingFixture:
            return
        except Exception as e:
            c["robustness"] = {"error": f"the model's variants could not be read ({type(e).__name__})"}
            return
        if not variants:
            c["robustness"] = {"error": "the model proposed no usable variant"}
            return
        out = []
        for j, v in enumerate(variants, 1):
            if self.out_of_time():
                self.state["time_limit_reached"] = True
                break
            script = self.scripts / f"robust__{cid}__{j:02d}.py"
            if not isinstance(v, dict) or not v.get("code"):
                continue
            script.write_text(LOADED + v["code"], encoding="utf-8")
            problem = script_problem(v["code"], c["b"]) or outcome_as_control(v["code"])
            if problem:
                out.append({"name": _no_numbers(v.get("name")), "script": script.name, "origin": "exploratory", "error": problem})
                continue
            r = self._run_script(script)
            row = {"name": _no_numbers(v.get("name")), "why": _no_numbers(v.get("why")), "assumption": _no_numbers(v.get("assumption")),
                   "changes_estimand": bool(v.get("changes_estimand")), "origin": "exploratory", "script": script.name}
            this = tuple(_num(r.result.get(k)) for k in ("b", "se", "n")) if r.ok else None
            if r.ok and term and r.result.get("term") != term:
                row["error"] = f"left out: it reports the coefficient {r.result.get('term')}, not {term}"
            elif r.ok and None not in this[:2] and any(_same(this, x) for x in seen):
                row["error"] = "left out: it fits the same model as the main script or as an earlier variant"
            elif r.ok:
                seen.append(this)
                row.update({k: _num(r.result.get(k)) for k in ("b", "se", "p")}, n=r.result.get("n"))
            else:
                row["error"] = r.error[-1500:]
            out.append(row)
            _log(f"  {cid} robustness {j}/{len(variants)} {row.get('name')}: "
                 f"{row.get('b', 'error')}")
        c["robust_base"] = c["reconstruction"]["values"]
        base = c["robust_base"]["b"]
        c["robustness"] = {"variants": out, "summary": robustness_summary(base, out)}

    def save(self):
        with open(self.out / "audit.json", "w") as fh:
            json.dump(self.state, fh, indent=2, ensure_ascii=False, default=str)
        rows = []
        for c in self.state["claims"]:
            rb = c.get("rebuilt") or {}
            cmp_ = c.get("compare") or {}
            sel = cmp_.get("selected") or {}
            rows.append({"id": c["id"], "description": c["description"], "table": c.get("table"), "column": c.get("column"),
                         "outcome": c.get("outcome"), "variable": c.get("variable"), "paper_b": c["b"],
                         "paper_se": c.get("se"), "paper_n": c.get("n"), "computed_b": rb.get("b"), "computed_se": rb.get("se"),
                         "computed_n": rb.get("n"), "verdict": cmp_.get("verdict", "pending"), "numeric": cmp_.get("numeric"),
                         "specification": cmp_.get("specification"), "evidence": cmp_.get("evidence"),
                         "execution": cmp_.get("execution"), "file": sel.get("file"), "line": sel.get("line"),
                         "candidates": cmp_.get("candidates_total", 0), "attempts": len(c.get("attempts") or [])})
        with open(self.out / "results.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()) if rows else ["id"])
            w.writeheader()
            w.writerows(rows)


def no_run(c: dict, status: str | None, reason: str | None) -> dict:
    """The finding for a claim when no code produced any output."""
    from .match import decide
    return {**decide(c, [], {}, "A", {"status": status or "insufficient", "reason": reason}), "method": "authors_code"}


def judge_reconstruction(c: dict, res: dict, state: dict) -> dict:
    """An AI-written script ran. Agreement supports the paper; disagreement may be the script's fault, so it is
    always sent to a person and never reported as a discrepancy of the paper."""
    v = {"b": _num(res.get("b")), "se": _num(res.get("se")), "n": res.get("n")}
    b, se, n = compare(c["b"], v["b"]), compare(c.get("se"), v["se"]), compare_count(c.get("n"), v["n"])
    ok = b == AGREE and (not c.get("se") or se == AGREE) and (not c.get("n") or n == AGREE) and bool(c.get("se") or c.get("n"))
    ok = ok and parse(c["b"]).informative
    model = f"{state.get('model') or state.get('backend')}"
    return {"verdict": "reconstruction_only" if ok else "human_review", "execution": "E", "execution_label": EXECUTION["E"],
            "numeric": {AGREE: "agrees", DIFFER: "differs"}.get(b, "undetermined"), "specification": "unverified", "evidence": "partial",
            "numbers": {"b": b, "se": se if c.get("se") else "not reported", "n": n if c.get("n") else "not reported"}, "values": v,
            "stated_model": {k: res.get(k) for k in ("outcome", "term", "estimator", "translation_notes")},
            "candidates": [], "selected": None, "explanation": {
                "tested": f"{c['description']}. {EXECUTION['E']} ({model}). The model was not shown the reported numbers.",
                "expected": f"{c['b']}" + (f" (se {c['se']})" if c.get("se") else "") + (f", N = {c['n']}" if c.get("n") else "") + ", as printed in the paper.",
                "observed": f"{v['b']} (se {v['se']}), N = {v['n']}.",
                "differs": "Nothing that was checked." if ok else "The rebuilt analysis does not arrive at all the reported numbers. The difference may lie in the reconstruction rather than in the paper.",
                "uncertainty": ["The translation has not been checked by a person.", "The authors' own code did not confirm this estimate."],
                "action": "Compare the script with the authors' code line by line."}}


_DECIMAL = re.compile(r"[-+]?\d*\.\d+")


def _no_numbers(s):
    """Model-written text may explain, but may not state results."""
    return None if s is None else _DECIMAL.sub("[number removed]", str(s))[:400]


def _printed_numbers(s) -> set:
    """Every number printed in a text, without sign, thousands separators or a leading zero."""
    from .numeric import MINUS
    out = set()
    for t in re.findall(r"\d[\d,]*\.?\d*|\.\d+", str(s).translate(MINUS)):
        t = t.replace(",", "").rstrip(".") if not re.search(r"\.\d", t) else t.replace(",", "")
        out.add(t[1:] if t.startswith("0.") else t)
    return out


def _same(a, b) -> bool:
    return all(x is not None and y is not None and abs(x - y) <= 1e-9 * max(abs(x), abs(y), 1e-9) for x, y in zip(a, b))


def _num(x):
    try:
        return None if x is None else float(x)
    except (TypeError, ValueError):
        return None
