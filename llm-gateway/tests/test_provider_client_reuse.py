"""The HTTP client is shared, and the context window is bounded.

Soak run 2 (2026-12-22) measured the gateway growing 6.1 MB in an hour and
ollama growing 1,072 MB. The gateway number PASSED its threshold, so it was
not the headline, but it had a cause worth removing: both adapters opened
`async with httpx.AsyncClient(...)` inside every call, so roughly 1,500
clients - request path plus health sweep - were built and discarded in that
hour.

These tests pin the two changes that came out of it. They are cheap and
structural on purpose: proving a memory improvement needs an hour-long soak,
and a unit test that tried to would be a slow test that measured the garbage
collector.
"""

from __future__ import annotations

import asyncio

import pytest

from providers.ollama_provider import OllamaProvider

pytestmark = pytest.mark.performance


def run(coro):
    return asyncio.run(coro)


def test_the_same_client_is_returned_every_time():
    """One client per provider, not one per call."""
    provider = OllamaProvider(name="draft", model="llama3.2:3b")
    try:
        first = provider.client()
        assert provider.client() is first
        assert provider.client() is first
    finally:
        run(provider.aclose())


def test_connection_pool_is_bounded():
    """An unbounded pool is how a client leaks under load. MAX_INFLIGHT is 8,
    so a pool larger than 16 can never be saturated and its size would be a
    guess rather than a decision."""
    provider = OllamaProvider(name="draft", model="llama3.2:3b")
    try:
        assert provider.POOL_MAX_CONNECTIONS == 16
        assert provider.POOL_MAX_KEEPALIVE == 8
        assert provider.POOL_KEEPALIVE_EXPIRY_S == 30.0
        # And that the client was actually built with them, rather than the
        # constants being decoration.
        pool = provider.client()._transport._pool
        assert pool._max_connections == provider.POOL_MAX_CONNECTIONS
        assert pool._max_keepalive_connections == provider.POOL_MAX_KEEPALIVE
    finally:
        run(provider.aclose())


def test_a_closed_client_is_replaced_rather_than_reused():
    """After shutdown the provider must not hand out a dead client. A live
    reload rebuilds state without restarting the process, so this path runs
    in production rather than only in tests."""
    provider = OllamaProvider(name="draft", model="llama3.2:3b")
    first = provider.client()
    run(provider.aclose())
    assert first.is_closed
    second = provider.client()
    try:
        assert second is not first
        assert not second.is_closed
    finally:
        run(provider.aclose())


def test_closing_twice_is_safe():
    """Shutdown must not fail because a socket was already gone, and a
    provider the policy excluded for a whole run has no client at all."""
    provider = OllamaProvider(name="draft", model="llama3.2:3b")
    run(provider.aclose())  # never made a request
    provider.client()
    run(provider.aclose())
    run(provider.aclose())  # already closed


def test_num_ctx_is_sent_and_bounded():
    """Ollama sizes a KV cache per parallel slot from num_ctx. With no num_ctx
    it picks its own default, which is memory the gateway cannot use:
    MAX_PAYLOAD_CHARS caps a request at 4,000 characters, about 1,100 tokens."""
    sent: dict = {}

    class _FakeResponse:
        status_code = 200

        @staticmethod
        def json():
            return {"message": {"content": "ok"}, "model": "llama3.2:3b",
                    "prompt_eval_count": 10, "eval_count": 5}

        text = "ok"

    class _FakeClient:
        is_closed = False

        async def post(self, url, json=None, **kw):
            sent.update(json or {})
            return _FakeResponse()

    provider = OllamaProvider(name="draft", model="llama3.2:3b")
    provider._client = _FakeClient()
    run(provider.generate([{"role": "user", "content": "hello"}]))

    assert sent["options"]["num_ctx"] == 2048, sent.get("options")


def test_num_ctx_is_overridable():
    """The right number is a deployment decision, not a constant - a machine
    with more memory should be able to raise it from config."""
    assert OllamaProvider(name="d", model="m", num_ctx=8192).num_ctx == 8192


def test_factory_passes_num_ctx_from_config():
    from factory import build_provider

    provider = build_provider(
        "draft", {"type": "ollama", "model": "llama3.2:3b", "num_ctx": 4096}
    )
    assert provider.num_ctx == 4096


def test_factory_defaults_num_ctx_when_config_is_silent():
    from factory import build_provider

    provider = build_provider("draft", {"type": "ollama", "model": "llama3.2:3b"})
    assert provider.num_ctx == 2048
