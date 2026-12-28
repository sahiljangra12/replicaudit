# Reproducibility of an audit

`manifest.json` records: audit ID, sources, retrieval times, checksums and names of all input files, package revision, system, processor, Python and R versions with all packages, numerical libraries, seeds, limits, durations, memory, every line changed in the code, AI model and usage, and checksums of all outputs.

```bash
python -m replicaudit verify audits/<slug>          # do the saved outputs still match the manifest?
python -m replicaudit bundle audits/<slug>          # zip of everything public
python -m replicaudit run --backend replay --fixtures audits/<slug>/llm_log --package PKG --claims audits/<slug>/claims_submitted.csv --out runs/replay
python -m replicaudit reaudit audits/<slug> --package PKG   # new audit with the current engine; the old one stays
```

Not deterministic: AI answers (saved answers replay exactly, but prompts from uploads are not published), code without a seed, and last digits on other processors or libraries. R packages are installed at their current version unless the package pins them, so an old paper can fail or differ for that reason.
