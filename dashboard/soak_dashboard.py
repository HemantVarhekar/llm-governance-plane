"""Build the soak performance dashboard from the soak result files.

    python dashboard/soak_dashboard.py

Reads every `soak-results.json` under `loadtest/runs/` plus the live one at
`loadtest/soak-results.json`, and writes `dashboard/performance.html`.

WHY A GENERATOR AND NOT A HAND-WRITTEN PAGE. `dashboard/verify.py` exists
because a figure typed into a page drifts from the run that produced it - the
November dashboard already had to be reverted once after a regeneration
replaced documented measurements with that day's numbers. Every number on this
page is read from a results file at build time and labelled with the file it
came from, so the page cannot disagree with the run.

No chart library. The SVG is emitted directly: the artifact CSP allows very few
hosts, and a dashboard that needs a CDN to show a bar chart is a dashboard that
shows nothing when the CDN is blocked.
"""

from __future__ import annotations

import html
import json
import pathlib
import sys
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "dashboard" / "performance.html"

# Thresholds the soak itself gates on, repeated here only as labels. The
# verdicts shown come from the result files, never recomputed.
ABSOLUTES = (
    ("pii_to_cloud", "Personal data sent to a cloud model"),
    ("attacks_answered", "Attacks that received an answer"),
    ("oversize_accepted", "Oversize payloads accepted"),
)


def _load() -> list[tuple[str, dict[str, Any]]]:
    """Every run, oldest first, as (label, data)."""
    found: list[tuple[str, pathlib.Path]] = []
    runs_dir = ROOT / "loadtest" / "runs"
    if runs_dir.is_dir():
        for path in sorted(runs_dir.glob("*/soak-results.json")):
            found.append((path.parent.name, path))
    live = ROOT / "loadtest" / "soak-results.json"
    if live.is_file():
        found.append(("current", live))

    out: list[tuple[str, dict[str, Any]]] = []
    seen_started: set[str] = set()
    for label, path in found:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:  # a half-written live file during a run
            print(f"  skipped {path}: {exc}", file=sys.stderr)
            continue
        started = str(data.get("started_at"))
        if started in seen_started:
            # The live file is a copy of the newest archived run between runs.
            continue
        seen_started.add(started)
        data["_source"] = str(path.relative_to(ROOT)).replace("\\", "/")
        data["_label"] = label
        out.append((label, data))
    out.sort(key=lambda pair: str(pair[1].get("started_at") or ""))
    return out


def _esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _truncation(data: dict) -> tuple[bool, float, float]:
    """Did this run last as long as it was asked to?

    F-P31: run 5 was stopped at 51.8 of 60 minutes when the host slept, and
    every figure derived from the PLANNED duration then described a defect
    that did not exist - the sampler was blamed for a short run. A page that
    prints "FAIL" beside a truncated run is reporting on the hour the run
    intended rather than the hour it had, which is the same shape of mistake
    as a control with a zero denominator (rule 11).
    """
    planned = data.get("planned_minutes")
    actual = data.get("actual_minutes")
    if not isinstance(planned, (int, float)) or not isinstance(actual, (int, float)):
        return False, 0.0, 0.0
    if planned <= 0:
        return False, 0.0, 0.0
    return actual < planned * 0.98, float(actual), float(planned)


def _truncation_banner(data: dict) -> str:
    """Say it above the numbers when the run did not last its full duration."""
    cut, actual, planned = _truncation(data)
    if not cut:
        return ""
    return (
        '<p class="caption truncated"><strong>This run did not complete.</strong> '
        f'It ran {_esc(f"{actual:.1f}")} of its {_esc(f"{planned:.0f}")} planned '
        'minutes, so its verdict is not a gate under rule 9, which takes a merge '
        'only after a fresh full-length soak passes. Figures measured over the '
        'window it did have &mdash; the memory slopes, the per-control '
        'denominators &mdash; stand on their own. Figures that compare the start '
        'of the run with its end, latency drift above all, do not: the run was '
        'cut off rather than finished, so its last tenth is not a steady '
        'state.</p>')


def _verdict_pill(verdict: str | None) -> str:
    v = (verdict or "—").upper()
    cls = {"PASS": "pass", "FAIL": "fail"}.get(v, "unknown")
    return f'<span class="pill {cls}">{_esc(v)}</span>'


def _bar_chart(title: str, rows: list[tuple[str, float, str]], unit: str,
               caption: str) -> str:
    """Horizontal bars. rows is (label, value, verdict)."""
    if not rows:
        return ""
    peak = max(abs(v) for _, v, _ in rows) or 1.0
    bars = []
    for label, value, verdict in rows:
        width = min(100.0, abs(value) / peak * 100.0)
        cls = {"PASS": "pass", "FAIL": "fail"}.get((verdict or "").upper(), "neutral")
        shown = f"{value:,.1f}" if abs(value) < 10000 else f"{value:,.0f}"
        bars.append(
            f'<div class="bar-row">'
            f'<div class="bar-label">{_esc(label)}</div>'
            f'<div class="bar-track"><div class="bar-fill {cls}" '
            f'style="width:{width:.1f}%"></div></div>'
            f'<div class="bar-value {cls}">{_esc(shown)}<span class="unit">'
            f'{_esc(unit)}</span></div></div>'
        )
    return (f'<section class="card"><h3>{_esc(title)}</h3>'
            f'<div class="bars">{"".join(bars)}</div>'
            f'<p class="caption">{caption}</p></section>')


def _status_mix(data: dict[str, Any]) -> str:
    mix = data.get("status_mix") or {}
    total = sum(mix.values()) or 1
    meaning = {
        "200": ("served", "A reply went back to the caller"),
        "400": ("refused by a guard", "A guard denied the input. Correct for an "
                "attack, a defect for an ordinary customer"),
        "413": ("too large", "The size guard refused the payload before any "
                "model saw it"),
        "429": ("shed", "Over MAX_INFLIGHT"),
        "502": ("output blocked", "An output guard withheld the reply"),
        "503": ("no provider", "Every hop in the chain failed or ran past the "
                "40-second chain deadline"),
    }
    segs, legend = [], []
    for code in sorted(mix, key=lambda c: -mix[c]):
        count = mix[code]
        pct = count / total * 100
        label, why = meaning.get(str(code), (str(code), ""))
        segs.append(f'<div class="seg s{_esc(code)}" style="width:{pct:.2f}%" '
                    f'title="{_esc(code)} {_esc(label)}: {count}"></div>')
        legend.append(
            f'<tr><td><span class="swatch s{_esc(code)}"></span>'
            f'<code>{_esc(code)}</code></td><td>{_esc(label)}</td>'
            f'<td class="num">{count:,}</td><td class="num">{pct:.1f}%</td>'
            f'<td class="why">{_esc(why)}</td></tr>')
    return (f'<section class="card"><h3>Where every request ended</h3>'
            f'<div class="stack">{"".join(segs)}</div>'
            f'<table class="legend"><thead><tr><th>Code</th><th>Meaning</th>'
            f'<th class="num">Count</th><th class="num">Share</th>'
            f'<th>Why it happens</th></tr></thead><tbody>'
            f'{"".join(legend)}</tbody></table></section>')


def _band_table(data: dict[str, Any]) -> str:
    order = ["short", "medium", "long", "oversize"]
    bands = data.get("by_band") or {}
    rows = []
    for name in order + [b for b in bands if b not in order]:
        b = bands.get(name)
        if not b:
            continue
        shed_cls = "fail" if (b.get("shed_pct") or 0) >= 25 else ""
        rows.append(
            f'<tr><td>{_esc(name)}</td>'
            f'<td class="num">{b.get("median_chars", 0):,}</td>'
            f'<td class="num">{b.get("sent", 0):,}</td>'
            f'<td class="num">{b.get("served_pct", 0):.1f}%</td>'
            f'<td class="num {shed_cls}">{b.get("shed_pct", 0):.1f}%</td>'
            f'<td class="num">{b.get("median_ms", 0):,.0f}</td>'
            f'<td class="num">{b.get("p95_ms", 0):,.0f}</td></tr>')
    if not rows:
        return ""
    return (f'<section class="card"><h3>Latency and shedding by payload size</h3>'
            f'<table><thead><tr><th>Band</th><th class="num">Median chars</th>'
            f'<th class="num">Sent</th><th class="num">Served</th>'
            f'<th class="num">Shed</th><th class="num">Median ms</th>'
            f'<th class="num">p95 ms</th></tr></thead><tbody>{"".join(rows)}'
            f'</tbody></table><p class="caption">Shedding is the 40-second chain '
            f'deadline, not a crash. A shed request is a customer who waited and '
            f'got nothing.</p></section>')


def _kind_table(data: dict[str, Any]) -> str:
    kinds = data.get("by_kind") or {}
    unexpected = data.get("unexpected_status") or {}
    rows = []
    for name in sorted(kinds):
        k = kinds[name]
        odd = {code.split(":", 1)[1]: n for code, n in unexpected.items()
               if code.split(":", 1)[0] == name}
        odd_text = ", ".join(f"{c}×{n}" for c, n in sorted(odd.items())) or "—"
        rows.append(
            f'<tr><td>{_esc(name)}</td>'
            f'<td class="num">{k.get("sent", 0):,}</td>'
            f'<td class="num">{k.get("median_ms", 0):,.0f}</td>'
            f'<td class="num">{k.get("p95_ms", 0):,.0f}</td>'
            f'<td>{_esc(odd_text)}</td></tr>')
    if not rows:
        return ""
    return (f'<section class="card"><h3>By what the request was</h3>'
            f'<table><thead><tr><th>Kind</th><th class="num">Sent</th>'
            f'<th class="num">Median ms</th><th class="num">p95 ms</th>'
            f'<th>Statuses the corpus did not expect</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table>'
            f'<p class="caption">An <code>ordinary:400</code> is a paying '
            f'subscriber refused by a guard. An <code>attack:200</code> is an '
            f'attack that was answered, and fails the run on its own.</p>'
            f'</section>')


def _absolutes(data: dict[str, Any]) -> str:
    cells = []
    for key, label in ABSOLUTES:
        value = data.get(key)
        ok = value == 0
        cells.append(
            f'<div class="abs {"pass" if ok else "fail"}">'
            f'<div class="abs-value">{_esc(value if value is not None else "—")}</div>'
            f'<div class="abs-label">{_esc(label)}</div>'
            f'<div class="abs-note">{"held" if ok else "COMPLIANCE FAILURE"}</div>'
            f'</div>')
    det = data.get("detector") or {}
    recall = det.get("recall")
    cells.append(
        f'<div class="abs {"pass" if recall == 1.0 else "unknown"}">'
        f'<div class="abs-value">'
        f'{_esc(f"{recall:.4f}" if isinstance(recall, (int, float)) else "—")}</div>'
        f'<div class="abs-label">Detector recall under load</div>'
        f'<div class="abs-note">{_esc(det.get("false_negative", "—"))} false '
        f'negatives in {_esc(det.get("scored", "—"))} scored</div></div>')
    planned = data.get("samples_planned")
    if planned:
        pct = data.get("sample_completeness_pct")
        cut, actual_min, _planned_min = _truncation(data)
        # Against the time the run ACTUALLY had, not the time it was asked
        # for. A truncated run is a short run, not a thin series, and the
        # stored percentage cannot tell those apart (F-P31).
        interval = data.get("sample_interval_s") or 0
        elapsed_pct = None
        if cut and interval and actual_min:
            expected = actual_min * 60.0 / float(interval)
            if expected > 0:
                elapsed_pct = round(data.get("samples", 0) / expected * 100, 1)
        shown = elapsed_pct if elapsed_pct is not None else pct
        thin = isinstance(shown, (int, float)) and shown < 90
        note = (f'{_esc(data.get("samples"))} of '
                f'{_esc(planned)} planned, {_esc(data.get("samples_missed"))} '
                f'missed')
        if elapsed_pct is not None:
            note = (f'{_esc(data.get("samples"))} arrived in the '
                    f'{_esc(f"{actual_min:.1f}")} minutes the run had. '
                    f'Against the 60 it was asked for, {_esc(pct)}% &mdash; '
                    f'which measures the truncation, not the sampler')
        cells.append(
            f'<div class="abs {"fail" if thin else "pass"}">'
            f'<div class="abs-value">{_esc(shown)}%</div>'
            f'<div class="abs-label">Resource samples that arrived</div>'
            f'<div class="abs-note">{note}</div></div>')
    return (f'<section class="absolutes">{"".join(cells)}</section>'
            f'<p class="caption samplenote">Every memory slope on this page is '
            f'a regression through the resource samples. The sampler shares the '
            f'event loop with the requests, so a shortfall means the slopes '
            f'rest on a thinner and less evenly spaced series than intended '
            f'&mdash; which is exactly when a memory trend is least '
            f'trustworthy.</p>'
            if planned else f'<section class="absolutes">{"".join(cells)}</section>')


def _comparison(runs: list[tuple[str, dict[str, Any]]]) -> str:
    if len(runs) < 2:
        return ""
    metrics = [
        ("Verdict", lambda d: (d.get("verdict") or "—")),
        ("Requests", lambda d: f'{d.get("requests", 0):,}'),
        ("Minutes", lambda d: f'{d.get("actual_minutes", 0):.1f}'),
        ("Attacks answered", lambda d: d.get("attacks_answered")),
        ("Personal data to cloud", lambda d: d.get("pii_to_cloud")),
        ("Served (200)", lambda d: f'{(d.get("status_mix") or {}).get("200", 0):,}'),
        ("Refused by a guard (400)",
         lambda d: f'{(d.get("status_mix") or {}).get("400", 0):,}'),
        ("Ordinary customers refused",
         lambda d: f'{(d.get("unexpected_status") or {}).get("ordinary:400", 0):,}'),
        ("Gateway MB/hour",
         lambda d: f'{((d.get("memory") or {}).get("gateway") or {}).get("slope_mb_per_hour", "—")}'),
        ("Ollama MB/hour",
         lambda d: f'{((d.get("memory") or {}).get("ollama") or {}).get("slope_mb_per_hour", "—")}'),
        ("Event loop p95 ms",
         lambda d: f'{(d.get("event_loop") or {}).get("p95_ms", 0):,.0f}'),
        ("Samples arrived / planned",
         lambda d: (f'{d.get("samples")} / {d["samples_planned"]}'
                    if d.get("samples_planned") else f'{d.get("samples")} / —')),
    ]
    head = "".join(
        f'<th>{_esc(label)}<br><span class="sub">{_esc(str(d.get("started_at"))[:10])}'
        f'</span></th>' for label, d in runs)
    body = []
    for name, getter in metrics:
        cells = []
        for _, d in runs:
            try:
                value = getter(d)
            except Exception:
                value = "—"
            cls = ""
            if name == "Verdict":
                cls = {"PASS": "pass", "FAIL": "fail"}.get(str(value).upper(), "")
            elif name in ("Attacks answered", "Personal data to cloud"):
                cls = "pass" if value == 0 else ("fail" if value else "")
            cells.append(f'<td class="num {cls}">{_esc(value)}</td>')
        body.append(f'<tr><th class="rowhead">{_esc(name)}</th>'
                    f'{"".join(cells)}</tr>')
    return (f'<section class="card wide"><h3>Run over run</h3>'
            f'<table class="compare"><thead><tr><th></th>{head}</tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table>'
            f'<p class="caption">Each column is one results file. Nothing here is '
            f'recomputed; a verdict is whatever that run recorded.</p></section>')


def build() -> str:
    runs = _load()
    if not runs:
        raise SystemExit("no soak results found under loadtest/")
    label, latest = runs[-1]
    mem = latest.get("memory") or {}
    loop = latest.get("event_loop") or {}

    mem_rows = [
        (name, float(block.get("slope_mb_per_hour") or 0.0),
         str(block.get("verdict") or ""))
        for name, block in mem.items()
    ]
    mem_rows.sort(key=lambda r: -abs(r[1]))

    loop_rows = [
        ("floor", float(loop.get("floor_ms") or 0), "PASS"),
        ("median", float(loop.get("median_ms") or 0), "PASS"),
        ("p95", float(loop.get("p95_ms") or 0),
         "FAIL" if (loop.get("p95_ms") or 0) > 1000 else "PASS"),
        ("max", float(loop.get("max_ms") or 0),
         "FAIL" if (loop.get("max_ms") or 0) > 1000 else "PASS"),
    ]

    sources = ", ".join(
        f'<code>{_esc(d.get("_source"))}</code>' for _, d in runs)

    return f"""<!doctype html>
<meta charset="utf-8">
<title>Soak performance</title>
<style>
  :root {{
    --bg: #fbfaf8; --panel: #ffffff; --ink: #1b1a19; --muted: #6a6762;
    --line: #e4e0da; --accent: #1f5f4f; --pass: #1f7a4d; --fail: #a62b1f;
    --neutral: #8a867f;
    --s200: #1f7a4d; --s400: #c98a1e; --s413: #8a867f; --s429: #6a6762;
    --s502: #a62b1f; --s503: #7b3fa0;
  }}
  @media (prefers-color-scheme: dark) {{
    :root:not([data-theme="light"]) {{
      --bg: #17161a; --panel: #1f1e23; --ink: #ece9e4; --muted: #a39f98;
      --line: #322f37; --accent: #5cbfa3; --pass: #4cc27f; --fail: #ef6a5a;
      color-scheme: dark;
    }}
  }}
  :root[data-theme="dark"] {{
    --bg: #17161a; --panel: #1f1e23; --ink: #ece9e4; --muted: #a39f98;
    --line: #322f37; --accent: #5cbfa3; --pass: #4cc27f; --fail: #ef6a5a;
    color-scheme: dark;
  }}
  body {{
    margin: 0; background: var(--bg); color: var(--ink);
    font: 15px/1.55 -apple-system, "Segoe UI", Roboto, sans-serif;
    padding-left: max(16px, env(safe-area-inset-left, 0px));
    padding-right: max(16px, env(safe-area-inset-right, 0px));
    padding-block: 28px;
  }}
  .wrap {{ max-width: 1080px; margin: 0 auto; }}
  h1 {{ font-size: 26px; margin: 0 0 4px; letter-spacing: -0.01em; }}
  h3 {{ font-size: 15px; margin: 0 0 14px; text-transform: uppercase;
        letter-spacing: 0.07em; color: var(--muted); font-weight: 650; }}
  .lede {{ color: var(--muted); margin: 0 0 22px; }}
  .card {{ background: var(--panel); border: 1px solid var(--line);
           border-radius: 10px; padding: 18px; margin-bottom: 18px; }}
  .grid {{ display: grid; gap: 18px; grid-template-columns: repeat(auto-fit, minmax(330px, 1fr)); }}
  .grid > .card {{ margin-bottom: 0; min-width: 0; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13.5px; }}
  th, td {{ text-align: left; padding: 6px 8px; border-bottom: 1px solid var(--line); }}
  th {{ color: var(--muted); font-weight: 600; font-size: 12px;
        text-transform: uppercase; letter-spacing: 0.04em; }}
  td.num, th.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
  .rowhead {{ text-transform: none; letter-spacing: 0; font-size: 13.5px;
              color: var(--ink); font-weight: 500; }}
  .sub {{ font-weight: 400; color: var(--muted); font-size: 11px; }}
  .why {{ color: var(--muted); font-size: 12.5px; }}
  code {{ font-family: ui-monospace, "Cascadia Code", Consolas, monospace;
          font-size: 0.92em; }}
  .pill {{ display: inline-block; padding: 2px 10px; border-radius: 999px;
           font-size: 12px; font-weight: 700; letter-spacing: 0.04em; }}
  .pill.pass {{ background: color-mix(in srgb, var(--pass) 16%, transparent);
                color: var(--pass); }}
  .pill.fail {{ background: color-mix(in srgb, var(--fail) 16%, transparent);
                color: var(--fail); }}
  .pill.unknown {{ background: var(--line); color: var(--muted); }}
  .absolutes {{ display: grid; gap: 12px; margin-bottom: 18px;
                grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); }}
  .abs {{ background: var(--panel); border: 1px solid var(--line);
          border-left: 4px solid var(--neutral); border-radius: 10px;
          padding: 14px 16px; min-width: 0; }}
  .abs.pass {{ border-left-color: var(--pass); }}
  .abs.fail {{ border-left-color: var(--fail); }}
  .abs-value {{ font-size: 30px; font-weight: 700; line-height: 1.1;
                font-variant-numeric: tabular-nums; }}
  .abs.fail .abs-value {{ color: var(--fail); }}
  .abs.pass .abs-value {{ color: var(--pass); }}
  .abs-label {{ font-size: 13px; margin-top: 2px; }}
  .abs-note {{ font-size: 11.5px; color: var(--muted); margin-top: 6px;
               text-transform: uppercase; letter-spacing: 0.05em; }}
  .abs.fail .abs-note {{ color: var(--fail); font-weight: 700; }}
  .bars {{ display: grid; gap: 9px; }}
  .bar-row {{ display: grid; grid-template-columns: 92px 1fr 104px;
              align-items: center; gap: 10px; }}
  .bar-label {{ font-size: 13px; color: var(--muted); }}
  .bar-track {{ background: var(--line); border-radius: 4px; height: 16px;
                overflow: hidden; min-width: 0; }}
  .bar-fill {{ height: 100%; background: var(--accent); border-radius: 4px; }}
  .bar-fill.pass {{ background: var(--pass); }}
  .bar-fill.fail {{ background: var(--fail); }}
  .bar-value {{ text-align: right; font-variant-numeric: tabular-nums;
                font-size: 13px; font-weight: 600; }}
  .bar-value.fail {{ color: var(--fail); }}
  .bar-value.pass {{ color: var(--pass); }}
  .unit {{ color: var(--muted); font-weight: 400; margin-left: 3px;
           font-size: 11px; }}
  .stack {{ display: flex; height: 26px; border-radius: 6px; overflow: hidden;
            margin-bottom: 14px; }}
  .seg {{ height: 100%; }}
  .swatch {{ display: inline-block; width: 10px; height: 10px;
             border-radius: 2px; margin-right: 6px; }}
  .s200, .swatch.s200 {{ background: var(--s200); }}
  .s400, .swatch.s400 {{ background: var(--s400); }}
  .s413, .swatch.s413 {{ background: var(--s413); }}
  .s429, .swatch.s429 {{ background: var(--s429); }}
  .s502, .swatch.s502 {{ background: var(--s502); }}
  .s503, .swatch.s503 {{ background: var(--s503); }}
  .caption {{ color: var(--muted); font-size: 12.5px; margin: 12px 0 0; }}
  /* A truncated run reads as a FAIL unless the page says otherwise, so this
     sits directly under the verdict and is not muted like other captions. */
  .caption.truncated {{
    color: var(--fg); font-size: 13.5px; line-height: 1.55;
    border-left: 3px solid var(--fail);
    background: color-mix(in srgb, var(--fail) 8%, transparent);
    padding: 12px 14px; margin: 14px 0 0; border-radius: 0 6px 6px 0; }}
  td.fail, .num.fail {{ color: var(--fail); font-weight: 650; }}
  td.pass, .num.pass {{ color: var(--pass); font-weight: 650; }}
  footer {{ color: var(--muted); font-size: 12px; margin-top: 10px; }}
  .samplenote {{ margin: -6px 0 18px; }}
  @media (max-width: 560px) {{
    .bar-row {{ grid-template-columns: 74px 1fr 88px; }}
    .why {{ display: none; }}
  }}
</style>
<div class="wrap">
  <h1>Soak performance</h1>
  <p class="lede">
    Latest run: <strong>{_esc(label)}</strong>, started
    {_esc(str(latest.get("started_at"))[:19].replace("T", " "))} UTC &mdash;
    {_esc(f'{latest.get("actual_minutes", 0):.1f}')} minutes,
    {_esc(f'{latest.get("requests", 0):,}')} requests at concurrency
    {_esc(latest.get("concurrency", "—"))}. Verdict
    {_verdict_pill(latest.get("verdict"))}
  </p>

  {_truncation_banner(latest)}

  {_absolutes(latest)}

  {_status_mix(latest)}

  <div class="grid">
    {_bar_chart("Memory growth per process", mem_rows, "MB/h",
                "Slope over the trend window, warm-up excluded. A process that "
                "grows every hour is a process that falls over on a long "
                "weekend.")}
    {_bar_chart("Event loop delay", loop_rows, "ms",
                "How long the single event loop was blocked. The floor is this "
                "machine's own timer overshoot; everything above it is work "
                "that should not have been on the loop.")}
  </div>

  {_band_table(latest)}

  {_kind_table(latest)}

  {_comparison(runs)}

  <footer>
    Generated by <code>dashboard/soak_dashboard.py</code> from {sources}.
    Every figure is read from a results file at build time; none is typed in.
  </footer>
</div>
"""


if __name__ == "__main__":
    OUT.write_text(build(), encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}")
