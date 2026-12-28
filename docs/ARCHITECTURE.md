# Architecture

```
Website (GitHub Pages, sahillab.com/replicaudit)
   | upload parts, form                         ^ results, evidence, reports
   v                                            |
Intake API (Netlify function + Blobs)        pages.yml builds the site from audits/
   ^ GitHub OIDC identity                       ^
   |                                            |
collect.yml  -> issue -> audit.yml:  fetch --encrypted--> audit --filtered results--> publish
```

| Job | Runs submitted code | Can read uploads | Can write to the repository |
|---|---|---|---|
| fetch | no | yes (OIDC) | no |
| audit | yes, isolated | only the encrypted bundle for this run | no |
| publish | no | no | yes |

## Modules

| Module | Does |
|---|---|
| `fetch`, `intake` | download, checksums, safe unpacking, is there enough to audit |
| `claims` | the structured claim; names of variables; hiding numbers from the AI |
| `numeric` | printed numbers and their rounding intervals |
| `runcode`, `isolation` | run the authors' code; users, namespaces, limits |
| `outputs` | read program output as models |
| `match`, `verdicts` | identify the model, then compare; the four findings and the verdict |
| `consistency` | the paper's numbers against each other |
| `pipeline`, `prompts`, `backends`, `sandbox` | order of the stages; blind AI reconstruction |
| `review` | decisions, history, versions |
| `provenance`, `privacy` | manifest and bundle; what may be published |
| `evidence` | one view of the findings for the site, the PDF and the exports |
| `site`, `latex`, `report`, `figures` | presentation |
| `methods`, `features` | supported methods; switches for planned features |

## Data and where it lives

| Data | Place | Kept |
|---|---|---|
| Uploaded files | Netlify Blobs | until fetched (minutes) |
| Request text | public GitHub issue; Netlify queue | permanent; status only in the queue |
| Materials between jobs | encrypted artifact | 1 day; the key exists only on the audit runner |
| Results | public artifact, then `audits/<slug>/` | 7 days; permanent |
| Theme, draft form, last request | the visitor's browser | until cleared |

## Audit folder

`submission.json`, `claims_*.csv|json`, `audit.json`, `results.csv`, `report.html`, `manifest.json`, `scripts/`, `llm_log/`, `authors_run/` (logs; only the run log for uploads), `review.json`, `review.md`, `author_response.md` (optional), `versions/`.

## Planned features

`features.py` lists accounts, workspaces, journals, quotas, API access and billing with what each needs, and a role table. All are off. Private review and billing cannot be switched on by configuration, because the code for them does not exist.
