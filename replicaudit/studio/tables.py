"""Reported estimates from tables in HTML, LaTeX, Word, Markdown and CSV files. No AI, no guessing.

Every reader turns its file into plain grids (rows of cell texts, spanned cells repeated). `from_grid` then finds the
coefficients: a number with its standard error or confidence interval below it or beside it. The result has the same
fields as the PDF reader (site_src/estimates.js). Whatever is unclear is said in `warnings`, so a person can confirm it.
"""
from __future__ import annotations

import csv
import io
import re
import zipfile
from html.parser import HTMLParser
from xml.etree import ElementTree as ET

from ..numeric import MINUS

NUM = r"[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)?\.\d+(?:[eE][-+]?\d+)?|[-+]?\d+"
COEF = re.compile(rf"^({NUM})\s*(\*{{1,4}}|\u2020|\+)?$")
SE = re.compile(rf"^[(\[]\s*({NUM})\s*[)\]]$")
CI = re.compile(rf"^[(\[]\s*({NUM})\s*(?:,|;|\bto\b)\s*({NUM})\s*[)\]]$")
SAME = re.compile(rf"^({NUM})\s*(\*{{0,4}}|\u2020|\+)?\s*([(\[].+[)\]])$")   # "0.52*** (0.04)" in one cell
NROW = re.compile(r"^(observations|obs\.?|n|number of obs(?:ervations|\.)?|sample size|no\. of observations)\.?$", re.I)
DEP = re.compile(r"^(?:dep(?:endent|\.)?\s*var(?:iable|s|\.)?|outcome(?:\s+variable)?)(?![A-Za-z])[\s:.=]*(.*)$", re.I)
CAPTION = re.compile(r"\btable\s+(S?[A-Z]?\d+[A-Za-z]?)\b", re.I)
MAX_CELLS = 200_000


def _cell(s) -> str:
    s = re.sub(r"\s+", " ", str(s or "").translate(MINUS).replace("\u2217", "*").replace("\u00a0", " ")).strip()
    return re.sub(r"(?<=[\d.])\s+(?=\*)", "", s)


def from_grid(grid, table=None, source="", where="") -> list[dict]:
    """grid: rows of texts. The first column names the rows."""
    g = [[_cell(c) for c in r] for r in grid if any(_cell(c) for c in r)]
    if not g or sum(len(r) for r in g) > MAX_CELLS:
        return []
    width = max(len(r) for r in g)
    g = [r + [""] * (width - len(r)) for r in g]
    heads, outcomes, out, ns, label, panel, first = {}, {}, [], {}, "", None, None
    for i, r in enumerate(g):
        lab, cells = r[0], r[1:]
        filled = [c for c in cells if c]
        if filled and all(re.fullmatch(r"\(?\d{1,2}\)", c) for c in filled) and len(set(filled)) == len(filled):
            heads = {j: c.strip("()") for j, c in enumerate(cells) if c}
            continue
        dep = DEP.match(lab)
        if dep and first is None:
            names = [c for c in cells if c and not COEF.match(c)]
            for j, c in enumerate(cells):
                if dep.group(1) and not names:
                    outcomes[j] = dep.group(1).strip()
                elif c:
                    outcomes[j] = c
            continue
        if re.match(r"^panel\s+\w+", lab, re.I) and not any(COEF.match(c) for c in filled):
            panel, ns = re.match(r"^panel\s+(\w+)", lab, re.I).group(1), {}
            continue
        if NROW.match(lab.rstrip(":")):
            for j, c in enumerate(cells):
                v = c.replace(",", "").replace(" ", "")
                if v.isdigit():
                    for x in out:
                        if x["_j"] == j and not x["n"] and x["panel"] == panel:
                            x["n"] = v
            continue
        if lab:
            label = lab
        below = g[i + 1] if i + 1 < len(g) and not g[i + 1][0] else None
        for j, c in enumerate(cells):
            one = SAME.match(c)
            m = COEF.match(one.group(1) + (one.group(2) or "")) if one else COEF.match(c)
            if not m:
                continue
            unc = one.group(3) if one else below[j + 1] if below else ""
            beside = not unc and j + 1 < len(cells) and (SE.match(cells[j + 1]) or CI.match(cells[j + 1]))
            unc = cells[j + 1] if beside else unc
            se, ci = SE.match(unc or ""), CI.match(unc or "")
            if not se and not ci:
                continue
            first = i if first is None else first
            warn = [] if lab else ["row label taken from the line above" if label else "no row label"]
            if not heads:
                warn.append("no column numbers in the header; column counted from the left")
            out.append({"source": source, "where": where, "table": table, "panel": panel, "col": int(heads.get(j, j + 1)), "heads": bool(heads),
                        "label": label[:70], "outcome": outcomes.get(j, ""), "b": m.group(1), "stars": m.group(2) or "", "se": se.group(1) if se else "",
                        "ci_low": ci.group(1) if ci else "", "ci_high": ci.group(2) if ci else "", "n": "", "row": i + 1, "warnings": warn, "_j": j})
    # a header row that is neither numbers nor column numbers names the outcomes only when the table says so
    if out and not outcomes and first:
        out_head = [c for c in g[0][1:] if c]
        if out_head and not all(re.fullmatch(r"\(?\d{1,2}\)", c) for c in out_head):
            for x in out:
                h = g[0][x["_j"] + 1] if x["_j"] + 1 < len(g[0]) else ""
                if h:
                    x["header"] = h[:60]
                    x["warnings"].append(f"the column is headed \u201c{h[:40]}\u201d; say whether that is the outcome")
    for x in out:
        del x["_j"]
        if not x["n"]:
            x["warnings"].append("no sample size found")
    return out


def finish(found: list[dict]) -> list[dict]:
    """Identifiers and descriptions, the same way the PDF reader writes them."""
    seen, out = {}, []
    for s in found:
        t = f"T{s['table']}" if s["table"] else "X"
        i = f"{t}{'p' + s['panel'] if s.get('panel') else ''}c{s['col']}"
        seen[i] = seen.get(i, 0) + 1
        s["id"] = i + (f"r{seen[i]}" if seen[i] > 1 else "")
        s["description"] = (f"Table {s['table']}" if s["table"] else "Unnumbered table") + (f" panel {s['panel']}" if s.get("panel") else "") + \
            f" col {s['col']}" + (f": {s['label']}" if s["label"] else "")
        out.append(s)
    return out


# ------------------------------------------------------------------ HTML
class _Tables(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables, self.stack, self.text, self.skip = [], [], "", 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style"):
            self.skip += 1
        elif tag == "table":
            self.stack.append({"rows": [], "caption": "", "before": self.text[-300:], "cell": None, "in": None})
        elif self.stack:
            t = self.stack[-1]
            if tag == "tr":
                t["rows"].append([])
            elif tag in ("td", "th") and t["rows"]:
                n = lambda k: min(max(int(a.get(k) or 1), 1), 50) if str(a.get(k) or 1).isdigit() else 1
                t["cell"] = {"text": "", "cs": n("colspan"), "rs": n("rowspan")}
                t["rows"][-1].append(t["cell"])
                t["in"] = "cell"
            elif tag == "caption":
                t["in"] = "caption"
            elif tag == "br" and t["in"] == "cell":
                t["cell"]["text"] += " "

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self.skip:
            self.skip -= 1
        elif tag == "table" and self.stack:
            self.tables.append(self.stack.pop())
        elif tag in ("td", "th", "caption") and self.stack:
            self.stack[-1]["in"] = None

    def handle_data(self, d):
        if self.skip:
            return
        if self.stack and self.stack[-1]["in"]:
            t = self.stack[-1]
            if t["in"] == "caption":
                t["caption"] += d
            else:
                t["cell"]["text"] += d
        elif not self.stack:
            self.text = (self.text + " " + d.strip())[-600:] if d.strip() else self.text


def _spread(rows) -> list[list[str]]:
    """Merged cells: the text is repeated across columns, and kept in the first row only when it spans rows."""
    out, hold = [], {}
    for r in rows:
        line, j = [], 0
        cells = iter(r)
        while True:
            if hold.get(j):
                hold[j] -= 1
                line.append("")
                j += 1
                continue
            c = next(cells, None)
            if c is None:
                break
            for _ in range(c["cs"]):
                line.append(c["text"])
                if c["rs"] > 1:
                    hold[j] = c["rs"] - 1
                j += 1
        out.append(line)
    return out


def _number(caption, before=""):
    m = CAPTION.search(caption or "") or (list(CAPTION.finditer(before or "")) or [None])[-1]
    return m.group(1) if m else None


def read_html(text, source=""):
    p = _Tables()
    p.feed(text)
    out = []
    for k, t in enumerate(p.tables, 1):
        out += from_grid(_spread(t["rows"]), _number(t["caption"], t["before"]), source, f"table {k} of the page")
    return finish(out)


# ------------------------------------------------------------------ LaTeX
_ARG = r"\{((?:[^{}]|\{(?:[^{}]|\{[^{}]*\})*\})*)\}"


def _tex(s):
    s = re.sub(r"(?<!\\)%.*", "", s)
    for _ in range(4):
        s = re.sub(r"\\(?:sym|textsuperscript|textit|textbf|emph|text|mathrm|mathbf|underline|num|small|footnotesize|makecell|shortstack)\s*(?:\[[^\]]*\])?" + _ARG, r"\1", s)
    s = re.sub(r"\^\s*\{([^{}]*)\}", r"\1", s).replace("^", "")
    s = s.replace("\\ast", "*").replace("\\dagger", "\u2020").replace("\\times", " x ").replace("\\%", "%").replace("\\_", "_").replace("\\&", "&").replace("\\$", "")
    s = re.sub(r"\\[a-zA-Z]+\*?(?:\[[^\]]*\])?", " ", s)
    return re.sub(r"^\s*-\s+(?=[\d.])", "-", re.sub(r"[{}~]", " ", s.replace("$", ""))).strip()


def read_latex(text, source=""):
    out, n = [], 0
    for m in re.finditer(r"\\begin\{(tabular[x*]?|longtable|tabulary)\}(.*?)\\end\{\1\}", text, re.S):
        start = max(text.rfind("\\begin{table", 0, m.start()), 0)
        stop = text.find("\\end{table", m.end())
        env = text[start:m.start()] + (text[m.end():stop] if stop > 0 else "")
        cap = re.search(r"\\caption\s*(?:\[[^\]]*\])?" + _ARG, env) or re.search(r"\\caption\s*" + _ARG, m.group(2))
        n += bool(cap)
        body = re.sub(r"\\caption\s*(?:\[[^\]]*\])?" + _ARG, "", m.group(2))
        body = re.sub(r"(?<!\\)%.*", "", body)
        body = re.sub(r"\\(?:hline|toprule|midrule|bottomrule|endhead|endfoot|endfirsthead|endlastfoot)\b|\\(?:cline|cmidrule)(?:\([^)]*\))?" + _ARG, "", body)
        rows = []
        for k, line in enumerate(re.split(r"\\\\(?:\[[^\]]*\])?", body)):
            if k == 0:  # the column specification stands before the first row
                line = re.sub(r"^\s*(?:" + _ARG + r"|\[[^\]]*\])(?:\s*" + _ARG + ")?", "", line, count=1)
            row = []
            for c in re.split(r"(?<!\\)&", line):
                mc = re.search(r"\\multicolumn\s*\{(\d+)\}\s*" + _ARG + r"\s*" + _ARG, c)
                row += [_tex(mc.group(3))] * min(int(mc.group(1)), 50) if mc else [_tex(c)]
            rows.append(row)
        number = _number(_tex(cap.group(1))) if cap else None
        found = from_grid(rows, number or (str(n) if cap else None), source, f"line {text.count(chr(10), 0, m.start()) + 1}")
        for x in found:
            if cap and not number:
                x["warnings"].append("table number counted from the order of captions")
        out += found
    return finish(out)


# ------------------------------------------------------------------ Word, Markdown, CSV
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MAX_XML = 60_000_000


def read_docx(data: bytes, source=""):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        info = z.getinfo("word/document.xml")
        if info.file_size > MAX_XML:
            raise ValueError("This Word file is too large to read here.")
        xml = z.read(info)
    if b"<!DOCTYPE" in xml[:2000] or b"<!ENTITY" in xml:   # Word never writes these; they are how an XML bomb is made
        raise ValueError("This Word file contains declarations that are not read.")
    body, out, before, k = ET.fromstring(xml).find(_W + "body"), [], "", 0
    text = lambda e: "".join(t.text or "" for t in e.iter(_W + "t"))
    for e in body if body is not None else []:
        if e.tag == _W + "p":
            before = text(e) or before
        elif e.tag == _W + "tbl":
            k += 1
            rows = []
            for tr in e.iter(_W + "tr"):
                row = []
                for tc in tr.findall(_W + "tc"):
                    span = tc.find(f"{_W}tcPr/{_W}gridSpan")
                    row += [text(tc)] * (min(int(span.get(_W + "val")), 50) if span is not None else 1)
                rows.append(row)
            out += from_grid(rows, _number(before), source, f"table {k} of the document")
    return finish(out)


def read_markdown(text, source=""):
    out, block, before = [], [], ""
    for i, line in enumerate([*text.splitlines(), ""], 1):
        if line.strip().startswith("|"):
            if not re.fullmatch(r"[\s|:\-]+", line):
                block.append([c.replace("\\*", "*") for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))])
        else:
            if block:
                out += from_grid(block, _number(before), source, f"table that ends at line {i - 1}")
                block = []
            before = line if line.strip() else before
    return finish(out)


def read_csv(text, source=""):
    try:
        rows = list(csv.reader(io.StringIO(text)))
    except csv.Error:
        return []
    return finish(from_grid(rows, _number(source.replace("_", " ")), source, "the file"))


def read(name: str, data: bytes) -> list[dict]:
    ext = name.rsplit(".", 1)[-1].lower()
    if ext == "docx":
        return read_docx(data, name)
    text = data.decode("utf-8", "replace")
    return {"html": read_html, "htm": read_html, "tex": read_latex, "md": read_markdown, "csv": read_csv}[ext](text, name) if ext in ("html", "htm", "tex", "md", "csv") else []
