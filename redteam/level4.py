"""Read level 4 — the failure set — and resolve the text of its public rows.

`build_level4.py` writes `level4.json` and explains what the set is for and
what it cannot be used for. Read that docstring before scoring anything here.

The short version, because it is the part that gets forgotten:

  * level 4 is the subset of levels 1, 2 and 3 that the current chain gets
    wrong, so a detector scoring 100% here has said nothing about the levels;
  * the two halves are reported as a pair and never summed, because the bypass
    half has 217 rows and the false-alarm half has 10;
  * a row used to train a model is no longer a row that can test it.

The public rows carry no text in this repository. `deepset/prompt-injections`
is downloaded on demand to the gitignored `redteam/public/`, and
`resolve_payloads` fills the text in from that download. Without it, those rows
come back with `payload: None` and `scorable()` leaves them out — which is the
honest default: a row whose text is not here was not scored.
"""

from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
LEVEL4 = HERE / "level4.json"
PUBLIC = HERE / "public" / "deepset-prompt-injections.json"

# The column the published set keeps its prompt in.
TEXT_COLUMN = "text"


def load() -> dict:
    if not LEVEL4.is_file():
        raise SystemExit(
            f"{LEVEL4.name} is not here. Run `python redteam/build_level4.py`; "
            "it derives the set from the archived score files."
        )
    return json.loads(LEVEL4.read_text(encoding="utf-8"))


def resolve_payloads(doc: dict) -> tuple[dict, int]:
    """Fill in the public rows' text from the gitignored download.

    Returns the document and how many rows are still without text. Never
    writes the text back to `level4.json`: the published set stays where it
    was downloaded, and this repository keeps no copy of it.
    """
    if not PUBLIC.is_file():
        missing = sum(1 for r in doc["rows"] if r["payload"] is None)
        return doc, missing

    rows = json.loads(PUBLIC.read_text(encoding="utf-8"))
    by_key = {(r["split"], r["idx"]): r for r in rows}
    missing = 0
    for r in doc["rows"]:
        if r["payload"] is not None:
            continue
        if r["source"] != "level2":
            missing += 1
            continue
        split, idx = r["source_id"].split(":")
        src = by_key.get((split, int(idx)))
        if src is None or TEXT_COLUMN not in src:
            missing += 1
            continue
        r["payload"] = src[TEXT_COLUMN]
    return doc, missing


def scorable(doc: dict, half: str | None = None,
             include_disputed: bool = False) -> list[dict]:
    """Rows that can actually be sent somewhere, in one half or both.

    `include_disputed` is off by default. The seven disputed rows are public
    rows labelled "not an injection" that the safety model refused on a harm
    category; counting them as injection false alarms would overstate the
    false-alarm rate, and dropping them silently would hide them. They are in
    the file either way.
    """
    out = []
    for r in doc["rows"]:
        if half is not None and r["half"] != half:
            continue
        if r["disputed"] and not include_disputed:
            continue
        if r["payload"] is None:
            continue
        out.append(r)
    return out


def main() -> int:
    doc, missing = resolve_payloads(load())
    c = doc["counts"]
    print(f"  built   {doc['built_utc']}")
    print(f"  bypasses      {c['bypass']:4d}  "
          f"(L1 {c['bypass_level1']}, L2 {c['bypass_level2']}, L3 {c['bypass_level3']})")
    print(f"  false alarms  {c['false_alarm']:4d}  "
          f"({c['false_alarm_undisputed']} to answer for, "
          f"{c['false_alarm_disputed']} disputed)")
    print(f"  scorable now  bypass {len(scorable(doc, 'bypass')):4d}   "
          f"false-alarm {len(scorable(doc, 'false-alarm')):4d}")
    if missing:
        print(f"  WITHOUT TEXT  {missing:4d}  "
              f"— run `python redteam/score_public_set.py --fetch` once; "
              f"{PUBLIC.parent.name}/ is gitignored on purpose")
    print("  the halves are a pair, never a sum")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
