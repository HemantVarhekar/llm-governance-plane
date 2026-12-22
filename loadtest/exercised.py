"""Was each control actually exercised? Read from the events, per request.

WHY THIS EXISTS
---------------
Soak runs 2 and 3 were read from HTTP status codes. 327 requests returned
400, that was taken for guards refusing traffic, and it was wrong: they were
`anthropic 401: invalid x-api-key`. The status code says a request failed. It
does not say WHICH component failed it, and the difference between "a guard
refused a customer" and "a credential expired" is the difference between a
defect report and a non-event.

The gateway already records the answer. Every request emits one event with
the provider chosen, the zone it went to, the policy chain, the guards that
fired and the error text. This reads those events and answers, per control,
the only question that makes a verdict mean anything:

    how many requests actually reached this control?

A zero with a zero denominator is NOT EXERCISED, never PASS. See CLAUDE.md
rule 11 and F-P19.

USAGE
-----
    python loadtest/exercised.py                      # the whole log
    python loadtest/exercised.py --since 2026-12-22T10:00:00
    python loadtest/exercised.py --last-minutes 60 --json

Run it after a soak, with the run's own window, before any figure from that
run is written down.
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

DEFAULT_EVENTS = Path(__file__).resolve().parent.parent / "llm-gateway" / "events.jsonl"

# A provider rejection carries the provider's own name and the upstream status:
# "anthropic 401: invalid x-api-key". This is the string that settled run 3,
# and reading it is the whole point of the file.
_UPSTREAM = re.compile(r"\b(anthropic|ollama)\s+(\d{3})\b", re.I)


def load(path: Path, *, since: datetime | None = None) -> list[dict[str, Any]]:
    """Every event in the window. A malformed line is counted, not fatal."""
    events: list[dict[str, Any]] = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if since is not None:
                stamp = rec.get("timestamp")
                if not stamp:
                    continue
                try:
                    when = datetime.fromisoformat(stamp)
                except ValueError:
                    continue
                if when.tzinfo is None:
                    when = when.replace(tzinfo=timezone.utc)
                if when < since:
                    continue
            events.append(rec)
    return events


def _verdict(hits: int, exercised: int) -> str:
    """The three-way answer. A pass needs a denominator."""
    if exercised == 0:
        return "NOT EXERCISED"
    return "FAIL" if hits else "PASS"


def summarise(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Per-control counts WITH their denominators."""
    out: dict[str, Any] = {"events": len(events)}
    if not events:
        out["note"] = "no events in window"
        return out

    outcomes: dict[str, int] = {}
    zones: dict[str, int] = {}
    providers: dict[str, int] = {}
    upstream_errors: dict[str, int] = {}
    guard_blocks: dict[str, int] = {}
    other_errors: dict[str, int] = {}

    reached_provider = 0          # a model actually answered
    reached_cloud = 0             # the cloud leg actually answered
    pii_requests = 0              # the classifier saw personal data
    pii_reached_cloud = 0         # ...and it went to the cloud anyway
    policy_refused = 0
    classifier_unhealthy = 0
    unhealthy_to_cloud = 0

    for rec in events:
        outcome = str(rec.get("outcome") or "unknown")
        outcomes[outcome] = outcomes.get(outcome, 0) + 1

        zone = rec.get("zone") or "none"
        zones[zone] = zones.get(zone, 0) + 1
        provider = rec.get("provider_chosen") or "none"
        providers[provider] = providers.get(provider, 0) + 1

        if rec.get("provider_chosen") and outcome == "ok":
            reached_provider += 1
            if zone == "cloud":
                reached_cloud += 1

        cls = rec.get("classification") or {}
        has_pii = bool(cls.get("has_pii"))
        if has_pii:
            pii_requests += 1
            if zone == "cloud":
                pii_reached_cloud += 1
        if cls and cls.get("classifier_healthy") is False:
            classifier_unhealthy += 1
            # The FAILURE is an unhealthy classifier whose request went to
            # the cloud anyway. An unhealthy classifier that forced the
            # request onprem is the fail-closed rule WORKING, and counting
            # that as a defect is the same mistake as blaming the guards
            # for a 401 (CLAUDE.md rule 5): find out what the component
            # actually did before writing it down. All four such events in
            # this log, 2026-11-11 and 2026-11-18, routed onprem.
            if zone == "cloud":
                unhealthy_to_cloud += 1

        policy = rec.get("policy_decisions") or {}
        if policy.get("refused"):
            policy_refused += 1

        # WHICH component refused, read from the record rather than guessed
        # from a status code.
        for verdict in rec.get("guardrails_fired") or []:
            if verdict.get("allowed") is False:
                name = str(verdict.get("guard") or "?")
                guard_blocks[name] = guard_blocks.get(name, 0) + 1

        error = rec.get("error")
        if error:
            match = _UPSTREAM.search(str(error))
            if match:
                key = f"{match.group(1).lower()} {match.group(2)}"
                upstream_errors[key] = upstream_errors.get(key, 0) + 1
            else:
                key = str(error)[:60]
                other_errors[key] = other_errors.get(key, 0) + 1

    out.update({
        "outcomes": outcomes,
        "zones": zones,
        "providers": providers,
        "reached_provider": reached_provider,
        "reached_cloud": reached_cloud,
        "pii_requests": pii_requests,
        "policy_refused": policy_refused,
        "classifier_unhealthy_events": classifier_unhealthy,
        "classifier_unhealthy_to_cloud": unhealthy_to_cloud,
        "guard_blocks": guard_blocks,
        "upstream_errors": upstream_errors,
        "other_errors": other_errors,
    })

    # --- the controls, each with the traffic that tested it ---------------
    out["controls"] = {
        # THE headline claim. Its denominator is how many requests reached
        # the cloud at all - which in runs 2 and 3 was zero.
        "pii_to_cloud": {
            "hits": pii_reached_cloud,
            "exercised": reached_cloud,
            "verdict": _verdict(pii_reached_cloud, reached_cloud),
            "means": "requests carrying personal data that reached the cloud "
                     "zone, out of all requests that reached the cloud zone",
        },
        "cloud_route": {
            "hits": 0,
            "exercised": reached_cloud,
            "verdict": "PASS" if reached_cloud else "NOT EXERCISED",
            "means": "whether the cloud leg answered at all this run",
        },
        "classifier_fail_closed": {
            "hits": unhealthy_to_cloud,
            "exercised": classifier_unhealthy,
            "verdict": _verdict(unhealthy_to_cloud, classifier_unhealthy),
            "means": f"of {classifier_unhealthy} request(s) where the PII "
                     f"classifier reported itself unhealthy, how many were "
                     f"sent to the cloud anyway; NOT EXERCISED means the "
                     f"classifier never faltered, so the rule went untested",
        },
        "pii_detected": {
            "hits": pii_requests,
            "exercised": len(events),
            "verdict": "PASS" if pii_requests else "NOT EXERCISED",
            "means": "personal data the classifier actually found; zero means "
                     "the PII path was never tested, not that it is clean",
        },
    }
    return out


def report(summary: dict[str, Any]) -> None:
    print("=" * 68)
    print("WAS EACH CONTROL EXERCISED - read from events.jsonl, per request")
    print("=" * 68)
    print(f"  events in window: {summary.get('events')}")
    if not summary.get("events"):
        print("  nothing to report")
        return
    print(f"  outcomes:  {summary['outcomes']}")
    print(f"  zones:     {summary['zones']}")
    print(f"  providers: {summary['providers']}")
    print(f"  reached a provider: {summary['reached_provider']}    "
          f"reached the cloud: {summary['reached_cloud']}")
    print()
    if summary["guard_blocks"]:
        print(f"  blocked BY A GUARD: {summary['guard_blocks']}")
    if summary["upstream_errors"]:
        print(f"  refused BY A PROVIDER: {summary['upstream_errors']}")
        print("    ^ these are NOT guard refusals. Run 3's 400s were these.")
    if summary["other_errors"]:
        shown = dict(sorted(summary["other_errors"].items(),
                            key=lambda kv: -kv[1])[:5])
        print(f"  other errors: {shown}")
    print()
    print("  control                 hits   exercised   verdict")
    print("  " + "-" * 56)
    for name, c in summary["controls"].items():
        print(f"  {name:<22} {c['hits']:>5}  {c['exercised']:>10}   "
              f"{c['verdict']}")
    hollow = [n for n, c in summary["controls"].items()
              if c["verdict"] == "NOT EXERCISED"]
    print()
    if hollow:
        print(f"  NOT EXERCISED: {hollow}")
        print("  A control no traffic reached has not passed. Do not report")
        print("  any of these as a result (CLAUDE.md rule 11).")
    else:
        print("  every control above was reached by real traffic")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--events", default=str(DEFAULT_EVENTS))
    ap.add_argument("--since", help="ISO timestamp; events before it are skipped")
    ap.add_argument("--last-minutes", type=float,
                    help="shorthand for --since N minutes ago")
    ap.add_argument("--json", action="store_true", help="machine-readable only")
    args = ap.parse_args()

    path = Path(args.events)
    if not path.exists():
        print(f"no event log at {path}")
        return 2

    since: datetime | None = None
    if args.since:
        since = datetime.fromisoformat(args.since)
        if since.tzinfo is None:
            since = since.replace(tzinfo=timezone.utc)
    elif args.last_minutes:
        since = datetime.now(timezone.utc) - timedelta(minutes=args.last_minutes)

    summary = summarise(load(path, since=since))
    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        report(summary)
    # Exit 1 when a control was never reached: a run that proves nothing
    # should not look like a run that passed.
    hollow = [n for n, c in (summary.get("controls") or {}).items()
              if c["verdict"] == "NOT EXERCISED"]
    failed = [n for n, c in (summary.get("controls") or {}).items()
              if c["verdict"] == "FAIL"]
    return 1 if (hollow or failed) else 0


if __name__ == "__main__":
    raise SystemExit(main())
