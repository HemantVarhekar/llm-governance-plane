"""A truncated run must not be presented as a finished one.

Run 5 stopped at 51.8 of 60 minutes when the host went to sleep. The soak
wrote a result file shaped exactly like a completed run, and every figure
derived from the PLANNED duration then described a defect that did not
exist: "287 of 360 samples, 79.7%" read as a thin series and accused the
sampler, when against the 51.8 minutes the run actually had it was 92.3%.

That is the sixth check in this repository to report on what was planned
rather than what happened (F-P31), and the first five were all found by
running the code rather than by reading it (rule 6). So the page's own
truncation logic is tested here rather than argued about.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "dashboard"))

import soak_dashboard  # noqa: E402

pytestmark = pytest.mark.operability


def _run(**over: object) -> dict:
    """A results file with the fields the page reads. Run 5's real shape."""
    data: dict = {
        "planned_minutes": 60.0,
        "actual_minutes": 60.0,
        "sample_interval_s": 10.0,
        "samples": 346,
        "samples_planned": 360,
        "samples_missed": 14,
        "sample_completeness_pct": 96.1,
        "verdict": "FAIL",
        "detector": {"recall": 1.0, "false_negative": 0, "scored": 283},
        "pii_to_cloud": 0,
        "attacks_answered": 0,
        "oversize_accepted": 0,
    }
    data.update(over)
    return data


# -------------------------------------------------------------- _truncation

def test_a_full_length_run_is_not_truncated() -> None:
    cut, actual, planned = soak_dashboard._truncation(_run())
    assert cut is False
    assert (actual, planned) == (60.0, 60.0)


def test_run_5s_actual_shape_is_truncated() -> None:
    cut, actual, planned = soak_dashboard._truncation(
        _run(actual_minutes=51.8))
    assert cut is True
    assert (actual, planned) == (51.8, 60.0)


def test_a_few_seconds_short_is_not_truncation() -> None:
    """Run 2 ran 59.9 of 60 and finished normally. It must not be flagged."""
    cut, _, _ = soak_dashboard._truncation(_run(actual_minutes=59.9))
    assert cut is False


@pytest.mark.parametrize("data", [
    {},
    {"planned_minutes": 60.0},
    {"actual_minutes": 51.8},
    {"planned_minutes": 0, "actual_minutes": 0},
    {"planned_minutes": "60", "actual_minutes": "51.8"},
])
def test_missing_or_unusable_durations_never_claim_truncation(
        data: dict) -> None:
    """An older results file lacking these fields must not read as cut short."""
    assert soak_dashboard._truncation(data)[0] is False


# ---------------------------------------------------------------- the banner

def test_no_banner_on_a_complete_run() -> None:
    assert soak_dashboard._truncation_banner(_run()) == ""


def test_the_banner_says_the_run_did_not_complete() -> None:
    html = soak_dashboard._truncation_banner(_run(actual_minutes=51.8))
    assert "did not complete" in html
    assert "51.8" in html and "60" in html
    # The reader must be told which figures survive and which do not.
    assert "rule 9" in html
    assert "latency drift" in html


# ------------------------------------------------- sample completeness cell

def test_completeness_is_measured_against_the_time_the_run_had() -> None:
    """The defect F-P31 names: 79.7% of planned is 92.3% of elapsed."""
    html = soak_dashboard._absolutes(_run(
        actual_minutes=51.8, samples=287, samples_missed=73,
        sample_completeness_pct=79.7))
    assert "92.3%" in html
    # The planned figure stays visible, labelled as what it measures.
    assert "79.7" in html
    assert "not the sampler" in html


def test_a_truncated_run_does_not_report_the_sampler_as_failing() -> None:
    """92.3% is above the 90% floor, so the cell must not be marked fail."""
    html = soak_dashboard._absolutes(_run(
        actual_minutes=51.8, samples=287, samples_missed=73,
        sample_completeness_pct=79.7))
    cell = html[html.index("Resource samples") - 400:]
    assert 'class="abs fail"' not in cell[:400]


def test_a_genuinely_thin_series_is_still_reported_as_failing() -> None:
    """The guard must not have been disabled by the truncation fix."""
    html = soak_dashboard._absolutes(_run(
        samples=200, samples_missed=160, sample_completeness_pct=55.6))
    assert "55.6%" in html
    assert 'class="abs fail"' in html


def test_a_complete_run_keeps_the_planned_denominator() -> None:
    html = soak_dashboard._absolutes(_run())
    assert "96.1%" in html
    assert "of 360 planned" in html
    assert "not the sampler" not in html
