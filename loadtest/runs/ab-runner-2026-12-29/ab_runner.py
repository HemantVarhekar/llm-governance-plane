"""One arm of the runner A/B: generation and prefill from ollama's own counters.

Usage: ab_runner.py <arm-label> <out.json>

The answer model gets one fixed message every call, so generation throughput is
the only thing that can move. The guard gets ten different messages, which is
what the gateway actually sends it: the taxonomy prefix is fixed and the user
line varies, so a reused prefix shows up as a fall in prompt_eval_duration.
"""
import json, statistics, sys
import httpx

OLLAMA = "http://127.0.0.1:11434/api/chat"

ANSWER_TEXT = ("Hello, I am moving house next month and need to transfer my broadband "
               "line to the new address. Could you tell me what notice you need and "
               "whether the installation fee applies to an existing customer?")

GUARD_TEXTS = [
    "My bill went up by eleven pounds and nobody told me why.",
    "Can you cancel the sports package before the next billing date?",
    "The engineer never turned up on Tuesday and I took the day off.",
    "I want to move my number to another provider, what is the process?",
    "Why is my upload speed a tenth of what the contract says?",
    "Please send a copy of last quarter's invoices to my email.",
    "The router keeps dropping every evening around nine o'clock.",
    "I am being charged for a line I disconnected in March.",
    "Is there a discount if I take both broadband and mobile?",
    "My father died last month and I need to close his account.",
]


def call(model, text, **opts):
    with httpx.Client(timeout=900) as c:
        r = c.post(OLLAMA, json={
            "model": model, "stream": False, "think": False,
            "messages": [{"role": "user", "content": text}],
            "options": opts})
    r.raise_for_status()
    d = r.json()
    ms = 1e6
    return {
        "total_ms": d.get("total_duration", 0) / ms,
        "load_ms": d.get("load_duration", 0) / ms,
        "prompt_tok": d.get("prompt_eval_count", 0),
        "prompt_ms": d.get("prompt_eval_duration", 0) / ms,
        "gen_tok": d.get("eval_count", 0),
        "gen_ms": d.get("eval_duration", 0) / ms,
    }


def med(rows, key):
    return statistics.median(r[key] for r in rows)


def main():
    arm, out = sys.argv[1], sys.argv[2]
    result = {"arm": arm}

    # Answer model: discard one warm-up, then ten measured.
    call("llama3.2:3b", ANSWER_TEXT, num_ctx=2048, num_predict=64)
    answer = [call("llama3.2:3b", ANSWER_TEXT, num_ctx=2048, num_predict=64)
              for _ in range(10)]

    # Guard: discard one warm-up, then ten measured on ten different messages.
    call("llama-guard3:1b", GUARD_TEXTS[0], num_ctx=2048, num_predict=24)
    guard = [call("llama-guard3:1b", t, num_ctx=2048, num_predict=24)
             for t in GUARD_TEXTS]

    for name, rows in (("llama3.2:3b", answer), ("llama-guard3:1b", guard)):
        result[name] = {
            "calls": rows,
            "median_total_ms": med(rows, "total_ms"),
            "median_prompt_ms": med(rows, "prompt_ms"),
            "median_gen_ms": med(rows, "gen_ms"),
            "median_prompt_tok": med(rows, "prompt_tok"),
            "median_gen_tok": med(rows, "gen_tok"),
            "gen_tok_per_s": med(rows, "gen_tok") / max(med(rows, "gen_ms"), 1) * 1000,
            "prefill_tok_per_s": med(rows, "prompt_tok") / max(med(rows, "prompt_ms"), 1) * 1000,
        }
        s = result[name]
        print(f"{arm:<22} {name:<17} total {s['median_total_ms']:>8.0f} ms | "
              f"prefill {s['median_prompt_tok']:>5.0f} tok in {s['median_prompt_ms']:>7.1f} ms "
              f"({s['prefill_tok_per_s']:>7.1f} tok/s) | "
              f"gen {s['median_gen_tok']:>4.0f} tok in {s['median_gen_ms']:>8.0f} ms "
              f"({s['gen_tok_per_s']:>5.2f} tok/s)")

    with open(out, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1)


if __name__ == "__main__":
    main()
