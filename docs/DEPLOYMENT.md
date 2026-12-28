# Deployment

Merging to `main` deploys everything: `pages.yml` builds the website, and Netlify deploys the intake API if `netlify/` changed. No secrets, DNS changes or settings are needed.

## After merging

1. Open `https://sahillab.com/replicaudit/submit.html`. The notice "Submissions are paused" must be gone. If it stays, check that Netlify has deployed the function.
2. Submit `https://github.com/sahiljangra12/replicaudit/tree/main/examples/demo-package` with the DOI and estimates of your choice. Watch the three jobs. The log of "Install tools" must say `isolation: namespace`.
3. Submit once more with an uploaded file. Check that the artifact `materials` holds only `bundle.enc`, and that `authors_run/` in the results holds only `run_log.txt`.

Steps 2 and 3 were **not** tested in production, because the intake API accepts only workflows on `main`.

## Optional settings

| Name | Kind | Meaning |
|---|---|---|
| `ANTHROPIC_API_KEY` | secret | use Claude instead of the local model (costs money) |
| `OLLAMA_MODEL`, `REPLICAUDIT_MODEL` | variable | which model |
| `SITE_URL` | variable | address used in request comments |

## Local setup

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
npm install --prefix tools --ignore-scripts --no-optional
python -m pytest -q tests                       # R tests are skipped without R
python -m benchmarks.run
python -m replicaudit site --audits audits --out _site && python tests/ui/check_site.py _site
```

## Older audits

Nothing to migrate. Audits without `methodology_version` are shown as protocol v1 with their original verdicts.
