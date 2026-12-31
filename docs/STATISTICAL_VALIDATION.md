# Statistical validation

| Layer | Test | What it compares |
|---|---|---|
| Printed numbers | `tests/test_numeric.py` | parsing, rounding limits, inequalities, missing and infinite values |
| Output reading | `tests/test_reference.py` | R and statsmodels output against plain linear algebra (10 models, 8 datasets) |
| Second implementation | `tests/test_reference.py` | R against Python: HC3, clustered, Cox, within estimator; pyfixest against linearmodels for IV; fixest against pyfixest in CI |
| Matching | `tests/test_match.py`, `benchmarks/` | identical numbers in other models, tables, subgroups, outcomes |
| Whole pipeline | `tests/test_packages.py` | 15 packages that are really run |
| Independent refit | `tests/test_studio.py` | two calculations against each other and against recorded R output (10 models, 8 datasets), pyfixest, linearmodels and SciPy |
| Paper consistency | `tests/test_review.py` | known inconsistencies; no flag from rounding alone |

Results: [BENCHMARK_RESULTS](BENCHMARK_RESULTS.md). Run everything with `python -m pytest -q tests` and `python -m benchmarks.run`.

## Held-out cases

Seeds 11 to 14 and five PDF layouts were kept apart while the rules were written. Their first run gave 180 of 180 and 74 of 74. The engine was extended after that (stated formulas), for reasons that did not come from those cases, and they were run again with the same result. They are now known, so the next change to the rules needs new ones.

## What is missing

Validation on published papers, against people. The rules and the scorer are ready in [benchmarks/real](../benchmarks/real/README.md); the set holds 0 of 50 packages. The plan and the thresholds are at the end of the benchmark results. The project `China-SolarPolicy-Replication` was not used: its own conclusions would have to be checked independently first.
