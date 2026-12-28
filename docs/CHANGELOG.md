# Changelog

## 0.3.0 (methodology 2.0), unreleased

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
