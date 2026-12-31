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

## First ten papers, chosen 31 December 2026

[The list](first_ten.tsv). No number has been read and no code has been run yet, so nothing is in `packages.json`.

- **Rule, set before any package was opened:** eight GitHub searches for replication packages; R, Python, Stata or HTML; licence MIT, CC0, CC BY 4.0, GPL-3.0, Apache-2.0 or BSD-3; no fork; at most 60 MB. Kept if there is a data file, an R or Python script that fits a regression, and at most two files that the scripts name but the package lacks. Order: stars, then name. Then the first ten that belong to a published paper in social science, economics or the environment.
- 118 packages were found, 22 passed. Left out by hand: working papers, theses, class exercises, papers from other fields, and one simulation study without a regression table.
- **What each reader copies:** the first three coefficients, without the constant, in the first column of the first regression table of the main text. Papers without such a table stay in the list and are counted.
- The rule asks for data in the package, so these papers are easier than average. A rate from them will not hold for papers in general.
- Ten papers are a pilot. The target stays at 50.
