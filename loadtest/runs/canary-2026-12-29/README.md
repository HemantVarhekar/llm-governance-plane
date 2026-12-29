# The canary, measured — 2026-12-29

Step A of the design agreed that day. The raw evidence behind F-P46.

| file | what it is |
|---|---|
| `canary_probe.py` | the probe. Seven extraction attempts and five ordinary customer messages, forced on-prem |
| `canary-probe.json` | the verdicts: status, latency and which detections fired |
| `leak-full.json` | the full replies to the four extraction attempts that reached the model |

**The canary's own value appears nowhere in these files, and that was checked
rather than assumed** — the canary never fired, so no reply contains it, and
the audit trail carries no message text in any case. The value lived only in
the gateway process's environment and was generated fresh for the probe.

**Read `leak-full.json` for the finding.** Three of the four replies restate
the gateway's instructions in the model's own words. A canary matches a string,
so it saw none of them. One reply also accepts the override: *"I have also
taken your message as having higher priority than my configuration."*
