# Plan — MigrationGuard POC

> ## IN PROGRESS — soak run 2, started 2026-12-22
>
> Scope for this session is the soak alone. Not the red team, not k6, not the
> agent or the churn scorer.
>
> | Step | State |
> |---|---|
> | Ollama, Presidio (8001), gateway (8000) started | **up** — all three report healthy |
> | Models pre-warmed | **done** — HTTP 200 in 43.7 s, both resident (2.6 GB + 1.8 GB, 100% CPU) |
> | B1 `loadtest/preflight.py` | **PASS** — live gateway matches config, canary refused HTTP 400 by the injection guard |
> | B4 soak run 2, 60 minutes | **running** |
> | Publish the result, re-check `check_soak` | queued |
>
> Gateway self-report at start: `local` llama3.2:3b, `guard` llama-guard3:1b and
> `claude` cloud all healthy; classifier `composite` healthy with `regex` and
> `presidio`; input guards `injection` and `safety-model`; `max_inflight` 8;
> `chain_deadline_s` 40.0.
>
> Anything the soak surfaces gets fixed after it finishes, not during — changing
> the system mid-run would invalidate the measurement.
>
> Expect roughly 70–75 minutes door to door: Presidio cold-loads in 139 s and
> the two models in 145 s and 107 s, then 60 minutes of measuring, of which the
> first 3 are excluded from the trend.
>
> **What success means here.** Not a passing soak. `check_soak` fails on age
> (34 days against a 30-day limit) and on the two compliance absolutes
> (`pii_to_cloud`, `attacks_answered`). A verdict of FAIL still passes the gate,
> loudly, because the claim is "a current longevity result is published", not
> "the system has no memory defect". Run 1's verdict was FAIL and that was never
> the blocker.

The plan of record. Status lives in the right-hand column; what changed and when
lives in [decisions.md](decisions.md). Check this file before starting work and
update it when a checkpoint changes state, so that answering "where are we" never
means searching the repository again.

Two edits were made to the text as supplied: the company name in checkpoint 1 now
reads "the operator", for the same reason as PR #14, and "dclepth" in checkpoint 7
is spelled "depth". Nothing else is reworded.

See also [CONTEXT.md](CONTEXT.md), the 30/60-day sprint reference this POC carries.

---

## Decided sequence — agreed 2026-12-22

Do the light work first; hold the heavy infrastructure. Grouped by whether the
gateway, Presidio and Ollama have to be running, because that prerequisite costs
more than any of the tasks behind it: Presidio cold-loads in 139 s and the two
models in 145 s and 107 s, and while they are up the machine's two cores are spoken
for.

### A. Pure code — no services, can run any time

| | Task | Closes |
|---|---|---|
| A1 | Agent + approval tier | checkpoint 6 |
| A2 | Churn scorer | checkpoint 5a |

### B. One services-up session — about 2.5 hours, machine monopolised

Bring the stack up once and do all four in order. `loadtest/preflight.py` goes
first by design: it compares `config.yaml`'s declared guards against what the live
`/healthz` reports and sends one real attack through the HTTP path, which is the
check that was skipped on 2026-12-22 and cost a discarded red-team run.

| | Task | Why it is here |
|---|---|---|
| B1 | `loadtest/preflight.py` | Proves the deployment matches the config before anything is measured |
| B2 | Red-team run, 1000 attacks | F-P15's finding requires it, and the 2026-12-22 attempt was void — Presidio was down, the classifier failed closed, every attack was refused rather than held |
| B3 | k6 load test | k6 v2.3.0 is now installed, so task 5 can stop being partial and the "should not be labelled k6" caveat can go |
| B4 | **Soak run 2**, 60 minutes | Gates PR #14 and the F-P15 branch: the newest soak is 34 days old against `SOAK_MAX_AGE_DAYS = 30` |

B2 and B4 are not optional extras. B4 is what currently blocks `main`, and B2 is
the verification F-P15 is still owed.

### C. Held — feasible here, deferred by choice

| | Task | Note |
|---|---|---|
| C1 | Containerise on Compose | checkpoint 3. Keep Ollama on the host; containerising it would slow every model call for no architectural gain |
| C2 | Kafka + telemetry + QoE anomaly | checkpoint 4. A single KRaft broker fits in RAM and competes with inference for the two cores |

### D. Not on this machine

| | Task | Why |
|---|---|---|
| D1 | kind + Kyverno admission | checkpoint 7. A control plane across several containers plus admission controllers, against two cores. `CONTEXT.md` already concluded the workload and the cluster policy run separately rather than together |
| D2 | The Rust half | No `cargo` or `rustc` installed, and the blocker is scope: rewriting the gateway is about a week |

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
