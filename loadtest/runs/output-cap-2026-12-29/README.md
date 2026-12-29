# The output cap, measured — 2026-12-29

The raw arms behind F-P44. Every figure here came from HTTP requests to the
gateway running on 127.0.0.1:8000, not from the test suite.

| file | what it is |
|---|---|
| `cap_probe.py` | the probe. Forces `model: "local"` so the on-prem path is what is measured, and reads sentences, completion tokens and whether the reply ends on a full stop |
| `cap-before.json` | 10 requests, no instruction and no cap — 5 `pii` and 5 `ordinary` short-band entries |
| `cap-after.json` | the same 10 with `response_contract` applied |
| `cap-after-fp.json` | all 32 ordinary and borderline entries, every band, capped — the rule 5 axis |

The gateway was restarted between the before and after arms, and
`/healthz` was read each time to confirm all four input guards and both output
guards were loaded. `loadtest/preflight.py --allow-stub` reported PASS against
the same process.

**Read `cap-after-fp.json` for the cost, not just the win.** `ord-l-05` is
7 sentences, 192 completion tokens — the backstop exactly — and
`ends_full_stop: false`. One reply in 31 reached the customer as a fragment.
