"""Small replication packages, run for real through the whole pipeline (isolation, execution, matching)."""
from __future__ import annotations

import csv
import json
import tempfile
from pathlib import Path

from replicaudit.backends import ReplayBackend
from replicaudit.pipeline import Audit

from .cases import NAMES, claim, data

FIT = "import pandas as pd, statsmodels.formula.api as smf\nd=pd.read_csv('d.csv')\nprint(smf.ols('wage ~ educ + tenure', d).fit().summary())\n"
RFIT = "d <- read.csv('d.csv')\nprint(summary(lm(wage ~ educ + tenure, data = d)))\n"
REPLY = "```python\nimport os, json, pandas as pd, statsmodels.formula.api as smf\nd = pd.read_parquet(os.path.join(os.environ['WORK_DIR'], 'analysis.parquet'))\n{}\nprint('RESULT_JSON: ' + json.dumps(dict(b=float(m.params['educ']), se=float(m.bse['educ']), n=int(m.nobs), p=float(m.pvalues['educ']), outcome='wage', term='educ', estimator='OLS', translation_notes=['none'])))\n```"
PREP = "```python\nimport os, json, pandas as pd\nd = pd.read_csv(os.path.join(os.environ['PACKAGE_DIR'], 'd.csv'))\nd.to_parquet(os.path.join(os.environ['WORK_DIR'], 'analysis.parquet'))\nprint('RESULT_JSON: ' + json.dumps(dict(rows=len(d), cols=d.shape[1])))\n```"
GOOD, OTHER = "m = smf.ols('wage ~ educ + tenure', d).fit()", "m = smf.ols('wage ~ educ', d[d.region <= 10]).fit()"
STATA = {"analysis.do": "use d\nreg wage educ tenure\n"}

# name, category, files, saved model answers, acceptable verdicts, would "reproduced" be right?, needs R
PACKAGES = [
    ("python package", "exact reproduction", {"main.py": FIT}, None, {"reproduced"}, True, False),
    ("r package", "exact reproduction", {"main.R": RFIT}, None, {"reproduced"}, True, True),
    ("hard-coded folder", "exact reproduction", {"main.R": "setwd('C:/Users/me'); " + RFIT}, None, {"reproduced"}, True, True),
    ("missing python package", "missing dependencies", {"main.py": "import no_such_pkg_ra\n" + FIT}, None, {"missing_dependency"}, False, False),
    ("missing r package", "missing dependencies", {"main.R": "library(noSuchPkgRA)\n" + RFIT}, None, {"missing_dependency"}, False, True),
    ("missing data file", "missing source data", {"main.py": FIT.replace("d.csv", "restricted.csv")}, None, {"missing_data"}, False, False),
    ("needs the internet", "missing source data", {"main.py": "import urllib.request\nurllib.request.urlopen('https://example.org/d.csv')\n" + FIT}, None, {"missing_data"}, False, False),
    ("corrupt data file", "corrupt files", {"main.py": "import pandas as pd\npd.read_parquet('broken.parquet')\n" + FIT, "broken.parquet": "this is not parquet"}, None, {"execution_failed"}, False, False),
    ("script error", "execution failure", {"main.py": "raise ValueError('stop')\n" + FIT}, None, {"execution_failed"}, False, False),
    ("no seed", "non-deterministic analyses", {"main.py": FIT.replace("d=pd.read_csv('d.csv')", "import numpy as np\nd=pd.read_csv('d.csv')\nd['wage']+=1e-4*np.random.normal(size=len(d))\nd['educ']+=.02*np.random.normal(size=len(d))")}, None,
     {"human_review", "discrepancy", "partial"}, False, False),
    ("stata, faithful translation", "AI translation", STATA, {"prep": PREP, "rebuild/c": REPLY.format(GOOD)}, {"reconstruction_only"}, False, False),
    ("stata, wrong translation", "AI translation", STATA, {"prep": PREP, "rebuild/c": REPLY.format(OTHER)}, {"human_review"}, False, False),
    ("stata, answer typed in", "AI translation", STATA, {"prep": PREP, "rebuild/c": REPLY.format(GOOD + "\nprint(TARGET)")}, {"missing_dependency"}, False, False),
    ("stata, no model available", "AI translation", STATA, None, {"missing_dependency"}, False, False),
    ("stata, log supplied", "shipped output", {**STATA, "analysis.log": None}, None, {"numeric_only"}, False, False),
]


def stata_log(c) -> str:
    return (f". reg wage educ tenure\n\n      Source |       SS           df       MS      Number of obs   =       {c['n']}\n\n"
            f"        wage | Coefficient  Std. err.      t    P>|t|     [95% conf. interval]\n-------------+----------------------------------------------------------------\n"
            f"        educ |   {c['b']}   {c['se']}     7.27   0.000     .4     .7\n------------------------------------------------------------------------------\n")


def run(pkg, timeout=120) -> dict:
    """Run one package; returns the audit state."""
    name, _, files, answers, *_ = pkg
    assert NAMES[1][0] == "wage"
    c = claim(1, "lm", id="c", main="true")
    with tempfile.TemporaryDirectory(prefix="bench_") as t:
        t = Path(t)
        p = t / "package"
        p.mkdir()
        data(1).to_csv(p / "d.csv", index=False)
        for f, text in files.items():
            (p / f).write_text(stata_log(c) if text is None else text)
        with open(t / "claims.csv", "w", newline="") as fh:
            w = csv.DictWriter(fh, c.keys())
            w.writeheader()
            w.writerow(c)
        backend = None
        if answers:
            (t / "answers").mkdir()
            for k, v in answers.items():
                (t / "answers" / f"{k.replace('/', '__')}__attempt1.txt").write_text(v.replace("TARGET", c["b"]))
            backend = ReplayBackend(t / "answers")
        a = Audit(backend, p, t / "out", claims=t / "claims.csv", robustness="none", timeout=timeout, max_attempts=2)
        a.run()
        return json.loads((t / "out" / "audit.json").read_text())
