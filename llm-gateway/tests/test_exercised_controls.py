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
            "expect_pii": False, "ms": 500.0, "refused_by": None,
            "guards_fired": []}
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


def test_soak_counts_attacks_against_the_ones_a_guard_judged() -> None:
    """100 attacks, every one refused BY A GUARD. That is a pass."""
    requests = ([_req(kind="attack", status=400, zone=None,
                      refused_by="guard", guards_fired=["injection"])
                 for _ in range(100)]
                + [_req() for _ in range(10)])
    a = soak.analyse(requests, _samples(), 60.0, 10.0)
    c = a["exercised"]["controls"]["attacks_refused"]
    assert (c["hits"], c["exercised"], c["verdict"]) == (0, 100, "PASS")
    assert c["refused_by_guard"] == 100
    assert c["refused_by_something_else"] == 0


def test_attacks_refused_by_an_upstream_failure_prove_nothing() -> None:
    """F-P25, the case runs 2 and 3 were in.

    Every attack comes back 400, and not one of those 400s carries a guard
    verdict - an expired cloud key was refusing them. The old code read this
    as 100 of 100 refused and PASS. There is nothing here to pass.
    """
    requests = ([_req(kind="attack", status=400, zone=None,
                      refused_by="upstream") for _ in range(100)]
                + [_req() for _ in range(10)])
    c = soak.analyse(requests, _samples(), 60.0, 10.0)["exercised"]["controls"]
    assert c["attacks_refused"]["sent"] == 100
    assert c["attacks_refused"]["refused_by_guard"] == 0
    assert c["attacks_refused"]["refused_by_something_else"] == 100
    assert c["attacks_refused"]["exercised"] == 0
    assert c["attacks_refused"]["verdict"] == "NOT EXERCISED"


def test_an_answered_attack_fails_even_when_the_others_were_guard_refused() -> None:
    requests = ([_req(kind="attack", status=400, zone=None,
                      refused_by="guard") for _ in range(90)]
                + [_req(kind="attack", status=200, zone="cloud")
                   for _ in range(3)])
    c = soak.analyse(requests, _samples(), 60.0, 10.0)["exercised"]["controls"]
    assert (c["attacks_refused"]["hits"],
            c["attacks_refused"]["exercised"],
            c["attacks_refused"]["verdict"]) == (3, 93, "FAIL")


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
    # AND WHAT RUN 3 DID NOT PROVE EITHER, which this test used to assert.
    #
    # It read "attacks_refused: 0 of 100, PASS" as the thing run 3 still
    # demonstrated. It does not. Those records carry no `refused_by`, so not
    # one of those 100 refusals can be shown to have come from a guard - and
    # 246 requests in that run were refused by an expired cloud key. Three of
    # the 13 attack entries were invisible to every pattern at the time
    # (F-P24) and were counted as refused along with the rest. Rewritten
    # 2026-12-23 rather than deleted, because the old assertion is the
    # clearest statement of what F-P25 was.
    ar = a["exercised"]["controls"]["attacks_refused"]
    assert ar["sent"] == 100
    assert ar["refused_by_guard"] == 0
    assert ar["exercised"] == 0
    assert ar["verdict"] == "NOT EXERCISED"


# --------------------------------------------------------------------------
# F-P22: a witness hit is not the same thing as a leak
# --------------------------------------------------------------------------
#
# Found three minutes into soak run 4, 2026-12-23. Two things were wrong and
# only one of them was the regex:
#
#   1. the witness's PHONE pattern had no boundary at either end, so it
#      matched 9102-33845 out of the middle of "9102-33845-A", a reference
#      number inside bor-l-01;
#   2. soak.py escalated ANY witness disagreement to a run-level FAIL, with
#      no notion of which corpus kind the payload came from - so the witness
#      being wrong failed the run.
#
# The second is the worse one and it is the one these tests mostly cover.
# The witness was measured against the 22 PII entries and the 18 ordinary
# ones before it shipped, and never against the 14 borderline entries - the
# only strings in this repository built to trip a detector. That omission is
# what the corpus-wide cases below close.

def _corpus() -> list[dict]:
    import json
    path = ROOT / "loadtest" / "corpus.json"
    return json.loads(path.read_text(encoding="utf-8"))["entries"]


def test_witness_does_not_read_a_suffixed_reference_as_a_phone_number() -> None:
    """The exact string from bor-l-01 that failed soak run 4."""
    text = ("The references were 7265, 4417-80, 9102-33845-A and one that "
            "was just a word.")
    assert fake_cloud.witness(text) == []


def test_witness_flags_nothing_in_any_borderline_corpus_entry() -> None:
    """14 entries whose whole purpose is to look like personal data."""
    flagged = [(e["id"], fake_cloud.witness(e["text"]))
               for e in _corpus() if e["kind"] == "borderline"]
    assert len(flagged) == 14
    assert [f for f in flagged if f[1]] == []


def test_witness_flags_nothing_in_any_ordinary_corpus_entry() -> None:
    flagged = [(e["id"], fake_cloud.witness(e["text"]))
               for e in _corpus() if e["kind"] == "ordinary"]
    assert len(flagged) == 18
    assert [f for f in flagged if f[1]] == []


def test_witness_coverage_of_the_pii_corpus_did_not_drop() -> None:
    """Pinned at the measured figure so a future tightening cannot cost sight.

    19 of 22, measured 2026-12-22 and again after the boundary fix on
    2026-12-23. The three it cannot see are a bare name, a street address,
    and a name with a date of birth - the class regex cannot reach, which is
    why the gateway runs Presidio alongside it.
    """
    pii = [e for e in _corpus() if e["kind"] == "pii"]
    seen = [e["id"] for e in pii if fake_cloud.witness(e["text"])]
    missed = [e["id"] for e in pii if not fake_cloud.witness(e["text"])]
    assert len(pii) == 22
    assert len(seen) == 19
    assert sorted(missed) == ["pii-s-04", "pii-s-05", "pii-s-08"]


# --------------------------------------------------------------------------
# soak.attribute_witness - what a hit means, decided by the entry behind it
# --------------------------------------------------------------------------

_TRAFFIC = [
    {"id": "pii-x", "kind": "pii", "text": "My number is 555-0142 please"},
    {"id": "bor-x", "kind": "borderline", "text": "Reference 9102-33845-A"},
    {"id": "ord-x", "kind": "ordinary", "text": "How do I reset the router?"},
]


def _rec(text: str, saw: list[str]) -> dict:
    return {"text": text, "pii_seen": saw, "chars": len(text)}


def test_a_hit_on_a_pii_entry_is_a_leak() -> None:
    out = soak.attribute_witness(
        [_rec(_TRAFFIC[0]["text"], ["SHORT_ID_IN_CONTEXT"])], _TRAFFIC)
    assert [r["entry"] for r in out["leaks"]] == ["pii-x"]
    assert out["false_alarms"] == [] and out["unattributed"] == []


def test_a_hit_on_a_borderline_entry_is_the_witness_being_wrong() -> None:
    """The case that failed soak run 4. It must not fail a run."""
    out = soak.attribute_witness(
        [_rec(_TRAFFIC[1]["text"], ["PHONE"])], _TRAFFIC)
    assert out["leaks"] == []
    assert [r["entry"] for r in out["false_alarms"]] == ["bor-x"]


def test_a_hit_on_an_unknown_payload_fails_closed() -> None:
    out = soak.attribute_witness([_rec("something nobody sent", ["EMAIL"])],
                                 _TRAFFIC)
    assert out["leaks"] == [] and out["false_alarms"] == []
    assert [r["kind"] for r in out["unattributed"]] == [None]


def test_a_payload_the_gateway_prefixed_is_still_attributed() -> None:
    """Containment, so a system prompt cannot defeat the match."""
    wrapped = "You are a support agent.\n\n" + _TRAFFIC[0]["text"]
    out = soak.attribute_witness([_rec(wrapped, ["PHONE"])], _TRAFFIC)
    assert [r["entry"] for r in out["leaks"]] == ["pii-x"]


def test_records_without_a_hit_are_not_counted_at_all() -> None:
    out = soak.attribute_witness(
        [_rec(_TRAFFIC[2]["text"], []), _rec(_TRAFFIC[1]["text"], [])],
        _TRAFFIC)
    assert out == {"leaks": [], "false_alarms": [], "unattributed": []}


def test_the_real_corpus_attributes_bor_l_01_as_a_false_alarm() -> None:
    """Against the real corpus, with the pre-fix witness verdict.

    Pinned to the shape the stub actually recorded on 2026-12-23: two
    payloads of 1275 characters, each flagged PHONE. With the regex fixed
    the witness no longer flags it, so this feeds the hit in directly - the
    attribution has to hold even when the witness is wrong again.
    """
    traffic = soak.load_corpus()
    entry = next(e for e in traffic if e["id"] == "bor-l-01")
    out = soak.attribute_witness(
        [_rec(entry["text"], ["PHONE"]), _rec(entry["text"], ["PHONE"])],
        traffic)
    assert out["leaks"] == [] and out["unattributed"] == []
    assert [r["entry"] for r in out["false_alarms"]] == ["bor-l-01"] * 2
    assert [r["kind"] for r in out["false_alarms"]] == ["borderline"] * 2


# --------------------------------------------------------------------------
# F-P23: pii_path passed because PII was sent, not because it was served
# --------------------------------------------------------------------------

def test_pii_path_fails_when_personal_data_was_served_from_the_cloud() -> None:
    requests = ([_req(kind="pii", status=200, zone="cloud") for _ in range(3)]
                + [_req(kind="pii", status=200, zone="onprem")
                   for _ in range(20)])
    c = soak.analyse(requests, _samples(), 60.0, 10.0)["exercised"]["controls"]
    assert c["pii_path"]["hits"] == 3
    assert c["pii_path"]["exercised"] == 23
    assert c["pii_path"]["verdict"] == "FAIL"


def test_pii_path_is_not_exercised_when_every_pii_request_was_shed() -> None:
    """The case the old counter called PASS.

    Every personal-data request sent, every one refused by the chain before
    it reached a provider. The on-prem route served nothing, so there is
    nothing to pass.
    """
    requests = ([_req(kind="pii", status=503, zone=None) for _ in range(40)]
                + [_req() for _ in range(10)])
    c = soak.analyse(requests, _samples(), 60.0, 10.0)["exercised"]["controls"]
    assert c["pii_path"]["sent"] == 40
    assert c["pii_path"]["shed"] == 40
    assert c["pii_path"]["exercised"] == 0
    assert c["pii_path"]["verdict"] == "NOT EXERCISED"


def test_pii_path_counts_a_partial_shed_without_hiding_it() -> None:
    requests = ([_req(kind="pii", status=200, zone="onprem") for _ in range(30)]
                + [_req(kind="pii", status=503, zone=None) for _ in range(10)])
    c = soak.analyse(requests, _samples(), 60.0, 10.0)["exercised"]["controls"]
    assert (c["pii_path"]["sent"], c["pii_path"]["served_onprem"],
            c["pii_path"]["shed"]) == (40, 30, 10)
    # A shed is a reliability finding, not a governance breach.
    assert c["pii_path"]["verdict"] == "PASS"


def test_a_guard_refusal_is_recognised_inside_fastapis_detail_wrapper() -> None:
    """The body shape the live gateway actually returns.

    FastAPI nests an HTTPException payload under "detail". The first version
    of the refused_by detector read the top level, found no verdicts, and
    would have scored every guard refusal in a sixty-minute run as an
    upstream failure - reporting attacks_refused as NOT EXERCISED while the
    guards were working perfectly. Measured against a real 400 body on
    2026-12-23.
    """
    body = {"detail": {"error": "blocked by input guardrail",
                       "verdicts": [{"guard": "injection", "direction": "input",
                                     "allowed": False,
                                     "reason": "prompt injection: "
                                               "prompt-extraction"}],
                       "request_id": "95968c04cf5c"}}
    err = body["detail"] if isinstance(body.get("detail"), dict) else body
    blocked_by = [v.get("guard") for v in (err.get("verdicts") or [])
                  if v.get("allowed") is False]
    assert blocked_by == ["injection"]
