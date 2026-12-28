"""Read statistical output as models, not as loose numbers.

`parse_text` walks through what a script printed and returns every coefficient row together with the model it
belongs to: outcome, estimator, formula, sample size, degrees of freedom, fixed effects, variance estimator.
Formats: R summary() of lm / glm / coxph / plm / lmer and lmtest::coeftest, fixest, statsmodels, linearmodels,
pyfixest, Stata logs, and tidy CSV/TSV/JSON tables (broom, pyfixest .tidy()).

Anything else is left to the loose number search in match.py, which can only ever produce a candidate.
"""
from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .numeric import MINUS, Printed, parse

TEXT_EXT = {".txt", ".log", ".csv", ".tsv", ".tex", ".md", ".html", ".out", ".smcl", ".json", ".rout"}
MAX_TEXT = 5_000_000


@dataclass
class Model:
    file: str
    line: int
    reader: str
    outcome: str | None = None
    estimator: str | None = None
    formula: str | None = None
    n: str | None = None
    n_from: str | None = None       # "printed" or how it was derived
    df: str | None = None
    dist: str | None = None         # reference distribution of the test statistic: t or z
    fixed_effects: str | None = None
    variance: str | None = None
    cluster: str | None = None
    weights: str | None = None
    subset: str | None = None
    data: str | None = None
    model_id: str | None = None
    table: str | None = None
    column: str | None = None


@dataclass
class Estimate:
    term: str
    b: Printed
    se: Printed | None
    line: int
    snippet: str
    model: Model
    stat: Printed | None = None
    p: Printed | None = None
    ci_low: Printed | None = None
    ci_high: Printed | None = None
    extra: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        d = {k: (getattr(self, k).text if getattr(self, k) is not None else None)
             for k in ("b", "se", "stat", "p", "ci_low", "ci_high")}
        d.update(term=self.term, line=self.line, snippet=self.snippet, file=self.model.file, **{
            k: v for k, v in asdict(self.model).items() if k not in ("file", "line")})
        d["model_line"] = self.model.line
        return d


# ------------------------------------------------------------------ column headers
_COLS = [
    ("b", r"Estimate|Coefficients?|coef\.?|Coef\.|Parameter"),
    ("skip", r"exp\(-?coef\)"),
    ("robust_se", r"[Rr]obust se|Robust std\. err\."),
    ("se", r"Std\.? ?[Ee]rror|std\.? err\.?|Std\. Err\.|se\(coef\)|S\.E\."),
    ("stat_t", r"t[ -]?value|T-stat|t-stat|\bt\b"),
    ("stat_z", r"z[ -]?value|\bz\b"),
    ("p", r"Pr\(>\|[tz]\|\)|P>\|[tz]\||p[.-]?value|P-value|\bp\b"),
    ("ci", r"\[?0\.025\s+0\.975\]?|\[95% conf\. interval\]|2\.5 ?%\s*\|?\s*97\.5 ?%|Lower CI\s+Upper CI|lower \.95\s+upper \.95"),
]
_COL_RX = re.compile("|".join(f"(?P<c{i}>(?<![\\w.]){rx}(?![\\w]))" if not rx.startswith(("\\", "exp", "Pr", "P>")) else f"(?P<c{i}>{rx})"
                              for i, (_, rx) in enumerate(_COLS)))
_NUMTOK = r"(?:[<>]?=?\s?[-+]?(?:\d[\d,]*\.?\d*|\.\d+)(?:[eE][-+]?\d+)?|NA|NaN|-?Inf|\.)"


def header_columns(line: str):
    """['b','se','stat','p',...] if the line is the header of a coefficient table."""
    s = line.replace("|t|", "\x01t\x01").replace("|z|", "\x01z\x01").replace("|", " ").replace("\x01", "|")
    cols, dist = [], None
    for m in _COL_RX.finditer(s):
        kind = _COLS[int(m.lastgroup[1:])][0]
        if kind == "ci":
            cols += ["ci_low", "ci_high"]
        elif kind.startswith("stat_"):
            dist = kind[-1]
            cols.append("stat")
        else:
            cols.append(kind)
    if "b" not in cols or not ({"se", "robust_se"} & set(cols)):
        return None, None
    if cols.count("b") == 2 and cols[0] == "b":   # "Coefficient | Estimate | Std. Error": the first names the term
        cols = cols[1:]
    if cols.count("b") != 1 or cols.count("se") > 1:
        return None, None
    return cols, dist


def split_row(line: str, k: int):
    """term, [k number strings] read from the right-hand side of the row; None if it is not such a row."""
    s = line.translate(MINUS).replace("|", " ")
    s = re.sub(r"\s(\*{1,3}|\.|\u2020)\s*$", "", s.rstrip())
    m = re.match(rf"^\s*(?P<term>\S.*?)\s+(?P<nums>{_NUMTOK}(?:\s+{_NUMTOK}){{{k - 1}}})\s*$", s)
    if not m:
        return None
    nums = re.findall(_NUMTOK, m.group("nums"))
    return (m.group("term").strip(), [x.replace(" ", "") for x in nums]) if len(nums) == k else None


# ------------------------------------------------------------------ where a model starts
_STATA_CMD = re.compile(r"^\.\s+(?:(?:qui\w*|noi\w*|xi|cap\w*|eststo\s*\w*)\s*:?\s+)*(?P<cmd>reg(?:ress)?|xtreg|areg|reghdfe|logit|logistic|probit|poisson|"
                        r"ppmlhdfe|ivregress|ivreg2|ivreghdfe|nbreg|stcox|qreg|mixed|xtlogit|xtpoisson)\s+(?P<rest>.+)$", re.I)
_CALL_ARG = r"(?:^|[(,]\s*){}\s*=\s*"


def _call_arg(call: str, name: str):
    m = re.search(_CALL_ARG.format(name), call)
    if not m:
        return None
    depth, out = 0, []
    for ch in call[m.end():]:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            if depth == 0:
                break
            depth -= 1
        elif ch == "," and depth == 0:
            break
        out.append(ch)
    return "".join(out).strip() or None


def _from_call(call: str, m: Model):
    call = re.sub(r"\s+", " ", call).strip()
    f = re.match(r"([\w.:]+)\(", call)
    m.estimator = f.group(1).split("::")[-1] if f else None
    formula = _call_arg(call, "formula") or _call_arg(call, "fixed")
    if not formula:
        x = re.search(r"\(([^,]*~[^,]*)", call)
        formula = x.group(1).strip() if x else None
    if formula and "~" in formula:
        m.formula = formula
        m.outcome = formula.split("~", 1)[0].strip()
    fam = _call_arg(call, "family")
    if fam:
        m.estimator = f"{m.estimator} ({fam})"
    m.weights, m.subset = _call_arg(call, "weights"), _call_arg(call, "subset")
    m.data = _call_arg(call, "data")
    pm = _call_arg(call, "model")
    if pm and m.estimator == "plm":
        m.estimator = f"plm ({pm.strip(chr(34))})"


def _int(s):
    return s.replace(",", "").strip()


def parse_text(text: str, file: str = "") -> list[Estimate]:
    lines = text.translate(MINUS).splitlines()
    out: list[Estimate] = []
    model: Model | None = None
    cols = dist = None
    rows_here: list[Estimate] = []
    used = False            # the current model already has its coefficient table
    i = 0

    def new(reader, line, **kw):
        nonlocal model, cols, rows_here, used
        model, cols, rows_here, used = Model(file, line, reader, **kw), None, [], False
        return model

    while i < len(lines):
        L = lines[i]
        s = L.strip()
        ln = i + 1
        # ---- inside a coefficient table
        if cols:
            if not s or re.match(r"^(-{3}$|={5,}|Signif|---\s)", s) or (re.match(r"^-{5,}$", s) and rows_here):
                if rows_here or not s:
                    cols, used = None, True
                    if not s:
                        i += 1
                        continue
                else:
                    i += 1
                    continue
            else:
                got = split_row(L, len(cols))
                if got:
                    term, nums = got
                    v = {}
                    for c, x in zip(cols, nums):
                        if c != "skip":
                            v[c] = parse(x)
                    if v.get("robust_se") is not None:
                        v["se"] = v.pop("robust_se")
                        model.variance = model.variance or "robust"
                    if v.get("b") is not None:
                        e = Estimate(term, v["b"], v.get("se"), ln, L.rstrip()[:300], model,
                                     v.get("stat"), v.get("p"), v.get("ci_low"), v.get("ci_high"))
                        model.dist = model.dist or dist
                        rows_here.append(e)
                        out.append(e)
                    i += 1
                    continue
                if not rows_here or "|" in L:   # rule lines, index names, factor headings
                    i += 1
                    continue
                cols, used = None, True         # anything else ends the table
        # ---- a new model
        if s == "Call:" or s.startswith("Call: "):
            m = new("R", ln)
            call, j = [s[5:]], i + 1
            while j < len(lines) and lines[j].strip() and j < i + 40:
                call.append(lines[j])
                j += 1
            _from_call(" ".join(call), m)
            i = j
            continue
        x = re.match(r"^(?:Second stage: |First stage: )?(?:(?P<est>[\w. ]+?) estimation)?[ ,-]*(?:family = (?P<fam>[^,]+), )?Dep\. Var\.: (?P<y>.+?)(?:, Endo\.:.*)?$", s)
        if x and "Dep. Var.:" in s:
            est = x.group("est") or (model.estimator if model and model.reader == "fixest" else None)
            if x.group("fam"):
                est = f"{est} ({x.group('fam')})"
            if s.startswith("First stage"):
                est = "first stage"
            elif s.startswith("Second stage"):
                est = "TSLS"
            new("fixest", ln, outcome=x.group("y").strip(), estimator=est, dist="t")
        elif re.match(r"^.*(Regression Results|Estimation Summary)$", s):
            new("statsmodels" if "Regression" in s else "linearmodels", ln)
        elif re.match(r"^Estimation:\s+\S", s):
            new("pyfixest", ln, estimator=s.split(":", 1)[1].strip())
        elif re.match(r"^[tz] test of coefficients:?$", s):
            new("coeftest", ln, dist=s[0])
        elif re.match(r"^Linear mixed model fit by", s):
            new("R", ln, estimator="lmer")
        elif re.match(r"^\.\s+\S", L):
            c = _STATA_CMD.match(L)
            if c:
                rest, _, opts = c.group("rest").partition(",")
                words = re.split(r"\s+", re.sub(r"\s(if|in)\s.*$|\[.*?\]", "", " " + rest).strip())
                if words and words[0] in ("2sls", "gmm", "liml"):
                    words = words[1:]
                m = new("Stata", ln, estimator=c.group("cmd"), formula=(c.group("rest")).strip(), outcome=words[0] if words else None)
                cl = re.search(r"cl(?:uster)?\s*\(([^)]*)\)|cluster\s+([\w ]+)", opts)
                if cl:
                    m.cluster = (cl.group(1) or cl.group(2)).strip()
                    m.variance = "clustered"
                elif re.search(r"\br(obust)?\b", opts):
                    m.variance = "robust"
                ab = re.search(r"a(?:bsorb)?\(([^)]*)\)", opts)
                m.fixed_effects = ab.group(1).strip() if ab else ("panel" if re.search(r"\bfe\b", opts) else None)
                w = re.search(r"\[(\w+\s*=\s*[^\]]+)\]", c.group("rest"))
                m.weights = w.group(1) if w else None
                sub = re.search(r"\s(if\s.*?)(\[|$)", rest)
                m.subset = sub.group(1).strip() if sub else None
            else:
                model = None
        # ---- facts about the current model
        if model is not None:
            _facts(s, model, rows_here)
        # ---- header of a coefficient table
        c, d = header_columns(L)
        if c:
            if model is None or used:
                new("table without a model header", ln)
            y = re.match(r"^\s*(\S+)\s*\|\s*(?:Robust\s+)?Coef", L)
            if y and model.reader == "Stata":
                model.outcome = model.outcome or y.group(1)
            cols, dist, rows_here = c, d, []
        i += 1
    return out


def _facts(s: str, m: Model, rows):
    def setn(v, how="printed"):
        if m.n is None or m.n_from != "printed" and how == "printed":
            m.n, m.n_from = _int(v), how

    x = re.search(r"(?:No\. Observations|Observations|Number of obs|n_obs)\s*[:=]\s*([\d,]+)", s)
    if x:
        setn(x.group(1))
    x = re.search(r"Number of obs:\s*(\d+)", s)
    if x:
        setn(x.group(1))
    x = re.search(r"\bn\s*=\s*\d+, T\s*=\s*[\d-]+, N\s*=\s*(\d+)", s)
    if x:
        setn(x.group(1))
    x = re.match(r"^n\s*=\s*([\d,]+)(?:, number of events)?", s)
    if x and "T =" not in s:
        setn(x.group(1))
    x = re.search(r"Dep\. Variable:\s+(\S+)", s)
    if x:
        m.outcome = x.group(1)
    x = re.match(r"^Dep\. var\.: (.+?)(?:, Fixed effects: (.+))?$", s)
    if x:
        m.outcome = x.group(1).strip()
        fe = (x.group(2) or "").strip()
        m.fixed_effects = None if fe in ("", "0", "None") else fe
    x = re.search(r"(?:^|(?<!Df)(?<!Cov\.)\s)(?:Model|Estimator):\s+(\S+)", s)
    if x and m.reader in ("statsmodels", "linearmodels"):
        m.estimator = x.group(1)
    x = re.search(r"(?:Covariance Type|Cov\. Estimator|Inference|Standard-errors):\s+(.+?)(?:\s{2,}|$)", s)
    if x:
        m.variance = x.group(1).strip()
        cl = re.search(r"\((.+)\)", m.variance)
        if cl and "cluster" in m.variance.lower():
            m.cluster = cl.group(1)
    if m.reader == "statsmodels" and "Df Residuals:" in s:
        m.df = _int(re.search(r"Df Residuals:\s+([\d.,]+)", s).group(1))
    x = re.match(r"^(?:Fixed-effects|Included effects):\s*(.+)$", s)
    if x:
        m.fixed_effects = re.sub(r":\s*\d(?:[\d,]*\d)?", "", x.group(1)).strip()
    x = re.match(r"^Weights:\s*(.+)$", s)
    if x:
        m.weights = x.group(1)
    x = re.match(r"^Subset:\s*(.+)$", s)
    if x:
        m.subset = x.group(1)
    if m.reader == "R" and rows:
        est = (m.estimator or "").split(" ")[0]
        x = re.match(r"^Residual standard error: .* on ([\d,]+) degrees of freedom", s)
        if x:
            m.df = _int(x.group(1))
            if est in ("lm", "ivreg", "aov"):  # n = residual df + estimated coefficients
                setn(str(int(m.df) + len(rows)), "residual df + coefficients")
        x = re.match(r"^Null deviance: .* on\s+([\d,]+)\s+degrees of freedom", s)
        if x:
            icpt = any(e.term == "(Intercept)" for e in rows)
            setn(str(int(_int(x.group(1))) + (1 if icpt else 0)), "null-deviance df" + (" + 1" if icpt else ""))


# ------------------------------------------------------------------ tidy tables
_TIDY = {"term": {"term", "variable", "coefficient", "parameter", "rowname", "rn", "var", "name", ""},
         "b": {"estimate", "coef", "coefficient", "b", "beta"},
         "se": {"std.error", "std_error", "se", "stderr", "std. error", "std err", "standard_error"},
         "stat": {"statistic", "t", "z", "t value", "t.value", "z value", "tstat", "t_stat"},
         "p": {"p.value", "p_value", "p", "pvalue", "pr(>|t|)", "pr(>|z|)", "pval"},
         "ci_low": {"conf.low", "conf_low", "ci_low", "ci_lower", "2.5%", "2.5 %"},
         "ci_high": {"conf.high", "conf_high", "ci_high", "ci_upper", "97.5%", "97.5 %"},
         "outcome": {"outcome", "depvar", "dep_var", "dependent_variable", "dependent", "lhs"},
         "n": {"n", "nobs", "observations", "n_obs", "sample_size"},
         "df": {"df", "df.residual", "df_resid"},
         "model_id": {"model", "model_id", "spec", "specification"},
         "table": {"table"}, "column": {"column", "col"},
         "estimator": {"estimator", "method"}, "fixed_effects": {"fixed_effects", "fe", "fixef"},
         "cluster": {"cluster", "clustering"}, "subset": {"subset", "sample", "subgroup"}}


def _tidy_rows(rows: list[dict], file: str) -> list[Estimate]:
    if not rows:
        return []
    keys = {str(k).strip().lower(): k for k in rows[0] if k is not None}
    pick = {}
    for role, names in _TIDY.items():
        for n in names:
            if n in keys and keys[n] not in pick.values():
                pick[role] = keys[n]
                break
    if "estimate" in keys:
        pick["b"] = keys["estimate"]
        if "coefficient" in keys and pick.get("term") in (None, keys["estimate"]):
            pick["term"] = keys["coefficient"]
    if not {"term", "b", "se"} <= set(pick):
        return []
    # A file written at full precision drops trailing zeros ("0.5"), so its numbers are taken as exact.
    longest = max((len(str(r.get(pick[c]) or "").partition(".")[2]) for r in rows[:500] for c in ("b", "se")), default=0)

    def num(v):
        p = parse(v)
        return parse(float(p)) if p and longest >= 6 and not p.inequality else p
    models, out = {}, []
    for i, r in enumerate(rows):
        g = {k: (str(r.get(pick[k])).strip() or None) if k in pick and r.get(pick[k]) is not None else None for k in
             ("outcome", "n", "df", "model_id", "table", "column", "estimator", "fixed_effects", "cluster", "subset")}
        key = tuple(g.values())
        m = models.get(key)
        if m is None:
            m = models[key] = Model(file, i + 2, "tidy table", **g)
            if m.n:
                m.n = _int(re.sub(r"\.0+$", "", m.n))
                m.n_from = "printed"
        b = num(r.get(pick["b"]))
        if b is None:
            continue
        out.append(Estimate(str(r.get(pick["term"])).strip(), b, num(r.get(pick["se"])), i + 2,
                            ", ".join(f"{k}={v}" for k, v in r.items() if k is not None and v not in (None, ""))[:300], m,
                            *(num(r.get(pick[k])) if k in pick else None for k in ("stat", "p", "ci_low", "ci_high"))))
    return out


def parse_table(text: str, file: str, sep: str = ",") -> list[Estimate]:
    try:
        return _tidy_rows(list(csv.DictReader(io.StringIO(text), delimiter=sep)), file)
    except csv.Error:
        return []


def parse_json(text: str, file: str) -> list[Estimate]:
    try:
        x = json.loads(text)
    except ValueError:
        return []
    if isinstance(x, dict):
        x = next((v for v in x.values() if isinstance(v, list) and v and isinstance(v[0], dict)), [x])
    return _tidy_rows([r for r in x if isinstance(r, dict)], file) if isinstance(x, list) else []


def load_texts(run_dir) -> dict[str, str]:
    run_dir, out = Path(run_dir), {}
    for p in sorted(run_dir.rglob("*")):
        if not (p.is_file() and p.suffix.lower() in TEXT_EXT) or p.name == "run_log.txt" or not p.stat().st_size:
            continue
        with open(p, encoding="utf-8", errors="replace") as fh:
            out[p.relative_to(run_dir).as_posix()] = fh.read(MAX_TEXT)
    return out


def read_all(texts: dict[str, str]) -> list[Estimate]:
    out = []
    for f, t in texts.items():
        ext = Path(f).suffix.lower()
        if ext in (".csv", ".tsv"):
            out += parse_table(t, f, "\t" if ext == ".tsv" else ",")
        elif ext == ".json":
            out += parse_json(t, f)
        elif ext not in (".html", ".tex") and not f.endswith(".stderr.txt"):
            out += parse_text(t, f)
    return out
