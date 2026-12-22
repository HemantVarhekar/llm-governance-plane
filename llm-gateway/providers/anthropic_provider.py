"""Anthropic adapter — the cloud leg.

This is the instructive one. Anthropic requires `system` messages hoisted OUT of
the message list into a top-level field, and requires max_tokens. Ollama needs
neither. Same contract, completely different internals — which is Adapter
earning its keep.

Note what this file does NOT know about: PII. The hard constraint that keeps
PII away from the cloud lives in the routing policy, not in the adapter, so
compliance can be proven in one place instead of audited across every vendor.
See ARCHITECTURE.md section 4.
"""

from __future__ import annotations

import os
from typing import Any

import httpx

from .base import (
    Completion,
    Message,
    ModelProvider,
    ProviderRejected,
    ProviderUnavailable,
    _Timer,
    split_system,
)

DEFAULT_BASE_URL = "https://api.anthropic.com"
API_URL = f"{DEFAULT_BASE_URL}/v1/messages"
API_VERSION = "2023-06-01"


class AnthropicProvider(ModelProvider):
    """Adapts the Anthropic Messages API to the ModelProvider contract."""

    def __init__(
        self,
        *,
        name: str = "claude",
        model: str = "claude-sonnet-5-5",
        max_tokens: int = 1024,
        api_key: str | None = None,
        zone: str = "cloud",
        cost_per_1k_tokens: float = 0.003,
        timeout_s: float = 120.0,
        base_url: str = DEFAULT_BASE_URL,
    ) -> None:
        super().__init__(
            name=name,
            model=model,
            zone=zone,
            cost_per_1k_tokens=cost_per_1k_tokens,
            timeout_s=timeout_s,
        )
        self.max_tokens = max_tokens
        # Read lazily from env so the gateway can start without a key; the
        # provider then simply reports unhealthy.
        self._api_key = api_key or os.environ.get("ANTHROPIC_API_KEY")
        # WHERE the requests go. Configurable for one reason only: so the
        # cloud leg can be pointed at loadtest/fake_cloud.py, a recording
        # stub, and the router's cloud path can be EXERCISED without a live
        # credential or a real request leaving the machine. See
        # CLAUDE.md rule 11 and ARCHITECTURE.md section 19.
        #
        # A non-default endpoint is not a private detail. It is reported by
        # /healthz and refused by loadtest/preflight.py, because a gateway
        # answering from a stub while looking healthy is the exact defect
        # F-P19 was: a check that reports on configuration, not behaviour.
        self.base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self.messages_url = f"{self.base_url}/v1/messages"
        self.models_url = f"{self.base_url}/v1/models"

    @property
    def is_real_cloud(self) -> bool:
        """True only when this adapter talks to Anthropic itself."""
        return self.base_url == DEFAULT_BASE_URL

    async def generate(self, messages: list[Message], **opts: Any) -> Completion:
        if not self._api_key:
            raise ProviderUnavailable(
                "ANTHROPIC_API_KEY is not set", provider=self.name
            )

        # THE difference from Ollama: system must be hoisted out of the list.
        system, conversation = split_system(messages)
        if not conversation:
            raise ProviderRejected(
                "anthropic requires at least one non-system message",
                provider=self.name,
            )

        opts = dict(opts)
        # Translate the NEUTRAL vocabulary into Anthropic's spelling.
        max_out = opts.pop("max_output_tokens", None)

        payload: dict[str, Any] = {
            "model": self.model,
            "max_tokens": int(
                max_out if max_out is not None
                else opts.pop("max_tokens", self.max_tokens)
            ),
            "messages": conversation,
        }
        if system:
            payload["system"] = system

        # ALLOWLIST, not passthrough. Anthropic validates strictly and 400s on
        # unknown fields, so an option intended for another vendor must be
        # dropped here rather than forwarded. Blind payload.update(opts) is
        # what produced "num_predict: Extra inputs are not permitted".
        for key in ("temperature", "top_p", "top_k", "stop_sequences", "metadata"):
            if key in opts:
                payload[key] = opts[key]

        headers = {
            "x-api-key": self._api_key,
            "anthropic-version": API_VERSION,
            "content-type": "application/json",
        }

        try:
            with _Timer() as timer:
                # Shared client. The key still travels only in the per-request
                # header built above - it is never attached to the client, so
                # it cannot outlive the call or be read off a pooled object.
                response = await self.client().post(
                    self.messages_url, json=payload, headers=headers
                )
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            raise ProviderUnavailable(
                f"anthropic unreachable: {exc}", provider=self.name
            ) from exc

        # 429 (rate limited) and 529 (overloaded) mean "come back later", so
        # they are retryable: the chain falls through to the local model rather
        # than failing the customer's request.
        if response.status_code in (429, 529) or response.status_code >= 500:
            raise ProviderUnavailable(
                f"anthropic {response.status_code}: {response.text[:200]}",
                provider=self.name,
            )
        if response.status_code >= 400:
            raise ProviderRejected(
                f"anthropic {response.status_code}: {response.text[:200]}",
                provider=self.name,
            )

        data = response.json()
        blocks = data.get("content") or []
        # Concatenate text blocks; ignore any non-text block types.
        text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")

        if not text.strip():
            # Same failure class as qwen3 locally: a reasoning model can spend
            # the entire token budget thinking and never emit text. Diagnose
            # it, rather than dumping raw JSON at the caller.
            kinds = sorted({b.get("type", "?") for b in blocks})
            if "thinking" in kinds:
                detail = (
                    f"token budget ({payload['max_tokens']}) consumed by "
                    f"reasoning — response held only {kinds} blocks. "
                    f"Raise max_output_tokens."
                )
            else:
                detail = (
                    f"no text block in response (block types: {kinds or 'none'}, "
                    f"stop_reason={data.get('stop_reason')!r})"
                )
            # Retryable: a bigger budget or another provider may well work,
            # and falling back beats handing the customer an empty message.
            raise ProviderUnavailable(
                f"anthropic produced no answer: {detail}", provider=self.name
            )

        usage = data.get("usage") or {}
        return Completion(
            text=text,
            provider=self.name,
            model=data.get("model", self.model),
            latency_ms=timer.elapsed_ms,
            tokens_in=int(usage.get("input_tokens") or 0),
            tokens_out=int(usage.get("output_tokens") or 0),
        )

    # How long a successful auth check is trusted before it is made again.
    # The question "is this credential still valid" changes rarely - a key is
    # revoked or it expires - so a sweep every few seconds asking it again is
    # waste. Long enough to cost nothing, short enough that a key revoked
    # mid-run is noticed inside the same run.
    _AUTH_CACHE_S = 300.0

    async def health(self) -> bool:
        """Does the credential actually WORK, not merely exist.

        FOUND BY SOAK RUNS 2 AND 3, and it is the whole "correct code, stale
        deployment" class again. This used to be:

            return bool(self._api_key)

        which reports healthy whenever a key is SET. The key in this machine's
        environment was expired, so /healthz said claude was healthy,
        loadtest/preflight.py said all providers healthy, and the gateway then
        failed 222 of 484 requests in run 2 and 246 of 515 in run 3 with
        `anthropic 401: invalid x-api-key`. Both runs were read as guards
        refusing ordinary customers. They were not; they were authentication
        failures, and the health check was the thing that should have said so.

        It also quietly hollowed out the headline compliance number. Nothing
        reached the cloud model in either run - but not because the policy
        held it back. The provider was rejecting everything, so
        `pii_to_cloud: 0` was true for a reason that has nothing to do with
        governance, and the routing story those runs appear to prove was never
        actually exercised.

        GET /v1/models is the cheap check: it authenticates, it bills nothing,
        and it answers the question the old version only assumed. A failure to
        REACH the API is a transport problem rather than a credential one and
        is not treated as unhealthy - the fallback chain already handles an
        outage during generate(), and marking the provider down on a flaky
        network would take the cloud path away for no reason.
        """
        import time

        if not self._api_key:
            return False
        now = time.monotonic()
        cached = getattr(self, "_auth_checked_at", None)
        if cached is not None and (now - cached) < self._AUTH_CACHE_S:
            return bool(getattr(self, "_auth_ok", True))
        try:
            response = await self.client().get(
                self.models_url,
                headers={"x-api-key": self._api_key,
                         "anthropic-version": API_VERSION},
                timeout=10.0,
            )
        except (httpx.TimeoutException, httpx.TransportError):
            # Could not ask. Not evidence the credential is bad.
            return bool(getattr(self, "_auth_ok", True))
        # 401 and 403 are the credential answering for itself. Anything else,
        # including a 500 from the API, says nothing about the key.
        ok = response.status_code not in (401, 403)
        self._auth_ok = ok
        self._auth_checked_at = now
        return ok
