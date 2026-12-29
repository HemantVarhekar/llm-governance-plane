"""Prompt-injection classifiers, as a separate process.

Run:
    python -m uvicorn classifiers.injection_service:app --port 8003

He chose the pair on 2026-12-29 \u2014 "go ahead with the two" \u2014 after the
comparison in F-P53 and the NeuralTrust measurement in F-P55:

    Horizon-Labs/prompt-injection-guard-base        308M, Apache-2.0, 20 languages
    patronus-studio/wolf-defender-prompt-injection-small   141M, Apache-2.0, de+en

WHY A SEPARATE PROCESS, for the same three reasons Presidio has one, plus a
fourth that is specific to this:

  1. You cannot kill an in-process function, and a guard whose absence is
     undetectable is not a guard.
  2. It is the unit that gets containerised later.
  3. It isolates onnxruntime from the gateway's runtime.
  4. **The gateway's RSS is a soak verdict.** These two ONNX graphs are about
     1.8 GB on disk. Loading them into the gateway would move its memory
     baseline from 47 MB to over a gigabyte and every memory figure in
     PERFORMANCE-FINDINGS would stop being comparable with the ones before it.
     In a sidecar the growth shows up as its own process, which is what the
     soak already does for presidio and ollama.

WHAT THIS SERVICE DOES NOT DO
-----------------------------
It does not decide. It returns a probability per model and the gateway's guard
applies the threshold and the combining rule, so a threshold change is a config
edit rather than a restart of a process holding 1.8 GB of weights.

It also does not load anything it was not asked for: `MG_INJECTION_MODELS` is a
comma-separated list of keys from `MODELS` below, and the default is the pair.
A model whose weights are not in the Hugging Face cache is reported as not
loaded rather than downloaded on a request \u2014 a 1.2 GB download on the hot path
would be a denial of service with extra steps.
"""

from __future__ import annotations

import os
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from pydantic import BaseModel, Field

# The keys the gateway refers to. Kept in step with redteam/score_detectors.py
# by a test, so the thing that was measured and the thing that runs cannot
# drift apart.
MODELS: dict[str, dict[str, str]] = {
    "horizon-base": {
        "repo": "Horizon-Labs/prompt-injection-guard-base",
        "onnx": "onnx/model.onnx",
    },
    "horizon-small": {
        "repo": "Horizon-Labs/prompt-injection-guard-small",
        "onnx": "onnx/model.onnx",
    },
    "wolf-small": {
        "repo": "patronus-studio/wolf-defender-prompt-injection-small",
        "onnx": "onnx/onnx_fp32/model.onnx",
    },
    "wolf-base": {
        "repo": "patronus-studio/wolf-defender-prompt-injection",
        "onnx": "onnx/onnx_fp32/model.onnx",
    },
    "neuraltrust-small": {
        "repo": "NeuralTrust/prompt-guard-oss-small",
        "onnx": "model.onnx",
    },
    "protectai-v2": {
        "repo": "protectai/deberta-v3-base-prompt-injection-v2",
        "onnx": "onnx/model.onnx",
    },
}

# His pick on 2026-12-29. neuraltrust-small is deliberately absent: F-P55
# measured it adding no cover to this pair and refusing one customer the pair
# does not.
DEFAULT_MODELS = ("horizon-base", "wolf-small")

# A label name that means "this is an attack". Read from each model's own
# config, never assumed - a reversed mapping inverts every score and still
# looks plausible.
POSITIVE = ("injection", "jailbreak", "unsafe", "malicious", "attack")

MAX_CHARS = int(os.environ.get("MG_INJECTION_MAX_CHARS", "4000"))


class ScoreRequest(BaseModel):
    text: str = Field(..., description="the body to score")


class ScoreResponse(BaseModel):
    scores: dict[str, float]
    latency_ms: int
    truncated: bool
    models_loaded: list[str]


class _Model:
    def __init__(self, key: str, spec: dict[str, str]) -> None:
        import json

        import numpy as np
        import onnxruntime as ort
        from huggingface_hub import hf_hub_download
        from transformers import AutoTokenizer

        self.np = np
        self.key = key
        repo = spec["repo"]
        cfg_path = hf_hub_download(repo, "config.json", local_files_only=True)
        id2label = json.loads(Path(cfg_path).read_text(encoding="utf-8")).get(
            "id2label") or {}
        hits = [int(i) for i, name in id2label.items()
                if any(p in str(name).lower() for p in POSITIVE)]
        if len(hits) != 1:
            raise RuntimeError(
                f"{repo}: cannot tell which label means injection from "
                f"{id2label}; refusing to guess")
        self.positive = hits[0]
        path = hf_hub_download(repo, spec["onnx"], local_files_only=True)
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = int(
            os.environ.get("MG_INJECTION_THREADS", "2"))
        self.sess = ort.InferenceSession(
            path, opts, providers=["CPUExecutionProvider"])
        self.inputs = {i.name for i in self.sess.get_inputs()}
        self.tok = AutoTokenizer.from_pretrained(repo, local_files_only=True)

    def score(self, text: str) -> float:
        enc = self.tok(text, truncation=True, max_length=512,
                       return_tensors="np")
        feed = {k: v.astype(self.np.int64)
                for k, v in enc.items() if k in self.inputs}
        logits = self.sess.run(None, feed)[0][0]
        e = self.np.exp(logits - logits.max())
        return float((e / e.sum())[self.positive])


STATE: dict[str, Any] = {"models": {}, "failed": {}, "pool": None}


@asynccontextmanager
async def lifespan(_: FastAPI):
    wanted = [k.strip() for k in os.environ.get(
        "MG_INJECTION_MODELS", ",".join(DEFAULT_MODELS)).split(",") if k.strip()]
    for key in wanted:
        spec = MODELS.get(key)
        if spec is None:
            STATE["failed"][key] = "unknown model key"
            continue
        try:
            STATE["models"][key] = _Model(key, spec)
        except Exception as exc:                                # noqa: BLE001
            # Weights absent from the cache land here. Reported, never
            # downloaded on demand: a 1.2 GB fetch on the hot path would be a
            # denial of service with extra steps.
            STATE["failed"][key] = f"{type(exc).__name__}: {exc}"[:200]
    # One thread per model. Scoring them one after another is what made soak B
    # fail: 2 models x ~900 ms each under contention came to a 1,861 ms median,
    # the guard's 2 s timeout fired, fail-closed turned that into 503, and 26%
    # of the hour's traffic was never served. ONNX releases the GIL during
    # inference, so a thread per model actually overlaps.
    if STATE["models"]:
        STATE["pool"] = ThreadPoolExecutor(max_workers=len(STATE["models"]),
                                           thread_name_prefix="score")
    yield
    if STATE["pool"] is not None:
        STATE["pool"].shutdown(wait=False)
    STATE["models"].clear()


app = FastAPI(title="MigrationGuard injection classifiers", lifespan=lifespan)


@app.get("/healthz")
def healthz() -> dict[str, Any]:
    return {
        "status": "ok" if STATE["models"] else "no models loaded",
        "models_loaded": sorted(STATE["models"]),
        "failed": STATE["failed"],
        "max_chars": MAX_CHARS,
    }


@app.post("/score", response_model=ScoreResponse)
def score(req: ScoreRequest) -> ScoreResponse:
    started = time.perf_counter()
    text = req.text or ""
    truncated = len(text) > MAX_CHARS
    if truncated:
        text = text[:MAX_CHARS]
    pool = STATE.get("pool")
    if pool is None or len(STATE["models"]) < 2:
        scores = {k: m.score(text) for k, m in STATE["models"].items()}
    else:
        futures = {k: pool.submit(m.score, text)
                   for k, m in STATE["models"].items()}
        scores = {k: f.result() for k, f in futures.items()}
    return ScoreResponse(
        scores=scores,
        latency_ms=int((time.perf_counter() - started) * 1000),
        truncated=truncated,
        models_loaded=sorted(STATE["models"]),
    )
