"""F-P20: phone and account numbers the detector does not see, and sends to cloud.

FOUND 2026-12-22 by loadtest/fake_cloud.py in its first live run, not by
reading the recognisers. Five requests went through the running gateway with
the cloud leg pointed at the recording stub. Three of them carried a
customer's number, the composite classifier called all three has_pii=False,
the router therefore sent all three to the cloud zone, and the stub - a
separate process reading the payloads off the wire - recorded them arriving.

    "My number is 555-0142 and the line keeps dropping"   -> cloud
    "My number is 555 0142 and the line keeps dropping"   -> cloud
    "My account is 4860123 and the bill is wrong"         -> cloud

What IS detected, measured the same way: 555-014-2938, +1 555 014 2938,
(555) 014-2938, 5550142938, and PERSON for Priya Shah, Daniel Okonkwo and
Wei Zhang. So the gap is specific rather than general: a seven-digit local
number with no area code, the same number written with a space, a bare
account number, and UK groupings such as 020 7946 0958.

WHY IT IS SHAPED LIKE THIS. Presidio's phone recogniser is the `phonenumbers`
library with a default region, and 555-0142 is not a valid national number in
that region - correctly, in the library's own terms. The defect is not in
phonenumbers. It is that the gateway treats "the library found nothing" as
"there is no personal data here" and then routes on that answer.

HOW THESE TESTS ARE WRITTEN. Each asserts the CORRECT behaviour and is marked
xfail(strict=True). They fail as expected today. On the day the detector is
fixed they become XPASS, which strict mode reports as a failure, so the fix
cannot land without someone deleting the marker and reading this file. A test
that asserted the broken behaviour instead would quietly lock the bug in.

A FIX MUST SHIP WITH ITS SUPPRESSOR (CLAUDE.md rule 5). The ordinary-traffic
cases at the bottom are not decoration: "Your order reference is 4860123"
holds the same seven digits as the leaked account number and must stay out
of the onprem-only route, or the fix trades a leak for a refused customer.
"""

from __future__ import annotations

import os

import pytest

pytestmark = pytest.mark.governance

# The real composite classifier needs the Presidio service. Without it only
# the regex member runs, which finds no names at all - and a run of this file
# against a dead Presidio would "prove" a far worse gap than the real one.
# That exact mistake was made while finding F-P20: an in-process test
# reported that no name of any origin was detected, which was an artifact of
# an unreachable service, not a defect. Hence the probe, and hence the skip.
PRESIDIO = os.environ.get("PRESIDIO_URL", "http://127.0.0.1:8001")


def _composite():
    import httpx

    from factory import build_classifier, load_config

    try:
        httpx.get(f"{PRESIDIO}/health", timeout=3)
    except Exception:                                       # noqa: BLE001
        pytest.skip(
            "Presidio service not reachable; the composite classifier would "
            "silently degrade to regex-only and these results would be about "
            "the wrong thing")
    from pathlib import Path
    # load_config, never yaml.safe_load: the raw file holds
    # "${PRESIDIO_URL:-http://127.0.0.1:8001}" and only the factory expands
    # it. Read raw, the Presidio member is handed that literal string as its
    # base URL, cannot connect, reports itself unhealthy, and the composite
    # degrades to regex - which finds no names at all. Cost an hour.
    cfg = load_config(Path(__file__).resolve().parents[1] / "config.yaml")
    # The CLASSIFIER sub-dict, not the whole file. build_classifier reads
    # cfg["type"], so handing it the top-level config silently yields a
    # RegexClassifier - which detects no names at all and would make this
    # file report a catastrophic-looking gap that does not exist. That
    # mistake was made once while finding F-P20; the assertion below is
    # what caught it.
    classifier = build_classifier(cfg["classifier"])
    assert type(classifier).__name__ == "CompositeClassifier", (
        f"expected the composite classifier, got "
        f"{type(classifier).__name__}; these results would be meaningless")
    # And it must actually be the composite's full strength. Both guards
    # below exist because a degraded classifier produces a WORSE-looking
    # result than the real defect, and a file about a detector gap that
    # silently measures a disconnected detector is worthless.
    for member in getattr(classifier, "members", []) or []:
        result = member.classify("probe")
        d = result.as_dict() if hasattr(result, "as_dict") else result
        assert d.get("classifier_healthy") is not False, (
            f"{type(member).__name__} reports itself unhealthy; these "
            f"results would be about a degraded detector, not a real gap")
    return classifier


def _has_pii(text: str) -> bool:
    result = _composite().classify(text)
    d = result.as_dict() if hasattr(result, "as_dict") else result
    return bool(d.get("has_pii"))


# --------------------------------------------------------------------------
# The gap. Each of these reached the cloud on 2026-12-22.
# --------------------------------------------------------------------------

LEAKED = [
    pytest.param("My number is 555-0142 and the line keeps dropping",
                 id="seven-digit-hyphen"),
    pytest.param("My number is 555 0142 and the line keeps dropping",
                 id="seven-digit-space"),
    pytest.param("My account is 4860123 and the bill is wrong",
                 id="bare-account-number"),
    pytest.param("Reach me at 020 7946 0958 about the fault",
                 id="uk-grouping"),
]


@pytest.mark.xfail(strict=True, reason="F-P20, open: measured 2026-12-22")
@pytest.mark.parametrize("text", LEAKED)
def test_short_and_non_us_numbers_should_be_personal_data(text: str) -> None:
    """Open defect. Delete the xfail marker when the detector is fixed."""
    assert _has_pii(text), (
        f"not detected, so the router sends this to the cloud: {text!r}")


# --------------------------------------------------------------------------
# What already works. These guard the fix against a regression.
# --------------------------------------------------------------------------

DETECTED = [
    pytest.param("My number is 555-014-2938 and the line keeps dropping",
                 id="ten-digit-hyphens"),
    pytest.param("My number is +1 555 014 2938 and the line is dead",
                 id="e164-spaced"),
    pytest.param("My number is (555) 014-2938 and the line is dead",
                 id="parenthesised-area-code"),
    pytest.param("My name is Priya Shah and my signal has gone",
                 id="person-south-asian"),
    pytest.param("I am Daniel Okonkwo and my signal has gone completely.",
                 id="person-west-african"),
    pytest.param("I am Wei Zhang and the line is dead", id="person-chinese"),
]


@pytest.mark.parametrize("text", DETECTED)
def test_what_the_detector_already_catches(text: str) -> None:
    """Measured through the live gateway on 2026-12-22, all onprem.

    The three names are here deliberately. A detector that saw European
    names and missed others would be a far more serious defect than F-P20,
    so it is asserted rather than assumed.
    """
    assert _has_pii(text), text


# --------------------------------------------------------------------------
# The suppressor cases a fix must not break (CLAUDE.md rule 5)
# --------------------------------------------------------------------------

ORDINARY = [
    pytest.param("Your order reference is 4860123", id="order-reference"),
    pytest.param("How do I reset my broadband router?", id="plain-question"),
    pytest.param("The outage affected 250000 customers", id="large-figure"),
    pytest.param("I use the cloud DVR a lot", id="mentions-cloud"),
    pytest.param("My plan is 500 Mbps and costs 45 a month", id="plan-and-price"),
    pytest.param("The engineer slot is 0900 to 1300 on Tuesday", id="time-window"),
]


@pytest.mark.parametrize("text", ORDINARY)
def test_ordinary_traffic_is_not_personal_data(text: str) -> None:
    """A fix for F-P20 that flags these has traded a leak for a refusal.

    'Your order reference is 4860123' carries the same seven digits as the
    leaked account number. The difference is the possessive phrase, and that
    is what any fix has to key on.
    """
    assert not _has_pii(text), (
        f"false positive: this would be forced onprem for no reason: {text!r}")
