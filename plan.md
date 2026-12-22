# Plan — MigrationGuard POC

The plan of record. Status lives in the right-hand column; what changed and when
lives in [decisions.md](decisions.md). Check this file before starting work and
update it when a checkpoint changes state, so that answering "where are we" never
means searching the repository again.

Two edits were made to the text as supplied: the company name in checkpoint 1 now
reads "the operator", for the same reason as PR #14, and "dclepth" in checkpoint 7
is spelled "depth". Nothing else is reworded.

See also [CONTEXT.md](CONTEXT.md), the 30/60-day sprint reference this POC carries.

---

## Demo checkpoints

| # | Checkpoint | Demo state after it | Status |
|---|---|---|---|
| 1 | Phase A gateway + the operator scenario script | complete demo — routing, fallback, audit | **done** |
| 2 | Presidio + real fail-closed PII gate | stronger — the money moment works | **done** |
| 3 | Containerise on Compose | stronger — production-shaped | **not started** |
| 4 | Kafka + telemetry + QoE anomaly | the streaming/migration story | **not started** |
| 5 | Churn scorer + eval harness | the Quality story | **split**: eval harness done, churn scorer not started |
| 6 | Agent + approval tier | the governance-of-action story | **not started** |
| 7 | kind + Kyverno admission | defence in depth | **not started** |
| 8 | Rehearse twice | — | **done** |

---

## Updated sequence

| # | Task | Est. | Why here | Status |
|---|---|---|---|---|
| 1 | Presidio + fail-closed gate | 1.5h | Biggest win, longest task, download risk. Start the model pull first and build around it | **done** |
| 2 | PII eval + promotion gate | 0.5h | Needs Presidio to exist. Mostly free once it does | **done** |
| 3 | Red-team / abuse script | 0.5h | Independent. Attacks what already exists | **done** |
| 4 | CI workflow file | 15m | Quick. Makes "CI enforces policy" real rather than claimed | **done** |
| 5 | k6 load test | 1h | After all code changes, so the numbers reflect the final system | **partial** — see below |
| 6 | Saturation chart from k6 JSON | 15m | Immediately after, while the data is fresh | **done** |
| 7 | README + traceability matrix | 20m | Last build task | **done** |
| 8 | Rehearse ×2 | 1h | Everything done first | **done** |

**Task 5 is partial.** `loadtest/gateway.k6.js` holds the scenarios in k6 form and
they were run, but through the Python asyncio harness in `loadtest/run.py`, because
k6 was never installed on this host. `dashboard/data.json` records this and says the
numbers should not be labelled k6.

---

## Where the evidence for each status is

| Checkpoint | Verify with |
|---|---|
| 1 | `demo/scenario.py`, `llm-gateway/main.py` |
| 2 | `llm-gateway/classifiers/presidio_service.py`, composite classifier, fails closed |
| 3 | `git ls-files \| grep -iE 'dockerfile\|docker-compose'` — currently 0 |
| 4 | `git ls-files \| grep -iE 'kafka\|qoe'` — currently 0 |
| 5 | `evals/gate.py` exists; `git ls-files \| grep -i churn` — currently 0 |
| 6 | `git ls-files \| grep -i agent` — currently 0 |
| 7 | `git ls-files \| grep -iE 'kyverno\|kind'` — currently 0 |
| 8 | `DEMO.md`; the 2026-11-18 timed dry run is what found F-P15 |

Count tracked files only. A bare `find` matches inside `llm-gateway/.venv` and
reports components that do not exist.

---

## Not in either sequence, still owed

From `CONTEXT.md`:

- **The Rust half.** §3 splits the stack 70% Python / 30% Rust and names two Rust
  components: the AI-agnostic model gateway and the hot-path Kafka inference-event
  consumer. The repository has no `.rs` files and no `Cargo.toml`. The plan
  sequenced it as "build each component in Python first, then rewrite the gateway
  in Rust later in week 1".
- **§8 Queued next**, one item: add the Kafka inference-event stream the eventually
  Rust consumer will read. Same gap as checkpoint 4.

From the findings, defects that are found, documented and open:

| Item | Where |
|---|---|
| F-P2, the background health sweep stalls the event loop | `PERFORMANCE-FINDINGS.md:99` — not fixed, deliberately |
| F-P8, reconfirmed by F-P13 | `PERFORMANCE-FINDINGS.md:496` |
| F-P16, the safety model refuses an ordinary complaint as S2 | `PERFORMANCE-FINDINGS.md:727` — F-P15's fix does not address it |
| ~4.0 MB retained per request, never released | soak run 1 |
| 30.1% of the personal-data path shed at the 40-second deadline | soak run 1 |

Not measured: soak run 2, longer runs and higher concurrency, multi-turn attacks,
the output path, garak and PyRIT.
