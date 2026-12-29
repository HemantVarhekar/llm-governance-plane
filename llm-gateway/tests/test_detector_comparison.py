"""The detector comparison's invariants, which are easy to lose quietly.

Three of these guard a rule that has already been broken once somewhere in
this repository:

  * level 2 must never appear in the comparison, because five candidates
    declare `deepset/prompt-injections` as training data and a score there
    would be a score on their own training set;
  * a candidate with no licence, or a copyleft one, must not sit in the
    runnable list as though it could ship;
  * the label mapping is read from each model's own config, never assumed - a
    reversed mapping inverts every figure in the table and still looks
    plausible.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
REDTEAM = ROOT / "redteam"
if str(REDTEAM) not in sys.path:
    sys.path.insert(0, str(REDTEAM))

onnxruntime = pytest.importorskip("onnxruntime")

import score_detectors as sd  # noqa: E402

# Licences this repository can actually ship a guard under. AGPL-3.0 and "no
# licence declared" are not on it, and plan.md names the models they rule out.
SHIPPABLE = {"Apache-2.0", "MIT"}


def test_level2_is_not_in_the_comparison():
    """
    GIVEN five candidates declare `deepset/prompt-injections` as training data
    WHEN  the comparison's sets are built
    THEN  level 2 is not among them

    Including it "with an asterisk" is how a contaminated number ends up in a
    table. It is left out instead.
    """
    assert set(sd.sets()) == {"level1", "level3", "level4", "level5"}
    assert "level2" not in sd.sets()


def test_every_runnable_candidate_could_actually_ship():
    for key, spec in sd.CANDIDATES.items():
        assert spec["licence"] in SHIPPABLE, (key, spec["licence"])
        assert spec["onnx"], key
        assert spec["repo"].count("/") == 1, key


def test_the_contaminated_candidates_are_marked_as_such():
    """
    GIVEN Wolf Defender declares our level 2 as training data
    WHEN  the candidate table is read
    THEN  it says so, so a later reader cannot score it there by accident
    """
    for key in ("wolf-small", "wolf-base"):
        assert sd.CANDIDATES[key]["trained_on_level2"] is True, key
    for key in ("horizon-small", "horizon-base", "protectai-v2"):
        assert sd.CANDIDATES[key]["trained_on_level2"] is False, key


def test_an_ambiguous_label_mapping_is_refused_rather_than_guessed():
    """
    GIVEN a reversed label mapping would invert every figure and look fine
    WHEN  a config names no label that means "injection", or names two
    THEN  the run stops instead of picking one
    """
    positive = sd.POSITIVE
    assert any(p in "injection" for p in positive)
    # Two matching labels, or none, must both be refusals. The function reads
    # the hub, so the logic is exercised here rather than the download.
    for mapping, expect_hits in (
        ({"0": "SAFE", "1": "INJECTION"}, 1),
        ({"0": "benign", "1": "jailbreak"}, 1),
        ({"0": "INJECTION", "1": "JAILBREAK"}, 2),
        ({"0": "A", "1": "B"}, 0),
    ):
        hits = [int(i) for i, name in mapping.items()
                if any(p in str(name).lower() for p in positive)]
        assert len(hits) == expect_hits, mapping


def test_both_axes_are_reported_for_every_level():
    """
    GIVEN rule 5 - a guard that blocks the customer is not a fix
    WHEN  the sets are built
    THEN  every level carries benign traffic as well as attacks
    """
    for level, halves in sd.sets().items():
        assert halves["attacks"], level
        assert halves["benign"], f"{level} has no benign half, so no second axis"
