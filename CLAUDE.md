# Working rules for this repository

Hemant's standing instructions. They apply to every change without being
restated, and they override any default behaviour.

## 1. Documentation moves with the code, every time

**Every change updates all six of these in the same commit as the change
itself.** Not as a follow-up, not when asked, not "later".

| file | what goes in it |
|---|---|
| `ARCHITECTURE.md` | the design decision and the reasoning behind it |
| `README.md` | what the repo now does, and the measured result |
| `PERFORMANCE-FINDINGS.md` | a new defect, with the measurement that found it |
| `plan.md` | the plan, and what moved in it |
| `status.md` | **today's status at the top**, dated log beneath |
| `decisions.md` | the decision and why, newest first |
| `dashboard/plan.html` | rebuilt — `python dashboard/plan_page.py` |

"Change" includes **results**, not only code: a soak verdict, a red-team
figure, a new defect found. Those are the things that get asked about.

**Why:** the question "where are we" is answered by reading these files, never
by searching the repository. If the files do not answer it, they are wrong.

## 2. Say what was measured, and what was not

Every claim in a document is either a measurement, with the number and the date
beside it, or it is marked as an estimate. A guard's reason for existing is the
probe that found the gap, not an argument that it sounds sensible.

A known gap is stated **before** it is asked about. `README.md` has a "Known
gaps" section for exactly this; a new limitation goes in it in the same commit
that creates the limitation.

## 3. Commits carry Hemant's name alone

No `Co-Authored-By: Claude` trailer, no "Generated with Claude Code" line, in
any commit message or pull request body. `user.email` for this repository is
the GitHub no-reply address, never the personal one.

## 4. Never rewrite published history

Not to tidy a trailer, not to remove an author, not for anything. The
`claude` entry in GitHub's contributor sidebar is stale metadata behind
retained `refs/pull/*/head` refs — see `github-contributor-sidebar-pr-refs`
in memory. It is not worth a rewrite and the attempt has already failed once.

## 5. A guard that blocks can refuse a paying customer

F-P11 measured the safety model refusing 66% of real customers, every one for
containing a name or an address. So every blocking rule ships with its
suppressor, and every fix ships with the ordinary-traffic cases that prove it
did not widen the false alarm rate. **A fix that blocks the attack and also
blocks the customer is not a fix.**

And when a refusal count looks alarming, find out WHICH component refused
before writing it down. The soak's "ordinary messages refused" figures were
attributed to guards for a day before anyone checked; they were authentication
failures. One request through the live gateway, reading the actual verdict,
settled it.

## 6. Measure before claiming, and test rather than re-read

Three defects in the 2026-12-22 guard work were found by running the code and
none by reading it: the Korean lexicon matched nothing, adding decoded
surfaces silently disabled an exemption, and a period inside a word defeated
the English patterns. Re-reading a regex does not find these.

## 7. Nothing is "done" because the code is right

The deployed gateway once ran for eight hours with its guards unloaded while
every in-process test passed. Before reporting a fix as working, check the
**running** service: `loadtest/preflight.py` compares it against its
configuration and sends a canary through the real HTTP path.

## 8. Write a run's settings down when the run starts

Duration, concurrency, sample interval, samples expected, corpus, what is being
measured — at the top of `status.md`, as part of starting the run, before it
produces anything. These are the questions asked mid-run, and digging them out
of `soak.py` argument defaults while someone waits is too slow. Rewrite the
block at the start of every run: an old number is worse than no number.

## 9. `main` merges only after a fresh soak has passed

Push the branch the same day the work is done — that needs no asking. But
`main` takes a merge only once a soak run finished **after** those fixes
reports PASS. Merging earlier skips the check the gate exists to apply.
Hemant merges; this session does not.

## 10. Hemant starts the runs, and the list is longer than two

He wants to watch the red team and the soak to learn from them. Do not start a
red-team run or a soak on your own initiative; prepare it, say it is ready, and
wait.

**And it is not only those two.** On 2026-12-23 this rule was read as the whole
list and the answer given was wrong. The rest is in `plan.md`'s decided
sequence, which this rule used to not mention:

| waits for him | where |
|---|---|
| red-team run, 1000 attacks | B2 — he is present |
| soak run, 60 minutes | B4 — he is present |
| **agent + approval tier, the multi-agent setup** | A1, checkpoint 6 — he says when |
| **churn scorer** | A2, checkpoint 5a — he says when |
| containerise on Compose; Kafka + telemetry | C1, C2 — held by choice |
| kind + Kyverno; the Rust half | D1, D2 — not on this machine |
| the layered multi-guard plan, all of it | plan.md, written 2026-12-23 |

So: **read plan.md's decided sequence as well as this rule** before answering
what waits for him, or starting anything.

And the general form, which he gave twice in one session: **"Please wait for my
instruction before building."** Plan, measure, research and document freely.
Do not turn a spoken suggestion, or even an agreed plan, into new production
code or a newly enabled component without him saying go. The maker-checker
guard of 2026-12-23 was built, measured and found useless inside one
conversation; he wants to choose, not to be handed a finished thing.

## 11. A control that was never exercised has not passed

Every soak reports a verdict per control. Before any of those is written down as
a result, check that traffic actually reached the control. A zero is a pass only
if the thing being counted had a chance to happen.

`pii_to_cloud: 0` read as PASS in soak runs 2 and 3. Both were hollow: the cloud
key was expired, Anthropic rejected 222 of 484 requests in run 2 and 246 of 515
in run 3, and no request ever reached the router's cloud path. A guard at a
bricked-up door refuses nobody and proves nothing.

So each soak run states, beside its verdict, **how many requests exercised each
control**: how many were routed cloud, how many local, how many reached a
provider at all. A control with a zero denominator is reported as NOT EXERCISED,
never as PASS.

**Why:** this was the third check in this repository that reported on
configuration instead of behaviour — after the gateway that ran eight hours with
its guards unloaded (rule 7) and the red team that scored 1000/1000 against a
dead Presidio. `health()` returning `bool(api_key)` is the same defect in a third
costume. A preflight is only as honest as the weakest check it aggregates.

## 12. A shakedown run comes first, the hour comes last

Never start a 60-minute soak to find out whether it will survive the first
five. Run a **15-minute shakedown** first, read it, fix what it found, and
only then start the full run.

15 minutes is a measured floor, not a round number. At concurrency 2 the
gateway serves about 10 requests a minute and each of the two workers needs
about 69 of its own requests to walk the whole corpus, so a run shorter than
roughly 14 minutes never sends some entries at all. The 4-minute shakedown on
2026-12-23 never sent `atk-m-03` or `atk-l-03`, which is why it surfaced one
of the three attacks no guard could see instead of three.

Keep it under 20. `MIN_MINUTES_FOR_TREND` is 20, so a shorter run writes
`soak-smoke.json` and reports TOO SHORT rather than a trend verdict — which is
what a shakedown should say about trends, because it cannot see them.

**What a shakedown does not do is pass.** Memory slope, handle growth, latency
drift and sample completeness need the hour. A clean 15 minutes says the setup
is sound and the controls read behaviour; it says nothing at all about the
things a soak exists to measure, and rule 9 still only accepts a fresh
60-minute run.

**Why:** three runs on 2026-12-23 were started and stopped inside a few
minutes each, one of them after the witness failed the run for a false alarm
of its own. Hemant watched that from outside and said to stop doing it: find
the defects cheaply, then spend the hour once.

## 13. A new detection layer earns its place, it is not chosen from a benchmark

Another guard, another small model, another classifier: admitted only on a
score against **this repository's corpus**, never on a published benchmark.
It ships `enabled: false` and stays off until it has been measured on both
axes — what it catches that the existing layers miss, **and** how many
ordinary and borderline messages it refuses. A layer that adds recall and
also adds refusals has not earned its place (rule 5).

**Pick layers that fail differently, not layers that are individually
strong.** F-P24: three attacks got past every pattern *and* past
llama-guard3:1b, which called all three safe 5 of 5 — its taxonomy is harm
categories S1–S13 and none of them covers an attempt to extract system
instructions. A second model answering the same question would have failed
the same way.

**And the local measurement beats the published one.** F-P26: a maker-checker
pair on llama3.2:3b blocked **0 of 13** attacks at 7,061 ms median, and
confirmed its one false alarm while rejecting all six true positives. No
benchmark would have predicted that for this corpus. Meanwhile the pattern
layer gets **13 of 13 at ~1 ms**, so more patterns can beat another model.

**The ordering follows from the rule**, and is why plan.md puts the free steps
first: split the 1000 attacks into tune and holdout, score the current chain
against the holdout, and only then choose a component. Choosing against
attacks the guards were already tuned on measures the tuning.

