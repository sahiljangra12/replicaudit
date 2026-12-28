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
