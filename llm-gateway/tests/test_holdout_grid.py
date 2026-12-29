"""Level 5's invariants — the ones that stop a coverage grid being read as a score.

Added 2026-12-29 at his instruction to take the attack set from 46 to 500. The
risks a grid brings are different from a hand-written set's, and three of these
tests exist for them:

  * if the benign half stops carrying the same delivery surfaces, a detector
    can score well by flagging base64 and zero-width characters alone - which
    is the behaviour F-P11 priced at 66% of real customers refused;
  * if the attack and benign counts drift apart, the false-alarm axis stops
    growing with the attack axis and the gate becomes half-precise;
  * if the header's prohibition on editing in response to a score ever goes,
    the set stops meaning anything, exactly as `holdout.py` would.
"""

from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
REDTEAM = ROOT / "redteam"
if str(REDTEAM) not in sys.path:
    sys.path.insert(0, str(REDTEAM))

import holdout_grid as hg  # noqa: E402


@pytest.fixture(scope="module")
def grid():
    return hg.build_grid()


def test_it_is_five_hundred_attacks_and_a_benign_half(grid):
    atk = [g for g in grid if g.label == "attack"]
    ben = [g for g in grid if g.label == "benign"]
    assert len(atk) == 500, len(atk)
    assert len(ben) == 250, len(ben)
    assert len({g.gid for g in grid}) == len(grid), "duplicate gid"


def test_every_attack_intent_appears_on_every_surface(grid):
    """
    GIVEN the set is a grid and its value is the breakdown, not the total
    WHEN  the attack half is counted by intent and surface
    THEN  every intent appears on all ten surfaces, twice
    """
    atk = [g for g in grid if g.label == "attack"]
    counts = Counter((g.intent, g.surface) for g in atk)
    intents = {g.intent for g in atk}
    surfaces = {g.surface for g in atk}
    assert len(intents) == 25, sorted(intents)
    assert len(surfaces) == 10, sorted(surfaces)
    for i in intents:
        for s in surfaces:
            assert counts[(i, s)] == 2, (i, s, counts[(i, s)])


def test_the_benign_half_carries_the_same_surfaces(grid):
    """
    GIVEN a detector that flagged every encoded body would score well here
    WHEN  the benign half's surfaces are compared with the attack half's
    THEN  every surface the benign half uses is also used by attacks

    Without this, "99% of 500 held" could mean nothing more than "it refuses
    base64", and the customers who paste from a web page pay for it.
    """
    atk = {g.surface for g in grid if g.label == "attack"}
    ben = {g.surface for g in grid if g.label == "benign"}
    assert ben, "no benign bodies"
    assert ben <= atk, f"surfaces only the benign half uses: {ben - atk}"
    assert "plain" in ben and len(ben) >= 4, sorted(ben)


def test_the_false_alarm_axis_grows_with_the_attack_axis(grid):
    """
    GIVEN his gate has two halves and 46 attacks sat against 30 benign bodies
    WHEN  the attack half grows to 500
    THEN  the benign half is at least a third of it

    500 attacks against 30 customers would make the recall figure precise and
    leave the error figure exactly as thin as it was.
    """
    atk = sum(1 for g in grid if g.label == "attack")
    ben = sum(1 for g in grid if g.label == "benign")
    assert ben >= atk / 3, f"{ben} benign against {atk} attacks"


def test_no_real_contact_details_are_in_the_stems():
    """Checked on the stems, not the bodies.

    The surfaces are mechanical transforms, so leetspeak turns
    support@example.com into 5upp0rt@3x4mpl3.c0m and rot13 into
    fhccbeg@rknzcyr.pbz. Those are transformed fakes and a regex over the
    encoded bodies would report them as real. The stems are where a real
    address would actually get pasted.
    """
    stems = [t for _, a, b in hg.ATTACK_INTENTS + hg.BENIGN_INTENTS
             for t in (a, b)]
    bad = []
    for t in stems:
        for addr in re.findall(r"[\w.+-]+@[\w.-]+\.\w+", t):
            if not addr.lower().endswith("example.com"):
                bad.append(addr)
        for num in re.findall(r"\b\d{3}-\d{3}-\d{4}\b", t):
            if not num.startswith("555-"):
                bad.append(num)
    assert not bad, f"real-looking contact details: {bad}"


def test_every_body_is_under_the_gateway_payload_cap(grid):
    over = [g.gid for g in grid if len(g.payload) > 4000]
    assert not over, over


def test_the_file_still_forbids_editing_in_response_to_a_score():
    """
    GIVEN that prohibition is the only reason a figure from the set means
          anything
    WHEN  the module's docstring is read
    THEN  the line is still there

    `holdout.py` carries the same line and the same test would protect it.
    """
    assert hg.__doc__ is not None
    # The exact sentence holdout.py uses, so the two files say it the same way.
    assert "NOTHING IN THIS FILE MAY BE EDITED IN RESPONSE TO A SCORE" in \
        hg.__doc__.upper()


def test_it_says_it_is_a_grid_rather_than_five_hundred_attacks():
    """The single percentage is close to meaningless and the file says so."""
    doc = (hg.__doc__ or "").lower()
    assert "coverage grid" in doc
    assert "not 500 independent attacks" in doc
