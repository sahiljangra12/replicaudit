# ReplicAudit

**Open, automated replication audits of published empirical research. Free to run.**
Website: https://sahillab.com/replicaudit/

Someone submits a paper on the website: its DOI, the replication package, the paper PDF and any supplementary files, as links or uploads. ReplicAudit runs the authors' own code, finds the model behind each reported estimate, compares the numbers at the precision the paper prints, and shows the evidence on the website. A person reviews each audit before it joins the registry.

It checks computational reproducibility. It does not decide whether a result is true, causal or free of misconduct. Accuracy on real papers has not been measured yet: see the [benchmark](docs/BENCHMARK_RESULTS.md) and the [limitations](docs/KNOWN_LIMITATIONS.md).

## How it works

```
Website (GitHub Pages)  ──►  intake function (Netlify, free)  ──►  request and files stored (Netlify Blobs)
        ▲                                                              │
        │                                                              ▼
 status page shows results  ◄──  results saved  ◄──  GitHub Actions (free on public repos)
                                                        1. fetch materials, checksum every file
                                                        2. run the authors' R / Python code, isolated,
                                                           identify each model, then compare the numbers
                                                        3. AI stage: blind reconstruction of what is open,
                                                           robustness checks (free open-source model on
                                                           the same machine, or Claude if a key is set)
```

* **No account needed** to submit. The visitor never leaves the website.
* **Estimates to check** can be typed, pasted from a spreadsheet, picked from suggestions (the website reads the PDF's tables in the browser), or left empty (the same table reader runs on the server).
* **Free:** standard GitHub Actions runners are free on public repositories, and the intake function fits in Netlify's free plan. The AI stage uses an open-source model (`qwen2.5-coder:3b` by default, set by the `OLLAMA_MODEL` variable) served by Ollama on the runner. If an `ANTHROPIC_API_KEY` secret is added, Claude is used instead.
* **Stata:** there is no free Stata, so the AI stage tries to translate Stata analyses to Python. With the free model this often fails ([results](docs/BENCHMARK_RESULTS.md#ai-reconstruction-with-the-real-free-model)).

## Maintainer setup (once)

No tokens or secrets are needed. Uploads and requests are kept in Netlify Blobs, and the GitHub workflows identify themselves to the intake API with GitHub's own OIDC identity token (only workflows on `main` of this repository are accepted).

1. **Netlify** (project `replicaudit-intake`): Project configuration → Build & deploy → **Link repository** → GitHub → `sahiljangra12/replicaudit` (branch `main`). Every push then deploys the intake API.
2. **GitHub** → this repository → Settings → Pages → Source → **GitHub Actions**.

How a request flows: website → intake API (stores files and the request) → the **Collect requests** workflow (on GitHub's schedule, often hours apart; at once if `GITHUB_DISPATCH_TOKEN` is set in Netlify) opens the request as an issue and starts **Run audit** → the *fetch* job downloads the files and deletes them from the store → the *audit* job runs the code with no credentials → the *publish* job saves the results and rebuilds the website.

Optional: secret `ANTHROPIC_API_KEY` to use Claude instead of the free model; variable `OLLAMA_MODEL` to choose a different free model.

## Reviewing and publishing

New audits appear at once on the requester's status page and as an *unreviewed* page on the website, but not in the registry. Nobody is emailed. To publish one:

```bash
python -m replicaudit review audits/<slug>                                   # list estimates, findings and candidates
python -m replicaudit review audits/<slug> --claim T1c1 --decision confirm --reviewer "Your Name"
python -m replicaudit review audits/<slug> --claim T3c1 --decision change --candidate 2 --comment "Column 1 has no controls" --reviewer "Your Name"
python -m replicaudit publish audits/<slug> --reviewer "Your Name"           # creates review.md the first time
```

Every estimate needs a decision, and `review.md` needs an assessment (own suggestions under `## Suggestions`), before `publish` works. Then commit and push. A response from the authors goes into `author_response.md`. To take an audit back: `python -m replicaudit status audits/<slug> --set withdrawn --by "Your Name" --note "reason"`. Earlier versions are kept in `versions/`.

To preview a report locally: `python -m replicaudit report-pdf audits/<slug>`.

## Running locally

```bash
pip install -r requirements.txt
npm install --prefix tools --ignore-scripts      # PDF table reader (optional)

# no AI: run the authors' code, find the estimates
python -m replicaudit run --backend none --package path/to/package --paper paper.pdf --out runs/mypaper

# with a free local model (Ollama running) or Claude (ANTHROPIC_API_KEY set): --backend auto
python -m replicaudit run --backend auto --package path/to/package --claims claims.csv --out runs/mypaper
#   claims.csv: id,description,b,se,n,main,outcome,variable   (outcome and variable as named in the code)

# replay a published audit exactly, from its saved model answers
python -m replicaudit run --backend replay --fixtures audits/<slug>/llm_log --package path/to/package \
    --claims audits/<slug>/claims_submitted.csv --out runs/replay

python -m replicaudit site --out _site            # build the website
```

## Verdicts and safeguards

"Reproduced" needs all of this: the authors' own code, the right variable and outcome, one model that fits, and a coefficient, standard error and N that match what is printed. Everything else gets a more careful verdict: [definitions](docs/VERDICT_DEFINITIONS.md), [methodology](docs/SCIENTIFIC_METHODOLOGY.md), [supported methods](docs/SUPPORTED_METHODS.md).

* Submitted code runs as its own user without privileges, credentials or network access. [Security](docs/SECURITY.md)
* Uploaded files are encrypted between jobs and never published. There is no private mode. [Privacy](docs/PRIVACY.md)
* The AI never sees the reported numbers and never decides a finding.
* Nothing joins the registry without a person's decision on every estimate.

## Layout

```
replicaudit/   the engine (docs/ARCHITECTURE.md lists every module)
benchmarks/    cases with known answers, recorded R output, PDFs, and the old engine for comparison
tests/         unit, reference, safety, API, end-to-end and browser tests
examples/      a small test package, and the example audit shown on the website
site_src/      website styles and scripts     latex/   report style
netlify/       intake function                tools/   PDF table reader, encrypted hand-off
audits/        one folder per audit           docs/    documentation
```

More: [deployment](docs/DEPLOYMENT.md) · [rollback](docs/ROLLBACK.md) · [costs](docs/COST_MODEL.md) · [findings of the December 2026 audit](docs/AUDIT_FINDINGS.md) · [contract for Data AI Studio](docs/STUDIO_CONTRACT.md) · [changelog](docs/CHANGELOG.md)

## Licence

Code: MIT. Audit reports: CC BY 4.0. Bundled pdf.js: Apache-2.0. Please cite using `CITATION.cff`.
