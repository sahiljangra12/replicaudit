"""Verdicts (methodology v2).

Four separate findings are recorded for every claim: how the number was obtained (execution), whether the
numbers agree (numeric), whether it is the same model (specification), and how complete the evidence is
(evidence). The overall verdict is derived from them and never says more than the weakest one allows.
"""
from __future__ import annotations

METHODOLOGY_VERSION = "2.0"

# key: (short label, meaning, tone)
VERDICTS = {
    "reproduced": ("Reproduced", "Reproduced at reported precision: same model, and every reported number lies inside the paper's rounding interval.", "good"),
    "reproduced_tolerance": ("Within tolerance", "Reproduced within a tolerance that was justified in writing for this estimate.", "good"),
    "partial": ("Partly reproduced", "The coefficient is reproduced, but at least one other reported number is not, or could not be checked.", "mixed"),
    "numeric_only": ("Number found, model unverified", "A matching number exists, but it could not be shown to come from the same model.", "mixed"),
    "ambiguous": ("Ambiguous match", "Several different models could be the one the paper reports. A person has to choose.", "mixed"),
    "discrepancy": ("Material discrepancy", "Same model, but the coefficient lies outside the paper's rounding interval.", "bad"),
    "direction_differs": ("Direction differs", "Same model, but the coefficient has the opposite sign.", "bad"),
    "model_differs": ("Model differs", "The matching result comes from a model that differs from the one described.", "bad"),
    "sample_differs": ("Sample differs", "Same model, but the number of observations is not the one reported.", "bad"),
    "insufficient": ("Not enough information", "The estimate could not be identified in the output, or the paper gives too little to identify it.", "none"),
    "missing_data": ("Missing data", "The code needs data that are not in the package.", "none"),
    "missing_dependency": ("Missing dependency", "The code needs software or a package that could not be installed.", "none"),
    "execution_failed": ("Code did not finish", "The code stopped before producing this estimate. This is not evidence that the result is wrong.", "none"),
    "unsupported": ("Method not supported", "ReplicAudit cannot check this kind of result yet.", "none"),
    "reconstruction_only": ("Reconstruction agrees", "A rewritten analysis arrives at the reported numbers. The authors' own code was not confirmed.", "mixed"),
    "human_review": ("Needs review", "The automated evidence is not enough to decide.", "mixed"),
}
# Verdicts of protocol v1. Audits made under it keep their original wording for ever.
LEGACY = {
    "exact": ("Reproduced (v1)", "Protocol v1: matches to the reported precision. The model was not verified.", "good"),
    "close": ("Close (v1)", "Protocol v1: same sign, within 5%.", "good"),
    "same_sign": ("Size differs (v1)", "Protocol v1: same sign, different size.", "mixed"),
    "different": ("Sign differs (v1)", "Protocol v1: sign flipped or not comparable.", "bad"),
    "failed": ("Not rebuilt (v1)", "Protocol v1: no working script.", "none"),
    "not_found": ("Not found (v1)", "Protocol v1: not found in the authors' outputs.", "none"),
    "pending": ("Pending", "Not checked yet.", "none"),
}
ALL = {**LEGACY, **VERDICTS}
REPRODUCED = ("reproduced", "reproduced_tolerance")
DISCREPANT = ("discrepancy", "direction_differs", "model_differs", "sample_differs", "partial")
UNSURE = ("ambiguous", "numeric_only", "human_review")
UNRESOLVED = ("insufficient", "missing_data", "missing_dependency", "execution_failed")

EXECUTION = {
    "A": "Original code, run without changes",
    "B": "Original code, run with documented environment or path changes",
    "C": "Original code, run with changes to the analysis",
    "D": "Analysis rebuilt independently by a person",
    "E": "Analysis rebuilt with AI assistance",
    "F": "Number found in shipped output; no code was run",
    "G": "Original Stata commands, run by a Stata-compatible interpreter, not by Stata",
    "H": "Model fitted again from its description by an independent implementation",
}
CAN_REPRODUCE = ("A", "B")  # C to H can never carry an unqualified "reproduced"


def label(v):
    return ALL.get(v, (str(v), "", "none"))[0]


def meaning(v):
    return ALL.get(v, ("", str(v), "none"))[1]


def tone(v):
    return ALL.get(v, ("", "", "none"))[2]


def tally(claims: list[dict]) -> dict:
    """Independent counts. They are deliberately not combined into a score."""
    v = [(c.get("compare") or {}).get("verdict", "pending") for c in claims]
    n = {"total": len(v),
         "reproduced": sum(x in REPRODUCED or x == "exact" for x in v),
         "discrepancies": sum(x in DISCREPANT or x in ("same_sign", "different") for x in v),
         "ambiguous": sum(x in UNSURE for x in v),
         "reconstructed": sum(x == "reconstruction_only" for x in v),
         "unsupported": sum(x == "unsupported" for x in v),
         "unresolved": sum(x in UNRESOLVED or x in ("failed", "not_found", "pending") for x in v)}
    n["evaluated"] = n["total"] - n["unsupported"] - n["unresolved"]
    return n
