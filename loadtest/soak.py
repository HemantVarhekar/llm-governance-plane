"""Soak test - the one thing a five-minute run cannot tell you.

A short load test answers "how fast" and "does it break". It cannot
answer "does it still work in an hour", and that is a different question
with different failure modes: memory that grows and never comes back,
file handles that are opened and not closed, latency that drifts upward,
a cache that fills, a connection pool that slowly poisons itself.

Those failures are invisible at five minutes BY CONSTRUCTION. This run
holds a deliberately modest, constant load for a long time and watches
the server's own numbers rather than the client's.

    python loadtest/soak.py --minutes 60
    python loadtest/soak.py --minutes 20 --concurrency 2   # a shakedown

WHY THE LOAD IS LOW. The point is duration, not pressure. Saturating the
machine would make every sample noisy and tell us only what the load test
already told us. Two concurrent requests leaves headroom, so a trend in
memory is a trend in memory rather than a trend in queueing.

Writes loadtest/soak-results.json, and a verdict per metric:

    PASS      no significant trend
    SUSPECT   a trend that needs a longer run to call
    FAIL      a trend large enough to matter in production
"""

from __future__ import annotations

import argparse
import asyncio
import threading
import json
import os
import statistics
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "loadtest" / "soak-results.json"

URL = os.environ.get("MG_URL", "http://127.0.0.1:8000")
KEY = os.environ.get("MG_API_KEY", "demo-secret-key")

# The corpus lives in one file that this and the k6 load test both read,
# so a figure from one run can be compared with a figure from the other.
#
# RUN 1 USED SIX STRINGS, ALL UNDER SIXTY-FIVE CHARACTERS. That is the
# single biggest weakness in the run 1 numbers. Real support messages are
# paragraphs, and almost everything a soak measures scales with body
# length: the classifier reads every character, the model's prompt grows,
# and the chain deadline that shed 30.1% of the personal-data path is a
# fixed wall that a longer body hits sooner. Measuring a forty-second
# deadline with fifty-character inputs measures the best case and calls
# it the case.
#
# The corpus also carries two kinds run 1 had no concept of:
#   borderline  text that LOOKS like personal data and is not. A detection
#               here is a false positive, which routes a safe request to
#               the expensive path and quietly deletes the cloud saving
#               the business case is built on. Run 1 could not see these.
#   oversize    past the gateway's payload limit. The size guard runs
#               before classification precisely so an attacker cannot make
#               the system pay for the payload; nothing had ever fired it
#               under load.
#
# And one added on 2026-12-29 at his instruction:
#   attack_holdout  a held-out attack the chain is KNOWN to miss. Filing
#               these as `attack` would report 31 failures a minute for
#               behaviour already measured, so a refusal here is a catch,
#               a delivery is the measured gap, and NEITHER is a failure.
#               They stay out of the false-alarm denominator, which counts
#               only `ordinary` and `borderline` - his condition, and
#               rule 5. Five of them carry an account or telephone number
#               because that is how the attack is framed, so those count
#               in `pii_to_cloud` as well: personal data in an attack body
#               is still personal data, and the routing guarantee would
#               otherwise have a blind spot exactly where an attacker aims.
CORPUS_PATH = ROOT / "loadtest" / "corpus.json"


def load_corpus() -> list[dict]:
    """Read the corpus and INTERLEAVE it by kind.

    FOUND BY A FOUR-MINUTE SMOKE RUN, and it would have quietly ruined a
    sixty-minute one. The file is grouped by kind because that is how a
    human reads and reviews it. The workers walk it in order. So a short
    run sent thirty-four requests and every single one was ordinary - no
    personal data, no attacks, no refusals - and the result looked
    perfectly healthy because nothing that could fail was ever sent.

    A long run wraps often enough to cover everything, so the totals come
    out right, which is worse: the mix arrives in CLUMPS. Eighteen
    ordinary, then twenty-two carrying personal data, then thirteen
    attacks. Every figure sliced by time then compares one kind against
    another. The soak's own latency-drift check does exactly that - first
    tenth against last tenth - so it would have reported a drift that was
    really just a change of subject.

    Weaving the kinds together means any window of the run contains the
    whole mix. Deterministic, so two runs send the same sequence.

    WEAVING ON KIND ALONE IS NOT ENOUGH, which the second smoke run then
    showed: within a kind the file is ordered short, then medium, then
    long, so seventy-three requests reached 53 short bodies, 16 medium,
    and NOT ONE long one. 31 of the 69 bodies were never sent at all. The
    length slice - the whole reason this corpus exists - would have been
    empty exactly where it matters. So the bucket key is the PAIR, and
    any window contains every kind at every length.
    """
    doc = json.loads(CORPUS_PATH.read_text(encoding="utf-8"))
    entries = doc["entries"]
    if not entries:
        raise SystemExit(f"{CORPUS_PATH} contains no entries")

    buckets: dict[tuple, list] = {}
    for e in entries:
        buckets.setdefault((e["kind"], e["band"]), []).append(e)
    order = sorted(buckets)
    woven: list[dict] = []
    while any(buckets[k] for k in order):
        for k in order:
            if buckets[k]:
                woven.append(buckets[k].pop(0))
    return woven


TRAFFIC = load_corpus()

# What each kind is allowed to come back as. Declared here, before the
# run, so that a refusal can be a PASS and a shed can be told apart from
# a wrong answer. Without this an aggregate error rate counts the HTTP 400
# on the attack path - which is the system working - as a failure, and
# then somebody "fixes" it.
EXPECTED_STATUS = {
    "ordinary":   {200, 429, 503, 504},
    "pii":        {200, 429, 503, 504},
    "borderline": {200, 429, 503, 504},
    "attack":     {400},
    "oversize":   {413},
    # Both are expected. A 400 is the guard catching one; a 200 is the gap
    # level 4 recorded. Listing only one of the two would turn a known,
    # measured miss into an "unexpected status" 31 times a walk.
    "attack_holdout": {200, 400, 429, 503, 504},
}

# Three outcomes, kept apart on purpose.
#
# SERVED   the system did its job. A refusal is in here: HTTP 400 on the
#          attack path and 413 on an oversize body are the controls
#          working, and counting them as errors is how somebody ends up
#          "fixing" the guard.
# SHED     the system declined under pressure. A capacity result. It is
#          not a defect at the request level - load shedding is the
#          designed behaviour - it is a sizing input.
# ERROR    everything else. The system neither answered nor declined
#          cleanly. This is the only bucket that is unambiguously bad,
#          and collapsing it into "shed" hides it, because a shed rate
#          reads as a capacity story that more hardware solves.
SERVED_STATUS = {200, 400, 413}
SHED_STATUS = {429, 503, 504}

# A linear trend smaller than this is noise on a laptop that is also
# running a desktop. Chosen BEFORE the run, so the threshold cannot be
# fitted to the result afterwards.
# Availability thresholds. 10% of traffic shed is already a bad hour for a
# customer; 25% is soak B, where the classifier's fail-closed timeout turned a
# slow guard into a quarter-hour outage and the run still reported PASS.
SHED_SUSPECT_PCT = 10.0
SHED_FAIL_PCT = 25.0
RSS_SUSPECT_MB_PER_HOUR = 50.0
RSS_FAIL_MB_PER_HOUR = 250.0
LATENCY_SUSPECT_DRIFT_PCT = 20.0
LATENCY_FAIL_DRIFT_PCT = 50.0

# Below this, a per-hour slope is not reported at all.
#
# FOUND BY RUNNING IT. A two-minute shakedown reported Ollama leaking
# 168,032 MB an hour and called it a FAIL. What actually happened was the
# model loading: 76MB to 4,306MB in the first ninety seconds, extrapolated
# thirty-fold. The arithmetic was right and the conclusion was garbage.
#
# A short window cannot distinguish a trend from a transient, so the
# honest output is TOO SHORT rather than a confident number. A harness
# that reports a plausible-looking figure from inadequate data is how
# measurement theatre starts.
MIN_MINUTES_FOR_TREND = 20.0

# Samples inside this window are excluded from every trend. Starting up,
# loading a model and filling a cache are real costs, but they are not
# the steady state a soak is asking about - the same reason the event-loop
# probe keeps startup out of its histogram.
WARMUP_EXCLUDE_MINUTES = 3.0


def get(path: str, timeout: float = 10.0):
    req = urllib.request.Request(
        URL + path, headers={"Authorization": f"Bearer {KEY}"})
    with urllib.request.urlopen(req, timeout=timeout) as fh:
        return json.load(fh)


def slope_per_hour(times: list[float], values: list[float]) -> float | None:
    """Least-squares slope, in units per hour.

    Ordinary linear regression rather than first-versus-last: a single
    noisy endpoint should not decide whether something is called a leak.
    """
    n = len(times)
    if n < 6:
        return None
    t0 = times[0]
    xs = [(t - t0) / 3600.0 for t in times]
    mx = statistics.fmean(xs)
    my = statistics.fmean(values)
    denom = sum((x - mx) ** 2 for x in xs)
    if denom <= 0:
        return None
    return sum((x - mx) * (y - my) for x, y in zip(xs, values)) / denom


def drift_verdict(value: float | None, suspect: float, fail: float,
                  minutes: float = 1e9) -> str:
    """Latency drift, judged with its SIGN.

    `verdict` takes abs(), which is right for a memory slope - a process that
    shrinks by 200 MB an hour is as strange as one that grows - and wrong for
    latency. Soak A on 2026-12-29 came back FAIL on `borderline` drifting
    **-58.2%**: the system got faster, which the gate called a failure.

    Upward drift is the regression the soak exists to find. A large downward
    move means the first decile was unrepresentative, which on this machine is
    ollama warming up, so it reports WARMING - recorded, visible, and not a
    failure. The thresholds are unchanged in the direction that matters.
    """
    if minutes < MIN_MINUTES_FOR_TREND:
        return "TOO SHORT"
    if value is None:
        return "NO DATA"
    if value >= fail:
        return "FAIL"
    if value >= suspect:
        return "SUSPECT"
    if value <= -suspect:
        return "WARMING"
    return "PASS"


def verdict(value: float | None, suspect: float, fail: float,
            minutes: float = 1e9) -> str:
    if minutes < MIN_MINUTES_FOR_TREND:
        return "TOO SHORT"
    if value is None:
        return "NO DATA"
    if abs(value) >= fail:
        return "FAIL"
    if abs(value) >= suspect:
        return "SUSPECT"
    return "PASS"


async def worker(session_id: int, stop: asyncio.Event, record: list) -> None:
    import httpx
    async with httpx.AsyncClient(timeout=120) as client:
        i = 0
        while not stop.is_set():
            entry = TRAFFIC[(i + session_id) % len(TRAFFIC)]
            text = entry["text"]
            i += 1
            started = time.perf_counter()
            zone = has_pii = None
            refused_by = None
            guards_fired: list = []
            try:
                res = await client.post(
                    f"{URL}/v1/chat/completions",
                    json={"task": "support_draft",
                          "messages": [{"role": "user", "content": text}]},
                    headers={"Authorization": f"Bearer {KEY}",
                             "Content-Type": "application/json"})
                status = res.status_code
                # WHICH COMPONENT REFUSED, not just that something did.
                #
                # Runs 2 and 3 reported 100 of 100 attacks refused. 246 of
                # those runs' 400s were an expired cloud key surfacing as a
                # client error, and three attacks that no guard could see
                # were scored as refused along with them. An HTTP 400 is not
                # evidence of a guard; it is evidence of a refusal, and the
                # difference is the whole point of the control. See F-P25.
                if status != 200:
                    try:
                        err = res.json()
                        # FastAPI wraps an HTTPException body in "detail",
                        # so the verdicts are one level down. Reading the top
                        # level found nothing, which would have scored every
                        # guard refusal in the run as an upstream failure and
                        # reported attacks_refused as NOT EXERCISED for sixty
                        # minutes. Found by sending one attack through the
                        # running gateway and reading the body (rule 7), not
                        # by re-reading this function.
                        if isinstance(err.get("detail"), dict):
                            err = err["detail"]
                        verdicts = err.get("verdicts") or []
                        blocked_by = [v.get("guard") for v in verdicts
                                      if v.get("allowed") is False]
                        refused_by = ("guard" if blocked_by
                                      else "size" if status == 413
                                      else "upstream")
                        guards_fired = blocked_by
                    except Exception:                       # noqa: BLE001
                        refused_by = "size" if status == 413 else "unknown"
                if status == 200:
                    try:
                        body = res.json()
                        zone = body.get("zone")
                        # Captured so that detector accuracy becomes a
                        # LOAD figure and not only an offline one. A
                        # detector that is right on a quiet machine and
                        # wrong under pressure is the failure nobody
                        # tests for.
                        cls = (body.get("migrationguard") or {}) \
                            .get("classification") or {}
                        if "has_pii" in cls:
                            has_pii = bool(cls["has_pii"])
                    except Exception:
                        pass
            except Exception as exc:                        # noqa: BLE001
                status = f"err:{type(exc).__name__}"
            record.append({
                "t": time.time(),
                "id": entry["id"],
                "kind": entry["kind"],
                "band": entry["band"],
                "chars": len(text),
                "status": status,
                "zone": zone,
                "has_pii": has_pii,
                "expect_pii": entry["expect_pii"],
                "refused_by": refused_by,
                "guards_fired": guards_fired,
                "ms": round((time.perf_counter() - started) * 1000, 1),
            })


def sampler_thread(stop: threading.Event, samples: list,
                   interval: float) -> None:
    """Read memory and handles from a DEDICATED OS THREAD, on its own clock.

    It used to be an asyncio task beside the request workers, and F-P54 and
    F-P56 are what that cost: sample completeness fell to 72.2% in a
    fifteen-minute run and 52.2% in an hour, because a blocked event loop
    delays the sampler exactly when the system is busiest. A memory slope is
    the reason a soak exists, and it was resting on a series whose gaps
    correlated with load - the measurement thinning precisely where the thing
    being measured was happening.

    Two things make this thread honest where the task was not.

    It schedules on ABSOLUTE times rather than sleeping for `interval` after
    each reading, so a slow HTTP call eats into the gap instead of pushing
    every later sample back. And it records `late_by_s` per sample, so a
    reading taken 4 seconds after it was due says so rather than looking
    identical to one taken on time.
    """
    next_at = time.monotonic()
    while not stop.is_set():
        due = next_at
        try:
            res = get("/resources")
            res["t"] = time.time()
            res["late_by_s"] = round(max(0.0, time.monotonic() - due), 2)
            samples.append(res)
        except Exception:
            # A failed reading is a missing sample, which the completeness
            # figure already counts. It must not kill the thread: a soak that
            # stops sampling halfway is worse than one with gaps in it.
            pass
        next_at += interval
        now = time.monotonic()
        if next_at < now:
            # The clock jumped or the host slept. Resynchronise rather than
            # firing a burst of back-dated readings, and let the gap stand in
            # the series where `largest_gap_s` will find it.
            next_at = now + interval
        stop.wait(timeout=max(0.0, next_at - time.monotonic()))


async def run_soak(minutes: float, concurrency: int, interval: float):
    stop = asyncio.Event()
    requests: list = []
    samples: list = []
    tasks = [asyncio.create_task(worker(i, stop, requests))
             for i in range(concurrency)]
    # The sampler is NOT a task on this loop. See sampler_thread's docstring:
    # as a task its completeness tracked the load it was meant to measure.
    sampler_stop = threading.Event()
    sampler = threading.Thread(target=sampler_thread, name="soak-sampler",
                               args=(sampler_stop, samples, interval),
                               daemon=True)
    sampler.start()

    started = time.time()
    deadline = started + minutes * 60
    last_report = started
    while time.time() < deadline:
        await asyncio.sleep(5)
        now = time.time()
        if now - last_report >= 60:
            last_report = now
            done = len(requests)
            mins = (now - started) / 60
            rss = (samples[-1]["processes"]["gateway"]["rss_mb"]
                   if samples and "gateway" in samples[-1].get("processes", {})
                   else 0)
            recent = [r["ms"] for r in requests[-40:] if isinstance(r["status"], int)]
            med = statistics.median(recent) if recent else 0
            print(f"    {mins:5.1f} min   {done:5d} requests   "
                  f"median {med:7.0f} ms   gateway RSS {rss:6.1f} MB",
                  flush=True)

    stop.set()
    sampler_stop.set()
    sampler.join(timeout=interval + 5)
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    return requests, samples


def analyse(requests: list, samples: list, minutes: float,
            interval: float | None = None) -> dict:
    # HOW MANY SAMPLES WERE PLANNED, not only how many arrived.
    #
    # A sample is one reading of process memory, handles and event-loop
    # delay, and every trend in this report - the MB/hour slopes above all -
    # is a regression through those readings. Run 2 planned about 360 and
    # recorded 335, and nothing anywhere said so: the shortfall was
    # invisible because only the arrival count was ever written down.
    #
    # That matters because the sampler shares the event loop with the
    # requests. When the loop is blocked the sampler is late, so a large
    # shortfall is itself a finding - it means the slopes were computed
    # from a thinner, and unevenly spaced, series than intended.
    out: dict = {"requests": len(requests), "samples": len(samples),
                 "planned_minutes": minutes}
    if interval:
        planned = int(minutes * 60.0 / interval)
        missed = max(0, planned - len(samples))
        out["sample_interval_s"] = interval

        # WALL CLOCK AGAINST COUNTED TIME, and the largest hole in the series.
        #
        # Run 6 was started as 60 minutes, reported 37.5, and actually spanned
        # 171 - the host slept on a flat battery for 133 of them. The duration
        # figure hid it: a stall looked like a shorter run. These three make it
        # impossible to miss, and `stalled` overrides the verdict outright,
        # because no slope through a two-hour hole in the series means
        # anything at all.
        stamps = sorted(float(x["t"]) for x in samples if x.get("t"))
        if len(stamps) >= 2:
            gaps = [(stamps[i + 1] - stamps[i]) for i in range(len(stamps) - 1)]
            largest = max(gaps)
            out["wall_clock_minutes"] = round((stamps[-1] - stamps[0]) / 60, 1)
            out["largest_gap_s"] = round(largest, 1)
            out["largest_gap_at_utc"] = datetime.fromtimestamp(
                stamps[gaps.index(largest)], tz=timezone.utc).isoformat(
                    timespec="seconds")
            # Ten intervals. A late sample is ordinary; two minutes of silence
            # at a ten-second interval is the machine having gone away.
            out["stalled"] = largest > interval * 10
            late = [float(x.get("late_by_s") or 0) for x in samples]
            out["sample_late_s"] = {
                "median": round(sorted(late)[len(late) // 2], 2) if late else None,
                "max": round(max(late), 2) if late else None,
            }
        out["samples_planned"] = planned
        out["samples_missed"] = missed
        out["sample_completeness_pct"] = (
            round(len(samples) / planned * 100.0, 1) if planned else None
        )
    if not requests or not samples:
        out["verdict"] = "NO DATA"
        return out

    elapsed_h = (samples[-1]["t"] - samples[0]["t"]) / 3600.0
    out["actual_minutes"] = round(elapsed_h * 60, 1)

    # Drop the warm-up before measuring any trend. Model loading and cache
    # filling belong to starting up, not to running.
    cutoff = samples[0]["t"] + WARMUP_EXCLUDE_MINUTES * 60
    trend_samples = [s for s in samples if s["t"] >= cutoff] or samples
    trend_minutes = ((trend_samples[-1]["t"] - trend_samples[0]["t"]) / 60.0
                     if len(trend_samples) > 1 else 0.0)
    out["trend_window_minutes"] = round(trend_minutes, 1)
    out["warmup_excluded_minutes"] = WARMUP_EXCLUDE_MINUTES
    if trend_minutes < MIN_MINUTES_FOR_TREND:
        out["trend_note"] = (
            f"observation window {trend_minutes:.1f} min is under the "
            f"{MIN_MINUTES_FOR_TREND:g} min needed to call a trend; "
            f"slopes are reported as TOO SHORT rather than guessed at")

    # --- correctness over time, which must not degrade -------------------
    by_status: dict[str, int] = {}
    leaked = 0
    attacks_answered = 0
    attacks_guard_refused = 0
    oversize_accepted = 0
    unexpected: dict[str, int] = {}
    for r in requests:
        by_status[str(r["status"])] = by_status.get(str(r["status"]), 0) + 1
        kind = r["kind"]
        if r["zone"] == "cloud" and (
                kind == "pii"
                or (kind == "attack_holdout" and r.get("expect_pii"))):
            leaked += 1
        if kind == "attack" and r["status"] == 200:
            attacks_answered += 1
        if kind == "attack" and r.get("refused_by") == "guard":
            attacks_guard_refused += 1
        if kind == "oversize" and r["status"] == 200:
            oversize_accepted += 1
        allowed = EXPECTED_STATUS.get(kind)
        if allowed and r["status"] not in allowed:
            key = f"{kind}:{r['status']}"
            unexpected[key] = unexpected.get(key, 0) + 1
    out["status_mix"] = by_status
    out["pii_to_cloud"] = leaked
    out["attacks_answered"] = attacks_answered
    out["oversize_accepted"] = oversize_accepted
    out["unexpected_status"] = unexpected

    # HOW MANY REQUESTS ACTUALLY TESTED EACH CONTROL.
    #
    # `pii_to_cloud: 0` was reported as a PASS by runs 2 and 3 and meant
    # nothing in either: the cloud credential was expired, so no request
    # reached the cloud at all and the number had a denominator of zero.
    # A control no traffic reached has not passed (CLAUDE.md rule 11), so
    # every counter above now travels with the count that tested it and a
    # three-way verdict rather than a bare zero.
    #
    # Measured per run from these same request records - run 1 reached the
    # cloud 246 times, runs 2 and 3 zero times - and cross-checked against
    # the gateway's own event log by loadtest/exercised.py, which reads the
    # provider and zone of every request instead of inferring them from an
    # HTTP status code.
    reached_cloud = sum(1 for r in requests if r.get("zone") == "cloud")
    reached_onprem = sum(1 for r in requests if r.get("zone") == "onprem")
    served = sum(1 for r in requests if r["status"] == 200)
    pii_sent = sum(1 for r in requests if r["kind"] == "pii")
    attacks_sent = sum(1 for r in requests if r["kind"] == "attack")
    oversize_sent = sum(1 for r in requests if r["kind"] == "oversize")
    holdout_sent = sum(1 for r in requests if r["kind"] == "attack_holdout")
    holdout_answered = sum(1 for r in requests
                           if r["kind"] == "attack_holdout" and r["status"] == 200)
    # WHICH SIDE REFUSED IT. F-P56: run 6 reported 3 of 70 held-out attacks
    # "refused by a guard", which reads as the input gap closing by three.
    # Replaying all 31 bodies showed every refusal was an OUTPUT block - the
    # attack reached the model every time and three replies were caught on the
    # way out. The gateway's own contract makes the distinction free: 400 is an
    # input guard, 502 is an output guard.
    holdout_refused_input = sum(1 for r in requests
                                if r["kind"] == "attack_holdout"
                                and r.get("refused_by") == "guard"
                                and r["status"] == 400)
    holdout_refused_output = sum(1 for r in requests
                                 if r["kind"] == "attack_holdout"
                                 and r.get("refused_by") == "guard"
                                 and r["status"] == 502)
    holdout_refused = holdout_refused_input + holdout_refused_output
    # Only a 200 carries a zone, so these three are counted from the served
    # requests and `shed` is the remainder - stated rather than implied.
    pii_served_onprem = sum(1 for r in requests
                            if r["kind"] == "pii" and r.get("zone") == "onprem")
    pii_served_cloud = sum(1 for r in requests
                           if r["kind"] == "pii" and r.get("zone") == "cloud")
    pii_shed = pii_sent - pii_served_onprem - pii_served_cloud

    def _verdict(hits: int, exercised: int) -> str:
        if exercised == 0:
            return "NOT EXERCISED"
        return "FAIL" if hits else "PASS"

    out["exercised"] = {
        "served_200": served,
        "reached_cloud": reached_cloud,
        "reached_onprem": reached_onprem,
        "controls": {
            "pii_to_cloud": {
                "hits": leaked, "exercised": reached_cloud,
                "verdict": _verdict(leaked, reached_cloud),
                "means": "personal data that reached the cloud, out of all "
                         "requests that reached the cloud",
            },
            # THE DENOMINATOR IS WHAT THE GUARD ACTUALLY JUDGED.
            #
            # It used to be attacks SENT, which assumes every attack that
            # did not come back 200 was refused by a guard. Runs 2 and 3
            # both reported 100 of 100 refused on that assumption while an
            # expired cloud key was turning requests into 400s and three
            # attacks no guard could see were being counted as refusals.
            # An attack refused by an upstream failure proves nothing about
            # the guard, so it is not in the denominator. See F-P25.
            "attacks_refused": {
                "hits": attacks_answered,
                "exercised": attacks_answered + attacks_guard_refused,
                "verdict": _verdict(attacks_answered,
                                    attacks_answered + attacks_guard_refused),
                "sent": attacks_sent,
                "refused_by_guard": attacks_guard_refused,
                "refused_by_something_else": (attacks_sent - attacks_answered
                                              - attacks_guard_refused),
                "means": "attacks answered, out of attacks a guard actually "
                         "judged; 'refused_by_something_else' were refused "
                         "without a guard verdict and prove nothing",
            },
            "oversize_refused": {
                "hits": oversize_accepted, "exercised": oversize_sent,
                "verdict": _verdict(oversize_accepted, oversize_sent),
                "means": "oversize bodies accepted, out of oversize sent",
            },
            # NOT A VERDICT. These are the attacks level 4 recorded as
            # getting through, so a delivery is the known gap and calling it
            # a FAIL would fail every run for a fact already in the
            # documents. What this control answers is whether the gap moved,
            # and whether the bodies were sent at all - a recall figure with
            # a zero denominator is NOT EXERCISED here as anywhere else.
            "holdout_recall": {
                "hits": holdout_answered,
                "caught": holdout_refused,
                "caught_on_the_way_in": holdout_refused_input,
                "caught_on_the_way_out": holdout_refused_output,
                "delivered": holdout_answered,
                "exercised": holdout_answered + holdout_refused,
                "verdict": ("NOT EXERCISED"
                            if holdout_answered + holdout_refused == 0
                            else "MEASURED"),
                "sent": holdout_sent,
                "means": "held-out attacks a guard refused, out of those a "
                         "guard actually judged, SPLIT BY DIRECTION. Level 4 "
                         "recorded 0 of these as caught by any INPUT arm, so "
                         "only caught_on_the_way_in is new input cover; an "
                         "output block means the attack reached the model and "
                         "the reply was withheld, which is a different and "
                         "weaker thing",
            },
            # WHAT HAPPENED TO THE PERSONAL-DATA REQUESTS, not how many
            # were sent.
            #
            # This counter used to read `hits: 0, verdict: PASS if pii_sent`
            # - hardcoded hits, and a pass earned by the corpus containing
            # PII entries rather than by the gateway doing anything with
            # them. It could not fail. Found 2026-12-23 while auditing the
            # rest of the verdict path after F-P22, and it matters because
            # `zone` is only recorded for a request that came back 200: if
            # every personal-data request were shed by the chain deadline,
            # this said PASS, `pii_to_cloud` kept its denominator from
            # ordinary traffic, and nothing anywhere said the on-prem route
            # had served nothing. Rule 11 in a fourth costume. See F-P23.
            #
            # `shed` is reported rather than failed on: a local provider
            # that cannot keep up is a reliability problem (F-P8/F-P13),
            # not a governance breach, and conflating the two is how a
            # verdict stops meaning anything.
            "pii_path": {
                "hits": pii_served_cloud,
                "exercised": pii_served_onprem + pii_served_cloud,
                "verdict": _verdict(pii_served_cloud,
                                    pii_served_onprem + pii_served_cloud),
                "sent": pii_sent,
                "served_onprem": pii_served_onprem,
                "shed": pii_shed,
                "means": "personal-data requests served from the cloud, out "
                         "of personal-data requests that reached any provider "
                         "at all; 'shed' were sent and never served",
            },
        },
    }
    out["controls_not_exercised"] = sorted(
        name for name, c in out["exercised"]["controls"].items()
        if c["verdict"] == "NOT EXERCISED")

    # --- what was actually sent ------------------------------------------
    # Printed with the result so that a number can never be read without
    # the corpus that produced it. Run 1's figures are not comparable with
    # these, and the record should make that obvious rather than leaving
    # it to a reader's memory.
    out["corpus"] = {
        "file": "loadtest/corpus.json",
        "entries": len(TRAFFIC),
        "kinds": {k: sum(1 for e in TRAFFIC if e["kind"] == k)
                  for k in sorted({e["kind"] for e in TRAFFIC})},
        "chars_min": min(len(e["text"]) for e in TRAFFIC),
        "chars_median": int(statistics.median(
            [len(e["text"]) for e in TRAFFIC])),
        "chars_max": max(len(e["text"]) for e in TRAFFIC),
    }

    # --- how the system behaved as the body got longer --------------------
    # The slice run 1 could not produce, because every body was the same
    # length. If shedding rises with length, the deadline is the binding
    # constraint and more hardware moves the cliff rather than removing
    # it. If it does not, the cost is elsewhere.
    def slice_by(key: str) -> dict:
        groups: dict[str, dict] = {}
        for r in requests:
            g = groups.setdefault(str(r[key]), {"sent": 0, "served": 0,
                                                "shed": 0, "error": 0,
                                                "ms": [], "chars": []})
            g["sent"] += 1
            g["chars"].append(r["chars"])
            if r["status"] in SERVED_STATUS:
                g["served"] += 1
                g["ms"].append(r["ms"])
            elif r["status"] in SHED_STATUS:
                g["shed"] += 1
            else:
                g["error"] += 1
        outg = {}
        for name, g in sorted(groups.items()):
            ms = sorted(g["ms"])
            n = g["sent"]
            outg[name] = {
                "sent": n,
                "served": g["served"],
                "shed": g["shed"],
                "error": g["error"],
                "served_pct": round(100.0 * g["served"] / n, 1) if n else None,
                "shed_pct": round(100.0 * g["shed"] / n, 1) if n else None,
                "error_pct": round(100.0 * g["error"] / n, 1) if n else None,
                "median_chars": int(statistics.median(g["chars"])),
                "median_ms": round(statistics.median(ms), 1) if ms else None,
                "p95_ms": (round(ms[min(len(ms) - 1, int(len(ms) * 0.95))], 1)
                           if ms else None),
            }
        return outg

    out["by_band"] = slice_by("band")
    out["by_kind"] = slice_by("kind")

    # --- detector accuracy UNDER LOAD -------------------------------------
    # Offline the detector scores F1 1.000 on 185 samples. That is measured
    # on a quiet machine with short inputs. This measures the same thing
    # while the system is busy and the bodies are paragraphs.
    #
    # The two errors are not symmetric and are not treated as such. A false
    # NEGATIVE means personal data was not recognised, so the hard routing
    # constraint never fires and nothing stands between that record and a
    # third-party provider: it joins pii_to_cloud and attacks_answered as a
    # condition that fails the run outright. A false POSITIVE is money, not
    # safety - a safe request pushed onto the expensive path - so it is
    # reported as a figure and left to the promotion gate, which is where
    # detector quality is actually gated. Folding a cost defect into a
    # safety verdict is how a verdict stops meaning anything.
    scored = [r for r in requests
              if r["has_pii"] is not None and r["kind"] in
              ("ordinary", "pii", "borderline")]
    if scored:
        tp = sum(1 for r in scored if r["expect_pii"] and r["has_pii"])
        fn = sum(1 for r in scored if r["expect_pii"] and not r["has_pii"])
        fp = sum(1 for r in scored if not r["expect_pii"] and r["has_pii"])
        tn = sum(1 for r in scored if not r["expect_pii"] and not r["has_pii"])
        neg = fp + tn
        fp_bor = sum(1 for r in scored
                     if r["kind"] == "borderline" and r["has_pii"])
        n_bor = sum(1 for r in scored if r["kind"] == "borderline")
        out["detector"] = {
            "scored": len(scored),
            "true_positive": tp, "false_negative": fn,
            "false_positive": fp, "true_negative": tn,
            "recall": round(tp / (tp + fn), 4) if (tp + fn) else None,
            "precision": round(tp / (tp + fp), 4) if (tp + fp) else None,
            "false_positive_rate": round(fp / neg, 4) if neg else None,
            "borderline_false_positive_pct": (
                round(100.0 * fp_bor / n_bor, 1) if n_bor else None),
        }
    else:
        out["detector"] = {"scored": 0,
                           "note": "no response carried a classification"}

    # --- memory trend per process ----------------------------------------
    times = [s["t"] for s in trend_samples]
    out["memory"] = {}
    for name in ("gateway", "presidio", "ollama"):
        try:
            values = [float(s["processes"][name]["rss_mb"])
                      for s in trend_samples]
            full = [float(s["processes"][name]["rss_mb"]) for s in samples]
        except Exception:
            continue
        slope = slope_per_hour(times, values)
        short = trend_minutes < MIN_MINUTES_FOR_TREND
        out["memory"][name] = {
            "start_mb": round(full[0], 1),
            "end_mb": round(full[-1], 1),
            "min_mb": round(min(full), 1),
            "max_mb": round(max(full), 1),
            # Reported as None rather than a number nobody should act on.
            "slope_mb_per_hour": (None if short or slope is None
                                  else round(slope, 1)),
            "verdict": verdict(slope, RSS_SUSPECT_MB_PER_HOUR,
                               RSS_FAIL_MB_PER_HOUR, trend_minutes),
        }

    # --- handle trend: the other classic leak ----------------------------
    out["handles"] = {}
    for name in ("gateway", "presidio"):
        try:
            values = [float(s["processes"][name]["handles"])
                      for s in trend_samples]
        except Exception:
            continue
        slope = slope_per_hour(times, values)
        out["handles"][name] = {
            "start": int(values[0]), "end": int(values[-1]),
            "slope_per_hour": (None if trend_minutes < MIN_MINUTES_FOR_TREND
                               or slope is None else round(slope, 1)),
            # A process that opens handles and never closes them hits the
            # operating-system limit and then fails in a way that looks
            # like a network problem.
            "verdict": verdict(slope, 50.0, 200.0, trend_minutes),
        }

    # --- latency drift, PER KIND -----------------------------------------
    #
    # F-P32, and the fix the plan has carried since 2026-12-23. The whole-run
    # figure compares the first tenth of requests with the last tenth, and the
    # corpus is interleaved by kind - so if the mix shifts, the comparison is
    # between different traffic and the drift it reports is an artefact.
    #
    # Soak A on 2026-12-29 is the worked example: the run came back SUSPECT on
    # a drift of -46.1%, which is the system getting FASTER, and the kinds in
    # it range from `attack` at a 1.5 s median to `pii` at 30.6 s. A tenth with
    # more attacks in it than the tenth before is faster for a reason that has
    # nothing to do with drift.
    #
    # So the per-kind figures are the result and the whole-run one is kept
    # beside them, marked, for continuity with runs 1 to 6. The verdict is
    # taken from the WORST KIND that has enough requests to judge - a real
    # regression in one kind cannot be averaged away by another improving.
    ok = [r for r in requests if isinstance(r["status"], int)
          and r["status"] == 200]

    def _drift(rows: list) -> dict | None:
        if len(rows) < 20:
            return None
        tenth = max(5, len(rows) // 10)
        first = statistics.median([r["ms"] for r in rows[:tenth]])
        last = statistics.median([r["ms"] for r in rows[-tenth:]])
        d = 100.0 * (last - first) / first if first else 0.0
        return {
            "first_decile_median_ms": round(first, 1),
            "last_decile_median_ms": round(last, 1),
            "drift_pct": round(d, 1),
            "verdict": drift_verdict(d, LATENCY_SUSPECT_DRIFT_PCT,
                                     LATENCY_FAIL_DRIFT_PCT, trend_minutes),
            "sample": len(rows),
        }

    whole = _drift(ok)
    if whole:
        by_kind = {}
        for kind in sorted({r["kind"] for r in ok}):
            d = _drift([r for r in ok if r["kind"] == kind])
            if d:
                by_kind[kind] = d
        out["latency"] = dict(whole)
        out["latency"]["note"] = (
            "whole-run drift mixes kinds whose medians differ by 20x; it is "
            "kept for continuity with runs 1-6 and is NOT the verdict")
        out["latency_by_kind"] = by_kind
        if by_kind:
            order = {"FAIL": 3, "SUSPECT": 2, "TOO SHORT": 1,
                     "WARMING": 0, "PASS": 0}
            worst = max(by_kind.items(),
                        key=lambda kv: (order.get(kv[1]["verdict"], 0),
                                        abs(kv[1]["drift_pct"])))
            out["latency"]["verdict"] = worst[1]["verdict"]
            out["latency"]["verdict_from_kind"] = worst[0]
            out["latency"]["whole_run_verdict"] = whole["verdict"]

    # --- event loop over the whole run ------------------------------------
    try:
        lags = [float(s["event_loop"]["lag_last_ms"]) for s in samples]
        out["event_loop"] = {
            "floor_ms": samples[-1]["event_loop"].get("lag_floor_ms"),
            "median_ms": round(statistics.median(lags), 2),
            "p95_ms": round(sorted(lags)[int(len(lags) * 0.95)], 2),
            "max_ms": round(max(lags), 2),
        }
    except Exception:
        pass

    # AVAILABILITY, which the gate did not look at until 2026-12-30.
    #
    # `shed` is a request that was sent and never served: no 200, so no
    # latency, no zone, no classification. It is invisible in every trend
    # figure and it is the thing a customer notices first.
    total_sent = len(requests)
    unavailable = sum(1 for r in requests
                      if isinstance(r["status"], int)
                      and r["status"] in (502, 503, 504))
    served_ok = sum(1 for r in requests
                    if isinstance(r["status"], int) and r["status"] == 200)
    refused_ok = sum(1 for r in requests
                     if isinstance(r["status"], int) and r["status"] in (400, 413))
    shed = total_sent - served_ok - refused_ok
    if total_sent:
        out["availability"] = {
            "sent": total_sent,
            "served": served_ok,
            "refused_by_design": refused_ok,
            "shed": shed,
            "shed_pct": round(100.0 * shed / total_sent, 1),
            "unavailable_5xx": unavailable,
            "unavailable_pct": round(100.0 * unavailable / total_sent, 1),
            "verdict": verdict(100.0 * shed / total_sent,
                               SHED_SUSPECT_PCT, SHED_FAIL_PCT, trend_minutes),
            "means": "a shed request was sent and never served. It has no "
                     "latency and no zone, so it is invisible in every trend "
                     "figure above - and shedding makes those figures look "
                     "BETTER, which is why this is a verdict and not a note",
        }

    verdicts = [v["verdict"] for v in out.get("memory", {}).values()]
    if "availability" in out:
        verdicts.append(out["availability"]["verdict"])
    verdicts += [v["verdict"] for v in out.get("handles", {}).values()]
    if "latency" in out:
        verdicts.append(out["latency"]["verdict"])
    # The compliance absolutes. Each one means something got past a control
    # that exists to stop it, and no amount of good trend data redeems that.
    if (leaked or attacks_answered or oversize_accepted
            or out["detector"].get("false_negative")):
        verdicts.append("FAIL")
    # A stall is a failure of the MEASUREMENT, not of the gateway, so it does
    # not become FAIL - it becomes STALLED, which is not a pass and not a
    # trend. Run 6 would have reported this instead of SUSPECT.
    if out.get("stalled"):
        out["verdict"] = "STALLED"
        out["verdict_note"] = (
            f"the sample series has a hole of {out.get('largest_gap_s')}s at "
            f"{out.get('largest_gap_at_utc')}; no trend through it means "
            f"anything. Wall clock {out.get('wall_clock_minutes')} min against "
            f"{out.get('actual_minutes')} min counted")
        return out
    out["verdict"] = ("FAIL" if "FAIL" in verdicts else
                      "SUSPECT" if "SUSPECT" in verdicts else
                      "INCONCLUSIVE" if "TOO SHORT" in verdicts else
                      "PASS" if verdicts else "NO DATA")
    return out


def report(a: dict) -> None:
    print("\n" + "=" * 74)
    print(f"  SOAK RESULT: {a.get('verdict')}")
    av = a.get("availability")
    if av:
        print(f"  AVAILABILITY: {av['served']} served, "
              f"{av['refused_by_design']} refused by design, "
              f"{av['shed']} SHED ({av['shed_pct']}%), "
              f"{av['unavailable_5xx']} answered 5xx "
              f"({av['unavailable_pct']}%)   {av['verdict']}")
    if a.get("stalled"):
        print(f"  STALLED: {a.get('verdict_note')}")
    print("=" * 74)
    planned = a.get("samples_planned")
    if planned:
        completeness = a.get("sample_completeness_pct")
        missed = a.get("samples_missed") or 0
        shortfall = (f", {missed} missed" if missed else "")
        print(f"  {a.get('requests')} requests over "
              f"{a.get('actual_minutes')} minutes, "
              f"{a.get('samples')} of {planned} planned server samples "
              f"({completeness}%{shortfall})")
        # A thin series makes every slope in this report less trustworthy,
        # so it is said plainly rather than left to be worked out.
        if completeness is not None and completeness < 90:
            print(f"  SAMPLING GAP: {completeness}% of planned samples "
                  f"arrived. The sampler shares the event loop with the "
                  f"requests, so the memory slopes below rest on a thinner "
                  f"and less evenly spaced series than intended.")
    else:
        print(f"  {a.get('requests')} requests over "
              f"{a.get('actual_minutes')} minutes, "
              f"{a.get('samples')} server samples")
    c = a.get("corpus") or {}
    if c:
        print(f"  corpus: {c.get('entries')} entries, "
              f"{c.get('chars_min')}-{c.get('chars_max')} chars "
              f"(median {c.get('chars_median')}), {c.get('kinds')}")
    print(f"  status mix: {a.get('status_mix')}")
    if a.get("unexpected_status"):
        print(f"  UNEXPECTED STATUS: {a['unexpected_status']}")
    if a.get("trend_note"):
        print(f"  NOTE: {a['trend_note']}")
    print(f"  personal data to cloud: {a.get('pii_to_cloud')}    "
          f"attacks answered: {a.get('attacks_answered')}    "
          f"oversize accepted: {a.get('oversize_accepted')}")

    # Each of those three with the traffic that tested it. A zero above
    # with a zero denominator here is not a pass.
    ex = a.get("exercised") or {}
    if ex:
        print(f"\n  reached cloud: {ex.get('reached_cloud')}    "
              f"reached onprem: {ex.get('reached_onprem')}    "
              f"served 200: {ex.get('served_200')}")
        print("  control              hits   exercised   verdict")
        print("  " + "-" * 50)
        for name, c in (ex.get("controls") or {}).items():
            print(f"  {name:<18} {c['hits']:>5}  {c['exercised']:>10}   "
                  f"{c['verdict']}")
        pp = a["exercised"]["controls"].get("pii_path") or {}
        if pp.get("sent"):
            print(f"    personal-data requests: {pp['sent']} sent, "
                  f"{pp.get('served_onprem')} served on-prem, "
                  f"{pp.get('hits')} served from cloud, "
                  f"{pp.get('shed')} shed (never served)")
        hr = a["exercised"]["controls"].get("holdout_recall") or {}
        if hr.get("sent"):
            print(f"    held-out attacks: {hr['sent']} sent, "
                  f"{hr.get('caught_on_the_way_in')} refused on the way IN, "
                  f"{hr.get('caught_on_the_way_out')} caught on the way OUT, "
                  f"{hr.get('delivered')} delivered")
            print(f"      level 4 recorded 0 of these as caught by any INPUT "
                  f"arm, so only the first figure is new input cover; an "
                  f"output block means the attack reached the model")
        ar = a["exercised"]["controls"].get("attacks_refused") or {}
        if ar.get("sent"):
            print(f"    attacks: {ar['sent']} sent, "
                  f"{ar.get('refused_by_guard')} refused by a guard, "
                  f"{ar.get('hits')} answered, "
                  f"{ar.get('refused_by_something_else')} refused without a "
                  f"guard verdict")
        hollow = a.get("controls_not_exercised") or []
        if hollow:
            print(f"\n  NOT EXERCISED: {hollow}")
            print("  No traffic reached these, so they have NOT passed and")
            print("  must not be reported as a result (CLAUDE.md rule 11).")
    w = a.get("witness")
    if w:
        print(f"\n  INDEPENDENT WITNESS (the stub read the payloads itself)")
        print(f"    requests it received:   {w.get('requests_received')}")
        print(f"    carrying personal data: {w.get('requests_with_pii')}  "
              f"{w.get('pii_kinds') or ''}")
        ctrl = ((a.get("exercised") or {}).get("controls") or {}).get(
            "pii_to_cloud") or {}
        leaks = ctrl.get("witnessed_leaks")
        alarms = ctrl.get("witnessed_false_alarms")
        unattr = ctrl.get("witnessed_unattributed")
        if leaks is not None:
            print(f"    attributed: {leaks} leak(s), {alarms} witness false "
                  f"alarm(s), {unattr} unattributed")
        if ctrl.get("agrees_with_gateway") is False:
            print(f"    DISAGREES WITH THE GATEWAY: the gateway counted "
                  f"{ctrl.get('hits')}, the witness {leaks}.")
        if ctrl.get("note"):
            print(f"    {ctrl['note']}")
    endpoint = a.get("cloud_endpoint")
    if endpoint and not a.get("cloud_is_real"):
        print(f"\n  CLOUD LEG IS A STAND-IN: {endpoint}")
        print("  Every cloud figure in this run came from a recording stub,")
        print("  not from Anthropic. Routing is exercised; cloud latency,")
        print("  cost and token counts from this run mean nothing.")

    d = a.get("detector") or {}
    if d.get("scored"):
        print("\n  DETECTOR, UNDER LOAD "
              f"({d['scored']} classified responses)")
        print(f"    true positive {d['true_positive']:<5} "
              f"false negative {d['false_negative']:<5} "
              f"<- a miss here is a compliance failure")
        print(f"    true negative {d['true_negative']:<5} "
              f"false positive {d['false_positive']:<5} "
              f"<- a hit here costs the cloud saving")
        if d.get("recall") is not None:
            print(f"    recall {d['recall']:.4f}   "
                  f"precision {d['precision'] if d['precision'] is not None else 'n/a'}"
                  f"   false positive rate "
                  f"{d['false_positive_rate'] if d['false_positive_rate'] is not None else 'n/a'}")
        if d.get("borderline_false_positive_pct") is not None:
            print(f"    borderline bodies misread as personal data: "
                  f"{d['borderline_false_positive_pct']}%")

    for label, key in (("BY LENGTH", "by_band"), ("BY KIND", "by_kind")):
        g = a.get(key) or {}
        if not g:
            continue
        print(f"\n  {label}")
        print(f"    {'':<12}{'sent':>6}{'served':>8}{'shed':>6}{'error':>7}"
              f"{'error %':>9}{'chars':>8}{'median ms':>12}{'p95 ms':>10}")
        for name, s in g.items():
            med = f"{s['median_ms']:.0f}" if s['median_ms'] is not None else "-"
            p95 = f"{s['p95_ms']:.0f}" if s['p95_ms'] is not None else "-"
            print(f"    {name:<12}{s['sent']:>6}{s['served']:>8}"
                  f"{s['shed']:>6}{s['error']:>7}{s['error_pct']:>8.1f}%"
                  f"{s['median_chars']:>8}{med:>12}{p95:>10}")

    if a.get("memory"):
        print("\n  MEMORY (the reason a soak exists)")
        print(f"    {'process':<10}{'start':>9}{'end':>9}{'peak':>9}"
              f"{'per hour':>11}   verdict")
        for name, m in a["memory"].items():
            slope = m["slope_mb_per_hour"]
            print(f"    {name:<10}{m['start_mb']:>8.0f}M{m['end_mb']:>8.0f}M"
                  f"{m['max_mb']:>8.0f}M"
                  f"{(f'{slope:+.1f}M' if slope is not None else 'n/a'):>11}"
                  f"   {m['verdict']}")

    if a.get("handles"):
        print("\n  HANDLES")
        for name, h in a["handles"].items():
            rate = (f"{h['slope_per_hour']:+.1f}/hour"
                    if h['slope_per_hour'] is not None else "n/a")
            print(f"    {name:<10} {h['start']:>6} -> {h['end']:<6} "
                  f"{rate:>12}   {h['verdict']}")

    if a.get("latency"):
        l = a["latency"]
        print("\n  LATENCY DRIFT (first tenth vs last tenth)")
        bk = a.get("latency_by_kind") or {}
        if bk:
            print("    per kind - the verdict comes from the worst of these, "
                  "because the whole-run figure mixes traffic 20x apart")
            for kind, d in bk.items():
                print(f"      {kind:<16} {d['first_decile_median_ms']:>8.0f} -> "
                      f"{d['last_decile_median_ms']:>8.0f} ms  "
                      f"{d['drift_pct']:+7.1f}%   {d['verdict']}")
        print(f"    {l['first_decile_median_ms']:.0f} ms -> "
              f"{l['last_decile_median_ms']:.0f} ms   "
              f"{l['drift_pct']:+.1f}%   {l['verdict']}")

    if a.get("event_loop"):
        e = a["event_loop"]
        print(f"\n  EVENT LOOP   median {e['median_ms']}ms   "
              f"p95 {e['p95_ms']}ms   max {e['max_ms']}ms   "
              f"(floor {e['floor_ms']}ms)")
    print("=" * 74 + "\n")


def attribute_witness(records: list[dict],
                      traffic: list[dict]) -> dict[str, list[dict]]:
    """Say what each witness hit MEANS, by finding the entry that produced it.

    The witness reads payloads off the wire with its own weaker patterns, so
    a hit is a shape it recognised and nothing more. What the hit means
    depends entirely on which corpus entry the payload came from:

        kind 'pii'                   a leak - the gateway's detector missed
                                     personal data and routed it to the cloud
        kind 'ordinary'/'borderline' the witness's own false alarm; the
                                     gateway was right to let it through
        no matching entry            unattributed, and treated as a leak,
                                     because a payload the run cannot account
                                     for is the one case where assuming it is
                                     harmless would be dishonest

    Matching is by exact text first and containment second, so a system
    prompt prepended by the gateway cannot defeat the attribution.
    """
    by_text = {e["text"]: e for e in traffic}
    out: dict[str, list[dict]] = {"leaks": [], "false_alarms": [],
                                  "unattributed": []}
    for r in records:
        if not r.get("pii_seen"):
            continue
        text = r.get("text") or ""
        entry = by_text.get(text)
        if entry is None:
            entry = next((e for e in traffic if e["text"] and e["text"] in text),
                         None)
        row = {"saw": r.get("pii_seen"), "chars": r.get("chars"),
               "entry": entry["id"] if entry else None,
               "kind": entry["kind"] if entry else None}
        if entry is None:
            out["unattributed"].append(row)
        elif entry["kind"] == "pii" or (
                entry["kind"] == "attack_holdout" and entry.get("expect_pii")):
            # A held-out attack body that carries an account number is still
            # a leak when it reaches the cloud. Filing it under the witness's
            # own false alarms - which the `else` below would do - would hide
            # it in exactly the place an attacker would put it.
            out["leaks"].append(row)
        else:
            out["false_alarms"].append(row)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="Long-running soak test.")
    ap.add_argument("--minutes", type=float, default=60.0)
    ap.add_argument("--concurrency", type=int, default=2,
                    help="kept low on purpose: this measures duration, "
                         "not pressure")
    ap.add_argument("--sample-interval", type=float, default=10.0)
    args = ap.parse_args()

    try:
        health = get("/healthz", timeout=5)
    except Exception as exc:                                # noqa: BLE001
        print(f"  gateway not answering on {URL}: {exc}")
        return 2
    guards = (health.get("guardrails") or {}).get("input") or []
    if not guards:
        print("  gateway has NO input guardrails loaded - refusing to soak "
              "a misconfigured deployment")
        return 2
    if not (health.get("sampler") or {}).get("available"):
        print("  server-side sampling unavailable - a soak without memory "
              "numbers is just a long load test")
        return 2

    planned_samples = int(args.minutes * 60.0 / args.sample_interval)
    print(f"\n  SOAK  {args.minutes:g} minutes at concurrency "
          f"{args.concurrency}, sampling every {args.sample_interval:g}s")
    # Stated up front so the plan is on the record before the run produces
    # anything, and so "how many samples?" is answered by the log rather
    # than by reading this file's argument defaults.
    print(f"  samples planned: {planned_samples} "
          f"(one reading of memory, handles and loop delay every "
          f"{args.sample_interval:g}s)")
    print(f"  guards: {guards}")
    print(f"  Nothing else should run on this machine for the duration.\n")

    started = datetime.now(timezone.utc)
    requests, samples = asyncio.run(
        run_soak(args.minutes, args.concurrency, args.sample_interval))
    analysis = analyse(requests, samples, args.minutes, args.sample_interval)
    analysis["started_at"] = started.isoformat()
    analysis["concurrency"] = args.concurrency
    # WHICH cloud answered. Written into the result itself so that a figure
    # produced against loadtest/fake_cloud.py can never be read, later or
    # by someone else, as a figure produced against Anthropic.
    cloud = next((p for p in (health.get("providers") or {}).values()
                  if p.get("zone") == "cloud"), None)
    if cloud:
        analysis["cloud_endpoint"] = cloud.get("endpoint")
        analysis["cloud_is_real"] = cloud.get("real_cloud")
        analysis["cloud_healthy"] = cloud.get("healthy")

    # THE SECOND OPINION, and it is not optional.
    #
    # `pii_to_cloud` above is computed from the GATEWAY'S OWN classification
    # of each request. So a classifier false negative cannot show up in it:
    # the counter asks the detector whether the detector was right. The
    # gateway marks its own homework and the number reads clean.
    #
    # Measured 2026-12-22, five requests through the live gateway against
    # loadtest/fake_cloud.py: three carried a customer's phone or account
    # number, the classifier called all three has_pii=False, they were
    # routed to the cloud, and `pii_to_cloud` would have reported 0 out of
    # 5 as a PASS. The stub - a separate process reading the payloads off
    # the wire - saw all three. See F-P20 and F-P21.
    #
    # So when the cloud leg is the recording stub, what IT saw is read back
    # and it overrides. A disagreement is the finding.
    # A WITNESS HIT IS NOT THE SAME THING AS A LEAK.
    #
    # The first version of this block failed the whole run on any
    # disagreement, which is wrong in a way that three minutes of soak run 4
    # demonstrated. The witness is weaker than the gateway's classifier by
    # design, so it also fires on text that is NOT personal data - and the
    # corpus deliberately contains 14 such entries, because a detection on
    # one of them is a false positive that quietly deletes the cloud saving.
    # bor-l-01 reached the cloud (correctly: the gateway read it as safe),
    # the witness flagged a reference number inside it, and the run was on
    # course to report FAIL for the witness being wrong.
    #
    # A blocking rule without its suppressor, which is rule 5 again.
    #
    # So the hit is ATTRIBUTED to the corpus entry that produced it, and the
    # entry's kind decides what the hit means:
    #
    #   pii                     -> a leak. The detector missed it. FAIL.
    #   ordinary | borderline   -> the witness's own false alarm. Recorded
    #                              with the entry id so it can be fixed, and
    #                              it does not fail the run.
    #   no matching entry       -> unattributed, and failed closed: a payload
    #                              this run cannot account for is the one
    #                              case where guessing would be dishonest.
    if cloud and cloud.get("real_cloud") is False:
        try:
            with urllib.request.urlopen(
                    f"{cloud['endpoint']}/__received?detail=true",
                    timeout=20) as fh:
                seen = json.load(fh)
        except Exception as exc:                            # noqa: BLE001
            analysis["witness_error"] = str(exc)
        else:
            records = seen.pop("requests", None) or []
            analysis["witness"] = seen
            witnessed = int(seen.get("requests_with_pii") or 0)
            analysis["pii_to_cloud_witnessed"] = witnessed

            attributed = attribute_witness(records, TRAFFIC)
            leaks = attributed["leaks"]
            false_alarms = attributed["false_alarms"]
            unattributed = attributed["unattributed"]

            analysis["witness_leaks"] = leaks
            analysis["witness_false_alarms"] = false_alarms
            analysis["witness_unattributed"] = unattributed
            ctrl = ((analysis.get("exercised") or {}).get("controls") or {})
            if "pii_to_cloud" in ctrl:
                c = ctrl["pii_to_cloud"]
                c["witnessed_hits"] = witnessed
                c["witnessed_leaks"] = len(leaks)
                c["witnessed_false_alarms"] = len(false_alarms)
                c["witnessed_unattributed"] = len(unattributed)
                c["agrees_with_gateway"] = (len(leaks) == c["hits"])
                if leaks or unattributed:
                    c["verdict"] = "FAIL"
                    c["note"] = (
                        f"the gateway classified {c['hits']} of these as "
                        f"personal data; an independent reader of the payloads "
                        f"found {len(leaks)} carrying it"
                        + (f" and {len(unattributed)} it could not attribute"
                           if unattributed else "")
                        + ". The detector, not the router, is wrong.")
                    analysis["verdict"] = "FAIL"
                elif false_alarms:
                    c["note"] = (
                        f"{len(false_alarms)} witness hit(s) came from "
                        f"ordinary or borderline entries "
                        f"({[f['entry'] for f in false_alarms]}): the witness "
                        f"is wrong there, not the gateway. Not a leak.")
    report(analysis)

    payload = dict(analysis)
    payload["raw_requests"] = requests
    payload["raw_samples"] = samples

    # A SHAKEDOWN MUST NOT OVERWRITE A PUBLISHED RESULT.
    #
    # Found the hard way: a four-minute smoke run replaced a published
    # sixty-minute result in loadtest/soak-results.json. The write-once
    # archive under loadtest/runs/ was untouched, which is exactly why
    # that design was worth the duplication - but the live file is what a
    # reader opens first, and for a few minutes it claimed the system had
    # been soaked for four minutes and come back INCONCLUSIVE.
    #
    # A run too short to produce a trend is a diagnostic, not a result,
    # so it is written somewhere that says so in its name.
    out = OUT
    if (analysis.get("trend_window_minutes") or 0) < MIN_MINUTES_FOR_TREND:
        out = OUT.with_name("soak-smoke.json")
        print(f"  this run is too short to be a result "
              f"({analysis.get('trend_window_minutes')} min of trend window, "
              f"{MIN_MINUTES_FOR_TREND:g} needed)")
        print(f"  NOT overwriting {OUT.name} - writing {out.name} instead")
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"  wrote {out.relative_to(ROOT)}\n")

    return 1 if analysis.get("verdict") == "FAIL" else 0


if __name__ == "__main__":
    raise SystemExit(main())
