"""Isolation of untrusted code, privacy of uploads, unsafe archives and links."""
import io
import json
import os
import tarfile
import zipfile

import pytest

from replicaudit import fetch, isolation, privacy, provenance
from replicaudit.runcode import run_package

need_ns = pytest.mark.skipif(isolation.level() != "namespace", reason="needs root or password-less sudo")


def _py(tmp_path, code, **kw):
    d = tmp_path / "job"
    d.mkdir(exist_ok=True)
    return isolation.run(["python3", "-c", code], d, [d], **{"timeout": 20, **kw})


@need_ns
def test_job_has_no_privileges_secrets_or_network(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-000000000000")
    r = _py(tmp_path, """
import os, socket, subprocess, glob
print('uid', os.getuid())
print('env', 'ANTHROPIC_API_KEY' in os.environ)
seen = b''
for p in glob.glob('/proc/[0-9]*/environ'):
    try: seen += open(p, 'rb').read()
    except OSError: pass
print('proc', b'sk-ant-test' in seen)
print('sudo', subprocess.run('sudo -n id', shell=True, capture_output=True).returncode != 0)
try: socket.create_connection(('1.1.1.1', 53), 2); print('net open')
except OSError: print('net closed')
try: open('/etc/replicaudit_probe', 'w'); print('write open')
except OSError: print('write closed')
""")
    assert r.returncode == 0, r.stderr
    assert r.stdout.split("\n")[:6] == [f"uid {isolation.UID}", "env False", "proc False", "sudo True", "net closed", "write closed"]


@need_ns
def test_limits(tmp_path):
    r = _py(tmp_path, "import time; time.sleep(60)", timeout=3)
    assert r.timed_out and r.seconds < 15
    r = _py(tmp_path, "f=open('big','wb')\nfor _ in range(3000): f.write(b'0'*(1<<20))", timeout=60)
    assert r.returncode != 0 and (tmp_path / "job" / "big").stat().st_size <= isolation.LIMITS["file_gb"] << 30
    (tmp_path / "job" / "big").unlink()


@need_ns
def test_background_processes_do_not_survive(tmp_path):
    import subprocess
    import time
    _py(tmp_path, "import subprocess; subprocess.Popen(['sleep','4242'], start_new_session=True)")
    time.sleep(.5)
    assert "sleep 4242" not in subprocess.run(["ps", "aux"], capture_output=True, text=True).stdout


def test_public_service_refuses_to_run_without_isolation(tmp_path, monkeypatch):
    monkeypatch.setattr(isolation, "level", lambda: "process")
    monkeypatch.setenv("REPLICAUDIT_REQUIRE_ISOLATION", "1")
    with pytest.raises(isolation.IsolationError):
        _py(tmp_path, "print(1)")


def test_output_links_are_not_followed(tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("private")
    (tmp_path / "a").mkdir()
    pkg = tmp_path / "a" / "pkg"
    pkg.mkdir()
    (pkg / "main.py").write_text(f"import os\nos.symlink({str(secret)!r}, 'out.txt')\nopen('real.txt','w').write('ok')")
    res = run_package(pkg, tmp_path / "out", timeout=30)
    assert res["outputs"] == ["real.txt"]


# ---------------------------------------------------------------- archives and links
@pytest.mark.parametrize("name", ["../evil.txt", "/etc/evil.txt", "../pkg-evil/x.txt"])
def test_zip_cannot_escape(tmp_path, name):
    z = tmp_path / "a.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr(name, "x")
    with pytest.raises(fetch.FetchError):
        fetch._safe_extract(z, tmp_path / "pkg")


def test_archive_limits_and_links(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch, "MAX_UNPACKED", 1000)
    with zipfile.ZipFile(tmp_path / "bomb.zip", "w", zipfile.ZIP_DEFLATED) as f:
        f.writestr("x", b"0" * 100_000)
    with pytest.raises(fetch.FetchError, match="over the limit"):
        fetch._safe_extract(tmp_path / "bomb.zip", tmp_path / "o")
    d = tmp_path / "pkg"
    d.mkdir()
    with tarfile.open(d / "a.tar", "w") as t:
        i = tarfile.TarInfo("link")
        i.type, i.linkname = tarfile.SYMTYPE, "/etc/passwd"
        t.addfile(i)
        j = tarfile.TarInfo("ok.txt")
        j.size = 2
        t.addfile(j, io.BytesIO(b"hi"))
    (d / "l2").symlink_to("/etc/passwd")
    fetch.unpack_archives(d)
    assert not (d / "link").exists() and not (d / "l2").is_symlink()


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://x.org/a", "http://127.0.0.1/x", "http://169.254.169.254/latest/meta-data", "http://localhost:8080/", "http://[::1]/"])
def test_links_to_private_addresses_are_refused(url):
    with pytest.raises(fetch.FetchError):
        fetch.check_url(url)


# ---------------------------------------------------------------- privacy
def _audit_folder(tmp_path):
    d = tmp_path / "a"
    (d / "authors_run" / "files").mkdir(parents=True)
    (d / "llm_log").mkdir()
    (d / "scripts").mkdir()
    (d / "authors_run" / "main.R.stdout.txt").write_text("patient 17: 120/80")
    (d / "authors_run" / "files" / "t.csv").write_text("id,v\n17,1\n")
    (d / "authors_run" / "run_log.txt").write_text("10:00 main.R: exit 1\n10:00 error tail: patient 17")
    (d / "llm_log" / "PROMPT__prep.txt").write_text("authors' code")
    (d / "llm_log" / "prep.txt").write_text("import os\ntoken = 'ghp_abcdefghijklmnopqrstuvwxyz0123456789'")
    (d / "package_profile.md").write_text("columns: patient")
    (d / "audit.json").write_text(json.dumps({"authors_code": {"changes": [{"file": "a.R", "before": "setwd('C:/me')", "after": "x"}]},
                                              "claims": [{"id": "c", "attempts": [{"error": "line one\npatient 17"}]}]}))
    return d


def test_uploaded_material_is_removed_before_publication(tmp_path):
    d = _audit_folder(tmp_path)
    privacy.prepare_for_publication(d, private=True)
    left = {p.relative_to(d).as_posix() for p in d.rglob("*") if p.is_file()}
    assert left == {"authors_run/run_log.txt", "llm_log/prep.txt", "audit.json"}
    text = "".join(p.read_text() for p in d.rglob("*") if p.is_file())
    assert "patient" not in text and "C:/me" not in text and "ghp_" not in text


def test_public_packages_keep_their_logs_but_not_secrets(tmp_path):
    d = _audit_folder(tmp_path)
    privacy.prepare_for_publication(d, private=False)
    assert (d / "authors_run" / "main.R.stdout.txt").exists() and "ghp_" not in (d / "llm_log" / "prep.txt").read_text()


def test_what_counts_as_private():
    assert privacy.is_private({"package": {"source": "upload://a/b"}}) and privacy.is_private({"supplement": [{"source": "upload://a/b"}]})
    assert not privacy.is_private({"package": {"source": "https://zenodo.org/records/1"}, "supplement": [{"source": "https://x.org"}]})


@pytest.mark.parametrize("s", ["sk-ant-api03-abcdefghijk", "AKIAABCDEFGHIJKLMNOP", "password = 'hunter2hunter2'", "-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----"])
def test_redaction(s):
    assert "[removed]" in privacy.redact(f"x {s} y")


def test_outside_ai_is_not_used_on_private_files(tmp_path, monkeypatch):
    from replicaudit import intake
    seen = {}

    class Fake:
        external, name, model = True, "outside", "m"

    class FakeAudit:
        def __init__(self, backend, *a, **k):
            seen["backend"], self.state = backend, {}

        def run(self):
            return {"methodology_version": "2.0", "audit_id": "x"}
    monkeypatch.setattr("replicaudit.pipeline.Audit", FakeAudit)
    monkeypatch.setattr("replicaudit.report.build_report", lambda d: None)
    for src, consent, used in (("upload://aaaaaaaaaaaaaaaa/x.zip", "no", False), ("upload://aaaaaaaaaaaaaaaa/x.zip", "yes", True), ("https://zenodo.org/records/1", "no", True)):
        m, a = tmp_path / "m", tmp_path / "a"
        m.mkdir(exist_ok=True)
        a.mkdir(exist_ok=True)
        (a / "submission.json").write_text(json.dumps({"package": {"source": src}, "external_ai": consent}))
        (m / "state.json").write_text(json.dumps({"adir": str(a), "ok": True, "title": "t"}))
        intake.audit_materials(m, Fake())
        assert (seen["backend"] is not None) == used


# ---------------------------------------------------------------- manifest
def test_manifest_detects_changes_and_bundle_is_complete(tmp_path):
    d = _audit_folder(tmp_path)
    provenance.write(d, {"audit_id": "ra-1", "methodology_version": "2.0"}, {"package": {"source": "upload://secretid/x.zip"}})
    m = json.loads((d / "manifest.json").read_text())
    assert m["package"]["source"] == "private upload" and m["outputs"] and provenance.verify(d) == []
    (d / "package_profile.md").write_text("changed")
    os.remove(d / "llm_log" / "prep.txt")
    assert sorted(provenance.verify(d)) == ["llm_log/prep.txt is missing", "package_profile.md has changed"]
    with zipfile.ZipFile(provenance.bundle(d, tmp_path / "b.zip")) as z:
        assert "a/manifest.json" in z.namelist() and "a/audit.json" in z.namelist()
