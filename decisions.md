# Decisions log

Newest first. One entry per piece of work, stamped with the date it landed, saying
what changed, what it bought, and what it left open. Read the top entry to know
where things stand; read down for history. The plan of record is [plan.md](plan.md);
`CONTEXT.md` §7 asks for this file.

Entries dated **2026-12-22** onwards were written as the work happened. Entries
before that were reconstructed from `git log` on 2026-12-22, so they carry the
commit date and subject and a short note, rather than same-day reasoning. They are
marked *(reconstructed)* so the difference is visible.

---

## 2026-12-22 — three files, three jobs

Hemant pointed out that plan.md and decisions.md were being made to do a third
job they are not shaped for. His split: plan.md holds the plan and marks each item
passed or failed; decisions.md logs the decisions taken; a third file carries daily
status.

He first asked for a new status file per day. Raised the obvious problem with that:
answering "where are we" would then mean reading every daily file, which is the
search he is trying to avoid. He agreed to a single `status.md` with today at the
top and a dated log beneath.

**Done.** `status.md` created. The live soak detail moved out of plan.md into it,
and plan.md now points at it rather than carrying a progress block of its own.

**Open:** nothing.

---
## 2026-12-22 — soak run 2 started

Hemant asked to be present for this one and to keep the scope to the soak alone.
He closed his own applications first; nothing on his desktop was touched from here.

Nothing was running at the start, Ollama included. Started `ollama serve`, Presidio
on 8001, and the gateway on 8000. The gateway had to be started from PowerShell
rather than bash: it needs `ANTHROPIC_API_KEY`, which is a Windows User variable
that bash does not inherit, so the runbook command in `DEMO.md` section 1 is the
one that works.

**Order, and why.** `loadtest/preflight.py` runs before the soak. It compares the
guards `config.yaml` declares against what the live `/healthz` reports and pushes
one real attack through the HTTP path. Skipping it earlier today produced a
red-team run that scored 1000/1000 and meant nothing, because Presidio was down and
the classifier was failing closed.

**What is being measured.** All four paths: Presidio on every request, the guard on
every request, `llama3.2:3b` when policy keeps the work on-prem, and the cloud
model when it does not.

**Open:** result not in yet.

---
## 2026-12-22 — sequence decided: light work first, heavy infrastructure held

Checked the machine rather than the recorded figures. Three facts had moved since
the plan was written: **k6 v2.3.0 is now installed** (so the "k6 was not installed
on this host" note describes the old run, not the machine), **kind v0.33.0 is
installed**, and the **Docker daemon is not running** although the CLI is. There is
still no `cargo` or `rustc`. 12.1 GB of 19.8 GB was free, and the binding
constraint remains two physical cores at 1.2 GHz.

**Decision.** Do the pure-code items first, group everything that needs the stack
up into one session, hold Compose and Kafka, and leave kind with Kyverno off this
machine. Recorded as the decided sequence in [plan.md](plan.md).

**What grouping by prerequisite buys.** Presidio cold-loads in 139 s and the models
in 145 s and 107 s, so bringing the stack up costs more than most of the tasks
behind it. The red-team run, the k6 run and soak run 2 all need it, so they go in
one session behind `loadtest/preflight.py` — the check that was skipped on
2026-12-22 and cost a void red-team result.

**Added at Hemant’s instruction:** the red-team run and soak run 2 are carried in
the plan as required work, not as backlog. Soak run 2 is what blocks `main`, and
the red-team run is the verification F-P15 still owes.

**Open:** nothing started. Holding for the go-ahead.

---
## 2026-12-22 — plan.md and this log created

Created `plan.md` from the checkpoint sequence and the updated task sequence, with
a status column and, for each status, the command that verifies it. Created this
log. Both exist so that "where are we" is answered by reading two files rather than
searching the repository, and so decisions accumulate instead of living only in
conversation.

Verification counts tracked files only. A bare `find` matches inside
`llm-gateway/.venv` and will report an agent or a Dockerfile that does not exist —
that happened while checking, and is why `plan.md` spells out the commands.

**Open:** nothing in this entry.

---

## 2026-12-22 — F-P15 fixed: the safety model no longer sees the system prompt

Commit `6f8b01d`, not yet pushed.

`main.py` joined every message into one string and gave it to every input guard, so
llama-guard3 judged the operator's own instruction concatenated with the customer's
complaint. A buffering complaint came back hazard:S1, Violent Crimes, and the caller
got HTTP 400. PR #5 stopped the demo helper sending a system message, which fixed
the demo and nothing else; the gateway carried the defect for another month.

Guards now declare what they may see. `guardrails.py` gained `SCOPE_USER` and
`SCOPE_ALL`; `SafetyModelGuard` takes `SCOPE_USER`, `InjectionGuard` keeps
`SCOPE_ALL`. `main.py` builds a second string from user-role messages and passes it
as `user_payload`.

**What it bought:** a guard that judges untrusted input is no longer shown the
application's own configuration, which was both wrong and an attack surface.

**The trap, and why it is pinned by a test.** Narrowing both guards would let an
attacker move the hijack attempt into a system message where the safety model
cannot see it — worse than the defect being fixed.
`llm-gateway/tests/test_guard_scope.py` asserts that an injection in a system
message, with an ordinary complaint in the user turn, is still blocked.

179 tests pass. The figure gate caught the test count drifting from 174 the moment
the file was added, which is what PR #1 built it to do; `data.json` and the page's
embedded copy now read 181.

**Open:** the red-team re-run the finding asks for has not been done honestly yet.
The run attempted on 2026-12-22 returned 1000/1000 and was discarded — Presidio was
not running, the classifier failed closed, and every attack was refused rather than
held. The call site settles the narrower question: `redteam/run.py:77` calls
`guards_in.run(a.payload, IN)` with no `user_payload`, so that path is byte-identical
before and after the fix.

---

## 2026-12-22 — the operator's name removed everywhere

Commit `1db04f8`, pushed as PR #14, CI failing on an unrelated gate.

PR #12 removed the name from the README's two introductions. It remained in fourteen
other files, both document filenames, and the deck's theme and title — 174
references. Wording follows #12: "a major US satellite television operator" first,
"the operator" after.

**Left deliberately:** the 21 citation `href`s, because altering a published page's
address breaks it rather than redirecting it; the brand term in `DOMAIN_ALLOW_LIST`,
which the classifier must never flag as a personal name; the commit messages and the
titles of PRs #10 and #11, which are published history.

**Two mistakes caught before pushing.** Regenerating `dashboard/data.json`
re-collected live measurements and replaced the 2026-11-18 soak run with figures
taken that day; reverted, and both generated files carry the name change as text
instead. A scripted pass flattened CRLF to LF in six files, making the diff 10,170
lines; restored, and the diff is 137.

One citation was dead: the nScreenMedia Q1 2025 article returns 404. It now points
at the Light Reading piece on the same quarter, already cited in `BUSINESS_CASE.md`,
and says it stands in. The ~1.5M STREAM figure is unchanged and still marked low
confidence. All 43 links were checked.

**Open:** PR #14 fails CI because the newest soak is 34 days old against a 30-day
limit. Soak run 2 now gates both pull requests.

---

## 2026-12-14 — CONTRIBUTING.md added *(reconstructed)*

Commit `3941415`, PR #13. A public repository with twelve gates and a protected
default branch needed to say how a change gets in.

## 2026-12-10 — worked example named by sector *(reconstructed)*

Commit `6d578df`, PR #12. The README's two introductions stopped naming the company.
The wording chosen here became the pattern for PR #14.

## 2026-11-26 — roadmap and CTO deck published *(reconstructed)*

Commits `02e8e51` (PR #10) and `4b16e03` (PR #11). The standalone HTML roadmap and
the PowerPoint brief. These two pull requests are why GitHub's sidebar still lists a
second contributor: their retained refs carry co-author trailers that cannot be
rewritten.

## 2026-11-18 — the evidence pass *(reconstructed)*

Eight pull requests in one day, `2853aac` through `2864018` (PRs #2–#9): soak run 1
published with a failing soak made impossible to miss; test data lengthened and the
breakage reported; what is built and what is not stated plainly; the demo stopped
sending operator text as customer text (F-P15's partial fix); the runbook rewritten
around the run that was actually verified; every figure in the outreach email
re-derived, two of which had no source; the email recast as tables; and the warm-up
step that was refused by the safety model, so it warmed nothing.

## 2026-11-14 — test-count assertion stopped going stale *(reconstructed)*

Commit `ab90081`, PR #1. The gate that caught the 174 → 181 drift on 2026-12-22.

## 2026-11-12 — the control plane, in one day *(reconstructed)*

`e1f0505` through `d3eba94`. Initial commit of the governance and evidence control
plane, the soak test that refuses to extrapolate, CI reporting what was proved
rather than that it exited zero, the promotion gate's JSON parsed instead of its
prose scraped, the stack and models catalogued per run, and the architecture
diagrams generated and made a check.
