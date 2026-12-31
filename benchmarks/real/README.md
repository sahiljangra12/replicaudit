# Real published papers: protocol

**Status: validation pending. No real paper is in this set yet, so no accuracy on real papers is claimed.**

`benchmarks/run.py` measures simulated cases only. This folder holds the rules and the scorer for real, openly licensed replication packages. The target is at least 50.

## Choosing packages

1. Write the sampling rule (journal or repository, years, method, language) in `packages.json` before opening any package.
2. Take packages in the order the rule gives. A package that fails to download, run or parse stays in and is counted.
3. Take only packages whose licence allows the use. Record the licence and the source address.

## Reference answers

Two people read each claim from the paper and the authors' own output, without seeing ReplicAudit's answer. Disagreements are settled by a third reading and kept on record. A reference is never taken from ReplicAudit's output or from a language model.

## Entry

| Field | Meaning |
|---|---|
| `id`, `source`, `licence`, `sha256` | which archive, from where, under which terms |
| `split` | `development` or `held_out`, set before the first run |
| `languages`, `methods` | for the breakdown |
| `readers` | the two people who recorded the reference |
| `claims` | each with `id`, `reported`, `reference` (one of the 11 statuses) and `result` (what ReplicAudit said, `null` until run) |

## Scoring

`python -m benchmarks.real` checks the entries and prints rates with 95% Wilson intervals. False reproductions come first: they are the error that matters most. With fewer than the target number of packages the output says "pending".

## Reading pilot, 30 December 2026

This is **not** part of the benchmark and gives no accuracy. No code was run and no number of a paper was compared. It asks one question: can ReplicAudit read packages as people really publish them?

- **Rule, set before any package was opened:** GitHub search "replication package paper"; licence MIT, CC0 or CC BY 4.0; R, Python, Stata or Jupyter; no fork; at most 30 MB; the first 10 of each language by stars. The search gave 33 packages ([list](reading_pilot.tsv)). Many are from software engineering, so they do not stand for economics.
- **Result:** all 33 were read without an error.
- **Found and fixed:** 275 files were reported as not found. 85 of them were not files at all: patterns such as `*.json`, pieces of names, Stata options read as names (`clear.dta`), words in comments. 34 helper files such as `__init__.py` were listed as analyses. After the fix: 190 and 0.
- These packages were used to write the fix, so they can only count as development cases from now on.
- Most packages leave their data elsewhere (a database, Zenodo, a folder on the author's computer). "Data unavailable" will be a common and correct answer.
