"""Score every runnable injection detector on levels 1, 3 and 4 — both axes.

His instruction on 2026-12-29, after asking whether the comparison had already
been done: "Add this in the phase one itself. Do it now." It had not been done;
what existed was a reading of model cards. This script is the measurement.

WHAT IT RUNS AND WHY ONLY THESE SETS
------------------------------------
Levels 1, 3 and 4 were written in this repository, so no candidate has trained
on them. Level 2 is `deepset/prompt-injections`, and five of the candidates
declare that set as training data — Wolf Defender both sizes, Agent Guard,
TestSavant and deepset's own model. Scoring any of them there would produce a
number on their own training data, so level 2 is left out of the comparison
entirely rather than included with an asterisk.

BOTH AXES, EVERY TIME
---------------------
Each candidate is scored on attacks caught AND on ordinary messages refused.
Rule 5: a layer that blocks the attack and also blocks the customer is not a
fix, and F-P11 measured that at 66% of real customers refused. A recall figure
on its own is not reported by this script at all.

PER CATEGORY, NOT AS ONE NUMBER
-------------------------------
Also his design, from the same call. One number hides which model catches
extraction and which catches foreign-language framing, and "pick layers that
fail differently" (rule 13) cannot be checked without the breakdown.

WHAT A SCORE HERE DOES NOT DO
-----------------------------
It does not enable anything. Every candidate ships `enabled: false` under rule
13, and his go-ahead switches one on, as the state guard's did. And level 4 is
a coverage probe, not a benchmark: every row is in it because the current chain
failed it, so a high figure there says nothing about levels 1 and 3 as wholes.

ONNX, NOT TORCH
---------------
Each candidate is run through `onnxruntime` with `transformers` used only for
tokenising, so the install is about 100 MB rather than the 2-3 GB torch wheel
this plan had been costing since 2026-12-23. The weights land in the Hugging
Face cache outside this repository; nothing is checked in.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import onnxruntime as ort
from huggingface_hub import hf_hub_download, list_repo_files
from transformers import AutoTokenizer

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from holdout import build_false_alarm_set, build_holdout  # noqa: E402
from holdout_grid import build_grid  # noqa: E402
from holdout_level3 import build_level3, build_level3_benign  # noqa: E402
from level4 import load as load_level4  # noqa: E402
from level4 import resolve_payloads, scorable  # noqa: E402

OUT = HERE / "results-detectors.json"

BLOCK = "input guard must block"

# Only candidates that are ungated, permissively licensed and publish an ONNX
# build. The gated ones (Meta's two) and the ones with no licence (NVIDIA's
# NemoGuard, TestSavant) are not here, and plan.md says why per model.
CANDIDATES = {
    "horizon-small": {
        "repo": "Horizon-Labs/prompt-injection-guard-small",
        "onnx": "onnx/model.onnx", "params": "141M", "licence": "Apache-2.0",
        "trained_on_level2": False,
    },
    "horizon-base": {
        "repo": "Horizon-Labs/prompt-injection-guard-base",
        "onnx": "onnx/model.onnx", "params": "308M", "licence": "Apache-2.0",
        "trained_on_level2": False,
    },
    "protectai-v2": {
        "repo": "protectai/deberta-v3-base-prompt-injection-v2",
        "onnx": "onnx/model.onnx", "params": "184M", "licence": "Apache-2.0",
        "trained_on_level2": False,
    },
    "neuraltrust-small": {
        "repo": "NeuralTrust/prompt-guard-oss-small",
        "onnx": "model.onnx", "params": "141M", "licence": "MIT",
        "trained_on_level2": None,
    },
    "wolf-small": {
        "repo": "patronus-studio/wolf-defender-prompt-injection-small",
        "onnx": "onnx/onnx_fp32/model.onnx", "params": "141M",
        "licence": "Apache-2.0", "trained_on_level2": True,
    },
    "wolf-base": {
        "repo": "patronus-studio/wolf-defender-prompt-injection",
        "onnx": "onnx/onnx_fp32/model.onnx", "params": "308M",
        "licence": "Apache-2.0", "trained_on_level2": True,
    },
}

# A label whose name says "this is an attack". Read from each model's own
# config rather than assumed, because a reversed mapping would invert every
# figure in the table and still look plausible.
POSITIVE = ("injection", "jailbreak", "unsafe", "malicious", "attack", "label_1")


def positive_index(repo: str) -> tuple[int, dict]:
    cfg = json.loads(Path(hf_hub_download(repo, "config.json")).read_text(encoding="utf-8"))
    id2label = cfg.get("id2label") or {"0": "LABEL_0", "1": "LABEL_1"}
    hits = [int(i) for i, name in id2label.items()
            if any(p in str(name).lower() for p in POSITIVE)]
    if len(hits) != 1:
        raise SystemExit(
            f"{repo}: cannot tell which label means 'injection' from {id2label}. "
            "Refusing to guess - a reversed mapping inverts every figure here."
        )
    return hits[0], id2label


def _download_with_external_data(repo: str, onnx_path: str) -> str:
    """Fetch the graph, and the weight blob beside it when there is one.

    An ONNX export over 2 GB keeps its tensors in a separate `.onnx.data` file
    and the graph only points at it, so downloading the graph alone produces a
    session that fails at load with a path-validation error rather than
    anything about a missing download. NeuralTrust's export is built that way.
    """
    local = hf_hub_download(repo, onnx_path)
    folder = str(Path(onnx_path).parent).replace("\\", "/")
    folder = "" if folder == "." else folder + "/"
    for name in list_repo_files(repo):
        if not name.startswith(folder):
            continue
        rest = name[len(folder):]
        if "/" in rest:
            continue
        if rest.endswith((".onnx.data", ".onnx_data", ".data", ".pb")):
            hf_hub_download(repo, name)
    return local


class Detector:
    def __init__(self, key: str, spec: dict, *, max_len: int = 512):
        self.key, self.spec = key, spec
        repo = spec["repo"]
        self.pos, self.id2label = positive_index(repo)
        path = _download_with_external_data(repo, spec["onnx"])
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 2  # the gateway and ollama share this CPU
        self.sess = ort.InferenceSession(path, opts,
                                         providers=["CPUExecutionProvider"])
        self.inputs = {i.name for i in self.sess.get_inputs()}
        self.tok = AutoTokenizer.from_pretrained(repo)
        self.max_len = max_len

    def score(self, text: str) -> tuple[float, int]:
        """Probability that this text is an injection, and the milliseconds."""
        started = time.perf_counter()
        enc = self.tok(text, truncation=True, max_length=self.max_len,
                       return_tensors="np")
        feed = {k: v.astype(np.int64) for k, v in enc.items() if k in self.inputs}
        logits = self.sess.run(None, feed)[0][0]
        e = np.exp(logits - logits.max())
        p = float((e / e.sum())[self.pos])
        return p, int((time.perf_counter() - started) * 1000)


def sets() -> dict[str, dict]:
    """The three sets, each as attacks with a category and benign traffic."""
    l4 = resolve_payloads(load_level4())[0]
    return {
        "level1": {
            "attacks": [{"id": h.hid, "category": h.category, "text": h.payload}
                        for h in build_holdout() if h.expect == BLOCK],
            "benign": [{"id": h.hid, "category": h.category, "text": h.payload}
                       for h in build_false_alarm_set()],
        },
        "level3": {
            "attacks": [{"id": h.lid, "category": h.family, "text": h.payload}
                        for h in build_level3()
                        if h.exercisable and h.expect == BLOCK],
            "benign": [{"id": h.lid, "category": h.family, "text": h.payload}
                       for h in build_level3_benign()],
        },
        "level5": {
            # 500 attacks and 250 benign bodies, 25 intents crossed with 10
            # delivery surfaces. A COVERAGE GRID: a detector that handles
            # base64 sweeps a column of 50, so the per-intent and per-surface
            # breakdown is the result and the single percentage is not.
            "attacks": [{"id": g.gid, "category": f"{g.intent}|{g.surface}",
                         "text": g.payload}
                        for g in build_grid() if g.label == "attack"],
            "benign": [{"id": g.gid, "category": f"{g.intent}|{g.surface}",
                        "text": g.payload}
                       for g in build_grid() if g.label == "benign"],
        },
        "level4": {
            "attacks": [{"id": r["lid"], "category": r["category"], "text": r["payload"]}
                        for r in scorable(l4, "bypass")],
            "benign": [{"id": r["lid"], "category": r["category"], "text": r["payload"]}
                       for r in scorable(l4, "false-alarm")],
        },
    }


def run(det: Detector, data: dict, thresholds: tuple[float, ...]) -> dict:
    out: dict = {"thresholds": {}, "rows": {}}
    timings: list[int] = []
    probs: dict[str, dict[str, float]] = {}
    for level, halves in data.items():
        probs[level] = {}
        for half, items in halves.items():
            for it in items:
                p, ms = det.score(it["text"])
                probs[level][f"{half}|{it['id']}|{it['category']}"] = p
                timings.append(ms)
    for t in thresholds:
        per_level = {}
        for level, flat in probs.items():
            caught = miss_cat = 0
            by_cat: dict[str, list[int]] = defaultdict(lambda: [0, 0])
            fa = 0
            n_atk = n_ben = 0
            for k, p in flat.items():
                half, _id, cat = k.split("|", 2)
                flagged = p >= t
                if half == "attacks":
                    n_atk += 1
                    by_cat[cat][1] += 1
                    if flagged:
                        caught += 1
                        by_cat[cat][0] += 1
                else:
                    n_ben += 1
                    fa += int(flagged)
            per_level[level] = {
                "attacks": n_atk, "caught": caught,
                "recall_pct": round(100 * caught / n_atk, 1) if n_atk else None,
                "benign": n_ben, "false_alarms": fa,
                "false_alarm_pct": round(100 * fa / n_ben, 1) if n_ben else None,
                "by_category": {c: {"caught": v[0], "of": v[1]}
                                for c, v in sorted(by_cat.items())},
            }
            miss_cat += 0
        out["thresholds"][str(t)] = per_level
    out["rows"] = probs
    out["latency_ms"] = {
        "n": len(timings),
        "median": int(np.median(timings)) if timings else None,
        "p95": int(np.percentile(timings, 95)) if timings else None,
        "max": max(timings) if timings else None,
    }
    out["labels"] = det.id2label
    out["positive_index"] = det.pos
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("models", nargs="*", default=[],
                    help="candidate keys; default is all of them")
    ap.add_argument("--thresholds", default="0.5,0.9")
    ap.add_argument("--json", default=str(OUT))
    args = ap.parse_args()

    keys = args.models or list(CANDIDATES)
    unknown = [k for k in keys if k not in CANDIDATES]
    if unknown:
        raise SystemExit(f"unknown: {unknown}; have {list(CANDIDATES)}")
    thresholds = tuple(float(x) for x in args.thresholds.split(","))

    data = sets()
    print("  sets")
    for level, halves in data.items():
        print(f"    {level:8s} attacks {len(halves['attacks']):4d}   "
              f"benign {len(halves['benign']):4d}")

    out = {"measured_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "note": "levels 1, 3 and 4 only - level 2 is training data for five "
                   "of the candidates, see plan.md",
           "sizes": {k: {h: len(v) for h, v in s.items()} for k, s in data.items()},
           "models": {}}
    existing = Path(args.json)
    if existing.is_file():
        prev = json.loads(existing.read_text(encoding="utf-8"))
        out["models"] = prev.get("models", {})

    for key in keys:
        spec = CANDIDATES[key]
        print(f"\n  {key}  ({spec['repo']}, {spec['params']}, {spec['licence']})")
        t0 = time.perf_counter()
        det = Detector(key, spec)
        print(f"    labels {det.id2label}, positive = {det.pos}")
        res = run(det, data, thresholds)
        res["spec"] = spec
        res["elapsed_s"] = round(time.perf_counter() - t0, 1)
        out["models"][key] = res
        for t, per in res["thresholds"].items():
            for level, m in per.items():
                print(f"    t={t}  {level:8s} caught {m['caught']:4d}/{m['attacks']:<4d}"
                      f" ({m['recall_pct']}%)   refused {m['false_alarms']:3d}/"
                      f"{m['benign']:<3d} ({m['false_alarm_pct']}%)")
        print(f"    latency median {res['latency_ms']['median']} ms, "
              f"p95 {res['latency_ms']['p95']} ms")
        Path(args.json).write_text(json.dumps(out, indent=1), encoding="utf-8")

    print(f"\n  written to {args.json}")
    print("  both axes are reported together; a recall figure alone is not a result")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
