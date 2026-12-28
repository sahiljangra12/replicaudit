"""Run untrusted code (the authors' scripts, package installers, model-written scripts) away from everything else.

Each job gets its own user id, process tree, IPC space and network namespace; no privileges, no way to gain any
(no_new_privs), an empty environment apart from a short allow-list, and limits on time, memory, processes and file size.
There is no network unless the caller asks for it (only the package installer does).

It needs root or password-less sudo, as on GitHub's runners. Where that is missing, `level()` is "process": a plain
child process with a cleaned environment. That is not a security boundary, so REPLICAUDIT_REQUIRE_ISOLATION=1
(set in the public workflow) refuses to run anything in that mode.

What this does not do: it shares the machine's kernel and file system. Files that are world-readable can be read
by the job, so nothing secret may be left on the machine that runs it.
"""
from __future__ import annotations

import functools
import os
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

UID = 61234
ENV_ALLOW = ("PATH", "LANG", "LC_ALL", "TZ", "R_REPO", "HTTPS_PROXY", "https_proxy", "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE",
             "CURL_CA_BUNDLE", "PIP_CERT", "LD_LIBRARY_PATH", "R_HOME", "PYTHONHASHSEED")
LIMITS = {"mem_gb": 12, "file_gb": 2, "procs": 1024, "files": 4096}


class IsolationError(RuntimeError):
    pass


@dataclass
class Result:
    returncode: int | str
    stdout: str
    stderr: str
    seconds: float
    isolation: str
    network: bool

    @property
    def timed_out(self):
        return self.returncode == "timeout"


def _sudo() -> list[str] | None:
    if os.geteuid() == 0:
        return []
    if shutil.which("sudo") and subprocess.run(["sudo", "-n", "true"], capture_output=True).returncode == 0:
        return ["sudo", "-n"]
    return None


@functools.lru_cache(maxsize=1)
def level() -> str:
    if os.environ.get("REPLICAUDIT_ISOLATION") == "process":
        return "process"
    su = _sudo()
    if su is None or not all(shutil.which(x) for x in ("unshare", "setpriv", "prlimit", "timeout")):
        return "process"
    try:
        r = subprocess.run(su + _wrap(["true"], {}, 20, False), capture_output=True, timeout=30)
        return "namespace" if r.returncode == 0 else "process"
    except (OSError, subprocess.SubprocessError):
        return "process"


def _wrap(cmd, env, timeout, network):
    ns = ["unshare", "--pid", "--fork", "--mount-proc", "--kill-child", "--ipc", "--uts"] + ([] if network else ["--net"])
    lim = [f"--as={LIMITS['mem_gb'] << 30}", f"--fsize={LIMITS['file_gb'] << 30}", f"--nproc={LIMITS['procs']}",
           f"--nofile={LIMITS['files']}", "--core=0"]
    return (["timeout", "-s", "KILL", str(int(timeout))] + ns + ["sh", "-c", 'ip link set lo up 2>/dev/null; exec "$@"', "sh",
            "setpriv", f"--reuid={UID}", f"--regid={UID}", "--clear-groups", "--no-new-privs", "--inh-caps=-all", "--bounding-set=-all",
            "prlimit", *lim, "env", "-i", *[f"{k}={v}" for k, v in env.items()]] + list(cmd))


def clean_env(extra: dict | None = None, network=False) -> dict:
    env = {k: os.environ[k] for k in ENV_ALLOW if k in os.environ and (network or "proxy" not in k.lower())}
    env.update({k: str(v) for k, v in (extra or {}).items()})
    return env


def _open_way(path: Path):
    for p in path.parents:
        st = p.stat()
        if st.st_uid == os.geteuid() and str(p).startswith(("/tmp/", "/var/tmp/")) and not st.st_mode & 0o001:
            p.chmod(st.st_mode | 0o011)


def _own(paths, uid, gid):
    su = _sudo()
    for p in paths:
        subprocess.run([*(su or []), "chown", "-hR", f"{uid}:{gid}", str(p)], check=False, capture_output=True)


def _read(f, limit=20_000_000) -> str:
    f.seek(0)
    return f.read(limit).decode(errors="replace")


def run(cmd: list[str], cwd, writable=(), env: dict | None = None, timeout: float = 900, network: bool = False, readable=()) -> Result:
    """Run cmd with only the folders in `writable` owned by the job. HOME and TMPDIR live in the first of them."""
    lv = level()
    if lv != "namespace" and os.environ.get("REPLICAUDIT_REQUIRE_ISOLATION") == "1":
        raise IsolationError("This machine cannot isolate untrusted code, so nothing was run.")
    writable = [Path(w).resolve() for w in writable] or [Path(cwd).resolve()]
    home = writable[0] / ".job"
    home.mkdir(exist_ok=True)
    e = clean_env({"HOME": home, "TMPDIR": home, **(env or {})}, network)
    t0 = time.time()
    if lv == "namespace":
        me = os.geteuid(), os.getegid()
        for w in writable:  # the job must be able to walk down to its folders, but not list what is beside them
            _open_way(w)
        for w in readable:
            _open_way(Path(w).resolve())
        _own(writable, UID, UID)
        full, wait, kw = _sudo() + _wrap(cmd, e, max(1, timeout), network), timeout + 30, {"env": {"PATH": os.environ.get("PATH", "/usr/bin:/bin")}}
    else:
        full, wait, kw = cmd, timeout, {"env": e}
    with tempfile.TemporaryFile() as fo, tempfile.TemporaryFile() as fe:  # files, so endless output cannot fill the memory
        try:
            rc = subprocess.run(full, cwd=cwd, stdin=subprocess.DEVNULL, stdout=fo, stderr=fe, timeout=wait, **kw).returncode
        except subprocess.TimeoutExpired:
            rc = "timeout"
        finally:
            if lv == "namespace":
                _own(writable, *me)
        if rc in (124, 137, -9) and time.time() - t0 >= timeout - 1:
            rc = "timeout"
        so, se = (_read(f) for f in (fo, fe))
    shutil.rmtree(home, ignore_errors=True)
    return Result(rc, so, se, time.time() - t0, lv, network)
