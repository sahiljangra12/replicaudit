## Data files
- farms.csv  rows=1200  columns: village:int64, trained:int64, rain:float64, land:float64, female:int64, yield_t:float64, income:float64, adopted:int64

## Code files
- README.md (188 bytes)
- main.R (500 bytes)
- make_data.py (775 bytes)

## Code contents
===== make_data.py =====
"""Simulated data for the example audit. No real farms, people or places."""
import numpy as np
import pandas as pd

r = np.random.default_rng(2026)
n = 1200
village = r.integers(1, 61, n)
d = pd.DataFrame({"village": village, "trained": (village % 2 == 0).astype(int), "rain": r.normal(size=n), "land": np.exp(r.normal(.2, .5, n)), "female": r.integers(0, 2, n)})
v = r.normal(0, .15, 61)[village]
d["yield_t"] = 2.4 + .18 * d.trained + .11 * d.rain + .07 * np.log(d.land) + v + r.normal(0, .6, n)
d["income"] = np.exp(6 + .05 * d.trained + .3 * np.log(d.land) + v + r.normal(0, .5, n))
d["adopted"] = (r.uniform(size=n) < 1 / (1 + np.exp(.4 - .55 * d.trained))).astype(int)
d.loc[r.choice(n, 24, replace=False), "rain"] = np.nan
d.round(5).to_csv("farms.csv", index=False)


===== main.R =====
# Example replication package for ReplicAudit (simulated data)
d <- read.csv("farms.csv")

cat("Table 1: yields\n")
print(summary(lm(yield_t ~ trained + rain, data = d)))

cat("Table 2: other outcomes\n")
print(summary(lm(log(income) ~ trained + rain + log(land), data = d)))
print(summary(glm(adopted ~ trained, family = binomial, data = d)))

cat("Table 3: yields by group\n")
print(summary(lm(yield_t ~ trained * female, data = d)))
print(summary(lm(yield_t ~ trained * female + rain, data = d)))


===== README.md =====
# Example package

Simulated data and a short R script, used for the example audit on the website (`examples/demo-audit`).
Rebuild the audit with `python examples/make_demo.py` (needs R).
