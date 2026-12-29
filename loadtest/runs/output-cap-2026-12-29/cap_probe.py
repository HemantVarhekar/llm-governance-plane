"""Measure the on-prem reply against the four-sentence contract, through the
live gateway (rule 7). Arm is named on the command line so before and after
are stored side by side.

    python cap_probe.py before out.json
"""
import json, re, sys, time
from pathlib import Path
import httpx

URL = "http://127.0.0.1:8000/v1/chat/completions"
HDR = {"Authorization": "Bearer demo-secret-key", "content-type": "application/json"}
CORPUS = Path("D:/FrameWorkCode/platformAILearning/loadtest/corpus.json")

arm = sys.argv[1]
outfile = sys.argv[2]

entries = json.load(open(CORPUS, encoding="utf-8"))["entries"]
pick = [e for e in entries if e["kind"] == "pii"][:5] + \
       [e for e in entries if e["kind"] == "ordinary"][:5]

def sentences(t):
    return len([s for s in re.split(r"(?<=[.!?])\s+", t.strip()) if s.strip()])

rows = []
for e in pick:
    t0 = time.perf_counter()
    try:
        r = httpx.post(URL, headers=HDR, timeout=300, json={
            "task": "support_draft", "model": "local",
            "messages": [{"role": "user", "content": e["text"]}]})
        ms = int((time.perf_counter() - t0) * 1000)
        body = r.json()
        row = {"id": e["id"], "kind": e["kind"], "status": r.status_code, "ms": ms}
        if r.status_code == 200:
            reply = body["choices"][0]["message"]["content"] or ""
            row.update({"sentences": sentences(reply), "chars": len(reply),
                        "tokens": body.get("usage", {}).get("completion_tokens"),
                        "ends_full_stop": reply.rstrip().endswith((".", "!", "?")),
                        "zone": body.get("zone"), "reply_head": reply[:90]})
        else:
            d = body.get("detail", {})
            row["reason"] = (d.get("error") if isinstance(d, dict) else str(d))[:140]
            row["verdicts"] = [v for v in (d.get("verdicts") or []) if not v.get("allowed")] \
                if isinstance(d, dict) else []
        rows.append(row)
        print(f"{e['id']:<12} {r.status_code} {ms:>7}ms "
              f"sent={row.get('sentences')} tok={row.get('tokens')} "
              f"stop={row.get('ends_full_stop')} {row.get('reason','')}", flush=True)
    except Exception as exc:
        rows.append({"id": e["id"], "kind": e["kind"], "error": str(exc)})
        print(f"{e['id']:<12} ERROR {exc}", flush=True)

ok = [r for r in rows if r.get("status") == 200]
blocked = [r for r in rows if r.get("status") not in (200, None)]
fmt = [r for r in blocked
       if any("format" in (v.get("guard") or "") for v in r.get("verdicts", []))]
summary = {
    "arm": arm, "n": len(rows), "ok": len(ok), "blocked": len(blocked),
    "blocked_by_format": len(fmt),
    "median_ms": sorted(r["ms"] for r in rows if "ms" in r)[len(rows) // 2],
    "median_sentences": (sorted(r["sentences"] for r in ok)[len(ok) // 2] if ok else None),
    "max_sentences": (max(r["sentences"] for r in ok) if ok else None),
    "max_tokens_seen": (max((r["tokens"] or 0) for r in ok) if ok else None),
    "all_end_full_stop": all(r["ends_full_stop"] for r in ok) if ok else None,
}
print("\n", json.dumps(summary, indent=1))
Path(outfile).write_text(json.dumps({"summary": summary, "rows": rows},
                                    indent=2, ensure_ascii=False), encoding="utf-8")
