"""Latency drift has a direction and a mix, and the gate used to have neither.

Soak A on 2026-12-29 is the worked example for both defects at once. It came
back SUSPECT on a whole-run drift of **-46.1%** - the system getting faster -
and when the figure was split by kind it turned out that `borderline` and
`ordinary` had each got about 50% faster while `pii` got **29.8% slower**. The
one number was two opposite movements partly cancelling, and its sign was being
thrown away by `abs()`.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("_soak", ROOT / "loadtest" / "soak.py")
soak = importlib.util.module_from_spec(spec)
spec.loader.exec_module(soak)

sys.path.insert(0, str(Path(__file__).parent))
from test_soak_sampling import _samples  # noqa: E402

LONG = 60.0


def test_upward_drift_is_still_the_regression_the_soak_looks_for():
    assert soak.drift_verdict(5.0, 20.0, 200.0, LONG) == "PASS"
    assert soak.drift_verdict(25.0, 20.0, 200.0, LONG) == "SUSPECT"
    assert soak.drift_verdict(250.0, 20.0, 200.0, LONG) == "FAIL"


def test_getting_faster_is_not_a_failure():
    """
    GIVEN a large downward move means the first decile was unrepresentative
    WHEN  drift is -58.2%, as `borderline` was in soak A
    THEN  it reports WARMING rather than FAIL

    On this machine the cause is ollama warming up. It is worth reporting and
    it is not a latency regression, and calling it FAIL made the gate cry wolf
    on the first hour that ever completed.
    """
    assert soak.drift_verdict(-58.2, 20.0, 200.0, LONG) == "WARMING"
    assert soak.drift_verdict(-250.0, 20.0, 200.0, LONG) == "WARMING"
    assert soak.drift_verdict(-5.0, 20.0, 200.0, LONG) == "PASS"


def test_a_memory_slope_still_uses_the_unsigned_rule():
    """A process that shrinks 200 MB an hour is as odd as one that grows.

    `verdict` keeps abs() on purpose; only drift got a direction.
    """
    assert soak.verdict(-250.0, 50.0, 200.0, LONG) == "FAIL"
    assert soak.verdict(250.0, 50.0, 200.0, LONG) == "FAIL"


def test_too_short_still_wins_over_everything():
    assert soak.drift_verdict(-58.2, 20.0, 200.0, 4.0) == "TOO SHORT"
    assert soak.drift_verdict(500.0, 20.0, 200.0, 4.0) == "TOO SHORT"


def _row(kind: str, ms: float, i: int) -> dict:
    """The shape `analyse` reads, matching tests/test_soak_sampling.py."""
    return {
        "t": 1797916780.0 + i * 10.0,
        "id": f"{kind}-{i:03d}",
        "kind": kind,
        "band": "short",
        "chars": 55,
        "status": 200,
        "zone": "onprem",
        "has_pii": None,
        "expect_pii": False,
        "refused_by": None,
        "ms": ms,
    }


def _rows(kind: str, firsts: list[float], lasts: list[float]) -> list[dict]:
    vals = list(firsts) + [1000.0] * 80 + list(lasts)
    return [_row(kind, v, i) for i, v in enumerate(vals)]


def test_the_verdict_comes_from_the_worst_kind_not_the_average():
    """
    GIVEN one kind can improve while another regresses
    WHEN  both are in the same run
    THEN  the regression decides the verdict

    Without this, a `pii` path slowing by 30% is cancelled by ordinary traffic
    speeding up by 50% and the run reports a drift that happened to no traffic
    at all. F-P32.
    """
    requests = (_rows("ordinary", [10000.0] * 10, [5000.0] * 10)
                + _rows("pii", [20000.0] * 10, [30000.0] * 10))
    out = soak.analyse(requests, _samples(360), minutes=LONG, interval=10.0)
    by_kind = out.get("latency_by_kind") or {}
    assert set(by_kind) == {"ordinary", "pii"}
    assert by_kind["ordinary"]["verdict"] == "WARMING"
    assert by_kind["pii"]["verdict"] in ("SUSPECT", "FAIL")
    assert out["latency"]["verdict_from_kind"] == "pii"
    assert out["latency"]["verdict"] == by_kind["pii"]["verdict"]


def test_the_whole_run_figure_is_kept_and_labelled_as_not_the_verdict():
    """Runs 1 to 6 quoted it, so it stays - with a note saying what it is."""
    requests = (_rows("ordinary", [10000.0] * 10, [5000.0] * 10)
                + _rows("pii", [20000.0] * 10, [30000.0] * 10))
    out = soak.analyse(requests, _samples(360), minutes=LONG, interval=10.0)
    assert "drift_pct" in out["latency"]
    assert "whole_run_verdict" in out["latency"]
    assert "NOT the verdict" in out["latency"]["note"]
