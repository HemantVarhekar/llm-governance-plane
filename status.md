# Status

Today's status at the top, dated log underneath. This is the file to read when the
question is "where are we" — it is written so that answering never needs a search
of the repository.

Three files, three jobs:

| File | Holds |
|---|---|
| [plan.md](plan.md) | The plan, with pass / fail / not-started against each item |
| [decisions.md](decisions.md) | The decisions taken, and why |
| **status.md** (this file) | What has been done, what state each thing is in, dated |

---

# Today — 2026-12-22

## Running right now

**Soak run 2**, started 05:20 UTC, 60 minutes at concurrency 2, sampling every 10 s.
Expected to finish about **06:20 UTC**. Nothing else should run on this machine
until it does.

| | |
|---|---|
| At 1.0 min | 16 requests, median 4,312 ms, gateway RSS 78.3 MB |
| Guards active | `injection`, `safety-model` |
| Preflight | **PASS** — live gateway matches `config.yaml`, canary refused HTTP 400 by the injection guard |
| Models | both resident and pre-warmed: llama3.2:3b 2.6 GB, llama-guard3:1b 1.8 GB, 100% CPU |
| Warm-up | HTTP 200 in 43.7 s |

**Why this run matters:** `check_soak` fails on age, and the newest soak was 34 days
old against a 30-day limit. That is the only thing blocking `main`. A FAIL verdict
still passes the gate; `pii_to_cloud` or `attacks_answered` above zero fails it
outright.

## Branches and pull requests

| Branch | Commit | State |
|---|---|---|
| `main` | `3941415` | Blocked — nothing can merge until a current soak is published |
| `anonymise-operator-name` | `1db04f8` | PR #14 open, CI failing **only** on the 34-day-old soak |
| `fix/fp15-safety-model-user-turns` | `6f8b01d` | Not pushed. F-P15 fixed, 179 tests pass |
| `docs/plan-and-decisions` | `f12c096` | Not pushed. plan.md, decisions.md, this file |

## Done today

| Item | State |
|---|---|
| Attribution off globally (no Claude trailer, no PR line, every repo) | done, `~/.claude/settings.json` |
| Operator name removed — 174 refs, 13 files, 2 filenames, deck internals | done, PR #14 |
| Dead citation replaced (nScreenMedia 404 → Light Reading) | done |
| F-P15 fixed: safety model sees user turns only | done, `6f8b01d` |
| `tests/test_guard_scope.py`, 7 regression tests | done |
| Test count drift 174 → 181 corrected in `data.json` and the page | done |
| plan.md, decisions.md, status.md created | done |
| Rename-and-rename-back, to clear the GitHub contributor entry | **failed** — sidebar still returns 2 |
| Red-team re-run | **void** — Presidio was down, classifier failed closed, 1000/1000 meaningless |

## Caught before it shipped

- Regenerating `data.json` replaced the 2026-11-18 soak measurements with figures
  taken that day. Reverted; the name change is applied as text instead.
- A scripted pass flattened CRLF to LF in six files, making the diff 10,170 lines.
  Restored; the real diff is 137.
- A red-team score of 1000/1000 that came from a dead dependency, not strong guards.

## Blocked on Hemant

- **GitHub support ticket**, drafted and sent to him, for the stale `claude`
  contributor entry. Four of GitHub's own APIs report zero; only `/_sidebar`
  disagrees. The rename trick was tried and did not work.

## Next, once the soak finishes

1. Read the verdict and check the two compliance absolutes first.
2. Publish the run, re-run `check_soak`, confirm PR #14 goes green.
3. Fix anything **new** the soak surfaces. A repeat of the known ~4 MB-per-request
   retention is F-P8 / F-P13 and is not a quick patch.
4. Then the honest red-team run, which now has the services it needed.

---

# Log

## 2026-12-22

- 05:20 UTC — soak run 2 started, after preflight PASS and a successful warm-up.
- 05:1x UTC — Ollama, Presidio (8001) and the gateway (8000) started. Nothing had
  been running. The gateway needs `ANTHROPIC_API_KEY`, a Windows User variable bash
  does not inherit, so it starts from PowerShell per `DEMO.md` section 1.
- Earlier — the decided sequence agreed and recorded: light work first, heavy
  infrastructure held, kind with Kyverno off this machine. k6 v2.3.0 and kind
  v0.33.0 turned out to be installed; Rust is not.
- Earlier — F-P15 fixed and committed. The figure gate caught the test count
  drifting the moment the new test file was added.
- Earlier — PR #14 opened and found to be failing CI on the soak age alone.
- Earlier — attribution switched off globally at Hemant's instruction.
