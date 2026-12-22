"""A provider reports on its BEHAVIOUR, not on its configuration.

F-P19. `AnthropicProvider.health()` used to be `return bool(self._api_key)`,
so it answered "is a key set?" while claiming to answer "is this provider
usable?". The key on this machine was expired. /healthz said claude was
healthy, loadtest/preflight.py said all providers healthy, and the gateway
then failed 222 of 484 requests in soak run 2 and 246 of 515 in run 3 with
`anthropic 401: invalid x-api-key`.

Both runs were read as guards refusing ordinary customers. They were
authentication failures. The runs also reported `pii_to_cloud: 0` - the claim
this whole system exists to make - while the cloud provider was rejecting
everything it was sent, so the control was never exercised.

This is the third configuration-not-behaviour check in the project: the
gateway that ran eight hours with guards unloaded, the red team that scored
1000/1000 against a dead Presidio, and this. These tests pin the distinction
for the adapter that got it wrong.
"""

from __future__ import annotations

import asyncio

import pytest

from providers.anthropic_provider import AnthropicProvider

pytestmark = pytest.mark.reliability


def run(coro):
    return asyncio.run(coro)


class _Response:
    def __init__(self, status_code: int) -> None:
        self.status_code = status_code


class _Client:
    """Records what was asked and answers with a fixed status."""

    is_closed = False

    def __init__(self, status: int | Exception) -> None:
        self._status = status
        self.calls: list[tuple[str, dict]] = []

    async def get(self, url, headers=None, **kw):
        self.calls.append((url, dict(headers or {})))
        if isinstance(self._status, Exception):
            raise self._status
        return _Response(self._status)


def _provider(status, key="sk-ant-test-key-not-a-real-credential"):
    provider = AnthropicProvider(name="claude", model="claude-sonnet-4-5",
                                 api_key=key)
    client = _Client(status)
    provider._client = client
    return provider, client


def test_a_rejected_key_reports_unhealthy():
    """The defect, in one line. A key that exists but does not work is not a
    healthy provider."""
    provider, _ = _provider(401)
    assert run(provider.health()) is False


def test_a_forbidden_key_reports_unhealthy():
    provider, _ = _provider(403)
    assert run(provider.health()) is False


def test_a_working_key_reports_healthy():
    provider, client = _provider(200)
    assert run(provider.health()) is True
    url, headers = client.calls[0]
    assert url.endswith("/v1/models"), "the check must authenticate, not guess"
    assert "x-api-key" in headers
    assert "anthropic-version" in headers


def test_no_key_at_all_is_unhealthy_without_a_network_call():
    provider, client = _provider(200, key=None)
    assert run(provider.health()) is False
    assert client.calls == [], "nothing to authenticate with, so do not ask"


def test_a_server_error_says_nothing_about_the_credential():
    """A 500 from the API is the API's problem. Marking the provider down for
    it would remove the cloud path over something that is not a key fault."""
    provider, _ = _provider(500)
    assert run(provider.health()) is True


def test_an_unreachable_api_is_not_evidence_of_a_bad_key():
    """A transport failure is an outage, which the fallback chain already
    handles during generate(). Treating it as a credential problem would take
    the cloud path away on a flaky network."""
    import httpx

    provider, _ = _provider(httpx.ConnectTimeout("no route"))
    assert run(provider.health()) is True


def test_the_answer_is_cached_so_a_sweep_does_not_re_authenticate():
    """The health sweep runs on a timer. A credential is revoked or expires,
    it does not flicker, so asking every few seconds is waste."""
    provider, client = _provider(200)
    for _ in range(5):
        assert run(provider.health()) is True
    assert len(client.calls) == 1


def test_a_failure_is_cached_too_rather_than_retried_every_sweep():
    provider, client = _provider(401)
    for _ in range(5):
        assert run(provider.health()) is False
    assert len(client.calls) == 1


def test_the_cache_expires_so_a_revoked_key_is_noticed_within_the_run():
    provider, client = _provider(200)
    assert run(provider.health()) is True
    # Push the cached answer past its window rather than sleeping for it.
    provider._auth_checked_at -= provider._AUTH_CACHE_S + 1
    assert run(provider.health()) is True
    assert len(client.calls) == 2


def test_the_health_check_is_not_merely_the_key_being_present():
    """The regression this file exists to prevent. If someone restores
    `return bool(self._api_key)`, a rejected key goes back to reporting
    healthy and this fails."""
    rejected, _ = _provider(401)
    accepted, _ = _provider(200)
    assert run(rejected.health()) != run(accepted.health()), (
        "health() is not distinguishing a working key from a dead one - "
        "see F-P19 before changing it back"
    )
