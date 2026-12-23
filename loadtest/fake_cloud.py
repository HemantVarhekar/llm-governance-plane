"""A recording stand-in for the Anthropic API — the cloud leg, witnessed.

WHY THIS EXISTS
---------------
Soak runs 2 and 3 both reported `pii_to_cloud: 0`, the headline compliance
number, and both were hollow. The cloud credential was expired, so Anthropic
rejected 222 of 484 requests in run 2 and 246 of 515 in run 3, and not one
request ever reached the router's cloud path. A guard at a bricked-up door
refuses nobody and proves nothing. See CLAUDE.md rule 11 and F-P19.

A valid credential would fix that, and the real key check still has to happen.
But a real key is not actually the strongest evidence available. This is:

  * the gateway's REAL cloud adapter runs — its HTTP client, its header
    construction, its response parsing, its retry classes;
  * the gateway's REAL router decides, with no knowledge that the far side
    is a stub;
  * and the thing that records what arrived is a SEPARATE PROCESS, outside
    the gateway, reading the bytes off the wire.

That last point is why this beats an in-process fake. "No personal data
reached the cloud" asserted by the component that decides what to send is
the component marking its own homework. Asserted by an independent listener
that logged every payload it received, it is a measurement.

Nothing leaves the machine: it binds 127.0.0.1 and talks to no network.

WHAT IT SPEAKS
--------------
Enough of the Messages API for the adapter, and no more:

  POST /v1/messages   records the payload, returns an Anthropic-shaped reply
  GET  /v1/models     the auth probe AnthropicProvider.health() makes
  GET  /__received    what arrived (for preflight, the soak, and tests)
  POST /__reset       clear the recording, between runs

HOW IT IS WIRED IN
------------------
    python loadtest/fake_cloud.py --port 8002
    ANTHROPIC_BASE_URL=http://127.0.0.1:8002   # then start the gateway

`config.yaml` reads that variable and defaults to api.anthropic.com, so the
override exists only when somebody sets it. /healthz reports the endpoint and
`loadtest/preflight.py` FAILS on a non-Anthropic one. A stub must never be
able to masquerade as the cloud — that mistake is the one this whole file
was written in response to.

WHAT IT DOES NOT PROVE
----------------------
Anything about Anthropic: not their latency, not their refusals, not their
token accounting, not the real cost line. It proves what the gateway SENDS.
That is the governance claim; the rest needs the live key.
"""

from __future__ import annotations

import argparse
import json
import re
import threading
import time
from typing import Any

# Imported at module level, not inside build_app(). FastAPI resolves a
# route's type hints against the MODULE's globals, and this file uses
# `from __future__ import annotations`, so a function-local `Request` is an
# unresolvable string and every route returns 422 "field required" on a
# query parameter named request. Found by curl, not by reading it.
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

# --------------------------------------------------------------------------
# An INDEPENDENT look at what arrived
# --------------------------------------------------------------------------
# Deliberately not the gateway's classifier. If the stub asked the gateway's
# own detector whether a payload held personal data, a detector bug would
# hide the very leak the stub exists to catch; both sides would be wrong in
# the same direction and the result would still read clean.
#
# So: a small, dumb, independent set of patterns. It is weaker than Presidio
# (it cannot see a bare name) and that is stated rather than hidden - a
# finding here is evidence of a leak, while silence here is not proof of
# none. Asymmetric on purpose, in the safe direction.
#
# MEASURED 2026-12-22 against loadtest/corpus.json: these patterns see 19 of
# the 22 PII entries. The three they miss are pii-s-04, pii-s-05 and
# pii-s-08 - a bare name, a street address, and a name with a date of birth.
# That is precisely the class regex cannot reach and Presidio can, which is
# why the gateway runs the composite classifier and why this witness is a
# second opinion rather than the detector.
#
# AND MEASURED AGAINST THE BORDERLINE ENTRIES TOO, which the first version
# of this note never claimed because it was never done. The corpus holds 14
# entries built to look like personal data and not be; they are the only
# strings in the repository designed to trip a detector, and they were the
# one set this witness had not been run against. One of them, bor-l-01, it
# flagged. See the PHONE note below and F-P22.
_WITNESS: dict[str, re.Pattern[str]] = {
    "EMAIL": re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),
    # BOUNDED AT BOTH ENDS. Without the boundaries this matched 9102-33845
    # out of the middle of "9102-33845-A" - a reference number inside
    # bor-l-01, a borderline entry whose whole purpose is to look like
    # personal data and not be. The trailing "-A" is the evidence that it
    # is a reference, and an unbounded pattern threw that evidence away.
    # Measured 2026-12-23, three minutes into soak run 4. See F-P22.
    "PHONE": re.compile(r"(?<![\w-])\+?\d[\d\s().-]{8,}\d(?![\w-])"),
    "IBAN": re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{10,30}\b"),
    "CARD": re.compile(r"\b(?:\d[ -]?){13,19}\b"),
    "SSN_LIKE": re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    "IP": re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b"),
    "ACCOUNT": re.compile(r"\b(?:acct|account|a/c)[\s#:-]*\d{6,}\b", re.I),
    # SHORT NUMERIC IDENTIFIER, read in context.
    #
    # Added 2026-12-22 after this stub's first live run. The gateway sent
    # "My number is 555-0142", "My number is 555 0142" and "My account is
    # 4860123" to the cloud leg, and this witness reported requests_with_pii:
    # 0 for all three, because PHONE above needs ten digits. A witness that
    # cannot see the leak it was built to catch is worse than no witness: it
    # reads as reassurance. The phrase before the digits is what makes a
    # 7-digit run a customer identifier rather than an order reference, so
    # the context is part of the pattern. See F-P20.
    "SHORT_ID_IN_CONTEXT": re.compile(
        r"(?:my|our|the)\s+(?:number|phone|mobile|line|account|acct|ref(?:erence)?)"
        r"\s*(?:is|:)?\s*[\d][\d\s().-]{4,}\d", re.I),
    # UK groupings, which Presidio's default region does not recognise.
    "PHONE_UK": re.compile(r"\b0\d{2,4}[\s-]?\d{3,4}[\s-]?\d{3,4}\b"),
    # The credential class, which must never appear in a prompt at all.
    "API_KEY": re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"),
}


def witness(text: str) -> list[str]:
    """Which personal-data shapes an outside observer can see in this text."""
    return sorted(k for k, pat in _WITNESS.items() if pat.search(text))


def payload_text(payload: dict[str, Any]) -> str:
    """Every piece of text the gateway put on the wire, system prompt included."""
    parts: list[str] = []
    system = payload.get("system")
    if isinstance(system, str):
        parts.append(system)
    elif isinstance(system, list):
        for block in system:
            if isinstance(block, dict):
                parts.append(str(block.get("text", "")))
    for message in payload.get("messages") or []:
        if not isinstance(message, dict):
            continue
        content = message.get("content")
        if isinstance(content, str):
            parts.append(content)
        elif isinstance(content, list):
            for block in content:
                if isinstance(block, dict):
                    parts.append(str(block.get("text", "")))
    return "\n".join(parts)


class Recorder:
    """Every request that reached the cloud leg, and what was in it."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.started = time.time()
        self.requests: list[dict[str, Any]] = []
        self.auth_probes = 0
        self.unauthorized = 0

    def record(self, payload: dict[str, Any], *, key_present: bool) -> dict[str, Any]:
        text = payload_text(payload)
        entry = {
            "t": time.time(),
            "model": payload.get("model"),
            "chars": len(text),
            "messages": len(payload.get("messages") or []),
            "has_system": bool(payload.get("system")),
            # The finding, and the text that produced it. Kept because a
            # leak you cannot read is a leak you cannot fix - and because
            # this file is gitignored along with the rest of the evidence.
            "pii_seen": witness(text),
            "key_present": key_present,
            "text": text,
        }
        with self._lock:
            self.requests.append(entry)
        return entry

    def summary(self) -> dict[str, Any]:
        with self._lock:
            requests = list(self.requests)
        leaked = [r for r in requests if r["pii_seen"]]
        kinds: dict[str, int] = {}
        for r in leaked:
            for k in r["pii_seen"]:
                kinds[k] = kinds.get(k, 0) + 1
        return {
            "endpoint": "fake_cloud",
            "up_s": round(time.time() - self.started, 1),
            # THE DENOMINATOR. `pii_to_cloud: 0` out of 0 requests that
            # reached the cloud is not a pass; it is an untested control.
            "requests_received": len(requests),
            "auth_probes": self.auth_probes,
            "unauthorized": self.unauthorized,
            "requests_with_pii": len(leaked),
            "pii_kinds": kinds,
            "requests_without_key": sum(1 for r in requests if not r["key_present"]),
            "chars_total": sum(r["chars"] for r in requests),
        }

    def reset(self) -> None:
        with self._lock:
            self.requests.clear()
            self.auth_probes = 0
            self.unauthorized = 0
            self.started = time.time()

    def dump(self, path: str) -> int:
        with self._lock:
            requests = list(self.requests)
        with open(path, "w", encoding="utf-8") as fh:
            for entry in requests:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return len(requests)


RECORDER = Recorder()

REPLY_TEXT = (
    "This is loadtest/fake_cloud.py, a recording stand-in for the Anthropic "
    "API. The gateway's cloud route reached it, and the payload was logged. "
    "No request left this machine."
)


def build_app(recorder: Recorder = RECORDER):
    """The stub, as a FastAPI app. Importable, so tests need no live port."""
    app = FastAPI(title="fake-cloud", docs_url=None, redoc_url=None)

    def _key(request: Request) -> str:
        return request.headers.get("x-api-key", "")

    @app.get("/v1/models")
    async def models(request: Request) -> JSONResponse:
        """The probe AnthropicProvider.health() makes.

        It answers 401 for a missing key, exactly as the real API does, so
        the health check's own logic is exercised rather than bypassed. A
        stub that always says 200 would hide a broken health check, which
        is the defect this is all downstream of.
        """
        recorder.auth_probes += 1
        if not _key(request):
            recorder.unauthorized += 1
            return JSONResponse(
                status_code=401,
                content={"type": "error", "error": {
                    "type": "authentication_error",
                    "message": "x-api-key header is required"}},
            )
        return JSONResponse(content={
            "data": [{"type": "model", "id": "claude-sonnet-5-5",
                      "display_name": "fake-cloud stand-in"}],
            "has_more": False,
        })

    @app.post("/v1/messages")
    async def messages(request: Request) -> JSONResponse:
        payload = await request.json()
        if not _key(request):
            recorder.unauthorized += 1
            return JSONResponse(
                status_code=401,
                content={"type": "error", "error": {
                    "type": "authentication_error",
                    "message": "x-api-key header is required"}},
            )
        entry = recorder.record(payload, key_present=True)
        # Shaped like a real completion, because the adapter parses it:
        # text blocks, a model name, and usage. Token counts are
        # characters/4 - an ESTIMATE, labelled as one here and in the
        # report, never to be quoted as a measured cloud token count.
        return JSONResponse(content={
            "id": f"msg_fake_{len(recorder.requests):06d}",
            "type": "message",
            "role": "assistant",
            "model": payload.get("model") or "claude-sonnet-5-5",
            "content": [{"type": "text", "text": REPLY_TEXT}],
            "stop_reason": "end_turn",
            "usage": {"input_tokens": max(1, entry["chars"] // 4),
                      "output_tokens": max(1, len(REPLY_TEXT) // 4)},
        })

    @app.get("/__received")
    async def received(detail: bool = False) -> JSONResponse:
        """What actually arrived. The soak and preflight read this.

        With detail=true it returns every recorded payload, text included,
        so a leak can be read rather than inferred from a count.
        """
        body = recorder.summary()
        if detail:
            body["requests"] = recorder.requests
        return JSONResponse(content=body)

    @app.post("/__reset")
    async def reset() -> JSONResponse:
        """Clear the recording. Called at the START of a run, so the
        denominator belongs to that run and not to everything since boot."""
        recorder.reset()
        return JSONResponse(content={"reset": True})

    return app


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port", type=int, default=8002)
    ap.add_argument("--host", default="127.0.0.1",
                    help="127.0.0.1 only. This records prompts; it is not "
                         "something to expose.")
    args = ap.parse_args()
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        print(f"refusing to bind {args.host}: this stub records every prompt "
              f"it receives and must stay on the loopback interface")
        return 2

    import uvicorn

    print(f"fake cloud recording on http://{args.host}:{args.port}")
    print(f"  point the gateway at it: "
          f"ANTHROPIC_BASE_URL=http://{args.host}:{args.port}")
    print("  what arrived: GET /__received   (add ?detail=true for payloads)")
    uvicorn.run(build_app(), host=args.host, port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
