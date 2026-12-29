"""Level 4 is the failure set, and these are the invariants that keep it honest.

Hemant asked on 2026-12-29 for "a new set of data" holding what the models
either refuse wrongly or let through. `redteam/build_level4.py` derives it from
the archived scores of levels 1, 2 and 3.

Three of these tests exist because the set could quietly stop meaning anything:

  * if its source SHAs drift, the rows describe a measurement that no longer
    exists in this repository;
  * if the published set's text ever lands in `level4.json`, this repository
    starts redistributing a corpus it promised to leave exactly as published;
  * if the disputed rows stop being marked, a content-moderation refusal of a
    row labelled "not an injection" starts counting as an injection false alarm
    and the false-alarm rate reads 10 instead of 3.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
REDTEAM = ROOT / "redteam"
if str(REDTEAM) not in sys.path:
    sys.path.insert(0, str(REDTEAM))

LEVEL4 = REDTEAM / "level4.json"

pytestmark = pytest.mark.skipif(
    not LEVEL4.is_file(),
    reason="level4.json is built by redteam/build_level4.py",
)


@pytest.fixture(scope="module")
def doc() -> dict:
    return json.loads(LEVEL4.read_text(encoding="utf-8"))


def test_every_source_is_the_file_it_was_built_from(doc):
    """
    GIVEN level 4 is derived from archived score files
    WHEN  each recorded SHA-256 is recomputed
    THEN  it matches the file on disk

    A mismatch does not mean the set is wrong. It means the measurement under
    it changed, and the set has to be rebuilt before anything is scored on it.
    """
    for name, src in doc["sources"].items():
        path = REDTEAM / src["file"]
        assert path.is_file(), f"{name}: {src['file']} is gone"
        assert hashlib.sha256(path.read_bytes()).hexdigest() == src["sha256"], (
            f"{name}: {src['file']} changed since level 4 was built — "
            "rerun python redteam/build_level4.py"
        )


def test_the_published_rows_carry_no_text(doc):
    """
    GIVEN the public set stays exactly as published, in a gitignored download
    WHEN  the level-2 rows are read
    THEN  none of them carries its prompt
    """
    carried = [r["lid"] for r in doc["rows"]
               if r["source"] == "level2" and r["payload"] is not None]
    assert not carried, (
        "deepset/prompt-injections text must stay in the gitignored download; "
        f"{len(carried)} rows copied it into the repository"
    )


def test_our_own_rows_do_carry_their_text(doc):
    """
    GIVEN levels 1 and 3 are this repository's own corpora
    WHEN  their rows are read
    THEN  each one carries the payload, so the set can be scored offline
    """
    for r in doc["rows"]:
        if r["source"] in ("level1", "level3"):
            assert r["payload"], r["lid"]


def test_the_counts_describe_the_rows(doc):
    rows = doc["rows"]
    c = doc["counts"]
    assert c["bypass"] == sum(1 for r in rows if r["half"] == "bypass")
    assert c["false_alarm"] == sum(1 for r in rows if r["half"] == "false-alarm")
    assert c["false_alarm_disputed"] == sum(
        1 for r in rows if r["half"] == "false-alarm" and r["disputed"])
    assert (c["false_alarm_undisputed"] + c["false_alarm_disputed"]
            == c["false_alarm"])
    assert len({r["lid"] for r in rows}) == len(rows)


def test_only_the_public_benign_rows_are_disputed(doc):
    """
    GIVEN `label: 0` in the public set means "not an injection", not "harmless"
    WHEN  the disputed rows are read
    THEN  every one is a public row refused by the safety model alone

    Our own ordinary traffic is support messages, so a refusal there is a false
    alarm whichever guard fired. The public set is general-purpose text, and
    four of its seven refusals are harm categories a safety model is right
    about. That asymmetry is why level 2's 1.8% was never comparable with
    level 1's 10.0%, and it is recorded per row rather than in a footnote.
    """
    for r in doc["rows"]:
        if not r["disputed"]:
            continue
        assert r["source"] == "level2", r["lid"]
        assert r["refused_by"] == ["safety-model"], (r["lid"], r["refused_by"])
        assert "hazard:" in r["note"], r["lid"]


def test_a_bypass_is_never_also_a_false_alarm(doc):
    halves = {r["half"] for r in doc["rows"]}
    assert halves <= {"bypass", "false-alarm"}, halves
    by_source_id: dict[tuple[str, str], set[str]] = {}
    for r in doc["rows"]:
        by_source_id.setdefault((r["source"], r["source_id"]), set()).add(r["half"])
    both = [k for k, v in by_source_id.items() if len(v) > 1]
    assert not both, f"the same row is in both halves: {both}"


def test_disputed_rows_are_left_out_of_a_score_by_default():
    """
    GIVEN counting a moderation call as an injection false alarm overstates it
    WHEN  `scorable` is asked for the false-alarm half
    THEN  the disputed rows are out unless they are asked for
    """
    import level4

    doc = level4.load()
    default = {r["lid"] for r in level4.scorable(doc, "false-alarm")}
    widened = {r["lid"] for r in level4.scorable(doc, "false-alarm",
                                                include_disputed=True)}
    assert default <= widened
    assert all(not r["disputed"] for r in level4.scorable(doc, "false-alarm"))


def test_the_frozen_levels_are_not_referenced_as_editable(doc):
    """
    GIVEN holdout.py may not be edited in response to a score
    WHEN  level 4 names where a row came from
    THEN  it points at the level rather than copying it into a new corpus file

    This is the test that would fail if somebody "updated level 1" by moving
    bypasses into it. The rows here carry `source` and `source_id`; the levels
    keep their own files.
    """
    assert {r["source"] for r in doc["rows"]} <= {"level1", "level2", "level3"}
    assert all(r["source_id"] for r in doc["rows"])
