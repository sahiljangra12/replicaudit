"""End-to-end: real packages through isolation, execution, matching and reconstruction."""
import shutil

import pytest

from benchmarks.packages import PACKAGES, run


@pytest.mark.parametrize("pkg", PACKAGES, ids=[p[0] for p in PACKAGES])
def test_package(pkg):
    if pkg[6] and not shutil.which("Rscript"):
        pytest.skip("R is not installed")
    st = run(pkg)
    f = st["claims"][0]["compare"]
    assert f["verdict"] in pkg[4], f["explanation"]
    if not pkg[5]:
        assert f["verdict"] not in ("reproduced", "reproduced_tolerance")
    for k in ("tested", "expected", "observed", "differs", "uncertainty", "action"):
        assert k in f["explanation"]
    if pkg[0] == "hard-coded folder":
        assert f["execution"] == "B" and st["authors_code"]["changes"][0]["after"].startswith("invisible(NULL); d <-")
    if pkg[0] == "no seed":
        assert st["authors_code"]["replay"]["changed"] == ["c"]


def test_scripts_run_when_the_audit_folder_is_out_of_reach(tmp_path, monkeypatch):
    """GitHub's runners keep the checkout below a home folder that other users cannot enter."""
    import tempfile
    from pathlib import Path

    from benchmarks import packages
    home = Path(tempfile.mkdtemp(prefix="home_", dir="/var/lib" if __import__("os").access("/var/lib", 2) else Path.home()))
    home.chmod(0o700)
    real = tempfile.TemporaryDirectory
    monkeypatch.setattr(packages.tempfile, "TemporaryDirectory", lambda prefix=None: real(prefix=prefix, dir=home))
    try:
        st = run(next(p for p in PACKAGES if p[0] == "stata, faithful translation"))
    finally:
        shutil.rmtree(home, ignore_errors=True)
    assert st["claims"][0]["compare"]["verdict"] == "reconstruction_only", st["prep"]
