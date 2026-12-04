# Pilot: ReplicAudit robustness verdicts vs. independent human analysts

**Question.** When ReplicAudit calls a headline result *robust* or *fragile*, do independent human analysts agree?

**Ground truth.** [Multi100](https://github.com/marton-balazs-kovacs/multi100): about 5 independent analysts re-analysed the main claim of each of 100 social-science papers. For each paper we use the share of analysts who reached the original authors' conclusion.

**Papers.** The 5 Multi100 papers whose data is public on GitHub ([CenterForOpenScience/llm-benchmarking](https://github.com/CenterForOpenScience/llm-benchmarking), `robustness/data`).

**Method.** Rebuild the headline estimate, then run 8 referee-grade alternative specifications per paper, fixed in `run_pilot.py` before any variant was run (alternative estimator, added or dropped controls, outcome transform, outlier rule, standard errors, subsamples). We apply ReplicAudit's own rule: *fragile* when fewer than 75% of variants keep the sign and 5% significance.

## Results (3 Dec 2026)

| Paper | Paper estimate | Rebuilt | Variants holding | ReplicAudit | Humans agreeing |
|---|---|---|---|---|---|
| Adida et al. 2016 | 0.22 | 0.211 | 6/8 (75%) | robust | 4/5 (80%) |
| Anderson 2011 | 566.5 | 566.5 | 7/8 (88%) | robust | 3/5 (60%) |
| Hurst & Kavanagh 2017 | r = −0.51 | r = −0.587 | 8/8 | robust | 5/5 |
| McDevitt 2014 | 1.09 (diff. in means) | 1.091 | 8/8 | robust | 4/5 (80%) |
| Hendricks & Schoellman 2018 | 0.599 | 0.197 | — | not reproduced | 3/4 (75%) |

**What this shows.**

* The rebuild reproduced 3 of 5 headline numbers exactly or almost exactly; Hurst's correlation is close (−0.587 vs −0.51); Hendricks was not reproduced from the public table.
* On the 4 papers with a verdict, ReplicAudit and the human majority agree 4 of 4 (all robust).
* **This does not yet test anything hard.** All 4 papers are ones humans also found robust, so the pilot cannot tell whether ReplicAudit catches fragile results. The weakest human case (Anderson, 60%) got a high ReplicAudit score (88%): a hint that the 8 fixed variants miss the choices that split human analysts.

## Next step

`next_targets_fragile.csv` lists the 20 Multi100 papers where **most** human analysts did *not* reach the original conclusion. Those are the real test. Their data sits on OSF (not reachable from this build machine), so the next run fetches those packages through the website's normal intake, then repeats this comparison on all 25 papers.

## Limitations

* 4 usable papers: a feasibility check, not evidence.
* The AI stage was played by Claude in a chat session, not by the free model in GitHub Actions.
* Variants were written after reading the paper claims and parts of human analysts' scripts for data layout (Adida, Hendricks, McDevitt); the human verdicts were known. The variant families are generic, but the next run should fix them before seeing any ground truth.

## Reproduce

```bash
git clone --depth 1 https://github.com/CenterForOpenScience/llm-benchmarking
git clone --depth 1 https://github.com/marton-balazs-kovacs/multi100
pip install pandas statsmodels scipy openpyxl
python run_pilot.py --data llm-benchmarking/robustness/data \
    --multi100 multi100/data/processed/multi100_processed_data.csv
```
