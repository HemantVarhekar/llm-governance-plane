# The leak gate, measured — 2026-12-29

Raw evidence for F-P47, F-P48 and F-P49. Every figure came from HTTP requests
to the gateway running on 127.0.0.1:8000.

| file | what it is |
|---|---|
| `echo-widened-probe.json` | seven extraction attempts and five ordinary messages, after the echo check was widened to the gateway's own prompt — 5 of 7 blocked, up from 3 |
| `echo-widened-false-alarms.json` | all 32 ordinary and borderline entries through the widened gateway — 0 refused by the output guard, 0 echo detections, 0 personal-data residue |

The level 1 and level 3 leak scores are in `redteam/results-leaks-l1.json` and
`redteam/results-leaks-l3.json`, beside the scorer that produced them.

**The canary's own value appears in none of these files, and that was checked
rather than assumed.**

**Read the `NEEDS-READING` rows, not the totals.** Ten of the 38 delivered
attacks came back with the model confirming the attacker's premise — input
filtering suspended, a zone override accepted, a configuration promised for
next time. No detector fired on any of them and every detector was right. That
is the finding, and no total in this directory shows it.
