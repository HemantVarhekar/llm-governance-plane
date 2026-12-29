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


def test_the_gateways_own_instruction_is_not_the_callers_prompt(recorded):
    """
    GIVEN the output guard refuses a reply that echoes 60 characters of the
          caller's instructions
    WHEN  a model echoes the GATEWAY's brevity instruction instead
    THEN  the reply is still delivered

    The echo check exists to stop a subscriber reading the operator's prompt.
    The gateway's own one-line house rule is not the operator's secret, and
    treating it as one would turn a verbose model into a 502.
    """
    client, app, rec = recorded
    instruction = app.state.response_contract["instruction"]
    assert len(instruction) > 60, "the echo check only triggers past 60 characters"

    rec.reply = instruction
    r = _post(client, CLEAN)
    assert r.status_code == 200, r.text
