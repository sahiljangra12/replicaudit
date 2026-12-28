"""Run model-written scripts through isolation.run and read their result."""
from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from . import isolation

RESULT_RE = re.compile(r"^RESULT_JSON:\s*(\{.*\})\s*$", re.M)
CODE_RE = re.compile(r"```(?:python|py)?\s*\n(.*?)```", re.S)


@dataclass
class RunResult:
    ok: bool
    result: dict | None
    stdout: str
    stderr: str
    seconds: float
    error: str = ""
    extra: dict = field(default_factory=dict)


def extract_code(answer: str) -> str | None:
    blocks = CODE_RE.findall(answer)
    if blocks:
        return max(blocks, key=len).strip() + "\n"
    if "RESULT_JSON" in answer and "import" in answer:  # bare script
        return answer.strip() + "\n"
    return None


def run_script(script: Path, workdir: Path, env_extra: dict, timeout: int = 900) -> RunResult:
    r = isolation.run([sys.executable, "-I", str(script)], workdir, [workdir], {"MPLBACKEND": "Agg", **env_extra}, timeout,
                      readable=[script, env_extra.get("PACKAGE_DIR", workdir)])
    if r.timed_out:
        return RunResult(False, None, r.stdout, r.stderr, r.seconds, error=f"timed out after {timeout}s")
    if r.returncode != 0:
        return RunResult(False, None, r.stdout, r.stderr, r.seconds,
                         error="script failed:\n" + "\n".join(r.stderr.strip().splitlines()[-120:]))
    m = RESULT_RE.findall(r.stdout)
    if not m:
        return RunResult(False, None, r.stdout, r.stderr, r.seconds, error="script ran but printed no RESULT_JSON line")
    try:
        res = json.loads(m[-1])
    except json.JSONDecodeError as e:
        return RunResult(False, None, r.stdout, r.stderr, r.seconds, error=f"bad RESULT_JSON: {e}")
    return RunResult(True, res, r.stdout, r.stderr, r.seconds)
