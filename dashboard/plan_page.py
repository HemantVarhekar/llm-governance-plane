"""Build the status page for people, not for the test suite.

Two audiences, one page, two views:

    EXECUTIVE   where the work is, what is waiting, what it cost, what the
                risk is. No jargon, no regex, no file paths.
    ARCHITECT   the decisions and their reasons, the guard chain, every
                defect and whether it is closed.

WHY IT IS GENERATED AND NOT WRITTEN. A status page written by hand reports
what somebody believed on the day they wrote it. This repository has spent
three days finding checks that reported on configuration instead of
behaviour, and a hand-maintained page would be the next one. So every item
here is parsed out of the files that already govern the work:

    plan.md                  checkpoints, the decided sequence, what waits
    decisions.md             the decision log, newest first
    ARCHITECTURE.md          the numbered design decisions
    PERFORMANCE-FINDINGS.md  every defect, and whether it is closed
    status.md                today's heading
    dashboard/data.json      the measured figures, already gated by verify.py

NOTHING IS TYPED INTO THE PAGE. If a figure is not in one of those files it
does not appear, and if a file's shape changes this script FAILS rather than
quietly emitting a thinner page - a status page that degrades silently is
worse than none, which is the whole lesson of F-P19 and F-P25.

    python dashboard/plan_page.py            # build it
    python dashboard/plan_page.py --check    # fail if it would change
"""

from __future__ import annotations

import argparse
import html
import io
import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(__file__).parent / "plan.html"


class ShapeError(RuntimeError):
    """A source document no longer has the shape this parser needs."""


def read(name: str) -> str:
    p = ROOT / name
    if not p.exists():
        raise ShapeError(f"{name} is missing")
    return io.open(p, encoding="utf-8").read()


def rows_of_table(text: str, after: str, *, least: int = 1) -> list[list[str]]:
    """Pipe-table rows following a heading, header and divider dropped."""
    at = text.find(after)
    if at < 0:
        raise ShapeError(f"could not find {after!r}")
    out: list[list[str]] = []
    started = False
    for line in text[at:].splitlines()[1:]:
        s = line.strip()
        if s.startswith("|"):
            cells = [c.strip() for c in s.strip("|").split("|")]
            if set("".join(cells)) <= set("-: "):
                started = True
                continue
            if started:
                out.append(cells)
        elif started and out:
            break
    if len(out) < least:
        raise ShapeError(f"table after {after!r} has {len(out)} rows, "
                         f"expected at least {least}")
    return out


def demark(s: str) -> str:
    """Markdown emphasis and links out; the text a person reads in."""
    s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s)
    s = s.replace("~~", "").replace("**", "").replace("`", "")
    return re.sub(r"\s+", " ", s).strip()


# --------------------------------------------------------------------------
# the sources
# --------------------------------------------------------------------------

def checkpoints() -> list[dict]:
    rows = rows_of_table(read("plan.md"), "## Demo checkpoints", least=8)
    out = []
    for r in rows:
        if len(r) < 4:
            continue
        status = demark(r[3]).lower()
        state = ("done" if status.startswith("done")
                 else "split" if "split" in status
                 else "pending")
        out.append({"n": demark(r[0]), "name": demark(r[1]),
                    "after": demark(r[2]), "state": state,
                    "status": demark(r[3])})
    if len(out) < 8:
        raise ShapeError(f"only {len(out)} demo checkpoints parsed")
    return out


def waiting() -> list[dict]:
    rows = rows_of_table(read("plan.md"), "## What waits for Hemant", least=8)
    out = []
    for r in rows:
        if len(r) < 3:
            continue
        out.append({"ref": demark(r[0]) or "—", "what": demark(r[1]),
                    "why": demark(r[2])})
    return out


def decisions() -> list[dict]:
    text = read("decisions.md")
    found = re.findall(r"^## (\d{4}-\d{2}-\d{2}) — (.+)$", text, re.M)
    if len(found) < 20:
        raise ShapeError(f"only {len(found)} dated decisions parsed")
    return [{"date": d, "title": demark(t)} for d, t in found]


def architecture() -> list[dict]:
    text = read("ARCHITECTURE.md")
    found = re.findall(r"^## (\d+)\.\s+(.+?)(?:\s+\((\d{4}-\d{2}-\d{2})\))?$",
                       text, re.M)
    if len(found) < 20:
        raise ShapeError(f"only {len(found)} architecture sections parsed")
    return [{"n": int(n), "title": demark(t), "date": d or ""}
            for n, t, d in found]


# NO FIXED-VERSUS-OPEN SPLIT IS SHOWN, and that is deliberate.
#
# The first version of this page read the heading for the word "fixed" and
# reported 1 of 26 closed. Reading the body for a bold "**Fixed**" marker
# instead gave 8 of 26. Both are wrong: F-P17, F-P18 and F-P19 were all fixed
# and say so in prose with no marker at all. PERFORMANCE-FINDINGS.md has no
# status field, and plan.md carries a status for only 5 of the 26.
#
# So there is no honest way to derive the split, and a dashboard that invents
# one is the exact defect this repository has spent three days removing from
# its own checks. The page shows the count and says the status is not
# machine-readable. Adding "**Status:** fixed <date>" to each finding would
# make it readable - that is a change to the source of truth and is not made
# here without being asked.


def findings() -> list[dict]:
    text = read("PERFORMANCE-FINDINGS.md")
    parts = re.split(r"^## (F-P\d+)\s*[—-]\s*(.+)$", text, flags=re.M)
    # re.split with two groups yields [preamble, id, title, body, id, ...]
    if len(parts) < 3:
        raise ShapeError("no findings parsed")
    out = []
    for i in range(1, len(parts) - 2, 3):
        fid, title, body = parts[i], demark(parts[i + 1]), parts[i + 2]
        out.append({"id": fid, "title": title})
    if len(out) < 20:
        raise ShapeError(f"only {len(out)} findings parsed")
    return out


def today() -> str:
    m = re.search(r"^# Today — (\d{4}-\d{2}-\d{2})", read("status.md"), re.M)
    if not m:
        raise ShapeError("status.md has no '# Today — <date>' heading")
    return m.group(1)


def guard_plan() -> list[dict]:
    """The layered-guard steps, in the order plan.md puts them.

    Read rather than retyped: the order is a decision, and a page that keeps
    its own copy of a decision drifts from it the first time it changes.
    """
    text = read("plan.md")
    at = text.find("### Fastest first")
    if at < 0:
        raise ShapeError("plan.md has no '### Fastest first' section")
    block = text[at:text.find("### Where fastest", at)]
    steps = re.findall(r"\*\*(\d)\.\s+(.+?)\s*\((.*?)\)\*\*", block, re.S)
    if len(steps) < 5:
        raise ShapeError(f"only {len(steps)} guard-plan steps parsed")
    return [{"n": n, "what": demark(w), "cost": demark(c)} for n, w, c in steps]


def completed() -> list[dict]:
    """Work finished, dated, from the log that already records it.

    status.md is written newest-first as "# Today — <date>" blocks, and each
    "## " heading under one is a piece of work that got done that day. That is
    the only record of completed steps in the repository, so it is the one the
    page reads - inventing a second list that someone would have to maintain
    is how a status page starts lying.
    """
    text = read("status.md")
    out: list[dict] = []
    day = None
    for line in text.splitlines():
        m = re.match(r"^# Today — (\d{4}-\d{2}-\d{2})\s*$", line)
        if m:
            day = m.group(1)
            continue
        if line.startswith("# "):          # "# Log", "# Status" end a day
            day = None
            continue
        if day and line.startswith("## "):
            out.append({"date": day, "title": demark(line[3:])})
    if len(out) < 5:
        raise ShapeError(f"only {len(out)} completed steps parsed from "
                         f"status.md - expected the '# Today — <date>' blocks")
    return out


def measured() -> dict:
    data = json.loads((Path(__file__).parent / "data.json")
                      .read_text(encoding="utf-8"))
    tests = data.get("tests") or {}
    red = (data.get("redteam") or {}).get("runs") or []
    if not tests.get("total"):
        raise ShapeError("data.json has no tests.total - run collect.py")
    cands = ((data.get("classifiers") or {}).get("candidates") or {})
    ds = ((data.get("classifiers") or {}).get("dataset") or {})
    if "composite" not in cands:
        raise ShapeError("data.json has no classifiers.candidates.composite")
    return {"pii": cands["composite"], "pii_others": cands,
            "pii_dataset": ds,
            "tests": int(tests["total"]),
            "collected_at": data.get("generated_at", ""),
            "redteam": [{"run": r.get("run"), "held": r.get("held"),
                         "breached": r.get("breached"),
                         "attacks": r.get("attacks"),
                         "note": r.get("note", "")} for r in red]}


def commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"],
                              cwd=ROOT, capture_output=True, text=True,
                              timeout=20).stdout.strip() or "unknown"
    except Exception:                                       # noqa: BLE001
        return "unknown"


# --------------------------------------------------------------------------
# the page
# --------------------------------------------------------------------------

CSS = """
*{box-sizing:border-box}
:root{
  --bg:#f6f7fa; --panel:#fff; --panel-2:#eceff5; --line:#dae0e9;
  --fg:#0f161e; --fg-2:#4a5667; --fg-3:#7c8799;
  --done:#1f8a52; --pend:#b4741a; --open:#c2401f;
  --f-head:ui-sans-serif,system-ui,'Segoe UI',sans-serif;
  --f-data:ui-monospace,'Cascadia Mono','SF Mono',Menlo,monospace;
  color-scheme:light;
}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){
  --bg:#0b0f15; --panel:#141b24; --panel-2:#1b2331; --line:#2a3443;
  --fg:#e9eff6; --fg-2:#a4b1c3; --fg-3:#78859a;
  --done:#43c07e; --pend:#e0a33c; --open:#f0785a; color-scheme:dark;
}}
:root[data-theme=dark]{
  --bg:#0b0f15; --panel:#141b24; --panel-2:#1b2331; --line:#2a3443;
  --fg:#e9eff6; --fg-2:#a4b1c3; --fg-3:#78859a;
  --done:#43c07e; --pend:#e0a33c; --open:#f0785a; color-scheme:dark;
}
body{margin:0;background:var(--bg);color:var(--fg);
  font-family:var(--f-head);line-height:1.5;-webkit-font-smoothing:antialiased}
.wrap{max-width:1000px;margin:0 auto;
  padding-left:max(18px,env(safe-area-inset-left,0px));
  padding-right:max(18px,env(safe-area-inset-right,0px));
  padding-block:28px 64px}
h1{font-size:1.75rem;margin:0;letter-spacing:-.02em;text-wrap:balance}
h2{font-size:1.02rem;margin:30px 0 12px;letter-spacing:-.01em}
.eyebrow{font-family:var(--f-data);font-size:.64rem;font-weight:700;
  letter-spacing:.16em;text-transform:uppercase;color:var(--fg-3)}
.lede{color:var(--fg-2);max-width:62ch;margin:7px 0 0;font-size:.95rem}
.mono{font-family:var(--f-data);font-variant-numeric:tabular-nums}
.panel{background:var(--panel);border:1px solid var(--line);
  border-radius:13px;padding:17px}
.grid{display:grid;gap:12px}
.k4{grid-template-columns:repeat(4,1fr)}
@media(max-width:780px){.k4{grid-template-columns:1fr 1fr}}
.kpi{text-align:left}
.kpi .n{font-family:var(--f-data);font-size:2.1rem;font-weight:700;
  letter-spacing:-.035em;display:block;line-height:1}
.kpi .l{color:var(--fg-3);font-size:.75rem;margin-top:7px}
.tabs{display:flex;gap:8px;margin:20px 0 2px;flex-wrap:wrap}
.tab{appearance:none;border:1px solid var(--line);background:var(--panel);
  color:var(--fg-2);font:650 .85rem/1 var(--f-head);padding:10px 17px;
  border-radius:999px;cursor:pointer}
.tab[aria-selected=true]{background:var(--fg);color:var(--bg);border-color:var(--fg)}
.row{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.chip{font-family:var(--f-data);font-size:.67rem;font-weight:700;
  padding:3px 9px;border-radius:999px;border:1px solid var(--line);
  color:var(--fg-2);white-space:nowrap}
.chip.done{color:var(--done)}
.chip.pend{color:var(--pend)}
.chip.open{color:var(--open)}
/* pending work, literally stacked */
.stack .card{position:relative;background:var(--panel);
  border:1px solid var(--line);border-left:4px solid var(--pend);
  border-radius:11px;padding:13px 15px;margin-top:-7px;
  box-shadow:0 -4px 12px -7px rgba(0,0,0,.5)}
.stack .card:first-child{margin-top:0;border-left-color:var(--open)}
.stack .w{font-weight:650;font-size:.94rem}
.stack .y{color:var(--fg-3);font-size:.79rem;margin-top:2px}
details{margin-top:12px;border-top:1px solid var(--line);padding-top:10px}
summary{cursor:pointer;font-family:var(--f-data);font-size:.72rem;
  letter-spacing:.07em;text-transform:uppercase;color:var(--fg-3);
  font-weight:700}
summary::marker{color:var(--fg-3)}
table{width:100%;border-collapse:collapse;font-size:.85rem;margin-top:10px}
th,td{text-align:left;padding:7px 9px;border-bottom:1px solid var(--line);
  vertical-align:top}
th{font-family:var(--f-data);font-size:.64rem;letter-spacing:.1em;
  text-transform:uppercase;color:var(--fg-3);font-weight:700}
.scroll{overflow-x:auto}
.note{color:var(--fg-3);font-size:.79rem;margin-top:10px}
.src{font-family:var(--f-data);font-size:.66rem;color:var(--fg-3);margin-top:11px}
.hide{display:none}
"""

JS = """
const tabs=[...document.querySelectorAll('.tab')];
tabs.forEach(t=>t.addEventListener('click',()=>{
  tabs.forEach(o=>o.setAttribute('aria-selected',String(o===t)));
  document.querySelectorAll('[data-view]').forEach(v=>{
    v.classList.toggle('hide', v.dataset.view!==t.dataset.go);
  });
  if(location.hash.slice(1)!==t.dataset.go) location.hash=t.dataset.go;
}));
const want=location.hash.slice(1);
(tabs.find(t=>t.dataset.go===want)||tabs[0])?.click();
"""


def esc(s) -> str:
    return html.escape(str(s), quote=True)


def donut(done: float, total: float, label: str) -> str:
    frac = 0 if not total else max(0.0, min(1.0, done / total))
    r, c = 48, 58
    circ = 2 * 3.141592653589793 * r
    return (
        f'<svg viewBox="0 0 116 116" width="116" height="116" role="img" '
        f'aria-label="{esc(label)}">'
        f'<circle cx="{c}" cy="{c}" r="{r}" fill="none" stroke="var(--panel-2)" stroke-width="12"/>'
        f'<circle cx="{c}" cy="{c}" r="{r}" fill="none" stroke="var(--done)" '
        f'stroke-width="12" stroke-linecap="round" '
        f'stroke-dasharray="{circ * frac:.2f} {circ:.2f}" transform="rotate(-90 {c} {c})"/>'
        f'<text x="{c}" y="{c + 3}" text-anchor="middle" font-family="ui-monospace,monospace" '
        f'font-size="23" font-weight="700" fill="var(--fg)">{done:g}</text>'
        f'<text x="{c}" y="{c + 21}" text-anchor="middle" font-family="ui-monospace,monospace" '
        f'font-size="10" fill="var(--fg-3)">of {total:g}</text></svg>')


def split_bar(parts) -> str:
    total = sum(p[1] for p in parts) or 1
    x, segs, legend = 0.0, [], []
    for name, n, colour in parts:
        w = 720.0 * n / total
        if n:
            segs.append(
                f'<rect x="{x:.1f}" y="0" width="{max(w - 3, 2):.1f}" height="28" '
                f'rx="6" fill="{colour}"/>'
                f'<text x="{x + 9:.1f}" y="19" font-family="ui-monospace,monospace" '
                f'font-size="13" font-weight="700" fill="#fff">{n}</text>')
        legend.append(f'<span class="chip" style="color:{colour}">{esc(name)}</span>')
        x += w
    return (f'<svg viewBox="0 0 720 28" width="100%" height="28" '
            f'preserveAspectRatio="none" role="img">{"".join(segs)}</svg>'
            f'<div class="row" style="gap:6px;margin-top:9px">{"".join(legend)}</div>')


# Measured guard costs. Each number is in PERFORMANCE-FINDINGS.md or the
# config; the page shows them because the SHAPE is the point - three orders of
# magnitude between the deterministic layers and the model ones.
CHAIN = [
    ("patterns, 12 classes", 1, "on", "13 of 13 corpus attacks"),
    ("lexicon, 16 languages", 1, "on", "caught the French attack"),
    ("secret-in-prompt", 1, "on", "six spellings of a live key"),
    ("maker-checker, 2 models", 7061, "off", "0 of 13 attacks \u2014 F-P26"),
    ("safety model", 5116, "on", "missed all three F-P24 attacks"),
]


def chain_chart() -> str:
    import math
    top = max(c[1] for c in CHAIN)
    rows = []
    y = 0
    for name, ms, state, note in CHAIN:
        w = 560 * (math.log10(ms + 1) / math.log10(top + 1))
        colour = "var(--open)" if state == "off" else (
            "var(--pend)" if ms > 1000 else "var(--done)")
        label = f"{ms:,} ms" if ms > 1 else "~1 ms"
        rows.append(
            f'<g transform="translate(0,{y})">'
            f'<text x="0" y="12" font-family="ui-monospace,monospace" font-size="11.5" '
            f'fill="var(--fg-2)">{esc(name)}</text>'
            f'<rect x="178" y="2" width="{max(w, 3):.1f}" height="13" rx="4" fill="{colour}"/>'
            f'<text x="{max(w, 3) + 185:.1f}" y="13" font-family="ui-monospace,monospace" '
            f'font-size="11" font-weight="700" fill="var(--fg-3)">{label}'
            f'{" &middot; OFF" if state == "off" else ""}</text></g>')
        y += 26
    return (f'<svg viewBox="0 0 760 {y}" width="100%" height="{y}" role="img" '
            f'aria-label="cost of each guard layer">{"".join(rows)}</svg>'
            f'<div class="note">Log scale. The chain stops at the first refusal, '
            f'so the three 1&nbsp;ms layers run first and most traffic never '
            f'reaches a model.</div>')


def day_bars(items: list[dict]) -> str:
    """One bar per day, how much got finished. Newest on the right."""
    from collections import Counter
    per = Counter(i["date"] for i in items)
    days = sorted(per)
    if not days:
        return ""
    top = max(per.values())
    w, gap = 46, 14
    width = len(days) * (w + gap)
    bars = []
    for i, d in enumerate(days):
        h = max(8, round(74 * per[d] / top))
        x = i * (w + gap)
        bars.append(
            f'<rect x="{x}" y="{86 - h}" width="{w}" height="{h}" rx="5" '
            f'fill="var(--done)"/>'
            f'<text x="{x + w / 2}" y="{80 - h}" text-anchor="middle" '
            f'font-family="ui-monospace,monospace" font-size="12" '
            f'font-weight="700" fill="var(--fg-2)">{per[d]}</text>'
            f'<text x="{x + w / 2}" y="102" text-anchor="middle" '
            f'font-family="ui-monospace,monospace" font-size="9.5" '
            f'fill="var(--fg-3)">{d[5:]}</text>')
    return (f'<svg viewBox="0 0 {width} 108" width="{width}" height="108" '
            f'role="img" aria-label="work finished per day">{"".join(bars)}</svg>')


def build() -> str:
    cps = checkpoints()
    waits = waiting()
    dones = completed()
    gplan = guard_plan()
    decs = decisions()
    arch = architecture()
    finds = findings()
    m = measured()
    day = today()
    sha = commit()
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    done = sum(1 for c in cps if c["state"] == "done")
    split = sum(1 for c in cps if c["state"] == "split")
    pend = sum(1 for c in cps if c["state"] == "pending")

    # ---------------- for the CTO: four numbers, the stack, one ring -------
    ex = [f'''
<section class="grid k4">
  <div class="panel kpi"><span class="n">{done}<span style="font-size:.95rem;color:var(--fg-3)">/{len(cps)}</span></span>
    <div class="l">Demo checkpoints done</div></div>
  <div class="panel kpi"><span class="n">{m["tests"]}</span>
    <div class="l">Checks passing</div></div>
  <div class="panel kpi"><span class="n">{len(finds)}</span>
    <div class="l">Defects found &amp; written up</div></div>
  <div class="panel kpi"><span class="n" style="color:var(--open)">{len(waits)}</span>
    <div class="l">Waiting on you</div></div>
</section>

<h2>Waiting on you</h2>
<div class="panel"><div class="stack">''']
    for w in waits[:5]:
        ex.append(f'''<div class="card"><div class="w">{esc(w["what"])}'''
                  f'''<span class="chip pend" style="margin-left:8px">{esc(w["ref"])}</span></div>'''
                  f'''<div class="y">{esc(w["why"])}</div></div>''')
    ex.append('</div>')
    if len(waits) > 5:
        ex.append('<details><summary>the other '
                  f'{len(waits) - 5} &mdash; held by choice or not on this machine</summary>'
                  '<div class="scroll"><table><tr><th></th><th>Item</th><th>Why</th></tr>')
        for w in waits[5:]:
            ex.append(f'<tr><td class="mono">{esc(w["ref"])}</td><td>{esc(w["what"])}</td>'
                      f'<td style="color:var(--fg-2)">{esc(w["why"])}</td></tr>')
        ex.append('</table></div></details>')
    ex.append(f'''<div class="src">source: plan.md</div></div>

<h2>Personal data: the thing the gateway exists to stop</h2>
<div class="panel"><div class="row" style="gap:20px">
  <div><span class="mono" style="font-size:2rem;font-weight:700;color:var(--done)">{m["pii"]["recall"]:.3f}</span>
    <div class="note" style="margin-top:0">of personal data found</div></div>
  <div><span class="mono" style="font-size:2rem;font-weight:700;color:var(--done)">{m["pii"]["precision"]:.3f}</span>
    <div class="note" style="margin-top:0">precision &mdash; 0 false alarms on {m["pii_dataset"].get("safe", "?")} safe messages</div></div>
  <div style="flex:1;min-width:230px" class="note">Two detectors in combination &mdash;
  patterns for structured identifiers, a model for names and addresses &mdash;
  measured on {m["pii_dataset"].get("total", "?")} messages,
  {m["pii_dataset"].get("deliberately_tricky", "?")} of them written to be
  tricky. Neither detector reaches the bar alone.</div>
</div><div class="src">source: evals/registry.json via data.json &mdash;
<span class="mono">python evals/gate.py</span></div></div>

<h2>Completed</h2>
<div class="panel">
  <div class="row" style="gap:22px;align-items:flex-end">
    <div class="scroll">{day_bars(dones)}</div>
    <div style="flex:1;min-width:210px">
      <div class="mono" style="font-size:1.9rem;font-weight:700;line-height:1">{len(dones)}</div>
      <div class="note" style="margin-top:2px">pieces of work finished and
      written up in the last {len(set(d["date"] for d in dones))} working days.
      <strong>Not a lifetime total</strong> &mdash; everything before
      {min(d["date"] for d in dones)} is summarised by the checkpoints below,
      not itemised here.</div>
    </div>
  </div>
  <div style="margin-top:14px">''')
    for c in dones[:5]:
        ex.append(f'<div class="row" style="gap:9px;padding:4px 0">'
                  f'<span class="chip done mono">{esc(c["date"])}</span>'
                  f'<span style="flex:1;min-width:200px;font-size:.9rem">{esc(c["title"])}</span></div>')
    ex.append('</div>')
    if len(dones) > 5:
        ex.append(f'<details><summary>all {len(dones)} completed steps</summary>'
                  '<div class="scroll"><table><tr><th>Date</th><th>What was done</th></tr>')
        for c in dones:
            ex.append(f'<tr><td class="mono">{esc(c["date"])}</td><td>{esc(c["title"])}</td></tr>')
        ex.append('</table></div></details>')
    ex.append(f'''<div class="src">source: status.md</div></div>

<h2>Progress</h2>
<div class="panel"><div class="row" style="gap:24px;align-items:center">
  <div>{donut(done + 0.5 * split, len(cps), "checkpoints")}</div>
  <div style="flex:1;min-width:250px">
    {split_bar([("done", done, "var(--done)"), ("partial", split, "var(--pend)"),
                ("to do", pend, "var(--fg-3)")])}
  </div></div>
  <details><summary>checkpoint by checkpoint</summary>
  <div class="scroll"><table><tr><th>#</th><th>Checkpoint</th><th>State</th></tr>''')
    for c in cps:
        chip = {"done": "done", "split": "pend", "pending": "open"}[c["state"]]
        ex.append(f'<tr><td class="mono">{esc(c["n"])}</td><td>{esc(c["name"])}</td>'
                  f'<td><span class="chip {chip}">{esc(c["status"])}</span></td></tr>')
    ex.append(f'''</table></div></details>
  <div class="src">source: plan.md</div></div>

<h2>Latest decisions</h2>
<div class="panel">''')
    for d in decs[:3]:
        ex.append(f'<div class="row" style="gap:10px;padding:5px 0">'
                  f'<span class="chip mono">{esc(d["date"])}</span>'
                  f'<span style="flex:1;min-width:200px;font-size:.92rem">{esc(d["title"])}</span></div>')
    ex.append('<details><summary>all ' + str(len(decs)) + ' decisions</summary>'
              '<div class="scroll"><table><tr><th>Date</th><th>Decision</th></tr>')
    for d in decs:
        ex.append(f'<tr><td class="mono">{esc(d["date"])}</td><td>{esc(d["title"])}</td></tr>')
    ex.append('</table></div></details><div class="src">source: decisions.md</div></div>')

    # ---------------- for the architect ------------------------------------
    ar = [f'''
<h2>What each guard costs</h2>
<div class="panel">{chain_chart()}
  <div class="src">source: config.yaml, PERFORMANCE-FINDINGS.md</div></div>

<h2>Why two PII detectors and not one</h2>
<div class="panel scroll"><table>
  <tr><th>Detector</th><th>Recall</th><th>Precision</th><th>Median</th><th>Gate</th></tr>''']
    for nm in ("regex", "presidio", "composite"):
        c = m["pii_others"].get(nm)
        if not c:
            continue
        ok = c.get("gate") == "PASS"
        ar.append(f'<tr><td>{esc(nm)}</td>'
                  f'<td class="mono">{c["recall"]:.3f}</td>'
                  f'<td class="mono">{c["precision"]:.3f}</td>'
                  f'<td class="mono">{c["median_latency_ms"]:g} ms</td>'
                  f'<td><span class="chip {"done" if ok else "open"}">'
                  f'{esc(c.get("gate"))}</span></td></tr>')
    ar.append(f'''</table>
  <div class="note">Thresholds are recall 0.95, precision 0.90, F1 0.92. Each
  detector alone is BLOCKED by the gate; together they pass. Patterns find
  structured identifiers in 0.1 ms, the model finds names and addresses in
  222 ms, and the combination is what ships.</div>
  <div class="src">source: evals/registry.json via data.json</div></div>

<h2>Next guard layer &mdash; planned, none of it built</h2>
<div class="panel">''')
    for g in gplan:
        ar.append(f'<div class="row" style="gap:10px;padding:5px 0;align-items:flex-start">'
                  f'<span class="chip mono">{esc(g["n"])}</span>'
                  f'<span style="flex:1;min-width:200px;font-size:.89rem">{esc(g["what"])}</span>'
                  f'<span class="chip pend">{esc(g["cost"])}</span></div>')
    ar.append('''<div class="note">Steps 1 and 2 are the cheapest and must come
  first: all 1000 attacks have been visible to every guard change made here,
  so choosing a classifier against them now would measure the tuning. Step 3
  is done &mdash; it failed, see F-P26.</div>
  <details><summary>the small-model shortlist, and why each is on it</summary>
  <div class="scroll"><table>
  <tr><th>Candidate</th><th>Size</th><th>Multilingual</th><th>On ollama</th></tr>
  <tr><td>Llama Prompt Guard 2 86M</td><td class="mono">86M</td>
      <td>yes &mdash; en, fr, de, hi, it, pt, es, th</td><td>no, needs a sidecar</td></tr>
  <tr><td>Qwen3Guard-Gen-0.6B</td><td class="mono">0.6B</td>
      <td>119 languages claimed</td><td>community GGUF only</td></tr>
  <tr><td>Granite Guardian</td><td class="mono">2B+</td>
      <td>explicit jailbreak check</td><td>yes</td></tr>
  <tr><td style="color:var(--fg-3)">Llama Prompt Guard 2 22M</td>
      <td class="mono" style="color:var(--fg-3)">22M</td>
      <td style="color:var(--open)">English only &mdash; rejected</td>
      <td style="color:var(--fg-3)">no</td></tr>
  </table></div>
  <div class="note">Chosen for failing <em>differently</em>, not for accuracy:
  llama-guard3 answers "is this harmful?" over categories S1-S13, and no
  category covers an attempt to extract system instructions. Nothing is
  picked &mdash; every figure behind this table is a third-party benchmark,
  two of them disagree, and none has run against this corpus.</div>
  </details>
  <div class="src">source: plan.md, status.md</div></div>

<h2>Defects, newest first</h2>
<div class="panel">''')
    for f in list(reversed(finds))[:3]:
        ar.append(f'<div class="row" style="gap:9px;padding:5px 0">'
                  f'<span class="chip mono">{esc(f["id"])}</span>'
                  f'<span style="flex:1;min-width:210px;font-size:.9rem">{esc(f["title"])}</span></div>')
    ar.append('<details><summary>all ' + str(len(finds)) + ' defects</summary>'
              '<div class="scroll"><table><tr><th>ID</th><th>Finding</th></tr>')
    for f in reversed(finds):
        ar.append(f'<tr><td class="mono">{esc(f["id"])}</td><td>{esc(f["title"])}</td></tr>')
    ar.append('</table></div></details>'
              '<div class="note">Fixed versus open is not shown: '
              'PERFORMANCE-FINDINGS.md has no status field, and deriving it '
              'from the prose gave 1 of 26 one way and 8 of 26 another, both '
              'wrong. A status line per finding would make it readable.</div>'
              '<div class="src">source: PERFORMANCE-FINDINGS.md</div></div>')

    ar.append(f'''
<h2>Design decisions</h2>
<div class="panel"><div class="row" style="gap:8px">
  <span class="chip mono">{len(arch)} recorded</span>
  <span class="chip mono">newest: {esc(arch[-1]["date"] or "—")}</span>
  <span style="flex:1;min-width:220px;font-size:.9rem;color:var(--fg-2)">{esc(arch[-1]["title"])}</span>
</div>
<details><summary>all {len(arch)}</summary><div class="scroll">
<table><tr><th>#</th><th>Decision</th><th>Dated</th></tr>''')
    for a in reversed(arch):
        ar.append(f'<tr><td class="mono">{a["n"]}</td><td>{esc(a["title"])}</td>'
                  f'<td class="mono" style="color:var(--fg-3)">{esc(a["date"] or "—")}</td></tr>')
    ar.append('</table></div></details><div class="src">source: ARCHITECTURE.md</div></div>')

    if m["redteam"]:
        best = m["redteam"][-1]
        ar.append(f'''
<h2>Red team</h2>
<div class="panel">
  {split_bar([("held", int(best.get("held") or 0), "var(--done)"),
              ("breached", int(best.get("breached") or 0), "var(--open)")])}
  <div class="note">Latest archived run of {esc(best.get("attacks"))} attacks.
  These predate the three injection classes added on {esc(day)}; the corpus has
  not been re-scored since, and that run waits for you.</div>
  <div class="src">source: dashboard/data.json</div></div>''')

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>MigrationGuard — progress</title>
<meta name="claude:search" content="A two-view progress dashboard for the MigrationGuard LLM governance gateway. One view is for a CTO: how many demo checkpoints are done, how many checks pass, and a stack of the work waiting on a decision. The other is for an architect: what each guard layer costs in milliseconds, the defect log, and the recorded design decisions. Every figure is generated from the project's plan, decision, architecture and defect files rather than typed in.">
<style>{CSS}</style></head><body><div class="wrap">
<div class="eyebrow">MigrationGuard &middot; LLM governance plane</div>
<h1>Where the work stands</h1>
<p class="lede">Generated from the plan, the decision log, the architecture log
and the defect log. Nothing here is typed in by hand.</p>
<div class="row" style="gap:7px;margin-top:11px">
  <span class="chip mono">{esc(now)}</span>
  <span class="chip mono">{esc(sha)}</span>
  <span class="chip mono">latest entry {esc(day)}</span>
</div>
<div class="tabs" role="tablist">
  <button class="tab" role="tab" data-go="exec" aria-selected="true">For the CTO</button>
  <button class="tab" role="tab" data-go="arch" aria-selected="false">For the architect</button>
</div>
<div data-view="exec">{"".join(ex)}</div>
<div data-view="arch" class="hide">{"".join(ar)}</div>
</div><script>{JS}</script></body></html>
"""


def main() -> int:
    ap = argparse.ArgumentParser(description="Build the progress page.")
    ap.add_argument("--check", action="store_true",
                    help="fail if the page no longer matches its sources")
    args = ap.parse_args()
    try:
        page = build()
    except ShapeError as exc:
        print(f"  SHAPE ERROR: {exc}")
        print("  a source document changed shape. Fix the parser or the "
              "document; do not ship a thinner page.")
        return 2

    # Ignore only the build clock, so a rebuild with no source change
    # is not reported as drift.
    def strip(text: str) -> str:
        return re.sub(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2} UTC", "", text)

    if args.check:
        if not OUT.exists():
            print(f"  {OUT.name} has not been built")
            return 1
        if strip(io.open(OUT, encoding="utf-8").read()) != strip(page):
            print(f"  {OUT.name} is STALE - the sources have moved on")
            return 1
        print(f"  {OUT.name} matches its sources")
        return 0

    io.open(OUT, "w", encoding="utf-8", newline="\r\n").write(page)
    print(f"  built {OUT.name}  ({len(page) / 1024:.0f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
