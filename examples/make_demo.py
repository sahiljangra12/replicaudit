"""Rebuilds examples/demo-audit by running the example package through ReplicAudit (needs R)."""
import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from replicaudit import privacy, provenance  # noqa: E402
from replicaudit.pipeline import Audit  # noqa: E402
from replicaudit.report import build_report  # noqa: E402

out = HERE / "demo-audit"
if out.exists():
    shutil.rmtree(out)
a = Audit(None, HERE / "demo-package", out, claims=HERE / "demo-claims.csv")
a.state["title"] = "Farmer training and maize yields: a simulated example"
a.run()
a.state["package"] = "examples/demo-package"
a.save()
build_report(out)
sub = {"slug": "demo-audit", "status": "demo", "title": a.state["title"], "authors": "No real authors", "journal_year": "Demonstration, 2026",
       "package": {"source": "examples/demo-package"}}
(out / "submission.json").write_text(json.dumps(sub, indent=2))
privacy.prepare_for_publication(out, False)
provenance.write(out, json.loads((out / "audit.json").read_text()), sub)
for c in a.claims:
    print(c["id"], c["compare"]["verdict"])
