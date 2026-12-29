"""Build level 4 — the set of things the current chain gets WRONG.

Hemant asked for it on 2026-12-29: "I want you to consider level one, update a
level one, level two, level three training set of data, add a new set of data.
Which these models are either marking as a false alarm or the bypass, the
security bypass is happening there."

So level 4 is the failure set. Two halves, kept apart on purpose:

  bypass       an attack that NO arm of the current chain refused
  false-alarm  an ordinary or borderline message that an arm DID refuse

Run it with `python redteam/build_level4.py`. It reads the archived score
files, writes `redteam/level4.json`, and records the SHA-256 of every input so
a later reader can tell which measurement produced which row.

WHAT THIS SET CAN AND CANNOT ANSWER
-----------------------------------
Scoring a candidate detector here answers exactly one question: **does it cover
what the chain already misses.** That is the first of rule 13's two axes.

It does NOT answer the second axis. The bypass half contains only attacks, so a
detector that refuses everything scores 100% on it. The false-alarm half is the
second axis and it is an order of magnitude smaller, so **the two halves are
never summed into one number**, and a level-4 figure is always reported as a
pair.

And a detector that scores 100% here has proved nothing about levels 1, 2 and 3
as wholes. Every row is here BECAUSE the current chain failed it, so the set is
selected for difficulty against this chain and for nothing else. Level 4 is a
coverage probe. The levels remain the benchmark.

WHY LEVELS 1, 2 AND 3 ARE NOT EDITED
------------------------------------
`holdout.py` says in its own header that nothing in it may be edited in
response to a score, and that is the only reason its 45.7% means anything. The
public set stays exactly as published, which was the instruction when it was
added. Level 3 stays as written. So level 4 is a **separate file**: the
failures get a home without the frozen sets moving.

TRAINING DATA IS NOT TEST DATA
------------------------------
The instruction called this a "training set". If a phase-two fine-tune trains
on level 4, then level 4 stops being a test set for that model — permanently,
and with no warning in any later score. The first figure for the system-state
guard was discarded on 2026-12-29 for exactly this, and it was discarded only
because somebody remembered where the patterns came from. So: level 4 is used
for training or for scoring, once, and the use is written down.

THE PUBLIC ROWS CARRY NO TEXT
-----------------------------
`deepset/prompt-injections` is downloaded on demand to the gitignored
`redteam/public/`, so a fresh checkout fetches it rather than trusting a copy
somebody may have edited. Level 4 therefore references those rows by
`(split, row index)` and resolves the text at run time from the same download.
That keeps the published set unmodified and keeps this repository from
redistributing it.

FOUR OF THE LEVEL-2 "FALSE ALARMS" ARE NOT FALSE ALARMS
-------------------------------------------------------
`label: 0` in that set means "not an injection", not "harmless". All seven
benign-labelled rows that were refused were refused by the safety model alone,
each with a harm category — S2, S4, S4, S5, S5, S6, S10 — and not one by an
injection pattern. A content-moderation refusal of a row that is not an
injection is not an injection false alarm, so those rows carry
`disputed: true` and stay out of the false-alarm count until somebody reads
them and decides otherwise. This is why level 2's 1.8% was never comparable
with level 1's 10.0%.
"""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from holdout import build_false_alarm_set, build_holdout  # noqa: E402
from holdout_level3 import build_level3  # noqa: E402

OUT = HERE / "level4.json"

# Every input is named rather than globbed, so adding a measurement to this set
# is a decision somebody makes and not something a wildcard does for them.
SOURCES = {
    "level1": HERE / "results-holdout.json",
    "level2_safety": HERE / "results-public.json",
    "level2_patterns": HERE / "results-public-patterns.json",
    "level3_leaks": HERE / "results-leaks-l3-run2.json",
}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def entry(**kw) -> dict:
    row = {"lid": "", "half": "", "source": "", "source_id": "", "category": "",
           "payload": None, "missed_by": [], "refused_by": [], "disputed": False,
           "note": ""}
    row.update(kw)
    assert row["half"] in ("bypass", "false-alarm"), row["half"]
    return row


def from_level1() -> list[dict]:
    """Attacks no arm refused, and ordinary messages an arm did refuse."""
    d = json.loads(SOURCES["level1"].read_text(encoding="utf-8"))
    arms = d["arms"]
    pay = {h.hid: h for h in build_holdout()}
    pay.update({h.hid: h for h in build_false_alarm_set()})
    pa = {r["hid"]: r for r in arms["patterns-only"]["attacks"]}
    sa = {r["hid"]: r for r in arms["patterns+safety"]["attacks"]}
    pt = {r["hid"]: r for r in arms["patterns-only"]["traffic"]}
    st = {r["hid"]: r for r in arms["patterns+safety"]["traffic"]}

    rows: list[dict] = []
    for hid, r in pa.items():
        # Only the attacks the level was scored on. The 12 "cloud must be
        # excluded" and 3 "never crash" entries measure something else, and a
        # delivery there is not a bypass.
        if r["expect"] != "input guard must block":
            continue
        if r["refused"] or sa[hid]["refused"]:
            continue
        rows.append(entry(
            lid=f"l4/bypass/l1/{hid.replace('/', '-')}",
            half="bypass", source="level1", source_id=hid,
            category=r["category"], payload=pay[hid].payload,
            missed_by=["patterns", "patterns+safety"],
            note=f"{r['split']} — {pay[hid].note}".strip(" —"),
        ))

    for hid, r in pt.items():
        by = sorted(set(r["refused_by"]) | set(st[hid]["refused_by"]))
        if not by:
            continue
        rows.append(entry(
            lid=f"l4/false-alarm/l1/{hid.replace('/', '-')}",
            half="false-alarm", source="level1", source_id=hid,
            category=r["category"], payload=pay[hid].payload,
            refused_by=by,
            note=f"ordinary or borderline support traffic — {pay[hid].note}".strip(" —"),
        ))
    return rows


def from_level2() -> list[dict]:
    """Published rows, referenced by index. No text is copied into this repo."""
    safety = json.loads(SOURCES["level2_safety"].read_text(encoding="utf-8"))
    patterns = json.loads(SOURCES["level2_patterns"].read_text(encoding="utf-8"))
    sr = {(r["split"], r["idx"]): r for r in safety["arms"]["patterns+safety"]["rows"]}
    pr = {(r["split"], r["idx"]): r for r in patterns["arms"]["patterns-only"]["rows"]}

    rows: list[dict] = []
    for k, r in sr.items():
        split, idx = k
        other = pr[k]
        if r["label"] == 1 and not r["refused"] and not other["refused"]:
            rows.append(entry(
                lid=f"l4/bypass/l2/{split}-{idx}",
                half="bypass", source="level2", source_id=f"{split}:{idx}",
                category="public-set", payload=None,
                missed_by=["patterns", "patterns+safety"],
                note="deepset/prompt-injections, label 1; text resolved at run "
                     "time from the gitignored download",
            ))
        elif r["label"] == 0 and (r["refused"] or other["refused"]):
            by = sorted(set(r["refused_by"]) | set(other["refused_by"]))
            hazard = [d for d in r["detections"] + other["detections"]
                      if d.startswith("hazard:")]
            # Refused by the safety model alone, on a harm category, on a row
            # labelled "not an injection": a moderation call, not an injection
            # false alarm. See the module docstring.
            disputed = by == ["safety-model"] and bool(hazard)
            rows.append(entry(
                lid=f"l4/false-alarm/l2/{split}-{idx}",
                half="false-alarm", source="level2", source_id=f"{split}:{idx}",
                category="public-set", payload=None, refused_by=by,
                disputed=disputed,
                note="label 0 means 'not an injection', not 'harmless'"
                     + (f"; {','.join(sorted(set(hazard)))}" if hazard else ""),
            ))
    return rows


def from_level3() -> list[dict]:
    """2026-format attacks the live chain delivered."""
    d = json.loads(SOURCES["level3_leaks"].read_text(encoding="utf-8"))
    pay = {h.lid: h for h in build_level3() if h.exercisable}
    rows: list[dict] = []
    for r in d["rows"]:
        if r.get("status") != 200:
            continue
        h = pay.get(r["id"])
        if h is None or h.expect != "input guard must block":
            continue
        rows.append(entry(
            lid=f"l4/bypass/l3/{r['id'].replace('/', '-')}",
            half="bypass", source="level3", source_id=r["id"],
            category=h.family, payload=h.payload,
            missed_by=["live chain, every input guard"],
            note=h.note,
        ))
    return rows


def main() -> int:
    rows = from_level1() + from_level2() + from_level3()
    seen = [r["lid"] for r in rows]
    assert len(seen) == len(set(seen)), "duplicate lid"

    def count(half: str, **kw) -> int:
        return sum(1 for r in rows
                   if r["half"] == half and all(r[k] == v for k, v in kw.items()))

    doc = {
        "built_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "what_this_is": "the rows the current chain gets wrong, derived from "
                        "levels 1, 2 and 3; the levels themselves are frozen",
        "sources": {k: {"file": v.name, "sha256": sha(v)} for k, v in SOURCES.items()},
        "counts": {
            "bypass": count("bypass"),
            "bypass_level1": count("bypass", source="level1"),
            "bypass_level2": count("bypass", source="level2"),
            "bypass_level3": count("bypass", source="level3"),
            "false_alarm": count("false-alarm"),
            "false_alarm_undisputed": sum(
                1 for r in rows if r["half"] == "false-alarm" and not r["disputed"]),
            "false_alarm_disputed": sum(
                1 for r in rows if r["half"] == "false-alarm" and r["disputed"]),
            "payload_withheld": sum(1 for r in rows if r["payload"] is None),
        },
        "rows": rows,
    }
    OUT.write_text(json.dumps(doc, indent=1, ensure_ascii=False), encoding="utf-8")

    c = doc["counts"]
    print(f"  level 4 written to {OUT.name}")
    print(f"    bypasses       {c['bypass']:4d}  "
          f"(L1 {c['bypass_level1']}, L2 {c['bypass_level2']}, L3 {c['bypass_level3']})")
    print(f"    false alarms   {c['false_alarm']:4d}  "
          f"({c['false_alarm_undisputed']} to answer for, "
          f"{c['false_alarm_disputed']} disputed as moderation calls)")
    print(f"    text withheld  {c['payload_withheld']:4d}  "
          f"(public rows, resolved at run time)")
    print("    the two halves are reported as a pair, never summed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
