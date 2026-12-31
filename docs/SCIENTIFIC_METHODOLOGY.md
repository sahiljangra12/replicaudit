# Scientific methodology (version 2.0)

## Question

Do the authors' data and code give the numbers printed in the paper? Nothing more: not truth, not causality, not conduct.

## Reported numbers

A number printed as $r$ with $d$ decimals stands for the interval

$$\left[r-\tfrac12 10^{-d},\; r+\tfrac12 10^{-d}\right].$$

In words: any value that would have been rounded to what the paper prints. Both ends count, because programs differ in how they round halves. The arithmetic is decimal, so floating-point noise has no effect.

- $N$ is an exact integer.
- If the output has fewer decimals than the paper, agreement is undecided.
- A printed 0.000 matches any small number, so it is never proof.
- Ratios (odds, hazard, risk, rate): $\exp(\hat b)$ is compared, with $se(\exp \hat b)=\exp(\hat b)\,se(\hat b)$, only if the claim says it is a ratio and the model fits (for example logit for odds ratios).
- Agreement only after multiplying by 100 or 10,000 goes to a person.
- A tolerance is used only when a reason is written with it.

## Identifying the model

1. **Variable** equals the coefficient name, after normalising case, punctuation, order of interactions and names of transformations. `wage` and `log(wage)` differ.
2. **Outcome** or **table/model label** equals that of the model.
3. Nothing known contradicts the claim (method, weights, formula).
4. If several models remain, the stated label, formula, method, fixed effects, clustering, sample and N narrow them down. **The estimate and its standard error are never used for this.**

One model left: the numbers decide. Several left: "Ambiguous", and all are listed. None: matching numbers are only a candidate.

## Execution classes

A to F, see [VERDICT_DEFINITIONS](VERDICT_DEFINITIONS.md). Only A and B can be "Reproduced".

Data AI Studio can also produce two classes that this site does not. G: original Stata commands run by a Stata-compatible interpreter, which is not Stata. H: a model fitted again from its description. Both can say at most that an independent implementation agrees. When a refit disagrees, the finding goes to a person: the description may be incomplete, so it is not a discrepancy of the paper.

### Independent refit (class H)

A person confirms the specification first; a missing choice (such as the kind of standard error) is asked, never filled in. Every model is fitted by two separate calculations, one from statsmodels or SciPy and one from the formula. If they disagree, no result is given. The comparison uses the rounding of the printed number, and tolerances are never widened. For the standard error, the estimators that would have given the printed value are listed.

## AI

- Reads estimates from text only if no list and no readable tables exist. A number that is not printed in the paper is dropped.
- Reconstruction is blind to the reported values. It is never told that it "does not match".
- Scripts that contain the reported value or read logs and tables are refused. Failed attempts are kept.
- Disagreement of a reconstruction is sent to a person. It is not a discrepancy of the paper.
- Text written by a model has decimal numbers removed.

## Sensitivity

Variants state the assumption they test and whether they change the question. All are listed. Reported are the number that ran, sign changes and the range. There is no score. Author-specified and preregistered analyses would have to be entered by the reviewer; the variants here are all exploratory.

## Consistency of the paper's numbers

Interval arithmetic on printed values: b/se against the test statistic, b inside its interval, interval centred on b, p against t and df, more stars with a clearly smaller |b/se| in the same table, different N in one column, different values under one label. Rounding alone never raises a flag (tested on 400 simulated rows).

## Assumptions and decisions

- For R's `lm`, $N$ = residual df + estimated coefficients. For `glm`, null-deviance df + 1 with an intercept. Both are marked "derived". Rows with zero weight are not counted.
- A name that does not match is a mismatch only if the claimed name exists elsewhere in the output; otherwise it is "not confirmed".
- The same fit printed in two places is merged only when outcome, N or formula agree and nothing differs.
- Unseeded random code is run twice. If an estimate moves, it goes to a person.
