# Studio contract 1.0.0

How another program uses ReplicAudit without copying its rules. Data AI Studio is the only user today.

```
tools/build_studio_bundle.py  ->  engine.zip, estimates.js, bundle.json, LICENSE  ->  data-ai-studio/docs/vendor/replicaudit/
```

- One entry point: `replicaudit.studio.call(op, json_text) -> json_text`. The answer is `{"ok": true, "contract": "1.0.0", "r": ...}` or `{"ok": false, "contract": "1.0.0", "error": "...", "kind": "..."}`.
- The package needs Python 3.12 or later, no network, no database and no AI model. `refit` needs numpy, pandas, SciPy and statsmodels.
- `bundle.json` records the versions, the operations, a SHA-256 of each file and of the source. The copy is a build product: change it here and build again. `--check DIR` says whether a copy matches.

## Operations

| Operation | Does |
|---|---|
| `info` | versions, statuses, meanings, limits, methods offered |
| `unpack` | opens an archive safely: path escapes, links, bombs and oversized files are refused |
| `inventory` | names each file's kind and abilities, and the order to run scripts in |
| `tables`, `claims`, `consistency` | estimates from documents, completed claims, checks of the paper's own numbers |
| `run_python`, `run_stata` | run one stage, inside the caller's sandbox |
| `prepare_r`, `collect_r` | the same for R, whose interpreter the caller supplies |
| `judge`, `choose` | the findings, and a person's decision beside them |
| `spec_of`, `columns`, `script`, `refit`, `variance` | the independent refit |
| `summary`, `report`, `fingerprint` | counts, the report in its formats, and the hash that shows when something changed |

## Independent refit

| Method | First calculation | Second calculation |
|---|---|---|
| Linear regression | statsmodels OLS/WLS | least squares by QR in numpy |
| Logistic regression | statsmodels Logit | Newton steps in numpy |
| Probit regression | statsmodels Probit | Newton steps in numpy |
| Poisson regression | statsmodels Poisson | Newton steps in numpy |
| Instrumental variables (2SLS) | statsmodels IV2SLS | projection formula in numpy |
| Mean | numpy | Python fractions |
| Median | numpy | Python statistics |
| Standard deviation (n - 1) | numpy | Python statistics |
| Pearson correlation | SciPy | formula in numpy |
| Two-sample t test | SciPy | formula in numpy |
| Chi-square test of independence | SciPy | formula in numpy |
| One-way ANOVA | SciPy | sums of squares in numpy |

Fixed effects are absorbed for linear models. Standard errors: conventional, HC0 to HC3 and clustered for linear models; conventional, HC0 and clustered for logit, probit and Poisson; conventional, HC0, HC1 and clustered for 2SLS. Not offered: mixed, survival, time-series and panel GMM models, survey weights, multiway clustering, bootstrap.

## What the caller must do

1. Run submitted code apart from its own page and data, without network, and stop it at a limit. `runner.py` is not a sandbox.
2. Record the language and the execution class itself. Never take them from the place where submitted code ran.
3. Call `judge` in a place where no submitted code has run.
4. Show the status, the verdict and the limits together. A status is never turned into a score.
5. Refuse a bundle whose hash or major version is unexpected, and go on working without it.

## Versions

Major: an operation or field is removed or means something else. Minor: something is added. Patch: a fix. The statuses are part of the contract.
