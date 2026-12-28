"""Figures for the PDF report (matplotlib) — the website draws the same charts as SVG (site.py)."""
from __future__ import annotations

from pathlib import Path

JHU = "#002D72"
GREEN, AMBER, RED, GRAY = "#1d8a3a", "#b25000", "#d70015", "#6e6e73"
TCOL = {"good": GREEN, "mixed": AMBER, "bad": RED, "none": GRAY}


def comparison_rows(rs):
    """Deviation from the paper and the ratio of the standard errors, both in units of the paper's standard error."""
    out = []
    for r in rs:
        try:
            se = float(str(r["se"]).replace(",", "")) if r["se"] else None
        except ValueError:
            se = None
        g = r["got"].get("se")
        out.append({"id": r["id"], "dev": r["diff_in_se"], "ratio": g / se if g and se else None, "tone": r["tone"]})
    return out


def _style(ax):
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.tick_params(labelsize=8)


def fig_comparison(rs, path: Path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    rows = comparison_rows(rs)
    lim = min(8.0, 1.12 * max([1.96] + [abs(r["dev"]) + 1.96 * (r["ratio"] or 0) for r in rows if r["dev"] is not None]))
    fig, ax = plt.subplots(figsize=(6.2, 0.32 * len(rows) + 1.1))
    ax.axvline(0, color="#444", lw=0.6)
    for i, r in enumerate(rows):
        y, col = len(rows) - 1 - i, TCOL[r["tone"]]
        if r["dev"] is None:
            ax.text(-lim * 0.97, y, "no located value", va="center", fontsize=7.5, color=GRAY, style="italic")
            continue
        ax.plot([-1.96, 1.96], [y, y], color="#d5d7dc", lw=7, solid_capstyle="butt")
        if r["ratio"]:
            ax.plot([r["dev"] - 1.96 * r["ratio"], r["dev"] + 1.96 * r["ratio"]], [y, y], color=col, lw=1.6)
        ax.plot([r["dev"]], [y], "o", ms=5, color=col)
    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels([r["id"] for r in reversed(rows)], fontsize=7.5, family="monospace")
    ax.set_xlim(-lim, lim)
    ax.set_ylim(-0.7, len(rows) - 0.3)
    ax.set_xlabel("Computed minus paper, in the paper's standard errors", fontsize=8)
    _style(ax)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def fig_robustness(base, variants, path: Path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    ok = [v for v in variants if v.get("b") is not None and v.get("se")]
    rows = [("Starting specification", base["b"], base["se"])] + [(v["name"], v["b"], v["se"]) for v in ok]
    fig, ax = plt.subplots(figsize=(6.2, 0.34 * len(rows) + 1.0))
    ax.axvline(0, color="#444", lw=0.6, ls=(0, (3, 3)))
    for i, (name, b, s) in enumerate(rows):
        y = len(rows) - 1 - i
        sig = (b > 0) == (base["b"] > 0)
        col = "#1d1d1f" if i == 0 else (JHU if sig else RED)
        ax.plot([b - 1.96 * s, b + 1.96 * s], [y, y], color=col, lw=1.6, solid_capstyle="round")
        ax.plot([b], [y], "o", color=col, ms=5)
    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels([r[0][:46] for r in reversed(rows)], fontsize=7.5)
    ax.set_xlabel("Estimate, plus and minus 1.96 standard errors", fontsize=8)
    _style(ax)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)
