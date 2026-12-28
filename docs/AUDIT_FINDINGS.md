# Audit findings

Baseline: commit `6afa0b2` (0.2.0), 28 December 2026. 13 of 13 existing tests passed. Live site: `sahillab.com/replicaudit` (the old `github.io` address redirects there; the domain is set outside this repository, which has no CNAME file).

"Fixed" means released in 0.3.0 or 0.3.1.

## P0: critical

| # | Finding | Where | Status |
|---|---|---|---|
| 1 | **Any matching number counted as "Reproduced".** A coefficient followed by its standard error anywhere in the output gave the verdict `exact`, whatever the model, outcome or N. On the trap-heavy benchmark the old engine wrongly reproduced 58% (development) and 67% (held out) of the cases that should fail. | `match.py`, `pipeline.py` | Fixed: the model is identified first |
| 2 | **N was never checked for the authors' code.** It was stored as unknown and the verdict stayed `exact`. | `pipeline.py` | Fixed |
| 3 | **The AI was shown the answer.** The prompt gave b, se and N, and a mismatch was sent back for another try. That is outcome-directed reconstruction. | `prompts.py`, `pipeline.py` | Fixed: blind; retries only for crashes |
| 4 | **AI rebuilds could be "Reproduced"**, the same verdict as the authors' code. | `compare.py` | Fixed: "Reconstruction agrees" at most |
| 5 | **Uploaded files were not private.** The website said they were, but the materials went between jobs as a plain artifact of a public repository, which any signed-in GitHub user can download for a day. Program output and prompts quoting uploaded code were then committed publicly. | `audit.yml`, `intake.py` | Fixed: encrypted hand-off, output filter |
| 6 | **Submitted code could read the Claude API key**, if one is set, from the parent process, and had password-less sudo and full network access. | `sandbox.py`, `runcode.py` | Fixed: separate user, no privileges, no network |

No audit in the registry was affected by 1 to 4: none has been published, and the one stored audit stopped before any comparison. Uploads for that request were deleted from the store. If other uploads were processed before, their artifacts have expired after one day.

## P1: major

| # | Finding | Status |
|---|---|---|
| 7 | **Submissions are down on the live site.** It moved to `sahillab.com`, but the intake API allows only `github.io`, so every visitor sees "Submissions are paused". | Fixed and checked live |
| 8 | **Waiting requests could be dropped.** One shared concurrency group keeps a single pending run and cancels older ones. | Fixed: one group per request, plus back-pressure |
| 9 | "Close" accepted 5% deviation for every field and estimator. | Removed |
| 10 | p-values and stars assumed a normal distribution, whatever the test. | Removed: p-values need a known distribution |
| 11 | "Fragile" was a 75% share of significant variants, used as a pass mark. | Replaced by a description |
| 12 | The chart said that deviations within half a standard error were "within rounding". They are not. | Fixed |
| 13 | The progress bar moved with elapsed time during the long step. | Fixed: finished steps only |
| 14 | Submitted links could point at private network addresses; archive path checks could be bypassed by a folder with the same prefix; no limit on unpacked size; links inside packages were followed. | Fixed |
| 15 | Anyone could replace the files of a request after it was sent, because its code is public. | Fixed: refused after sending |
| 16 | Publishing needed no decision on individual estimates. | Fixed: every claim needs one |
| 17 | Long lists of estimates were cut without notice. | Fixed: clear error |
| 18 | Every results push could trigger a Netlify deploy, which uses paid credits. | Fixed: deploys only when `netlify/` changes |
| 29 | **Requests waited for hours.** The site promised pickup every 5 minutes; GitHub ran the schedule 3 to 7 hours apart. | Text corrected. Immediate start is built and needs one token |
| 30 | Found in the live check: AI scripts could not be opened by the isolated user on GitHub's runners. | Fixed |

## P2: important

| # | Finding | Status |
|---|---|---|
| 19 | Disabling `setwd(...)` commented out the rest of the line and damaged files that are not UTF-8. | Fixed |
| 20 | Code failures were not classified (missing data, missing package, time limit). | Fixed |
| 21 | Tables with confidence intervals instead of standard errors were not read. | Fixed |
| 22 | The PDF reader hid its doubts (inherited labels, guessed columns). | Fixed: shown to the submitter |
| 23 | Only the first 20 main-text estimates are checked, without saying so. | Now stated on the audit page |
| 24 | Text contrast below WCAG AA in places; small touch targets; chart text unreadable on phones; no skip link. | Fixed |
| 25 | Website claims without support: "checks every reported number", "any field", "replayed exactly". | Reworded |
| 26 | The author response file was read but never shown. | Fixed |
| 27 | GitHub Actions are pinned to version tags, not commit hashes. | Open |
| 28 | The Ollama installer is downloaded and run on the audit machine without a checksum. It runs before submitted code and without secrets. | Open |

## P3: optional

- 31: side-by-side LaTeX and HTML tables are searched for numbers only. Open.
- 32: OCR for scanned PDFs. Open.
- 33: a reviewer interface in the browser; review is on the command line. Open.
