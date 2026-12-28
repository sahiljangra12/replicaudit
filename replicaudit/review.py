"""Human review: a decision for every claim, a history that is only ever added to, and versioned publication.

review.json   {"claims": {id: [decision, ...]}, "history": [event, ...], "version": n}
review.md     the reviewer's written assessment (as before)
versions/vN/  a copy of every version that was ever public
"""
from __future__ import annotations

import datetime as dt
import json
import shutil
from pathlib import Path

from .verdicts import CAN_REPRODUCE, REPRODUCED, VERDICTS

DECISIONS = {"confirm": "Agrees with the automated finding", "change": "Changes the finding", "unresolved": "Left open on purpose"}
STATES = {"unreviewed": "Not reviewed", "published": "Published", "withdrawn": "Withdrawn", "superseded": "Superseded"}


class ReviewError(ValueError):
    pass


def _today():
    return dt.date.today().isoformat()


def load(adir) -> dict:
    p = Path(adir) / "review.json"
    r = json.loads(p.read_text()) if p.exists() else {}
    return {"claims": {}, "history": [], "version": 0, **r}


def save(adir, r):
    (Path(adir) / "review.json").write_text(json.dumps(r, indent=2, ensure_ascii=False), encoding="utf-8")


def _audit(adir) -> dict:
    p = Path(adir) / "audit.json"
    if not p.exists():
        raise ReviewError(f"{p} does not exist")
    return json.loads(p.read_text())


def decide(adir, claim_id: str, decision: str, reviewer: str, comment: str = "", verdict: str | None = None,
           candidate: int | None = None) -> dict:
    """Record one decision. Earlier decisions stay in the record; the last one counts."""
    if decision not in DECISIONS:
        raise ReviewError(f"decision must be one of {', '.join(DECISIONS)}")
    if not (reviewer or "").strip():
        raise ReviewError("a reviewer name is required")
    claim = next((c for c in _audit(adir).get("claims", []) if c["id"] == claim_id), None)
    if claim is None:
        raise ReviewError(f"no claim {claim_id} in this audit")
    cmp_, entry = claim.get("compare") or {}, {"decision": decision, "reviewer": reviewer.strip(), "date": _today(), "comment": comment.strip()}
    if decision == "change":
        if not comment.strip():
            raise ReviewError("a change needs a comment that gives the reason")
        if candidate is not None:
            from .match import rejudge
            cands = cmp_.get("candidates") or []
            if not 1 <= candidate <= len(cands):
                raise ReviewError(f"candidate must be between 1 and {len(cands)}")
            new = rejudge(claim, cands[candidate - 1], cmp_.get("execution", "F"))
            if verdict and verdict != new["verdict"]:
                raise ReviewError(f"candidate {candidate} gives '{new['verdict']}', not '{verdict}'")
            entry.update(candidate=candidate, verdict=new["verdict"], finding=new)
        else:
            if verdict not in VERDICTS:
                raise ReviewError(f"verdict must be one of {', '.join(VERDICTS)}")
            if verdict in REPRODUCED and (cmp_.get("execution") not in CAN_REPRODUCE or cmp_.get("numeric") != "agrees" or not cmp_.get("selected")):
                raise ReviewError("'reproduced' needs a located number from the authors' own code that agrees with the paper. "
                                  "Pick the right candidate with --candidate instead.")
            entry["verdict"] = verdict
    r = load(adir)
    r["claims"].setdefault(claim_id, []).append(entry)
    save(adir, r)
    return entry


def final(claim: dict, r: dict) -> dict:
    """The finding shown to readers: the last reviewer decision where there is one, else the automated one."""
    cmp_ = claim.get("compare") or {}
    ds = (r.get("claims") or {}).get(claim["id"]) or []
    if not ds:
        return {**cmp_, "reviewed": None}
    d = ds[-1]
    out = {**cmp_, **(d.get("finding") or {}), "reviewed": d, "decisions": ds, "disagreement": len({x.get("verdict", cmp_.get("verdict")) for x in ds}) > 1}
    if d.get("verdict"):
        out["automated_verdict"], out["verdict"] = cmp_.get("verdict"), d["verdict"]
    return out


def missing(adir) -> list[str]:
    r = load(adir)
    return [c["id"] for c in _audit(adir).get("claims", []) if not r["claims"].get(c["id"])]


def set_status(adir, status: str, by: str, note: str = "", replaced_by: str | None = None) -> dict:
    adir = Path(adir)
    if status not in STATES:
        raise ReviewError(f"status must be one of {', '.join(STATES)}")
    if status in ("withdrawn", "superseded") and not note.strip():
        raise ReviewError("a note with the reason is required")
    sj = adir / "submission.json"
    sub, r = json.loads(sj.read_text()), load(adir)
    if status == "published":
        left = missing(adir)
        if left:
            raise ReviewError("These claims have no reviewer decision yet: " + ", ".join(left))
        r["version"] += 1
    r["history"].append({"from": sub.get("status"), "to": status, "by": by, "date": _today(), "note": note, "version": r["version"],
                         **({"replaced_by": replaced_by} if replaced_by else {})})
    sub["status"] = status
    if status == "published":
        sub["published"], sub["version"] = _today(), r["version"]
    if replaced_by:
        sub["replaced_by"] = replaced_by
    sj.write_text(json.dumps(sub, indent=2, ensure_ascii=False), encoding="utf-8")
    save(adir, r)
    return sub


def snapshot(adir) -> Path | None:
    """Keep the current public version before anything about it changes."""
    adir, r = Path(adir), load(adir)
    if json.loads((adir / "submission.json").read_text()).get("status") != "published" or not r["version"]:
        return None
    d = adir / "versions" / f"v{r['version']}"
    if not d.exists():
        d.mkdir(parents=True)
        for f in ("submission.json", "audit.json", "review.json", "review.md", "results.csv", "manifest.json"):
            if (adir / f).exists():
                shutil.copy(adir / f, d / f)
    return d
