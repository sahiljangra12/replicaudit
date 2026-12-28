# Verdicts

Four findings are stored for every claim: **execution** (A to F), **numeric**, **specification** and **evidence**. The verdict follows from them.

| Verdict | Key | Meaning |
|---|---|---|
| Reproduced | `reproduced` | Reproduced at reported precision: same model, and every reported number lies inside the paper's rounding interval. |
| Within tolerance | `reproduced_tolerance` | Reproduced within a tolerance that was justified in writing for this estimate. |
| Partly reproduced | `partial` | The coefficient is reproduced, but at least one other reported number is not, or could not be checked. |
| Number found, model unverified | `numeric_only` | A matching number exists, but it could not be shown to come from the same model. |
| Ambiguous match | `ambiguous` | Several different models could be the one the paper reports. A person has to choose. |
| Material discrepancy | `discrepancy` | Same model, but the coefficient lies outside the paper's rounding interval. |
| Direction differs | `direction_differs` | Same model, but the coefficient has the opposite sign. |
| Model differs | `model_differs` | The matching result comes from a model that differs from the one described. |
| Sample differs | `sample_differs` | Same model, but the number of observations is not the one reported. |
| Not enough information | `insufficient` | The estimate could not be identified in the output, or the paper gives too little to identify it. |
| Missing data | `missing_data` | The code needs data that are not in the package. |
| Missing dependency | `missing_dependency` | The code needs software or a package that could not be installed. |
| Code did not finish | `execution_failed` | The code stopped before producing this estimate. This is not evidence that the result is wrong. |
| Method not supported | `unsupported` | ReplicAudit cannot check this kind of result yet. |
| Reconstruction agrees | `reconstruction_only` | A rewritten analysis arrives at the reported numbers. The authors' own code was not confirmed. |
| Needs review | `human_review` | The automated evidence is not enough to decide. |

## How the number was obtained

- **A.** Original code, run without changes.
- **B.** Original code, run with documented environment or path changes.
- **C.** Original code, run with changes to the analysis.
- **D.** Analysis rebuilt independently by a person.
- **E.** Analysis rebuilt with AI assistance.
- **F.** Number found in shipped output; no code was run.

Installing packages counts as B. C and D are not produced automatically.

## Protocol v1

Older audits keep their verdicts, marked (v1):

- `exact`: Protocol v1: matches to the reported precision. The model was not verified.
- `close`: Protocol v1: same sign, within 5%.
- `same_sign`: Protocol v1: same sign, different size.
- `different`: Protocol v1: sign flipped or not comparable.
- `failed`: Protocol v1: no working script.
- `not_found`: Protocol v1: not found in the authors' outputs.
- `pending`: Not checked yet.

Every finding states what was tested, expected and observed, what differs, what is still uncertain and the next step. No verdict says that a study is wrong, invalid or dishonest.
