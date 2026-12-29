# Runner A/B, 2026-12-29

The two latency A/Bs from `plan.md`'s P1 item 2, run at Hemant's instruction.
Four arms, each a fresh `ollama serve` with the setting confirmed in the runner's
own log rather than assumed. Ten measured calls per model per arm after a
discarded warm-up.

| file | arm | `llama3.2:3b` generation |
|---|---|---|
| `ab_arm_a.json` | `LLAMA_ARG_CACHE_RAM=0` (= soak run 5) | 9.23 tok/s |
| `ab_arm_b.json` | `LLAMA_ARG_CACHE_RAM=512` | 7.93 tok/s |
| `ab_arm_c.json` | `=0` plus `OLLAMA_IGPU_ENABLE=1` | 4.18 tok/s |
| `ab_arm_a2.json` | `=0` again, run last as a heat control | 8.90 tok/s |

`ab_runner.py` is the probe. It sends one fixed message to the answer model, so
generation throughput is the only thing that can move, and **ten different**
messages to the guard, which is what the gateway actually sends it. The earlier
probes repeated one message and so measured a cache hit — that is F-P38, and
ARCHITECTURE.md section 27 says why it matters beyond this run.

`runner-log-excerpts.txt` holds the decisive lines from each arm's ollama log:
whether the prompt cache was enabled, whether the integrated GPU was dropped or
accepted, how many layers were offloaded, and whether the CPU weight repacking
was in use. Arm A's lines carry 2026-12-23 timestamps because arm A was served by
the `ollama serve` that had been running since soak run 5 — that is the point of
arm A, and the figures in `ab_arm_a.json` were taken on 2026-12-29.

Findings: **F-P38** (the guard is 1,364 ms, not 253 ms), **F-P39** (the cache
A/B), **F-P40** (the iGPU A/B), **F-P41** (a second safety-model false alarm,
found while timing ordinary traffic through the live gateway).
