"""Score ReplicAudit on real papers (see README.md). Prints "pending" until the set holds the target number of packages."""
import json
import sys
from collections import Counter
from pathlib import Path

from replicaudit.studio import STATUS

REPRODUCED = {"original", "independent"}
FIELDS = ("id", "source", "licence", "sha256", "split", "languages", "methods", "readers", "claims")


def wilson(k: int, n: int) -> tuple[float, float]:
    if not n:
        return 0.0, 1.0
    z, p = 1.959963984540054, k / n
    mid, half = (p + z * z / (2 * n)) / (1 + z * z / n), z * ((p * (1 - p) + z * z / (4 * n)) / n) ** 0.5 / (1 + z * z / n)
    return max(0.0, mid - half), min(1.0, mid + half)


def problems(data: dict) -> list[str]:
    out, seen = [], set()
    for p in data["packages"]:
        name = p.get("id", "?")
        out += [f"{name}: {f} is missing" for f in FIELDS if not p.get(f)]
        if name in seen:
            out.append(f"{name}: listed twice")
        seen.add(name)
        if len(set(p.get("readers", []))) < 2:
            out.append(f"{name}: a reference needs two readers")
        if p.get("split") not in ("development", "held_out"):
            out.append(f"{name}: split must be development or held_out")
        out += [f"{name}/{c.get('id')}: unknown status {c.get(k)!r}" for c in p.get("claims", []) for k in ("reference", "result")
                if c.get(k) not in STATUS and not (k == "result" and c.get(k) is None)]
    return out


def score(data: dict) -> dict:
    """Rates over every claim. One that was not run counts as not agreeing, so hard packages cannot raise the score by failing."""
    claims = [c for p in data["packages"] for c in p["claims"]]
    no, yes = [c for c in claims if c["reference"] not in REPRODUCED], [c for c in claims if c["reference"] in REPRODUCED]
    rate = lambda k, n: {"count": k, "of": n, "interval": wilson(k, n)}
    return {"packages": len(data["packages"]), "target": data["target"], "pending": len(data["packages"]) < data["target"] or any(c["result"] is None for c in claims),
            "false_reproduction": rate(sum(c["result"] in REPRODUCED for c in no), len(no)), "missed_reproduction": rate(sum(c["result"] not in REPRODUCED for c in yes), len(yes)),
            "status_agrees": rate(sum(c["result"] == c["reference"] for c in claims), len(claims)), "results": dict(Counter(str(c["result"]) for c in claims))}


def main() -> int:
    data = json.loads((Path(__file__).parent / "packages.json").read_text())
    bad = problems(data)
    for b in bad:
        print("PROBLEM", b)
    s = score(data)
    if s["pending"]:
        print(f"Validation on real papers is pending: {s['packages']} of {s['target']} packages. No accuracy may be quoted.")
    if s["packages"]:
        for k in ("false_reproduction", "missed_reproduction", "status_agrees"):
            r = s[k]
            print(f"{k.replace('_', ' ')}: {r['count']} of {r['of']} ({r['interval'][0]:.1%} to {r['interval'][1]:.1%})")
    return bool(bad)


if __name__ == "__main__":
    sys.exit(main())
