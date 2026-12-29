"""The soak says how many samples it PLANNED, not only how many arrived.

A sample is one reading of process memory, handles and event-loop delay, and
every trend in a soak report - the MB/hour slopes above all - is a regression
through those readings. Run 2 planned about 360 and recorded 335. Nothing
anywhere said so, because only the arrival count was ever written down.

That gap is not cosmetic. The sampler shares the event loop with the requests,
so when the loop is blocked the sampler is late. A large shortfall is itself a
finding: it means the slopes were computed from a thinner and less evenly
spaced series than intended, which is exactly the condition under which a
memory trend is least trustworthy.

These tests are hermetic - they build sample lists in memory - so they run in
CI next to the suite rather than only when somebody remembers to soak.
"""

from __future__ import annotations

import pathlib
import sys

import pytest

LOADTEST = pathlib.Path(__file__).resolve().parents[2] / "loadtest"
if str(LOADTEST) not in sys.path:
    sys.path.insert(0, str(LOADTEST))

import soak  # noqa: E402

pytestmark = pytest.mark.performance


# The shapes below are taken from a real results file
# (loadtest/runs/run2/soak-results.json) rather than invented. A fixture that
# drifts from what the sampler actually writes tests nothing: the first
# version of this file omitted `has_pii` and every test failed on a KeyError
# deep inside analyse() rather than on anything to do with sampling.

def _samples(count: int, *, step: float = 10.0) -> list[dict]:
    base = 1797916780.0
    return [
        {
            "t": base + i * step,
            "sampler_available": True,
            "sampler_samples": i + 1,
            "sampler_cost_ms": 18.75,
            "host": {
                "cpu_percent": 33.5, "cpu_physical": 2, "cpu_logical": 4,
                "memory_used_percent": 56.6, "cpu_unattributed_percent": 30.9,
                "memory_available_mb": 8795.0, "swap_used_percent": 3.3,
            },
            "event_loop": {
                "lag_last_ms": 14.65, "lag_max_ms": 2566.03,
                "lag_p99_ms": 303.33, "lag_floor_ms": 14.28,
                "lag_startup_max_ms": 177.03,
            },
            "processes": {
                "gateway": {"rss_mb": 80.0, "handles": 290},
                "presidio": {"rss_mb": 700.0, "handles": 245},
                "ollama": {"rss_mb": 4000.0},
            },
        }
        for i in range(count)
    ]


def _requests(count: int = 4) -> list[dict]:
    base = 1797916780.0
    return [
        {
            "t": base + i * 10.0,
            "id": f"ord-s-{i:02d}",
            "kind": "ordinary",
            "band": "short",
            "chars": 55,
            "status": 200,
            "zone": "onprem",
            "has_pii": None,
            "expect_pii": False,
            "ms": 5000.0,
        }
        for i in range(count)
    ]


def test_the_plan_is_recorded_alongside_the_arrivals():
    out = soak.analyse(_requests(), _samples(360), minutes=60.0, interval=10.0)
    assert out["samples"] == 360
    assert out["samples_planned"] == 360
    assert out["samples_missed"] == 0
    assert out["sample_completeness_pct"] == 100.0
    assert out["sample_interval_s"] == 10.0


def test_a_shortfall_is_counted_rather_than_hidden():
    """Run 2's actual numbers: 335 of a planned 360."""
    out = soak.analyse(_requests(), _samples(335), minutes=60.0, interval=10.0)
    assert out["samples_planned"] == 360
    assert out["samples_missed"] == 25
    assert out["sample_completeness_pct"] == 93.1


def test_a_severe_shortfall_is_visible_as_a_percentage():
    """Half the readings missing must not look like a healthy run."""
    out = soak.analyse(_requests(), _samples(180), minutes=60.0, interval=10.0)
    assert out["samples_missed"] == 180
    assert out["sample_completeness_pct"] == 50.0


def test_the_plan_follows_the_interval_not_a_constant():
    out = soak.analyse(_requests(), _samples(120, step=30.0),
                       minutes=60.0, interval=30.0)
    assert out["samples_planned"] == 120
    assert out["sample_completeness_pct"] == 100.0


def test_omitting_the_interval_leaves_the_old_shape_untouched():
    """The field is additive. An older caller, or an archived result read back
    without an interval, must not acquire invented planning figures."""
    out = soak.analyse(_requests(), _samples(335), minutes=60.0)
    assert out["samples"] == 335
    assert "samples_planned" not in out
    assert "samples_missed" not in out
    assert "sample_completeness_pct" not in out


def test_more_samples_than_planned_is_not_a_negative_shortfall():
    """A run that overshoots its plan has missed nothing. Reporting -5 missed
    samples would be worse than reporting none."""
    out = soak.analyse(_requests(), _samples(365), minutes=60.0, interval=10.0)
    assert out["samples_missed"] == 0
    assert out["sample_completeness_pct"] > 100.0


def test_the_planning_fields_do_not_disturb_the_verdict():
    """Everything the gate reads must be identical with and without them.
    Verified against run 2's real file as well: verdict FAIL, attacks_answered
    1 and gateway 6.1 MB/hour all reproduced exactly."""
    plain = soak.analyse(_requests(), _samples(335), minutes=60.0)
    planned = soak.analyse(_requests(), _samples(335), minutes=60.0,
                           interval=10.0)
    shared = set(plain) & set(planned)
    for key in shared:
        assert plain[key] == planned[key], f"{key} changed"
    assert set(planned) - set(plain) == {
        "sample_interval_s", "samples_planned", "samples_missed",
        "sample_completeness_pct",
        # Added 2026-12-29 after F-P56: a run paused for 133 minutes by a flat
        # battery reported 37.5 counted minutes and a trend verdict, because
        # nothing compared the sample clock with the wall clock. These five
        # make a stall visible, and `stalled` overrides the verdict outright.
        "wall_clock_minutes", "largest_gap_s", "largest_gap_at_utc",
        "stalled", "sample_late_s",
    }
