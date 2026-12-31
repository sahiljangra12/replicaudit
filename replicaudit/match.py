"""Decide whether the output of an analysis contains a reported estimate.

Order of evidence:
  1. identity   the coefficient row is for the claimed variable, in a model with the claimed outcome
                (or carries the claimed table/model label), and nothing known contradicts the claim;
  2. numbers    only then are the coefficient, standard error and sample size compared with the paper.

A number that merely looks right is a candidate. It is reported with its location, but it never becomes
"reproduced". When several different models fit the description, all are listed and a person chooses:
picking the one whose number matches the paper would be choosing the answer by the answer.
"""
from __future__ import annotations

import math
import re
from pathlib import Path

from .claims import RATIO_TYPES, estimator_family, name_key, same_name
from .numeric import AGREE, DIFFER, UNDETERMINED, Printed, compare, compare_count, parse, scaled
from .outputs import Estimate, load_texts, read_all
from .methods import unsupported
from .verdicts import CAN_REPRODUCE, EXECUTION

NUM_RE = re.compile(r"(?<![\w.])[-\u2212]?(?:\d+\.\d*|\.\d+)(?:[eE][-+]?\d+)?")
WINDOW = 260
MAX_CANDIDATES = 12
SKEWED = {"logit": ("odds_ratio",), "poisson": ("incidence_rate_ratio", "risk_ratio"), "negbin": ("incidence_rate_ratio",),
          "cox": ("hazard_ratio",)}


# ------------------------------------------------------------------ identity
def identity(claim: dict, e: Estimate, outcomes: set, terms: set) -> dict:
    """Compare what the claim says about its model with what the output says. Each entry is
    'match', 'mismatch' or 'unknown'. A name that differs is a mismatch only when the claimed name exists
    elsewhere in the output; otherwise the paper may simply use a label the code does not."""
    m, out = e.model, {}

    def names(want, have, pool):
        r = same_name(want, have)
        if r == "different":
            return "mismatch" if name_key(want) in pool else "unknown"
        return {"match": "match", "transform": "mismatch", "unknown": "unknown"}[r]

    out["variable"] = names(claim.get("variable"), e.term, terms)
    if claim.get("transformation") and out["variable"] == "match":
        want = name_key(f"{claim['transformation']}({claim['variable']})")
        if name_key(claim["variable"]) != want and name_key(e.term) != want:
            out["variable"] = "unknown"
    out["outcome"] = names(claim.get("outcome"), m.outcome, outcomes)
    fc, fe = estimator_family(claim.get("estimator")), estimator_family(m.estimator)
    out["estimator"] = "unknown" if not fc or not fe else "match" if fc == fe else "mismatch"
    lab = "unknown"
    if claim.get("model_id") and m.model_id:
        lab = "match" if _plain(claim["model_id"]) == _plain(m.model_id) else "mismatch"
    elif claim.get("table") and m.table:
        same = _plain(claim["table"]).removeprefix("table") == _plain(m.table).removeprefix("table")
        if claim.get("column") and m.column:
            lab = "match" if same and _plain(claim["column"]) == _plain(m.column) else "mismatch"
        elif not same:
            lab = "mismatch"
    out["label"] = lab
    want, have = formula_key(claim.get("specification")), formula_key(m.formula)
    out["specification"] = "unknown" if not want or not have else "match" if want == have else "mismatch"
    for f, have in (("fixed_effects", m.fixed_effects), ("cluster", m.cluster), ("sample", m.subset)):
        want = claim.get(f)
        if not want or not have:
            out[f] = "unknown"
        else:
            out[f] = "match" if _set(want) == _set(have) else "unknown"
    out["weights"] = "mismatch" if claim.get("weights") and str(claim["weights"]).lower() in ("none", "unweighted", "no") and m.weights else "unknown"
    return out


def formula_key(s):
    """(outcome, set of terms) of a formula such as y ~ x * z; None for text that is not a formula."""
    if not s or str(s).count("~") != 1:
        return None
    lhs, rhs = str(s).split("~")
    terms = set()
    for t in re.split(r"\+(?![^()]*\))", rhs):
        parts = [name_key(x) for x in re.split(r"\*(?![^()]*\))", t) if x.strip() and x.strip() != "1"]
        for mask in range(1, 1 << len(parts)):
            terms.add(frozenset().union(*(p for i, p in enumerate(parts) if mask >> i & 1 and p)))
    return name_key(lhs), frozenset(terms)


def _plain(s):
    return re.sub(r"[^0-9a-z]+", "", str(s).lower())


def _set(s):
    return {_plain(x) for x in re.split(r"[+,;&]|\band\b", str(s)) if _plain(x)}


def verified(ident: dict) -> bool:
    """The model is identified: the right variable, and either the right outcome or the right table/model label."""
    return (ident["variable"] == "match" and (ident["outcome"] == "match" or ident["label"] == "match")
            and "mismatch" not in ident.values())


# ------------------------------------------------------------------ numbers
def numbers(claim: dict, e: Estimate) -> dict:
    """Coefficient, standard error, interval, N, each against the paper's rounding interval."""
    b, se, scale = parse(claim.get("b")), parse(claim.get("se")), None
    cb, cse, clo, chi = e.b, e.se, e.ci_low, e.ci_high
    fam, ctype = estimator_family(e.model.estimator), claim.get("coefficient_type")
    if ctype in RATIO_TYPES:
        if ctype in SKEWED.get(fam, ()):
            x = math.exp(float(cb))  # documented transformation: ratio = exp(b), se(ratio) = ratio * se(b)
            scale = f"exp(b), because the paper reports a {ctype.replace('_', ' ')}"
            u = float(cb.ulp)
            cb = _derived(x, x * u)
            cse = _derived(x * float(cse), x * float(cse.ulp) + x * u * float(cse)) if cse else None
            clo, chi = (_derived(math.exp(float(v)), math.exp(float(v)) * float(v.ulp)) if v else None for v in (clo, chi))
        else:
            scale = "unverified"
    out = {"b": compare(b, cb), "se": compare(se, cse) if se is not None else "not reported",
           "n": compare_count(claim.get("n"), e.model.n) if claim.get("n") else "not reported", "scale": scale}
    if se is not None and cse is not None and cse.value < 0:
        out["se"] = UNDETERMINED
    lo, hi = parse(claim.get("ci_low")), parse(claim.get("ci_high"))
    if lo and hi:
        r = [compare(lo, clo), compare(hi, chi)]
        out["ci"] = DIFFER if DIFFER in r else UNDETERMINED if UNDETERMINED in r else AGREE
    else:
        out["ci"] = "not reported"
    if out["b"] == DIFFER and b is not None and not scale:
        for f, why in ((100, "computed value x 100"), (0.01, "computed value / 100"), (10000, "computed value x 10,000"), (0.0001, "computed value / 10,000")):
            c2, s2 = scaled(cb, f), scaled(cse, f) if cse else None
            if b.informative and compare(b, c2) == AGREE and (se is None or s2 is None or compare(se, s2) == AGREE) and b.sigfigs >= 2:
                out["rescaled"] = why
                break
    if b is not None:
        out["diff_b"] = float(cb.value - b.value)
        if se is not None:
            out["diff_se"] = float(cse.value - se.value) if cse else None
            if se.value:
                out["diff_in_se"] = out["diff_b"] / float(se.value)
        out["computed_b"], out["computed_se"] = float(cb.value), float(cse.value) if cse else None
        if b.sign and cb.sign and b.sign != cb.sign:
            out["sign"] = "opposite"
        elif b.sign and cb.sign:
            out["sign"] = "same"
        else:
            out["sign"] = "undetermined"
    return out


def _derived(x, u) -> Printed:
    from decimal import Decimal
    return Printed(repr(x), Decimal(repr(x)), Decimal(repr(max(u, 0.0))), 99)


def _agrees(n: dict) -> bool:
    return n["b"] == AGREE and n["se"] in (AGREE, "not reported")


# ------------------------------------------------------------------ candidates
def _same_model(a: dict, b: dict) -> bool:
    """The same fit printed twice (screen and CSV, say). Conservative: two unlabelled fits stay separate."""
    x, y = a["est"], b["est"]
    if name_key(x.term) != name_key(y.term):
        return False
    if compare_loose(x.b, y.b) and ((x.se is None) or (y.se is None) or compare_loose(x.se, y.se)):
        mx, my = x.model, y.model
        for f in ("outcome", "n", "formula", "model_id", "table", "column", "weights", "subset", "data"):
            u, v = getattr(mx, f), getattr(my, f)
            if u and v and (formula_key(u) != formula_key(v) if f == "formula" else _plain(u) != _plain(v)):
                return False
            if f in ("weights", "subset") and mx.reader == my.reader != "tidy table" and bool(u) != bool(v):
                return False  # the same program prints a subset or weights when there are any
        fx, fy = estimator_family(mx.estimator), estimator_family(my.estimator)
        if fx and fy and fx != fy:
            return False
        if mx.file == my.file:
            return bool(mx.formula and my.formula and mx.n == my.n)
        return bool(mx.outcome and my.outcome and ((mx.n and my.n) or (mx.formula and my.formula)))
    return False


def compare_loose(a: Printed, b: Printed) -> bool:
    return a.lo <= b.hi and b.lo <= a.hi


def candidates(claim: dict, ests: list[Estimate]) -> list[dict]:
    outcomes = {name_key(e.model.outcome) for e in ests if e.model.outcome}
    terms = {name_key(e.term) for e in ests}
    out = []
    for e in ests:
        ident, num = identity(claim, e, outcomes, terms), numbers(claim, e)
        if ident["variable"] == "match" and ident["outcome"] != "mismatch" or _agrees(num) or num.get("rescaled"):
            out.append({"est": e, "identity": ident, "numbers": num, "verified": verified(ident), "also": []})
    out.sort(key=lambda c: (not c["verified"], not _agrees(c["numbers"]), -list(c["identity"].values()).count("match")))
    uniq = []
    for c in out:
        twin = next((u for u in uniq if _same_model(u, c)), None)
        if twin:
            twin["also"].append(f"{c['est'].model.file}, line {c['est'].line}")
            if twin["est"].model.n is None and c["est"].model.n:
                twin["est"].model.n, twin["est"].model.n_from = c["est"].model.n, f"printed in {c['est'].model.file}"
                twin["numbers"] = numbers(claim, twin["est"])
        else:
            uniq.append(c)
    return uniq


def narrow(good: list[dict]) -> list[dict]:
    """Use what the claim states about its model (label, estimator, effects, sample, N) to tell apart several
    models of the same outcome. The coefficient and its standard error are never used here."""
    for f in ("label", "specification", "estimator", "fixed_effects", "cluster", "sample"):
        hit = [c for c in good if c["identity"][f] == "match"]
        good = hit or good
    if len(good) > 1:
        hit = [c for c in good if c["numbers"]["n"] == AGREE]
        if hit and all(c["numbers"]["n"] in (AGREE, DIFFER) for c in good):
            good = hit
    return good


def loose_hits(claim: dict, texts: dict[str, str], limit=5) -> list[dict]:
    """Numbers in unstructured output (LaTeX, HTML, custom prints) that could be this estimate."""
    b, se = parse(claim.get("b")), parse(claim.get("se"))
    if b is None or not b.informative:
        return []
    hits = []
    for f, t in texts.items():
        nums = [(m.start(), m.group()) for m in NUM_RE.finditer(t)]
        for i, (pos, raw) in enumerate(nums):
            if compare(b, raw) != AGREE:
                continue
            raw_se = None
            if se is not None:
                raw_se = next((r2 for p2, r2 in nums[i + 1:i + 12] if p2 - pos <= WINDOW and compare(se, r2) == AGREE), None)
                if raw_se is None:
                    continue
            line = t.count("\n", 0, pos) + 1
            a = t.rfind("\n", 0, pos) + 1
            z = t.find("\n", pos)
            hits.append({"file": f, "line": line, "b": raw, "se": raw_se, "snippet": t[a:z if z > 0 else a + 200].strip()[:300]})
            if len(hits) >= limit:
                return hits
    return hits


# ------------------------------------------------------------------ decision
def _cand_json(c: dict) -> dict:
    return {**c["est"].as_dict(), "identity": c["identity"], "numbers": c["numbers"],
            "model_verified": c["verified"], "also_printed_in": c["also"]}


def decide(claim: dict, ests: list[Estimate], texts: dict[str, str], execution: str = "A", run: dict | None = None) -> dict:
    """The full finding for one claim. `execution` is a letter from verdicts.EXECUTION; `run` describes how the
    code ended ({"status": ..., "reason": ...}) and is used only when no candidate exists."""
    run = run or {}
    b = parse(claim.get("b"))
    res = {"execution": execution, "execution_label": EXECUTION[execution], "candidates": [], "selected": None}

    def out(v, observed, differs="", action="", uncertainty=None):
        se = f" (se {claim['se']})" if claim.get("se") else ""
        n = f", N = {claim['n']}" if claim.get("n") else ""
        what = claim.get("description") or claim["id"]
        res.update(verdict=v, explanation={
            "tested": f"{what}. {EXECUTION[execution]}.", "expected": f"{claim.get('b')}{se}{n}, as printed in the paper.",
            "observed": observed, "differs": differs or "Nothing that was checked.",
            "uncertainty": uncertainty or [], "action": action})
        return res

    if b is None or b.inequality:
        res.update(numeric="not checked", specification="not checked", evidence="insufficient")
        return out("insufficient", "Nothing was compared.", "The reported value is missing or is not a single number.",
                   "Enter the coefficient exactly as the paper prints it.")

    no = unsupported(claim)
    if no:
        res.update(numeric="not checked", specification="not checked", evidence="insufficient")
        return out("unsupported", f"{no} results are not checked automatically.", "No comparison was made.", "Check this estimate by hand.")

    cands = candidates(claim, ests)
    res["candidates"] = [_cand_json(c) for c in cands[:MAX_CANDIDATES]]
    res["candidates_total"] = len(cands)
    good = narrow([c for c in cands if c["verified"]])
    match = [c for c in cands if _agrees(c["numbers"]) and "mismatch" not in c["identity"].values()]
    wrong_model = [c for c in cands if _agrees(c["numbers"]) and "mismatch" in c["identity"].values()]

    if len(good) == 1:
        return _judge(claim, good[0], execution, res, out)
    if len(good) > 1:
        res.update(numeric="several candidates", specification="ambiguous", evidence="partial")
        k = sum(_agrees(c["numbers"]) for c in good)
        return out("ambiguous", f"{len(good)} different models in the output fit the description; {k} of them print{'s' if k == 1 else ''} the reported numbers.",
                   "It is not known which of these models the paper reports.",
                   "Open the candidates, pick the model the paper describes, and record the choice in the claim (for example its N, estimator or model label).",
                   ["Choosing the model whose number matches would be choosing the answer by the answer."])
    # the claimed variable and outcome exist, but the model differs in a known way
    near = [c for c in cands if c["identity"]["variable"] == "match" and c["identity"]["outcome"] == "match"
            and "mismatch" in (c["identity"]["estimator"], c["identity"]["weights"], c["identity"]["specification"])]
    if near or (wrong_model and not match):
        c = (near or wrong_model)[0]
        bad = [k for k, v in c["identity"].items() if v == "mismatch"]
        res.update(numeric="agrees" if _agrees(c["numbers"]) else "differs", specification="differs", evidence="partial", selected=_cand_json(c))
        return out("model_differs", _seen(c), f"The {' and '.join(bad).replace('_', ' ')} in the output {'is' if len(bad) == 1 else 'are'} not what the claim states.",
                   "Check whether the paper and the code describe the same model.",
                   ["Names are compared as text, so a relabelled variable can look like a different one."])
    if match:
        res.update(numeric="agrees", specification="unverified", evidence="partial", selected=_cand_json(match[0]) if len(match) == 1 else None)
        if len(match) > 1:
            return out("ambiguous", f"{len(match)} different places in the output print the reported numbers.",
                       "None of them could be tied to the model the paper describes.", "Open the candidates and pick the right model.")
        missing = [k for k in ("variable", "outcome") if match[0]["identity"][k] != "match"]
        return out("numeric_only", _seen(match[0]), "The numbers agree, but the " + " and ".join(missing) + " could not be confirmed.",
                   "State the variable and outcome names used in the code, or confirm this row by hand.",
                   ["Equal numbers can come from a different model."])
    loose = loose_hits(claim, texts)
    if loose:
        res["loose_hits"] = loose
        res.update(numeric="agrees", specification="unverified", evidence="partial")
        if len(loose) > 1:
            return out("ambiguous", f"The reported numbers appear in {len(loose)} places in unstructured output.",
                       "Which model they belong to is not known.", "Open the locations and pick the right one.")
        h = loose[0]
        return out("numeric_only", f"{h['b']}" + (f" (se {h['se']})" if h["se"] else "") + f" in {h['file']}, line {h['line']}.",
                   "The numbers agree, but this output does not say which model they come from.", "Read the output around this line and confirm the model.")
    res.update(numeric="not found", specification="not checked", evidence="insufficient")
    st = run.get("status")
    if st in ("missing_data", "missing_dependency", "execution_failed", "unsupported"):
        return out(st, run.get("reason") or "The code did not produce this estimate.", "No output to compare.",
                   {"missing_data": "Ask for the missing data files.", "missing_dependency": "Install the dependency and run again.",
                    "execution_failed": "Read the error, fix the environment and run again.",
                    "unsupported": "Check this estimate by hand."}[st],
                   ["A failed run says nothing about whether the result is right."])
    seen = [c for c in cands if c["identity"]["variable"] == "match"]
    return out("insufficient", "The output has a coefficient for this variable, but not from a model that could be identified, and its value is not the reported one."
               if seen else "No row for this estimate was found in the output.", "Nothing could be compared.",
               "Give the variable and outcome names used in the code, or point to the script that makes this table.",
               ["A number that was not found is not evidence of an error."])


def _seen(c):
    e = c["est"]
    m = e.model
    bits = [f"{e.term} = {e.b.text}" + (f" (se {e.se.text})" if e.se else "")]
    if m.outcome:
        bits.append(f"outcome {m.outcome}")
    if m.estimator:
        bits.append(m.estimator)
    if m.n:
        bits.append(f"N = {m.n}")
    return ", ".join(bits) + f"; {m.file}, line {e.line}."


def _judge(claim, c, execution, res, out):
    """One identified model: now, and only now, the numbers decide."""
    num, e = c["numbers"], c["est"]
    b = parse(claim["b"])
    res["selected"] = _cand_json(c)
    unsure = []
    if e.model.n_from and e.model.n_from != "printed":
        unsure.append(f"N was derived ({e.model.n_from}), not printed.")
    for f, name in (("estimator", "estimation method"), ("fixed_effects", "fixed effects"), ("cluster", "clustering"), ("sample", "sample restriction")):
        if claim.get(f) and c["identity"].get(f) == "unknown":
            unsure.append(f"The {name} stated for the claim could not be confirmed in the output.")
    if not claim.get("n"):
        unsure.append("The claim gives no sample size, so the sample was not checked.")
    res.update(specification="verified", numeric={AGREE: "agrees", DIFFER: "differs"}.get(num["b"], "undetermined"),
               evidence="complete" if claim.get("se") and claim.get("n") else "partial", numbers=num)
    seen, act = _seen(c), "Confirm the mapping between the paper's table and this output."
    if num["scale"] == "unverified":
        res["numeric"] = "undetermined"
        return out("human_review", seen, f"The paper reports a {claim['coefficient_type'].replace('_', ' ')}, and the output does not say whether its number is on that scale.", act, unsure)
    if not b.informative:
        res["numeric"] = "undetermined"
        return out("human_review", seen, "The paper prints zero at this precision, which any small number would match.", "Compare the standard error and the unrounded value by hand.", unsure)
    if num.get("rescaled"):
        return out("human_review", seen, f"The numbers agree only after rescaling ({num['rescaled']}).", "Confirm the units used in the paper.", unsure)
    if execution not in CAN_REPRODUCE and (num["b"] == DIFFER or num["n"] == DIFFER):
        return out("human_review", seen, "The rebuilt analysis does not arrive at the reported numbers. The difference may lie in the reconstruction rather than in the paper."
                   if execution != "F" else "The shipped output does not show the reported numbers.", "Compare this script with the authors' code before drawing any conclusion.", unsure)
    if num["n"] == DIFFER:
        same = "The coefficient and standard error agree." if _agrees(num) else "The estimate differs as well."
        return out("sample_differs", seen, f"N is {e.model.n} in the output and {claim['n']} in the paper. {same}", "Find the sample restriction that explains the difference.", unsure)
    if num["b"] == UNDETERMINED:
        return out("human_review", seen, "The output prints fewer decimals than the paper, so agreement cannot be decided.", "Print the estimate with more digits.", unsure)
    if num["b"] == DIFFER:
        if num.get("sign") == "opposite":
            return out("direction_differs", seen, "The signs are opposite.", "Check the coding of the variable and its reference category first.", unsure)
        tol, why = parse(claim.get("tolerance")), claim.get("tolerance_reason")
        if tol and why and abs(num["diff_b"]) <= float(tol.value) and num["se"] in (AGREE, "not reported") and num["n"] in (AGREE, "not reported") and execution in CAN_REPRODUCE:
            return out("reproduced_tolerance", seen, f"The coefficient differs by {num['diff_b']:.4g}, inside the stated tolerance of {claim['tolerance']}: {why}", act, unsure)
        return out("discrepancy", seen, f"The coefficient differs by {num['diff_b']:.4g}, which rounding cannot explain.", "Look for a different version, option or sample.", unsure)
    # the coefficient agrees
    bad = [n for k, n in (("se", "standard error"), ("ci", "confidence interval")) if num[k] == DIFFER]
    gap = [n for k, n in (("se", "standard error"), ("ci", "confidence interval"), ("n", "sample size")) if num[k] == UNDETERMINED]
    if bad:
        return out("partial", seen, f"The coefficient agrees; the {' and '.join(bad)} differ{'s' if len(bad) == 1 else ''}.", "Compare the variance estimator (robust, clustered, small-sample correction).", unsure)
    if gap:
        return out("partial", seen, f"The coefficient agrees; the {' and '.join(gap)} could not be checked.", "Print the missing quantity and compare it.", unsure)
    stated = [name for f, name in (("estimator", "estimation method"), ("fixed_effects", "fixed effects"), ("cluster", "clustering"), ("sample", "sample restriction"))
              if claim.get(f) and c["identity"].get(f) == "unknown"]
    if stated:
        res["specification"] = "unverified"
        return out("numeric_only", seen, f"The numbers agree, but the stated {' and '.join(stated)} could not be confirmed in the output.", "Read the code for this model and confirm the specification.", unsure)
    if num["se"] == num["ci"] == num["n"] == "not reported":
        return out("numeric_only", seen, "Only a coefficient was reported, which is too little to confirm the estimate.", "Add the standard error or sample size from the paper.", unsure)
    if execution not in CAN_REPRODUCE:
        v = "reconstruction_only" if execution in ("C", "D", "E", "G", "H") else "numeric_only"
        return out(v, seen, "The numbers agree, but they do not come from running the authors' code.", act, unsure)
    return out("reproduced", seen, "", act, unsure)


def rejudge(claim: dict, cand: dict, execution: str) -> dict:
    """A reviewer confirmed that this candidate is the paper's model. The numbers are then judged by the same rules."""
    from .outputs import Model
    names = Model.__dataclass_fields__
    m = Model(**{**{k: cand.get(k) for k in names}, "line": cand.get("model_line") or 0, "reader": cand.get("reader") or ""})
    e = Estimate(cand["term"], parse(cand["b"]), parse(cand.get("se")), cand["line"], cand["snippet"], m,
                 *(parse(cand.get(k)) for k in ("stat", "p", "ci_low", "ci_high")))
    ident = {k: "match" for k in cand["identity"]}
    c = {"est": e, "identity": ident, "numbers": numbers(claim, e), "verified": True, "also": cand.get("also_printed_in") or []}
    held = {}

    def out(v, observed, differs="", action="", uncertainty=None):
        held.update(verdict=v, explanation={"tested": f"{claim.get('description')}. {EXECUTION[execution]}. The model was identified by the reviewer.",
                                            "expected": f"{claim.get('b')} (se {claim.get('se')}), N = {claim.get('n')}", "observed": observed,
                                            "differs": differs or "Nothing that was checked.", "uncertainty": uncertainty or [], "action": action})
        return held
    held.update(execution=execution, execution_label=EXECUTION[execution])
    _judge(claim, c, execution, held, out)
    held["selected"]["identity"] = cand["identity"]
    held["specification"] = "confirmed by reviewer"
    return held


def match_claims(claims: list[dict], run_dir: Path, execution="A", run=None) -> dict:
    texts = load_texts(run_dir)
    ests = read_all(texts)
    for c in claims:
        c["compare"] = {**decide(c, ests, texts, execution, run), "method": "authors_code"}
    return {"files_read": len(texts), "coefficients_read": len(ests), "models_read": len({id(e.model) for e in ests})}


MOVES = ("reproduced", "reproduced_tolerance", "discrepancy", "direction_differs", "partial")


def second_run(claims: list[dict], texts: dict[str, str], execution="A") -> list[str]:
    """The code drew random numbers without a seed and was run again. Estimates that moved are sent to a person."""
    ests, moved = read_all(texts), []
    for c in claims:
        sel = c["compare"].get("selected")
        if not sel:
            continue
        new = decide(c, ests, texts, execution).get("selected") or {}
        if (sel.get("b"), sel.get("se")) != (new.get("b"), new.get("se")):
            moved.append(c["id"])
            c["compare"]["second_run"] = {"b": new.get("b"), "se": new.get("se")}
            if c["compare"]["verdict"] in MOVES:
                c["compare"]["verdict_before_replay"] = c["compare"]["verdict"]
                c["compare"]["verdict"] = "human_review"
                c["compare"]["explanation"].update(
                    differs="The code draws random numbers without a seed, and a second run gave a different estimate.",
                    action="Judge whether the reported value lies within the spread of repeated runs.")
    return moved


SHIPPED = (".log", ".smcl", ".out", ".rout", ".lst")


def shipped(claims: list[dict], texts: dict[str, str]) -> None:
    """Logs that came with the package, for claims that are still open. Nothing was run, so the most they can support
    is "number found"."""
    from .verdicts import UNRESOLVED
    open_claims = [c for c in claims if c["compare"]["verdict"] in UNRESOLVED]
    if not texts or not open_claims:
        return
    texts = {f: re.sub(r"\{[^{}\n]*\}", "", t) if f.lower().endswith(".smcl") else t for f, t in texts.items()}
    ests = read_all({f + ("" if f.endswith((".log", ".out", ".rout")) else ".log"): t for f, t in texts.items()})
    for c in open_claims:
        r = decide(c, ests, texts, "F")
        if r["verdict"] not in UNRESOLVED:
            r["explanation"]["uncertainty"].append("This comes from output the authors supplied. " + (c["compare"].get("explanation") or {}).get("observed", ""))
            c["original_run"], c["compare"] = c["compare"], {**r, "method": "shipped_output"}
