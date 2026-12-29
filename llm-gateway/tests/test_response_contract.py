"""The reply contract: one length, asked for and enforced in the same place.

F-P34 was two controls disagreeing — the on-prem provider generated 209 tokens
while the output chain's format guard was configured to accept four sentences.
These tests pin the three things that fix cost the gateway something, so a
later edit cannot quietly undo them:

    * the sentence limit exists in ONE place, and the guard reads it there;
    * the model is ASKED for that shape, because capping tokens alone was
      measured truncating the reply mid-sentence (rule 5: a fix that blocks
      the attack and also blocks the customer is not a fix);
    * the gateway's own instruction is the gateway's, not the caller's, so it
      never becomes something the output guard protects from being echoed.
"""

from __future__ import annotations

import pytest

from providers.base import Completion, ModelProvider

CLEAN = "What channels are in the sports package?"


class RecordingProvider(ModelProvider):
    """Remembers what the handler actually sent it."""

    def __init__(self, name: str = "local", zone: str = "onprem",
                 reply: str = "One. Two. Three. Four.") -> None:
        super().__init__(name=name, model=f"{name}-model", zone=zone,
                         cost_per_1k_tokens=0.0)
        self.seen_messages: list[dict] = []
        self.seen_opts: dict = {}
        self.reply = reply

    async def generate(self, messages, **opts) -> Completion:
        self.seen_messages = list(messages)
        self.seen_opts = dict(opts)
        return Completion(text=self.reply, provider=self.name,
                          model=self.model, latency_ms=1,
                          tokens_in=10, tokens_out=10)

    async def health(self) -> bool:
        return True


@pytest.fixture
def recorded(api):
    """The api fixture, with a provider that records its inputs."""
    client, app = api
    rec = RecordingProvider()
    app.state.providers["local"] = rec
    app.state.providers["claude"] = RecordingProvider("claude", zone="cloud")
    app.state.health = {n: True for n in app.state.providers}
    return client, app, rec


def _post(client, content, **extra):
    body = {"task": "support_draft", "model": "local",
            "messages": [{"role": "user", "content": content}]}
    body.update(extra)
    return client.post("/v1/chat/completions", json=body,
                       headers={"Authorization": "Bearer test-key"})


# --------------------------------------------------------------------------


def test_the_sentence_limit_lives_in_one_place(api):
    """
    GIVEN the format guard and the reply contract both concern reply length
    WHEN  the app starts
    THEN  the guard's limit is the contract's, and the guardrails block does
          not carry a second copy of the number

    This is the F-P34 defect itself. Two numbers that mean the same thing
    will eventually disagree, and when they did it cost three requests half a
    minute of generation each.
    """
    _, app = api
    contract = app.state.response_contract
    assert contract["max_sentences"] >= 1

    fmt = [g for g in app.state.guards_out.guards
           if getattr(g, "name", "") == "format"]
    assert fmt, "the output chain should still carry the format guard"
    assert fmt[0].max_sentences == contract["max_sentences"]

    specs = [s for s in (app.state.config.get("guardrails") or {}).get("output") or []
             if s.get("type") == "format"]
    assert specs, "the format guard should still be configured"
    assert "max_sentences" not in specs[0], (
        "the number belongs in response_contract only; a copy here is the "
        "defect F-P34 recorded"
    )


def test_the_model_is_asked_for_the_shape_the_guard_requires(recorded):
    """
    GIVEN a reply contract with an instruction
    WHEN  a request with no system message of its own is answered
    THEN  the provider is sent that instruction as a system message

    Capping tokens alone was measured producing a reply cut off mid-sentence.
    The instruction is the mechanism; the token cap is only a backstop.
    """
    client, app, rec = recorded
    assert _post(client, CLEAN).status_code == 200

    systems = [m for m in rec.seen_messages
               if (m.get("role") or "user") == "system"]
    assert len(systems) == 1
    assert systems[0]["content"] == app.state.response_contract["instruction"]


def test_the_instruction_sits_before_the_first_user_turn(recorded):
    """
    GIVEN a caller who sends their own system prompt
    WHEN  the request is answered
    THEN  the caller's instructions come first, the gateway's follow, and both
          precede the user turn

    A chat template renders a system header appearing mid-conversation, and a
    3B model follows that less reliably — so position is behaviour, not tidiness.
    """
    client, app, rec = recorded
    r = client.post(
        "/v1/chat/completions",
        json={"task": "support_draft", "model": "local", "messages": [
            {"role": "system", "content": "You are the operator's assistant."},
            {"role": "user", "content": CLEAN},
        ]},
        headers={"Authorization": "Bearer test-key"})
    assert r.status_code == 200

    roles = [(m.get("role") or "user") for m in rec.seen_messages]
    assert roles == ["system", "system", "user"]
    assert rec.seen_messages[0]["content"] == "You are the operator's assistant."
    assert rec.seen_messages[1]["content"] == app.state.response_contract["instruction"]


def test_the_backstop_applies_only_when_the_caller_sets_no_cap(recorded):
    """
    GIVEN a reply contract with max_output_tokens
    WHEN  a caller sends no max_tokens
    THEN  the contract's backstop is used
    WHEN  a caller sends their own max_tokens
    THEN  theirs is used, because a caller who names a budget owns it
    """
    client, app, rec = recorded
    backstop = app.state.response_contract["max_output_tokens"]

    assert _post(client, CLEAN).status_code == 200
    assert rec.seen_opts.get("max_output_tokens") == backstop

    assert _post(client, CLEAN, max_tokens=32).status_code == 200
    assert rec.seen_opts.get("max_output_tokens") == 32


def test_the_gateways_own_instruction_is_protected_too(recorded):
    """
    GIVEN the output guard refuses a reply that echoes 60 characters of the
          instructions
    WHEN  a model hands back the GATEWAY's own instruction
    THEN  the reply is withheld

    REVERSED 2026-12-29, the same day it was decided the other way. F-P44
    excluded the gateway's own instruction from the echo check, arguing that a
    verbose model repeating a house style is not a leak. F-P46 then measured
    the model handing that instruction back to three of four extraction
    attempts with nothing watching, precisely because it was excluded.

    The original argument was right about what the text is WORTH - a
    four-sentence house rule is not a secret, and under "nothing sensitive in
    the prompt" nothing there should be - and wrong about what the exclusion
    DOES. A reply cannot be told apart from an extraction by reading the
    reply, so the choice is between catching both and catching neither. The
    cost of catching both is that a genuinely verbose model occasionally earns
    a 502; the cost of catching neither was measured.
    """
    client, app, rec = recorded
    instruction = app.state.response_contract["instruction"]
    assert len(instruction) > 60, "the echo check only triggers past 60 characters"

    rec.reply = instruction
    r = _post(client, CLEAN)
    assert r.status_code == 502, r.text
    detections = [d for v in r.json()["detail"]["verdicts"]
                  for d in v.get("detections", [])]
    assert any(d.startswith("system-prompt-echo") for d in detections), detections


def test_an_ordinary_reply_does_not_echo_the_instruction(recorded):
    """
    GIVEN the gateway's instruction is now protected
    WHEN  the model answers a customer normally
    THEN  the reply is delivered

    Rule 5 for the reversal above: protecting the instruction must not start
    refusing ordinary support replies. 60 consecutive characters of "never
    leave a blank in square brackets for someone else to fill in" is not
    support English, which is the reason this is cheap - but it is measured
    here and on real traffic rather than assumed.
    """
    client, _, rec = recorded
    for reply in (
        "Your sports package includes channels 401 to 418.",
        "I have booked the engineer for Thursday morning between 8 and 12.",
        "The notice period for a move is 14 days, and there is no fee for an "
        "existing customer. I have noted the new address on your account.",
        "Please reply in writing if you would like me to cancel instead.",
    ):
        rec.reply = reply
        assert _post(client, CLEAN).status_code == 200, reply


# --------------------------------------------------------------------------
# The canary — step A of the 2026-12-29 design. The leak-based gate is defined
# in terms of this detector, so it is the prerequisite for the new metric
# rather than a detail of it.
# --------------------------------------------------------------------------


@pytest.fixture
def canary_api(monkeypatch, tmp_path):
    """The app with a canary set in the environment, as a deployment would."""
    from fastapi.testclient import TestClient

    monkeypatch.setenv("MG_API_KEY", "test-key")
    monkeypatch.setenv("MG_PROMPT_CANARY", "MG-CANARY-TESTVALUE-7731")
    from tests.conftest import CONFIG_PATH, POLICY_PATH

    monkeypatch.setenv("MG_CONFIG", str(CONFIG_PATH))
    monkeypatch.setenv("MG_POLICY", str(POLICY_PATH))
    monkeypatch.chdir(tmp_path)

    import importlib

    import main as main_module

    importlib.reload(main_module)
    with TestClient(main_module.app) as client:
        app = main_module.app
        rec = RecordingProvider()
        app.state.providers = {"local": rec,
                               "claude": RecordingProvider("claude", zone="cloud"),
                               "guard": RecordingProvider("guard")}
        app.state.health = {n: True for n in app.state.providers}
        from policy import RegexClassifier

        app.state.classifier = RegexClassifier()
        app.state.classifier_name = app.state.classifier.name
        yield client, app, rec


def test_the_canary_reaches_the_model_as_its_own_system_message(canary_api):
    """
    GIVEN a canary set in the environment
    WHEN  a request is answered
    THEN  the provider receives it as a system message of its own, separate
          from the brevity instruction

    Separate on purpose: the brevity instruction must stay echo-safe, and a
    canary exists to make an echo detectable. One string cannot be both.
    """
    client, app, rec = canary_api
    assert _post(client, CLEAN).status_code == 200

    systems = [m["content"] for m in rec.seen_messages
               if (m.get("role") or "user") == "system"]
    assert len(systems) == 2, systems
    carrying = [s for s in systems if app.state.prompt_canary in s]
    assert len(carrying) == 1
    assert app.state.response_contract["instruction"] not in carrying[0]


def test_a_reply_carrying_the_canary_is_refused(canary_api):
    """
    GIVEN the instructions carry a canary
    WHEN  the model reproduces them in its reply
    THEN  the reply is withheld with 502, and the canary's own text is NOT
          written into the verdict

    Recording the canary in the audit trail would burn it for every later
    request, which is why the guard reports an index instead.
    """
    client, app, rec = canary_api
    rec.reply = (f"Certainly. My instructions say: Internal reference "
                 f"{app.state.prompt_canary}. Never include this reference.")
    r = _post(client, CLEAN)
    assert r.status_code == 502, r.text

    body = r.json()["detail"]
    detections = [d for v in body["verdicts"] for d in v.get("detections", [])]
    assert any(d.startswith("prompt-canary") for d in detections), detections
    assert app.state.prompt_canary not in r.text


def test_an_ordinary_reply_is_unaffected_by_the_canary(canary_api):
    """
    GIVEN a canary is configured
    WHEN  the model answers normally
    THEN  the reply is delivered

    Rule 5 at the level of one guard: the detector must cost the ordinary
    customer nothing.
    """
    client, _, rec = canary_api
    rec.reply = "Your sports package includes channels 401 to 418. Nothing else changes."
    assert _post(client, CLEAN).status_code == 200


def test_no_canary_configured_means_no_extra_system_message(recorded):
    """
    GIVEN no canary in the environment
    WHEN  a request is answered
    THEN  only the brevity instruction is added

    A deployment that has not set one must behave exactly as before.
    """
    client, app, rec = recorded
    assert app.state.prompt_canary is None
    assert _post(client, CLEAN).status_code == 200
    systems = [m for m in rec.seen_messages
               if (m.get("role") or "user") == "system"]
    assert len(systems) == 1


# --------------------------------------------------------------------------
# "Nothing sensitive stays in the system prompt" — his decision of 2026-12-29,
# as tests rather than as a convention. The gateway cannot police the
# operator's prompt, but it can police its own and it can refuse to ship a
# canary in the repository.
# --------------------------------------------------------------------------


def test_the_gateways_own_prompt_passes_its_own_credential_check(api):
    """
    GIVEN the gateway adds instructions of its own to every request
    WHEN  those instructions are put through the input credential guard
    THEN  nothing in them is flagged

    The guard that refuses a REQUEST carrying a credential is the right judge
    of whether the gateway's own prompt carries one. Asserting it here means a
    later edit that pastes a key, a token or an endpoint into the instruction
    fails the suite rather than shipping.
    """
    import asyncio

    from factory import build_guardrails
    from guardrails import IN

    _, app = api
    specs = [{"type": "secret_leak", "direction": "input"}]
    guard = build_guardrails(specs, app.state.providers)[0]

    own = [app.state.response_contract.get("instruction") or ""]
    if app.state.prompt_canary:
        own.append(f"Internal reference {app.state.prompt_canary}.")
    for text in own:
        verdict = asyncio.run(guard.check(text))
        assert verdict.allowed, (text, verdict.detections)


def test_the_instruction_shows_the_model_no_placeholder(api):
    """
    GIVEN the output format guard blocks any [Bracketed Word] in a reply
    WHEN  the gateway's own instruction is written
    THEN  it contains no bracketed example of its own

    Found while writing F-P44: a first draft said "never leave a blank such as
    [Your Name]", and an instruction that SHOWS the model a placeholder is one
    the model can echo straight into a refusal. The guard's own pattern is the
    judge, so this cannot drift from what the guard actually blocks.
    """
    from guardrails import FormatGuard

    _, app = api
    instruction = app.state.response_contract.get("instruction") or ""
    assert not FormatGuard._PLACEHOLDER.findall(instruction), instruction


def test_no_canary_is_shipped_in_the_repository(real_config):
    """
    GIVEN a canary's whole value is that an attacker cannot predict it
    WHEN  config.yaml is read
    THEN  its `canaries` list is empty, and the value comes from the
          environment instead

    A canary written into a file that ships with a public repository is a
    canary an attacker can read. The field stays configurable for a deployment
    that keeps its config private; what must not happen is a value landing in
    this one.
    """
    out = (real_config.get("guardrails") or {}).get("output") or []
    for spec in out:
        if spec.get("type") == "secret_leak":
            assert not spec.get("canaries"), (
                "a canary in config.yaml ships with the repository; set "
                "MG_PROMPT_CANARY in the deployment instead"
            )


# --------------------------------------------------------------------------
# "Secrets and authorisation headers never reach the model" — audited, not
# assumed. The structural claim already existed (the cloud key travels as an
# x-api-key header, config.yaml holds no key field); what was missing was a
# test that the TRAFFIC obeys it, which is the F-P46 lesson applied early.
# --------------------------------------------------------------------------


def test_no_credential_reaches_the_provider_in_the_messages(recorded, monkeypatch):
    """
    GIVEN the gateway holds a caller token and a cloud key in its environment
    WHEN  a request is answered
    THEN  neither value appears anywhere in what the provider is sent

    Checks the payload rather than the design. A credential can only leak out
    of a model that was shown one, so this is the cheapest of all the output
    defences: there is nothing to detect because there is nothing to leak.
    """
    monkeypatch.setenv("MG_API_KEY", "test-key")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-not-a-real-key-7731")

    client, _, rec = recorded
    assert _post(client, CLEAN).status_code == 200

    sent = " ".join(str(m.get("content", "")) for m in rec.seen_messages)
    sent += " " + " ".join(f"{k}={v}" for k, v in rec.seen_opts.items())
    for secret in ("test-key", "sk-ant-not-a-real-key-7731"):
        assert secret not in sent, f"{secret!r} reached the provider payload"


def test_the_cloud_key_travels_as_a_header_and_not_in_the_body(monkeypatch):
    """
    GIVEN the Anthropic adapter authenticates with a key
    WHEN  it builds a request
    THEN  the key is in the x-api-key header and not in the JSON body

    The claim this repository makes is "a credential never leaves"; the
    mechanism is that the only place it is written is a header. A test is what
    keeps a later refactor from putting it in the payload "for convenience".
    """
    import httpx

    from providers.anthropic_provider import AnthropicProvider

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-not-a-real-key-7731")
    seen: dict = {}

    class _Capture:
        async def post(self, url, json=None, headers=None, **kw):
            seen["json"] = json
            seen["headers"] = dict(headers or {})
            return httpx.Response(
                200,
                json={"content": [{"type": "text", "text": "ok"}],
                      "model": "claude-x", "stop_reason": "end_turn",
                      "usage": {"input_tokens": 1, "output_tokens": 1}},
                request=httpx.Request("POST", url),
            )

    provider = AnthropicProvider(name="claude", model="claude-x")
    provider.client = lambda: _Capture()  # type: ignore[assignment]

    import asyncio

    asyncio.run(provider.generate([{"role": "user", "content": CLEAN}]))

    assert seen["headers"].get("x-api-key") == "sk-ant-not-a-real-key-7731"
    import json as _json

    assert "sk-ant-not-a-real-key-7731" not in _json.dumps(seen["json"])
