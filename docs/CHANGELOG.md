# Changelog

## 0.4.1, 30 December 2026

Found by reading 33 published packages (`benchmarks/real`). Only Data AI Studio uses this part.
- Patterns, pieces of names, Stata options and words in comments are no longer reported as missing files. Names that are put together while the code runs are counted in a note.
- Files behind `using` in Stata are found. `__init__.py`, `setup.py` and `conftest.py` are not run as analyses.

## 0.4.0, 30 December 2026

**Added**
- `replicaudit/studio`: the engine behind one versioned contract (1.0.0), for programs that run it on the reader's own device. Data AI Studio uses it. See [STUDIO_CONTRACT](STUDIO_CONTRACT.md). The public website and its workflows do not use it.
- An independent refit of a described model by two separate calculations, a fixed list of robustness checks, tables from HTML, LaTeX, Word and Markdown, and reports in more formats.
- Execution classes G (original Stata commands run by a Stata-compatible interpreter, not by Stata) and H (model fitted again from its description). Neither can give "Reproduced". The public site does not produce them.
- `benchmarks/real`: rules and a scorer for real papers. The set is empty; validation is pending.

**Fixed**
- The header `Std. err.` of Stata 17 and later was not recognised, so those tables were not read as models.

**Unchanged**
- Verdicts, tolerances, the public registry, its history and its workflows. Benchmark rates are the same as before.

## 0.3.2, 28 December 2026

- The AI reconstruction runs with the free model. ReplicAudit now writes the setup code itself (imports, opening files, fitting common regressions, printing the result), and a package with one data file needs no AI for the data step.
- After an error the model gets the message, and the authors' line that creates a missing variable, instead of a long trace.
- Sensitivity checks are run only on a reconstruction that arrives at the reported numbers. Repeated models, other coefficients and the outcome used as a control are left out.
- New check with the real model on simulated packages (`benchmarks/ai_stage.py`, workflow "AI stage check").
- The website no longer suggests that Stata papers can reliably be rebuilt.

## 0.3.1, 28 December 2026

Found by running real requests through the live site:
- AI scripts run on GitHub's machines again.
- Pages no longer run with cached scripts of an older release.
- The status page shows findings as cards on phones, and no longer promises pickup within 5 minutes.
- A damaged archive is named in the message. `pyreadstat` is installed, as the AI instructions say.
- Optional token for starting audits at once.

## 0.3.0 (methodology 2.0), 28 December 2026

**Changed**
- Estimates are tied to a model before numbers are compared. New verdicts; old audits keep theirs.
- AI reconstruction is blind and can no longer count as a reproduction.
- Submitted code runs isolated and without network access. Materials are encrypted between jobs.
- Publishing needs a decision for every estimate.
- Sensitivity checks are described, without "fragile". No normal-distribution p-values.

**Added**
- Evidence for every finding, checks of the paper's own numbers, manifest, bundle, CSV, Excel and LaTeX downloads, versions, withdrawal, author responses, re-audit, example audit, registry filters.
- Names of variables and outcomes on the submission form; reading of confidence intervals and outcomes from PDFs.
- Benchmark, reference comparisons, safety, API and browser tests.

**Fixed**
- Submissions from `sahillab.com`; dropped requests in the queue; see [AUDIT_FINDINGS](AUDIT_FINDINGS.md).

**New dependencies:** none at run time except `openpyxl` for the website build. For tests: `pytest`, `linearmodels`, `openpyxl`, `playwright`, `axe-core`.
