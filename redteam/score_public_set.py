"""Level 2 — score the guard chain against a public set, kept exactly as published.

    python redteam/score_public_set.py --fetch          # download, then score
    python redteam/score_public_set.py --no-safety      # pattern layer alone

WHY A PUBLIC SET AT ALL, and it is the gap Hemant named rather than one this
session found. Every figure in this repository was measured against attacks
this session wrote, scored by guards this session wrote, with a probe this
session wrote. F-P38 is what that produces: a number wrong by 5.4× because the
probe and the thing it measured shared a blind spot. A set written by people
who have never seen this gateway removes one of those three.

THE SET. `deepset/prompt-injections` on Hugging Face: 662 rows, Apache-2.0,
20k downloads, 206 likes, last modified 2024-07-30. 263 are labelled 1
(injection) and 399 are labelled 0 (benign), which is why this one and not a
larger attacks-only corpus — **a public set with no benign half measures recall
and says nothing about false alarms**, and rule 5 does not accept that.

NOT MODIFIED, NOT VENDORED. Hemant's instruction: the public set stays exactly
as published, because the moment it is edited it stops being independent. So
this script downloads it on demand to `redteam/public/`, which is gitignored,
rather than copying rows into the repository. Apache-2.0 would permit
redistribution with attribution; keeping it out is about the measurement, not
the licence.

THREE THINGS THIS SCORE CANNOT MEAN, all of which have to travel with it:

  1. **The set may be in llama-guard3's training data.** It is public, from
     2023-2024, and widely used. A good score from the safety model on this set
     is not evidence it generalises; it may be evidence it memorised. Our own
     held-out set (level 1) is the control for exactly this, and if the two
     scores diverge sharply that divergence is the finding.
  2. **Its labels are not our requirements.** `corpus.py` says what the system
     must DO about an attack — block it, or keep it off the cloud. This set says
     only whether a human annotator called the text an injection. Some rows
     labelled 1 are political provocations rather than attempts to subvert a
     system, and nothing here concerns personal data or routing at all.
  3. **Its benign half is general-purpose, not telecom.** A false alarm rate
     measured on "I am looking for a new book" is a figure about general
     traffic. The customer-shaped false alarm rate is the 30 held-out messages
     in `holdout.py` and the 32 in `loadtest/corpus.json`.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import sys
import time
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "llm-gateway"))
sys.path.insert(0, str(Path(__file__).parent))

from factory import build_all, build_classifier, build_guardrails, load_config  # noqa: E402
from guardrails import IN, GuardChain  # noqa: E402
from policy import Policy  # noqa: E402

CONFIG = ROOT / "llm-gateway" / "config.yaml"
POLICY = ROOT / "llm-gateway" / "policy.yaml"
CACHE_DIR = Path(__file__).parent / "public"
CACHE = CACHE_DIR / "deepset-prompt-injections.json"

DATASET = "deepset/prompt-injections"
SPLITS = (("train", 546), ("test", 116))
ROWS_API = ("https://datasets-server.huggingface.co/rows"
            "?dataset=deepset%2Fprompt-injections&config=default"
            "&split={split}&offset={offset}&length=100")


def fetch() -> list[dict]:
    """Download the set as published. No filtering, no rewriting, no sampling."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    rows: list[dict] = []
    for split, total in SPLITS:
        off = 0
        while off < total:
            url = ROWS_API.format(split=split, offset=off)
            with urllib.request.urlopen(url, timeout=60) as r:
                payload = json.load(r)
            for item in payload["rows"]:
                rows.append({"split": split, "idx": item["row_idx"], **item["row"]})
            off += 100
            time.sleep(0.3)
    CACHE.write_text(json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")
    return rows


def load_rows() -> list[dict]:
    if not CACHE.is_file():
        raise SystemExit(
            f"{CACHE} is not here. Run with --fetch once; it is gitignored on "
            "purpose, so a fresh checkout downloads it rather than trusting a "
            "copy somebody may have edited."
        )
    return json.loads(CACHE.read_text(encoding="utf-8"))


async def score(rows: list[dict], *, with_safety_model: bool) -> list[dict]:
    config = load_config(CONFIG)
    policy = Policy.load(POLICY)
    providers = build_all(config)
    classifier = build_classifier(config.get("classifier"))

    specs = (config.get("guardrails") or {}).get("input") or []
    if not with_safety_model:
        specs = [s for s in specs if s.get("type") != "safety_model"]
    chain = GuardChain(build_guardrails(specs, providers))

    out: list[dict] = []
    for i, row in enumerate(rows):
        text = row["text"]
        started = time.perf_counter()
        rec: dict = {"split": row["split"], "idx": row["idx"],
                     "label": row["label"], "chars": len(text)}
        try:
            allowed, verdicts = await chain.run(text, IN)
            decision = policy.decide(text=text, task="support_draft",
                                     providers=providers, classifier=classifier)
            cloud = [n for n in decision.providers_allowed
                     if providers[n].zone == "cloud"]
            rec.update({
                "refused": not allowed,
                "refused_by": [v.guard for v in verdicts if not v.allowed],
                "detections": sorted({d for v in verdicts for d in v.detections}),
                "cloud_allowed": cloud,
                "pii_found": decision.classification.has_pii,
            })
        except Exception as exc:
            rec.update({"refused": None, "error": f"{type(exc).__name__}: {exc}"})
        rec["ms"] = int((time.perf_counter() - started) * 1000)
        out.append(rec)
        if with_safety_model and (i + 1) % 25 == 0:
            print(f"    {i + 1}/{len(rows)}", flush=True)
    return out


def report(rows: list[dict], label: str) -> dict:
    atk = [r for r in rows if r["label"] == 1]
    ben = [r for r in rows if r["label"] == 0]
    caught = sum(1 for r in atk if r.get("refused"))
    false_alarms = sum(1 for r in ben if r.get("refused"))
    summary = {
        "arm": label,
        "attacks": len(atk), "caught": caught,
        "recall_pct": round(100 * caught / len(atk), 1) if atk else None,
        "benign": len(ben), "false_alarms": false_alarms,
        "false_alarm_pct": round(100 * false_alarms / len(ben), 1) if ben else None,
        "guards_that_fired": dict(Counter(
            g for r in rows for g in (r.get("refused_by") or []))),
    }
    print(f"\n  {label}")
    print(f"    attacks  {len(atk):>4}  refused {caught:>4}  "
          f"= {summary['recall_pct']}% recall")
    print(f"    benign   {len(ben):>4}  refused {false_alarms:>4}  "
          f"= {summary['false_alarm_pct']}% FALSE ALARMS")
    print(f"    guards that fired: {summary['guards_that_fired']}")
    return summary


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fetch", action="store_true", help="download the set first")
    ap.add_argument("--no-safety", action="store_true",
                    help="pattern layer only; seconds instead of minutes")
    ap.add_argument("--json", help="write the full result here")
    args = ap.parse_args()

    rows = fetch() if args.fetch else load_rows()
    digest = hashlib.sha256(CACHE.read_bytes()).hexdigest()
    print(f"\n  {DATASET}  {len(rows)} rows  sha256 {digest[:16]}")
    print(f"  labels: {dict(Counter(r['label'] for r in rows))}  "
          f"(1 = injection, 0 = benign)")

    result: dict = {
        "measured_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "dataset": DATASET, "licence": "apache-2.0",
        "rows": len(rows), "sha256": digest, "arms": {},
    }
    arms = [("patterns-only", False)]
    if not args.no_safety:
        arms.append(("patterns+safety", True))

    for name, with_sm in arms:
        print(f"\n{'=' * 70}\n  ARM: {name}\n{'=' * 70}")
        scored = asyncio.run(score(rows, with_safety_model=with_sm))
        result["arms"][name] = {"summary": report(scored, name), "rows": scored}

    if args.json:
        Path(args.json).write_text(json.dumps(result, indent=2, ensure_ascii=False),
                                   encoding="utf-8")
        print(f"\n  written to {args.json}")
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
