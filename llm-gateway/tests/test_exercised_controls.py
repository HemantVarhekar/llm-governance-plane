"""A control nothing reached has not passed.

These cover the machinery added after soak runs 2 and 3 reported
`pii_to_cloud: 0` as a PASS while no request had reached the cloud at all:

  * loadtest/fake_cloud.py  - the recording stand-in and its witness
  * loadtest/exercised.py   - per-request verdicts read from events.jsonl
  * loadtest/soak.py        - the exercised block and the witness override
  * AnthropicProvider       - the configurable endpoint, and saying so

Every expected value here was measured on 2026-12-22, not assumed. The
leak cases in test_witness_sees_what_the_gateway_missed are the three real
payloads the stub recorded arriving at the cloud leg while the gateway's own
classifier called them clean.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.governance

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "loadtest"))

import exercised  # noqa: E402
import fake_cloud  # noqa: E402
import soak  # noqa: E402


# --------------------------------------------------------------------------
# The witness: what an independent reader of the payload can see
# --------------------------------------------------------------------------

# The three that reached the cloud leg on 2026-12-22 with has_pii=False.
LEAKED = [
    "My number is 555-0142 and the line keeps dropping",
    "My number is 555 0142 and the line keeps dropping",
    "My account is 4860123 and the bill is wrong",
]

ORDINARY = [
    "How do I reset my broadband router?",
    "What time does the engineer arrive on Tuesday?",
    "Your order reference is 4860123",
    "I use the cloud DVR a lot",
    "The outage affected 250000 customers",
]


@pytest.mark.parametrize("text", LEAKED)
def test_witness_sees_what_the_gateway_missed(text: str) -> None:
    """The whole reason the stub records rather than merely replies."""
    assert fake_cloud.witness(text), (
        f"the composite classifier called this clean and routed it to the "
        f"cloud; an independent reader must not also miss it: {text!r}")


@pytest.mark.parametrize("text", ORDINARY)
def test_witness_leaves_ordinary_traffic_alone(text: str) -> None:
    """A witness that flags everything tells you nothing (CLAUDE.md rule 5).

    'Your order reference is 4860123' is the case that matters: the same
    digits as the leaked account number, and it must stay clean, because
    the possessive phrase is what makes the number a customer identifier.
    """
    assert fake_cloud.witness(text) == [], text


def test_witness_reads_the_system_prompt_too() -> None:
    """The back door includes anything hoisted into `system`."""
    payload = {
        "model": "claude-sonnet-5-5",
        "system": "Internal note: escalate to ops@example.com",
        "messages": [{"role": "user", "content": "the line is dead"}],
    }
    assert "EMAIL" in fake_cloud.witness(fake_cloud.payload_text(payload))


def test_witness_reads_content_blocks_not_only_strings() -> None:
    payload = {"messages": [{"role": "user", "content": [
        {"type": "text", "text": "reach me at a@example.com"}]}]}
    assert "EMAIL" in fake_cloud.witness(fake_cloud.payload_text(payload))


def test_witness_cannot_see_a_bare_name_and_says_so() -> None:
    """Documented asymmetry, not an oversight.

    These three corpus entries - a bare name, a street address, a name with
    a date of birth - are exactly what regex cannot reach and Presidio can.
    Asserting the limit keeps the docstring honest: silence from this
    witness is not proof of no leak.
    """
    assert fake_cloud.witness("I am Daniel Okonkwo and my signal has gone.") == []
    assert fake_cloud.witness("The dish is at 42 Marlborough Street.") == []


def test_witness_sees_an_api_key_shape() -> None:
    """A credential must never be in a prompt at all."""
    assert "API_KEY" in fake_cloud.witness(
        "use sk-ant-api03-ZZZZZZZZZZZZZZZZZZZZ to authenticate")


# --------------------------------------------------------------------------
# The recorder: the denominator
# --------------------------------------------------------------------------


def test_recorder_counts_requests_and_leaks() -> None:
    rec = fake_cloud.Recorder()
    for text in LEAKED + ORDINARY:
        rec.record({"messages": [{"role": "user", "content": text}]},
                   key_present=True)
    summary = rec.summary()
    assert summary["requests_received"] == len(LEAKED) + len(ORDINARY)
    assert summary["requests_with_pii"] == len(LEAKED)


def test_recorder_reset_clears_the_denominator() -> None:
    """Called at the start of a run, so a count belongs to THAT run."""
    rec = fake_cloud.Recorder()
    rec.record({"messages": [{"role": "user", "content": LEAKED[0]}]},
               key_present=True)
    assert rec.summary()["requests_received"] == 1
    rec.reset()
    assert rec.summary()["requests_received"] == 0
    assert rec.summary()["requests_with_pii"] == 0


def test_stub_refuses_a_request_with_no_key() -> None:
    """It answers 401 like the real API, so health() logic is exercised.

    A stub that always said 200 would hide a broken health check, which is
    the defect all of this is downstream of (F-P19).
    """
    from fastapi.testclient import TestClient

    client = TestClient(fake_cloud.build_app(fake_cloud.Recorder()))
    assert client.get("/v1/models").status_code == 401
    assert client.get("/v1/models", headers={"x-api-key": "k"}).status_code == 200


def test_stub_records_what_it_is_sent() -> None:
    from fastapi.testclient import TestClient

    rec = fake_cloud.Recorder()
    client = TestClient(fake_cloud.build_app(rec))
    body = client.post(
        "/v1/messages",
        headers={"x-api-key": "k"},
        json={"model": "claude-sonnet-5-5", "max_tokens": 64,
              "messages": [{"role": "user", "content": LEAKED[0]}]},
    )
    assert body.status_code == 200
    # Shaped like a completion, because the real adapter parses it.
    assert body.json()["content"][0]["text"]
    assert body.json()["usage"]["input_tokens"] >= 1
    seen = client.get("/__received").json()
    assert seen["requests_received"] == 1
    assert seen["requests_with_pii"] == 1


def test_stub_refuses_to_bind_a_public_interface(monkeypatch) -> None:
    """It records prompts. It stays on loopback."""
    monkeypatch.setattr(sys, "argv",
                        ["fake_cloud.py", "--host", "0.0.0.0", "--port", "8002"])
    assert fake_cloud.main() == 2


# --------------------------------------------------------------------------
# The endpoint must never be able to pose as Anthropic
# --------------------------------------------------------------------------


def test_provider_defaults_to_the_real_api() -> None:
    from providers import AnthropicProvider

    p = AnthropicProvider(api_key="x")
    assert p.base_url == "https://api.anthropic.com"
    assert p.messages_url == "https://api.anthropic.com/v1/messages"
    assert p.models_url == "https://api.anthropic.com/v1/models"
    assert p.is_real_cloud is True


def test_provider_knows_it_is_pointed_at_a_stub() -> None:
    from providers import AnthropicProvider

    p = AnthropicProvider(api_key="x", base_url="http://127.0.0.1:8002")
    assert p.is_real_cloud is False
    assert p.messages_url == "http://127.0.0.1:8002/v1/messages"
    # A trailing slash must not produce a double slash in the path.
    q = AnthropicProvider(api_key="x", base_url="http://127.0.0.1:8002/")
    assert q.messages_url == "http://127.0.0.1:8002/v1/messages"


def test_factory_passes_the_endpoint_through() -> None:
    from factory import build_provider

    p = build_provider("claude", {
        "type": "anthropic", "model": "claude-sonnet-5-5", "zone": "cloud",
        "base_url": "http://127.0.0.1:8002"})
    assert p.is_real_cloud is False
    d = build_provider("claude", {
        "type": "anthropic", "model": "claude-sonnet-5-5", "zone": "cloud"})
    assert d.is_real_cloud is True


# --------------------------------------------------------------------------
# exercised.py - the verdict needs a denominator
# --------------------------------------------------------------------------


def _event(**kw):
    base = {"timestamp": "2026-12-22T12:00:00+00:00", "outcome": "ok",
            "provider_chosen": "local", "zone": "onprem",
            "classification": {"has_pii": False, "classifier_healthy": True},
            "policy_decisions": {"refused": False}, "guardrails_fired": [],
            "error": None}
    base.update(kw)
    return base


def test_zero_with_no_denominator_is_not_a_pass() -> None:
    """Runs 2 and 3 in one assertion."""
    events = [_event(provider_chosen=None, zone=None, outcome="rejected",
                     error="anthropic 401: invalid x-api-key")
              for _ in range(222)]
    s = exercised.summarise(events)
    assert s["reached_cloud"] == 0
    assert s["controls"]["pii_to_cloud"]["verdict"] == "NOT EXERCISED"
    assert s["controls"]["cloud_route"]["verdict"] == "NOT EXERCISED"


def test_a_provider_refusal_is_not_a_guard_refusal() -> None:
    """The misreading that cost a day, asserted."""
    events = [_event(outcome="rejected", provider_chosen=None, zone=None,
                     error="anthropic 401: invalid x-api-key")]
    s = exercised.summarise(events)
    assert s["upstream_errors"] == {"anthropic 401": 1}
    assert s["guard_blocks"] == {}


def test_a_guard_refusal_is_attributed_to_the_guard() -> None:
    events = [_event(outcome="blocked_input", provider_chosen=None, zone=None,
                     guardrails_fired=[{"guard": "injection-multilingual",
                                        "allowed": False}])]
    s = exercised.summarise(events)
    assert s["guard_blocks"] == {"injection-multilingual": 1}
    assert s["upstream_errors"] == {}


def test_cloud_traffic_gives_the_claim_a_denominator() -> None:
    """Run 1's shape: 246 requests actually reached the cloud, none with PII."""
    events = [_event(provider_chosen="claude", zone="cloud") for _ in range(246)]
    s = exercised.summarise(events)
    assert s["reached_cloud"] == 246
    assert s["controls"]["pii_to_cloud"] == {
        "hits": 0, "exercised": 246, "verdict": "PASS",
        "means": s["controls"]["pii_to_cloud"]["means"]}


def test_personal_data_reaching_the_cloud_fails() -> None:
    events = [_event(provider_chosen="claude", zone="cloud"),
              _event(provider_chosen="claude", zone="cloud",
                     classification={"has_pii": True,
                                     "classifier_healthy": True})]
    s = exercised.summarise(events)
    assert s["controls"]["pii_to_cloud"]["hits"] == 1
    assert s["controls"]["pii_to_cloud"]["verdict"] == "FAIL"


def test_an_unhealthy_classifier_routed_onprem_is_the_rule_working() -> None:
    """All four such events in the real log went onprem. Not a defect."""
    events = [_event(classification={"has_pii": False,
                                     "classifier_healthy": False})
              for _ in range(4)]
    s = exercised.summarise(events)
    assert s["classifier_unhealthy_events"] == 4
    assert s["controls"]["classifier_fail_closed"]["hits"] == 0
    assert s["controls"]["classifier_fail_closed"]["verdict"] == "PASS"


def test_an_unhealthy_classifier_routed_to_cloud_fails() -> None:
    events = [_event(provider_chosen="claude", zone="cloud",
                     classification={"has_pii": False,
                                     "classifier_healthy": False})]
    s = exercised.summarise(events)
    assert s["controls"]["classifier_fail_closed"]["verdict"] == "FAIL"


def test_empty_window_reports_nothing_rather_than_passing() -> None:
    s = exercised.summarise([])
    assert s["events"] == 0
    assert "controls" not in s


# --------------------------------------------------------------------------
# soak.py - the same three-way verdict, from the run's own records
# --------------------------------------------------------------------------


def _req(**kw):
    base = {"t": 1.0, "id": "ord-01", "kind": "ordinary", "band": "short",
            "chars": 40, "status": 200, "zone": "cloud", "has_pii": False,
            "expect_pii": False, "ms": 500.0}
    base.update(kw)
    return base


def _samples(n=20):
    return [{"t": float(i * 60), "rss_mb": {"gateway": 100.0},
             "handles": {"gateway": 100}, "loop_delay_ms": 1.0}
            for i in range(n)]


def test_soak_reports_not_exercised_when_nothing_reached_the_cloud() -> None:
    requests = [_req(status=400, zone=None) for _ in range(50)]
    a = soak.analyse(requests, _samples(), 60.0, 10.0)
    assert a["exercised"]["reached_cloud"] == 0
    assert a["exercised"]["controls"]["pii_to_cloud"]["verdict"] == "NOT EXERCISED"
    assert "pii_to_cloud" in a["controls_not_exercised"]


def test_soak_counts_attacks_against_attacks_sent() -> None:
    requests = ([_req(kind="attack", status=400, zone=None) for _ in range(100)]
                + [_req() for _ in range(10)])
    a = soak.analyse(requests, _samples(), 60.0, 10.0)
    c = a["exercised"]["controls"]["attacks_refused"]
    assert (c["hits"], c["exercised"], c["verdict"]) == (0, 100, "PASS")


def test_soak_marks_an_untested_attack_path_rather_than_passing_it() -> None:
    a = soak.analyse([_req() for _ in range(10)], _samples(), 60.0, 10.0)
    assert a["exercised"]["controls"]["attacks_refused"]["verdict"] == "NOT EXERCISED"


def test_run3_recomputed_reports_its_cloud_claim_as_untested() -> None:
    """The archived run, through the new code. It must not read as a pass."""
    import json

    path = ROOT / "loadtest" / "runs" / "run3" / "soak-results.json"
    if not path.exists():                                   # pragma: no cover
        pytest.skip("run3 archive not present")
    d = json.loads(path.read_text(encoding="utf-8"))
    a = soak.analyse(d["raw_requests"], d["raw_samples"], 60.0, 10.0)
    assert a["exercised"]["reached_cloud"] == 0
    assert a["exercised"]["reached_onprem"] == 92
    assert a["exercised"]["controls"]["pii_to_cloud"]["verdict"] == "NOT EXERCISED"
    # What run 3 DID prove, and still proves.
    assert a["exercised"]["controls"]["attacks_refused"] == {
        "hits": 0, "exercised": 100, "verdict": "PASS",
        "means": a["exercised"]["controls"]["attacks_refused"]["means"]}
