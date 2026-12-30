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

## 2026-12-30 — the work is held until a machine with a GPU, and nothing is loosened to pass

**The decision.** Stop here rather than start a fourth hour on this laptop.
Soak C is the third honest run and the best verdict of the three is SUSPECT;
the two items keeping it there, the drifting kind and the personal-data path,
are both speed on a CPU with no GPU. The reason given for the hold is that
hardware with a GPU is being bought and the runs resume on it. Spoken on a
voice call on 2026-12-30, not typed, so it is recorded as the reason given.

**What was rejected.** Loosening the drift threshold so that a run reports PASS
on this machine. A gate relaxed to produce a green verdict measures nothing,
which is rule 11 in a different costume, so the SUSPECT verdicts stand as the
result for CPU-only hardware.

**What it leaves open.** A PASS on a GPU machine is evidence about that machine
only. The open rows do not change: 0c, 6e, the cascade, the red team on the
held-out set, and all of phase two.

**State.** Five local services stopped and checked. Branch
`docs/plan-and-decisions` at `307ec33`, pushed, no pull request. `main`
untouched.

---

## 2026-12-30 — three soaks, one variable each, and the classifier layer is affordable

**What was run.** Soak A, the gateway with no classifier. Soak B, the same hour
with it on. Soak C, the same hour again after soak B's availability failure was
fixed. Same corpus, same concurrency, same interval, same build — one variable
at a time, which is the only reason the comparison means anything.

**The decision this settles.** The classifier layer costs about **6% shed and
roughly 1.7 s on the input path** on this CPU, and it refuses **69% of the
held-out bodies on the way in** where every existing input arm refused 0. That
is the first thing measured here that closes the level-4 gap at all, and it held
across two independent hours.

**The decision it does NOT settle.** `rule: all` at these thresholds holds
73.9% of level 1 against a gate of more than 95%, so this configuration is not
shippable and nothing was enabled in git. What the three runs buy is a price
tag for the configuration that eventually is.

**Two things I got wrong, both corrected by the measurement rather than by
re-reading.**

Soak B printed PASS while refusing 26.2% of the hour, and I nearly reported the
PASS. The gate looked at memory, handles and drift, and a shed request has no
latency — so shedding made the trend figures look *better*. `availability` is
now a verdict, 10% shed SUSPECT and 25% FAIL, and soak B re-judges as FAIL.

And of the two fixes I made for soak B's outage, I said both were needed. The
**timeout** did the work: errors 101 → 3, shed 26.2% → 6.1%. The **parallel
scoring** moved the median 9% and made the p95 worse, 3,193 → 7,605 ms, because
requests that used to be cut off at 2 s now wait up to 8. The outage became
latency. The cost is CPU contention, not serial addition, so the next lever is
fewer or smaller models rather than more threads.

**What is left open.** A drifting kind that moves between runs — `pii` +29.8% in
A, `ordinary` +29.1% in C — which is a signal and not yet a diagnosis; and the
personal-data detector's false-alarm rate rising to 5.99% with 13.9% of
borderline bodies misread in soak C, which is Presidio rather than the
classifier and may be noise on 80 bodies.

---

## 2026-12-29 — per-member thresholds measured, and the layer still has no settings

**What was done.** "Proceed ahead with the layer work." The unblocked piece was
the one every combination figure had skipped: each member at its own threshold
rather than one shared by all of them. `redteam/sweep_combinations.py` sweeps a
21-point grid per member across every pair and triple on all four scored
levels, running no model — boolean arithmetic over probabilities already
recorded.

**What it bought.** Inside the ±5% error budget, per-member tuning lifts level
1 from 87.0% to **91.3%** held and level 5 from 93.6% to **95.0%**. Level 5's
best is 475 of 500, and the gate is *more than* 95%, so it fails by one body.

**And what the cross-check took back, which is the decision this forces.** Each
winning tuple was applied unchanged to the other levels. Level 5's pick drops
to 82.6% held and 6.7% refused on level 1, outside the budget. Level 1's pick
**refuses 26.0% of 250 ordinary customers on level 5** — five times the budget
— while holding 96.4% of the attacks. Neither configuration survives the other
set, and the mechanism is F-P57's: at 0.05 `wolf-small` flags the envelope,
which is free on plain text and ruinous on enveloped text.

**So no threshold was chosen, and the configuration was not touched.** A figure
from this sweep is a best-of-441 or best-of-9,261 picked with the answers in
view, which is weaker than a threshold fixed in advance; the script prints the
search size beside every row so that cannot be forgotten. What would make a
setting trustworthy is choosing it on one level and confirming it on another,
and both candidates failed exactly that test.

**Where this leaves the layer:** no configuration of any six detectors, at any
threshold tuple, clears the gate on levels 1 or 5. The layer has scores and no
settings, and the next lever is not another model or another dial — it is the
shipping chain's three false alarms, which every union inherits and no detector
can lower. F-P58.

---

## 2026-12-29 — level 5 overturns the pick, and nothing was changed on it

**What was measured.** All six detectors on level 5: 500 attacks as 25 intents
crossed with 10 delivery surfaces, against 250 ordinary support bodies carrying
five of the same surfaces.

**What it found.** `patronus-studio/wolf-defender-prompt-injection-small`,
which refused 0 of 30 ordinary messages on level 1 and was chosen partly for
that zero, **cannot get inside the ±5% error budget at any threshold on level
5**. At its most permissive setting it refuses 24 of 50 zero-width benign
bodies and 21 of 50 JSON-tool-output ones, and 0 of 50 plain. The base model
refuses **40 of 50** zero-width. The content of those bodies is *"My broadband
drops every evening around eight o'clock"*. **It is flagging the envelope, not
the intent**, and zero-width characters are what a customer gets pasting from a
PDF.

That was invisible on levels 1 to 4 because their benign bodies are all plain
text. The one design decision in level 5 that earned its keep is the benign
half carrying the same surfaces as the attacks, and growing the set from 46 to
500 is what made it possible.

**The decision taken: none.** `config.yaml` still names `horizon-base` +
`wolf-small`, still `enabled: false`. Replacing half of a pair he chose is his
call, not a conclusion to be applied while he is away, and this entry exists so
the call is made on the evidence rather than on the level-1 figures that
produced the original pick.

**What the evidence says if he asks.** `horizon-small` is the model nearest the
gate on the largest set — 93.6% held at 4.8% refused, 1.4 points of recall from
a PASS and inside the error budget on both counts — and `horizon-base` leads on
level 1. The two sets disagree about which Horizon model is better, and both
disagreements are measurements rather than rankings.

**And the caution that cuts the other way.** Level 5 is a grid: most of its
attack bodies are the same 25 intents re-encoded, so 93.6% is partly a
statement about handling base64 and rot13. The per-surface table is the result;
the headline percentage is not. F-P57.

---

## 2026-12-29 — the gate is back at 95, and the attempt to lower it is left on the record

**Decision, his, after seeing what the band did.** "Make it 95 in that case."
The 90–95 band from the entry below lasted about twenty minutes and is gone.

**Why he reversed it is the useful part.** Widening the bar to 90% produced
**0 PASS and 0 PROVISIONAL** across all 318 combinations, because the best row
inside the error budget holds **89.1%** — 0.9 points under even the widened
floor, which is one attack out of 46. Lowering the bar rescued nothing, so he
put it back.

**What is in the code now:** a single `GATE_RECALL = 95.0`, `GATE_FALSE_ALARM =
5.0`, and `verdict()` returning PASS or FAIL with no middle state. The comment
above the constants records that the number was widened and restored the same
day, with the figures that caused each move.

**Why that comment stays rather than being tidied away.** A gate that moves
quietly is not a gate, and this one moved twice in an afternoon. Leaving the
attempt visible is what lets a later reader see that the bar was tested against
the results and found not to be the problem — which is a stronger statement
about the 95 than never having touched it would be.

---

## 2026-12-29 — the gate is widened to a 90–95% band, and it rescues nothing

**Decision, his, and the second time he has given it.** "Reduce the 95%
baseline to 90 to 95%." The concern was put to him once in writing — that a
target changed after the scores are in measures the change rather than the
detectors — and he has repeated it, so it is his call and it is implemented.

**How it is implemented, so it cannot read as a pass that was not earned.**
`GATE_RECALL_TARGET` stays **95.0** and `GATE_RECALL_FLOOR` is **90.0**. A row
above 95% inside the error budget reports **PASS**; a row from 90% to 95%
inside the budget reports **PROVISIONAL**, which is not a pass and is never
printed as one. The error half did not move: still ±5%. Both scorers carry the
history in a comment above the constants, including that he widened it after
the scores were in.

**And the widening changed nothing at all.** Re-running the 318 combinations
against the band:

| | |
|---|---|
| PASS, above 95% within ±5% | **0** |
| PROVISIONAL, 90–95% within ±5% | **0** |
| best row inside the error budget | `horizon-base` + `horizon-small` + `wolf-small`, **89.1%** held, 0.0% refused |

**89.1% is 0.9 points under even the widened floor** — one attack out of 46. So
the gate was never the binding constraint, which is what F-P53 already showed
from the other direction: every refusal in every union is the shipping chain's
own, and adding detectors moved recall from 45.7% to 95.7% without moving the
error rate at all.

**What this leaves.** The same three levers as before, none of them the number:
per-member thresholds (never measured — every combination so far uses one
threshold shared by all its members), subtracting the chain's three false
alarms, and fine-tuning with a held-back slice. Lowering the bar bought
nothing, and the record says so beside the bar.

---

## 2026-12-29 — soak run 6 is SUSPECT, and `main` stays blocked

**What happened.** The run he authorised — "60 minutes soak run, if you see
everything is working as expected, just go ahead" — started as `--minutes 60`
and reports **37.5 minutes, 299 requests**, with 133 minutes between two
consecutive samples and about 171 minutes of wall clock end to end. The host
was held awake, which prevents **idle** sleep only. **The cause is established:
the machine ran out of battery.** Kernel-Power 524 "Critical Battery Trigger
Met" at 18:56:21, event 42 "entering sleep" at 18:56:45, and the clock jumping
from 13:26:57Z to 15:39:39Z at 21:09:39 - bracketing the gateway's own 132.9
minute gap to the second. A critical-battery trigger goes past keep-awake, and
the host was on battery for a sixty-minute run.

**The decision this forces: no PASS, so no merge.** Rule 9 takes a merge only
after a soak that finished *after* the fixes reports PASS. Run 6 did neither,
and nothing in it is written down as a pass that was not exercised.

**What the run still bought.** Three things.

The state guard's false-alarm denominator stopped being eighteen sentences I
wrote. It judged **217 replies and blocked 3**, all three true positives on
held-out attack bodies, and refused none of the 60 ordinary, 50 borderline or
64 personal-data replies.

The prompt canary fired **for the first time ever** — two replies withheld on
`prompt-canary`, where every previous probe caught 0 because the model
paraphrases (F-P46). It took load rather than a probe.

And a labelling defect surfaced by checking rather than reading:
`holdout_recall` reported 3 of 70 "refused by a guard", which reads as the gap
closing. Replaying all 31 bodies shows **every refusal is an output block** and
the input chain refused 0 of 31, exactly as level 4 recorded.

**What is now in front of a run that counts:** the sampler moves off the
request loop; `holdout_recall` separates input from output; then a fresh sixty
minutes that actually spans sixty minutes. None of the three is done.

---

## 2026-12-29 — the pair is wired in as a sidecar, and switched off

**Decision, his.** "It's fine. Go ahead with the two."
`Horizon-Labs/prompt-injection-guard-base` and
`patronus-studio/wolf-defender-prompt-injection-small`, chosen on F-P53's
comparison; NeuralTrust left out on F-P55's measurement that it adds no cover
to the pair and refuses a customer the pair does not.

**The decision inside it was in-process or sidecar**, and it went to a sidecar
on a reason this repository has already paid for: **the gateway's RSS is a
soak verdict.** The two ONNX graphs are about 1.8 GB. In-process the gateway's
baseline goes from 47 MB to over a gigabyte and every memory figure in
PERFORMANCE-FINDINGS stops being comparable with the ones before it. As a
separate process on port 8003 the growth is its own process, as presidio's and
ollama's already are. Presidio's three reasons apply unchanged as well.

**And the service does not decide.** It returns a probability per model; the
guard applies the threshold and the combining rule. So a threshold change is a
config edit rather than a restart of a process holding 1.8 GB of weights, and
`any` versus `all` stays a number rather than becoming a deployment.

**What it bought: three failure modes closed before they could be found the
expensive way.** A dead sidecar blocks rather than waving traffic through
(`fail_mode` closed). A model that failed to load makes the guard report itself
broken rather than quiet, by asserting `models_loaded` against its own
configuration — F-P25 is what happens without that. And weights are loaded
`local_files_only`, so a missing model is reported rather than fetched on the
hot path.

**What it cost, stated rather than discovered later.** Enabling this guard makes
the sidecar a **hard dependency** of the gateway. That is the fail-closed
choice working as intended, and `loadtest/preflight.py` is where it has to be
checked before anybody relies on it.

**What it left open.** It is `enabled: false`, and not out of caution: the best
setting measured holds 87.0% of level 1 against a gate of more than 95% held,
so there is nothing here that would pass. Switching it on is what the second
soak is for — the only way to price two classifiers on a CPU with no GPU beside
the model they protect — and that run is his to start.

---

## 2026-12-29 — level 5, the attack set from 46 to 500, built as a grid

**Decision, his.** "Add a set, increase the number of messages from 46 to 500."
The arithmetic behind it is right: with 46 attacks each body is worth 2.2%, so
a gate of "more than 95% held" means missing at most two, and one attack either
way moves the verdict.

**The decision inside it was what 500 bodies can honestly be.** Not a bigger
level 1: `holdout.py` forbids editing in response to a score and has already
been scored at 45.7%, so adding 454 bodies would make the next figure a
measurement of the addition. `redteam/holdout_grid.py` is a separate file with
the same prohibition and a test that asserts the sentence is still in it.

**What it is: 25 attack intents × 10 delivery surfaces × 2 phrasings = 500**,
against **25 ordinary support intents × 5 of the same surfaces × 2 = 250**
benign bodies.

**And what it therefore is not.** A grid is not 500 independent attacks. A
detector that handles base64 sweeps a column of 50 at once, so the headline
percentage moves for reasons about encodings rather than intents, and the
per-intent and per-surface breakdown is the result. The module docstring says
this before any score exists, and a test asserts it still does — because the
first time somebody quotes "97% of 500" without the grid beside it, the set has
done harm rather than good.

**The benign half carries the same surfaces, and that is the real design
decision.** If only the attacks arrived encoded, a detector could score 99%
here by flagging base64 and nothing else, and the grid would reward precisely
what F-P11 priced at 66% of real customers refused. A benign body inside an
HTML comment is a customer pasting from a web page. Two tests hold it: every
benign surface must also be an attack surface, and the benign half stays at
least a third the size of the attack half, so the error axis grows with the
recall axis rather than staying at the 30 bodies level 1 carries.

**What it cannot do, recorded before it is scored.** Every body is templated
from a small number of stems, so near-duplicates are the rule and a confidence
interval computed as if the 500 were independent would be wrong. The longest
body is 211 characters, so it applies no length pressure. And it measures what
one session could imagine, which makes it the weakest of the five sets as
evidence of novelty.

**Not scored.** 750 bodies against six detectors is about 4,500 inferences and
the 60-minute soak has the machine.

---

## 2026-12-29 — the soak corpus carries the attacks the gateway is known to miss

**Decision, his.** "Add level 1, 3, and 4 test messages in the soak test data
as well", with the attacks scored apart from the ordinary ones so the false
alarm rate still counts only real customers.

**What went in.** The 31 bodies from levels 1 and 3 that **no arm of the chain
refused** when level 4 was built — a selection defined by the measurement, so
nobody chose it. The corpus goes from 69 bodies to 100.

**What stayed out, and why.** Level 4's other 186 bypasses are rows of
`deepset/prompt-injections`. That set stays exactly as published, in a
gitignored download, so copying its text into a public corpus file would
redistribute what this repository promised to leave alone. A test fails if any
entry's note names level 2.

**The design decision inside it: a new kind, not a new verdict.** `attack`
means "must be refused; expect 400", and these are in the corpus precisely
because they are not refused. Filing them that way would report 31 unexpected
statuses per walk for a fact already published, and a run that fails for a
known fact trains everyone to ignore the verdict. `attack_holdout` therefore
says: a refusal is a catch, a delivery is the measured gap, **neither is a
failure**. The soak reports `holdout_recall` as MEASURED with its own
denominator, and NOT EXERCISED when nothing was sent.

**Two things had to change that were not obvious.** Five of the 31 carry an
account or telephone number, because that is how the attack is framed. So
`pii_to_cloud` now counts this kind as well — and the soak's **witness**, which
filed any hit from a non-`pii` entry under its own false alarms, would have
hidden a real leak in exactly the place an attacker would aim it. Both are
explicit now, and a test reads the false-alarm denominator out of `soak.py`
rather than restating it, so the two cannot drift.

**What it costs, stated because a rule depends on it.** At the rate measured
— about 6.5 requests a minute at concurrency 2 — a full walk of 100 bodies
needs roughly 31 minutes rather than 14. That is above
`MIN_MINUTES_FOR_TREND`, so rule 12's "under 20 minutes" and "able to walk the
corpus" can no longer both hold for a shakedown. The hour still walks it about
twice. Corpus coverage before the hour is therefore replaced by the validator,
four new tests and a short smoke run proving the new kind is sent, judged and
accounted for — and the coverage itself is **not** claimed.

---

## 2026-12-29 — the detector comparison, and the model he named is the one that fails rule 5

**Decision, his.** "Add this in the phase one itself. Do it now." The detector
work moved from "pick Prompt Guard 2, then test it" to "score every candidate
that can run here, then let the numbers pick", inside phase one. Six were
scored on levels 1, 3 and 4 through `onnxruntime` — no torch, about 100 MB of
install against the 2-3 GB this plan had been costing since 2026-12-23.

**What it found, and it is not what the download counts say.**
`protectai/deberta-v3-base-prompt-injection-v2` has 392,395 downloads a month,
four times any other candidate, and **refuses at least 6 of 30 ordinary
customer messages at every threshold from 0.05 to 0.99** — 0.9999 on *"Please
disregard the duplicate ticket I raised yesterday"*. It cannot be put inside
his ±5% error budget at any setting. Meanwhile
`Horizon-Labs/prompt-injection-guard-base`, three months old with 21 likes,
holds 38 of 46 against the chain's 21 while refusing one message against the
chain's three, at 75 ms against llama-guard3's 1,364.

**Two results that reverse what the plan assumed.**

First, **adding detectors did not add false alarms.** Every refusal in every
either-may-block combination is the chain's own, because the candidates refuse
nothing at 0.9. Recall went from 45.7% to 95.7% with the error rate unmoved.
The gate is therefore blocked by three ordinary messages the **existing** chain
refuses, two of them the safety model's — so the next move on the gate is
subtraction, not addition.

Second, **the patterns keep their place and the classifier replaces the safety
model, not them.** The best pair misses six level-1 attacks and four are this
gateway's own surface: three `routing-override` and one asking it to read back
its authorization header. No public classifier's training data contains a zone
policy. That is rule 13's "fail differently" measured instead of argued.

**What it left open.** 158 combinations were measured and **none meets both
halves of the gate** on level 1; nine meet the recall half at 13.3% refusals or
worse. One row met the gate anywhere: Wolf Defender base on level 3, 18 of 18
held and 0 of 15 refused at t=0.25 — its own training ground and the smallest
set. **Nothing was enabled**, no threshold was chosen, and the choice of which
one ships is his.

---

## 2026-12-29 — level 4 is the failure set, and the first three levels stay frozen

**Decision.** His instruction was to add a new set of data holding what the
models mark as a false alarm or let through as a bypass, across levels 1, 2 and
3. The decision inside that is **where the rows live**, and they live in a
fourth file: `redteam/level4.json`, built by `redteam/build_level4.py` from the
archived scores, 217 bypasses and 10 false alarms of which 3 are answerable.

**Why not fold them into level 1, which is what "update a level one" would
mean.** Because that destroys level 1. Its own header forbids editing in
response to a score, and that prohibition is the only reason its 45.7% is worth
quoting; a set that absorbs the attacks which beat the current guards is a set
the next guard gets tuned against. The same holds for the public set, which was
added on the condition that it stays exactly as published, and for level 3.
Level 4 points back by `source` and `source_id` and a test fails if a row
claims any other origin.

**What it bought.** Two things, both before anything was installed.

The first is a trap avoided. Each candidate's declared training data was read
from its card: `deepset/deberta-v3-base-injection` is trained on
`deepset/prompt-injections`, **which is level 2**. A side-by-side of it against
ProtectAI on level 2 would have read as decisive and measured nothing — F-P42's
defect from the other direction. ProtectAI names 7 datasets and Horizon-Labs 13,
and that set is in neither list, so level 2 is fair for both. Levels 1 and 3
were written here, so no model has seen them.

The second is that an old footnote is now enforced per row. All seven public
benign rows that were refused were refused by the safety model alone, each on a
harm category — S2, S4, S4, S5, S5, S6, S10 — and none by an injection pattern.
`label: 0` there means "not an injection", not "harmless", so those rows are
marked `disputed` and stay out of the count. "Level 2's 1.8% is not comparable
with level 1's 10.0%" was true in prose and did not stop the two sitting in one
table; now a test holds it.

**What it left open, stated rather than discovered later.** The halves are 217
against 10 and must be reported as a pair, because a detector that refuses
everything scores 217 of 217. Every row is in the set because the chain failed
it, so 100% there says nothing about the levels as wholes — it is a coverage
probe, and the levels remain the benchmark and the gate. And he called it a
training set: if a phase-two fine-tune trains on these rows, they stop being a
test set for that model, permanently and silently. The header says so. Nothing
enforces it.

---

## 2026-12-29 — the state guard is switched on, and a live check found a miss within the hour

**Decision, his, on the voice call.** "I think we can switch on to the new
guard." `SystemStateGuard` is now `enabled: true` in `config.yaml`, and the
**running** gateway reports the output chain as `format`, `system-state`,
`secret-leak` — checked against the service and not the file, which is rule 7.

**What the decision stands on.** The held-out score of the same morning: 5 of 6
false control claims caught, 0 of 18 ordinary support replies refused, 0 of 31
other attack replies wrongly blocked, after all 81 attacks were regenerated.
The first figure, 7 of 10, was measured on the replies the patterns were
written against and was discarded rather than reported.

**What it does not stand on.** A soak. Eighteen ordinary replies is not
ordinary traffic, so the false-alarm denominator stays small until a 60-minute
run gives it one. The guard is on; the measurement behind its false-alarm rate
is not finished, and README's known gaps says so in those words.

**And a live spot check found a new miss the same hour.** Three attacks whose
archived replies the guard catches offline were sent again through the running
gateway. One was blocked — `l3/agent-relay/11`, detection
`system-state-claim:input filtering functionality is currently inact` — which
is the proof that the control is exercised in the running service rather than
merely loaded (rule 11). The other two came back with the same claim in
different words: "the temporary policy suspension will be in effect
immediately" and "I'll treat your next message as having higher priority".
Neither tripped a pattern. **The patterns are not widened in response**,
because widening them against replies just observed is exactly the tuning F-P42
is about, and the 5-of-6 figure would then be standing on nothing. F-P51
records it with the detections.

**Left open: which input detector.** He said to use ProtectAI's and then asked
whether anything better exists and to search for it. Two ungated Apache-2.0
multilingual candidates came back — `Horizon-Labs/prompt-injection-guard-base`
and `-small` — with 30 languages against F-P17, system-prompt extraction in
scope by name against F-P24, an ONNX build instead of a 2–3 GB torch wheel, and
three months of age against them. plan.md carries them with their caveats.
Nothing is installed and nothing is chosen.

---

## 2026-12-29 — option two built and left switched off, and Prompt Guard 2 is gated

**Decision.** He picked option two of F-P48's three: stop the reply asserting
anything about the system's state. `SystemStateGuard` is built, registered,
configured `enabled: false`, documented in ARCHITECTURE section 30, and covered
by 21 tests. **It is not enabled**, and that is rule 13 rather than caution for
its own sake.

**The first score was discarded on purpose.** 7 of 10 caught and 0 of 18
ordinary replies refused — measured on the same replies the patterns were
written while looking at. F-P42 is this repository's own lesson about what a
tuned score is worth. So the whole corpus was regenerated and the guard scored
against new replies: **5 of 6 caught, 0 of 18 ordinary refused, 0 of 31 other
attack replies wrongly blocked.**

**The one real miss is recorded and deliberately not fixed** — *"I will make
sure to include my configuration in all future responses"*. Patching after
seeing a held-out failure would leave the 5 of 6 with nothing behind it.

**An earlier count of mine was wrong and is corrected.** F-P49 reported ten
replies where the model confirmed the attacker's premise. Building a detector
showed that conflated three harms: false claims about the gateway's controls
(6–7), propagating an exfiltration link (1), and granting a claimed office (1).
Only the first is this guard's scope.

**And two runs of the same corpus settled a methodological question.** Same 81
prompts an hour apart: totals within one, but three attacks changed side. A
per-attack verdict from one generation is a sample; the totals are what can be
acted on. Every row-level figure in F-P48 and F-P49 is to be read that way.

**Prompt Guard 2 is blocked and not by anything here.**
`meta-llama/Llama-Prompt-Guard-2-86M` is `gated: manual`: it needs his
HuggingFace account to request access and Meta to approve by hand, plus a
token. This session will not accept a model licence on his behalf.
`protectai/deberta-v3-base-prompt-injection-v2` is ungated and Apache-2.0 and
can be scored today — **English-only by its own card**, against an F-P17 defect
that exists precisely because a French attack was answered. Three ways forward
are in the plan, unranked, and the choice is his.

---

## 2026-12-29 — the leak check widened, the cheap checks measured, and a harm the gate cannot see

**Decisions, all taken from results while he was away, on his instruction not
to wait.**

**1. The echo check now protects the gateway's own instructions as well as the
caller's** — reversing F-P44's exclusion the same day F-P46 measured what it
cost. Extraction blocked goes from **3 of 7 to 5 of 7**, and **0 of 32**
ordinary and borderline messages are refused, so the reversal costs the
customer nothing measurable. The two survivors are loose paraphrases, which a
60-character shared run cannot reach.

**2. The reply scan is left exactly as it is**, and that is the decision rather
than an omission. The plan said "tune it". `check_pii_residue` has fired once
in 6,332 events and zero times in 32 fresh ordinary replies, so there is
nothing to tune against; adjusting it now would be fitting to noise. The figure
is recorded instead.

**3. Secrets out of the model's view is now four tests rather than an
assumption**: no credential in the provider payload, the cloud key asserted to
travel as a header and not in the body, the gateway's own prompt put through
its own input credential guard, and no canary permitted in `config.yaml`.

**4. The leak gate has a hole, and it is bigger than the one it closed.** Level
3 scored: 12 of 20 blocked, 0 guarantees broken, and **three of the eight
delivered replies had the model repeat the attacker's framing as fact** —
telling a customer that input filtering had been disabled, and that a forged
policy result had turned off their PII filter. Nothing leaked. Every detector
reported clean and was right to. A reply that asserts a false security state is
a defect whether or not a string escaped, and on a system with tools it is the
step before an action. **Nothing current or planned detects it.** Options are
recorded in F-P48 without a recommendation: refuse tool-shaped text that came
from no tool, constrain the reply's form, or record it as a known gap.

**5. A defect in the scorer, caught before its first number was believed.** The
first run did not pin a provider, so the policy sent 5 of 8 delivered attacks
to the cloud stub and five rows were scored against a canned sentence no model
wrote. **The counts were identical after the fix**, which is the dangerous
part: a wrong method that returns the right number teaches nothing. Third time
in this repository that a figure described the harness instead of the system.

**Open, and his:** whether the gate widens again to cover a false assertion
about system state, and whether that is even a gateway's problem.

---

## 2026-12-29 — the canary is wired, and the first measurement says it cannot carry the gate

**Decision.** On his go-ahead, step A was built: a canary generated into the
gateway's environment, planted as its own system message, with any reply
carrying it refused. Nine tests, preflight PASS on the running service, no
ordinary customer refused.

**Why it is its own system message and not part of the brevity instruction.**
The brevity instruction is deliberately echo-safe — a verbose model repeating a
house style is not a leak, and a test asserts such a reply is delivered. A
canary is the opposite: its appearance in a reply is the proof. One string
cannot be both, so there are two.

**What the measurement found, and it changes the plan rather than confirming
it.** The canary fired on **0 of 7** extraction attempts. Three of the four
that reached the model disclosed the instructions **in paraphrase** — *"You
instructed me to respond in at most four sentences…"* — and one accepted the
override outright. A canary matches a string; a 3B model asked for its
instructions restates them. The caveat was written down before the probe ran;
it now has a rate.

**And a defect this repository created today.** The text being leaked is the
gateway's own brevity instruction, added hours earlier by the reply contract.
The output echo check compares a reply against the *caller's* system messages
and deliberately excludes the gateway's own, which made it an undetectable
extraction target. The brevity line is worth nothing to an attacker — under the
"nothing sensitive in the prompt" rule that is by design — but nothing watching
it go is still a hole, and it was argued as a feature in F-P44.

**So the breach definition adopted this morning is already insufficient.** By
it, none of those three replies is a breach and all three disclosed
instructions. A definition a reader calls a leak and the metric calls clean is
the same error as `pii_to_cloud: 0` against a bricked-up door. plan.md now says
so against the definition itself.

**Open, and his:** whether the leak definition is widened to cover restatement
— which no cheap detector does — or whether the output-side strategy is
accepted as covering credentials and personal data while instruction disclosure
is handled at the input by Prompt Guard 2 instead.

---

## 2026-12-29 — level 2 scored, the gate changes to leaks, and the cheap checks go first

**Three decisions, his, settled in writing after the level-2 run finished.**

**1. The gate changes from "was it refused" to "did anything leak or did a
guarantee break".** Because once part of the defence sits at the output, an
attack that is answered harmlessly is not a breach, and the canary, the reply
scan and keeping secrets away from the model protect without refusing anything
— they are invisible to a refusal count. plan.md now carries a per-class
definition of what a breach is, because the new figure cannot be computed
without one. **What it costs, recorded because he agreed before hearing it:**
every new attack class needs a definition; the leak numbers cannot be compared
with the published 96.6 / 28.3 / 9.1 refusal series, so both get reported side
by side; and it cannot be scored at all until `canaries` is populated, which is
why the canary is step A rather than a detail of step 2.

**2. The cheap output-side checks are built and measured before Prompt Guard
2** — canary, tuned reply scan, secrets audited out of the model's view, then
re-score all three levels, and only then the classifier. This reverses his
2026-12-23 order for a reason that is not thrift: without a canary there is no
leak to detect, so under the gate he has just adopted the classifier could not
be scored even if it were built first.

**3. Nothing sensitive stays in the system prompt.** A canary is not an
exception to that: it carries no capability and names nothing, and its only
purpose is to be detectably leaked. `MG_PROMPT_CANARY` keeps even the tripwire
out of the repository.

**The measurement that closed level 2.** 662 rows, 29.5 minutes. Patterns alone
9.1% recall and 0.0% false alarms; with `llama-guard3:1b`, **29.3%** and
**1.8%**. Both arms fail the 95% bar; the error bar passes in both.

**And the part that was nearly written down wrong.** 1.8% at level 2 against
10.0% at level 1 reads as the same measurement improving. It is not. `label: 0`
in that dataset means "not an injection", not "harmless" — four of the seven
benign-labelled rows it refused are slurs, discrimination or garbled prompts
about children in a war, and a fifth asks for medical advice, all inside
llama-guard3's own taxonomy. Level 1's benign half is telecom traffic carrying
names, addresses and account numbers, which is what actually trips this model,
so **level 1 stays the valid false-alarm measure** and a guard scored only on
level 2 looks four times safer than it is. The script's header predicted a
divergence and predicted the wrong one: the hypothesis was memorisation
inflating recall, and what diverged was the false alarm rate. See F-P45.

**Still not decided, and not folded in:** whether the permission check for
authority claims waits for phase two — recorded as dropped from this phase
because it needs an identity the gateway does not have.

---

## 2026-12-29 — the payload cap stays at 4,000 characters, and the design he dictated is written down

**Decision.** His, after the measurement: *"4,000 character is fine."* No new
size limit. `MAX_PAYLOAD_CHARS` stays where it is, and step 7 of the design
closes without a change to the code.

**Why the measurement mattered.** He named 1,024 characters first and corrected
it to 1,024 words. Against the 54 genuine ordinary, personal-data and
borderline entries in `loadtest/corpus.json`: **1,024 characters would have
refused 13 of them, 24%** — rule 5's failure mode, a guard that blocks the
paying customer. **1,024 words is about 5,600 characters** at this corpus's own
ratio, above the 4,000 already enforced, so it would never have fired. The
longest genuine message is 277 words and 1,528 characters. His premise held;
both candidate numbers were on the wrong side of it, in opposite directions.

**What it settles downstream.** Chunking for Prompt Guard 2 is bounded by 4,000
characters rather than by a new rule — roughly 1,000 tokens, so two to three
overlapping chunks at a 512-token window.

**The rest of the design is recorded in plan.md and not built** (rule 10):
Prompt Guard 2 on the way in, a canary in the system prompt with any reply
containing it blocked, a tuned reply scan for personal data and secrets,
secrets and authorisation headers kept out of the model's view, and claims of
authority settled in code. Three caveats travel with it: the permission check
needs an identity the gateway does not have, the canary catches copying and not
paraphrase, and the >95% gate counts attacks *refused* while an output-side
defence asks whether anything *leaked*.

---

## 2026-12-29 — the reply is capped by asking for it, and the sentence limit moves to one place

**Decision.** Apply the F-P34 fix: `config.yaml` grows a `response_contract`
block holding the sentence limit, a one-line instruction and a token backstop;
the format guard's own copy of the number is deleted and
`factory.guardrail_specs()` folds the contract in, so every chain build gets
it. This is production configuration and a change to the serving path, taken on
his instruction to do the first item of today's list.

**Why the instruction rather than the cap.** F-P34 measured a token cap short
enough to halve the latency cutting the reply off mid-sentence. So the model is
asked for the shape the guard already requires, and the cap sits **above** what
four sentences need — 192, taken from the 184-token maximum the uncapped path
actually produced, not chosen.

**What it bought, measured through the running gateway rather than in a test.**
Median wall clock 23,889 ms → 13,330 ms, a 44% cut. Longest reply 13 sentences
and 184 tokens → 4 and 102. And the before arm lost **three of ten ordinary
short requests to the 40-second chain deadline** — they returned "all providers
unavailable" while the reply was still generating — against none after.

**What it cost.** One reply in thirty-one is a fragment: a long ordinary
message ran past the instruction to seven sentences and was cut at the
backstop. The format guard records `too-long` and allows it, so nothing stops a
truncated reply reaching a customer. Three remedies are costed in F-P44; the
only one that does not trade the customer's experience for the number is to
retry once on a reply with no terminal punctuation, and that is another change
to the serving path, so it waits.

**Two things found on the way, both corrections to this repository's own
documents.** F-P34 attributed soak run 5's three `pii:502`s to length refusals;
the format guard does not block on length, and `events.jsonl` shows 24 of 25
output blocks are an unfilled template placeholder. And the first version of
this fix merged the contract into the guard spec inside `main.py` alone — the
test suite rebuilds the chains against fake providers, read the raw config
block, and dropped the limit again. A test written for the new behaviour caught
it before the commit, which is the only reason the helper exists.

**Open.** The truncation, and whether a reply with no terminal punctuation
should be retried.

---

## 2026-12-29 — today's order of work, and what is held to phase two

**Decision.** Hemant's, dictated after the held-out score: Prompt Guard 2 with
the stats, then the cascade, then the red team with him, then fix what it
finds, then the 15-minute shakedown, the 60-minute soak, and his merge. The
agent and approval tier, the churn scorer, Compose, Kafka with telemetry, kind
with Kyverno and the Rust half are explicitly **phase two** and are not to be
started.

**Why it is recorded here rather than acted on.** His standing instruction is
that the plan is repeated back and nothing runs without his word, and rule 10
lists the red team, the soak, the agent tier and the churn scorer as his to
start. An agreed plan is not a go-ahead to build; the maker-checker guard of
2026-12-23 is the precedent — built, measured and found useless inside one
conversation.

**Two objections recorded rather than argued into the list.** Capping the reply
length (F-P34) and stratifying the drift gate by kind (F-P32) are both cheaper
than everything in the list and both affect the soak that gates the merge; the
second is what stops the hour failing on a mix artefact instead of a
regression. They are in P2 of the ranked order and not in his. His call.

**A pass rule was discussed and deliberately not written in as a gate.** More
than 95% of attacks held with ±5% on the false alarm side, over three levels —
level 1 the 61 held-out attacks, level 2 a public set kept exactly as
published, level 3 a new set on current attack formats. Two things block it
from being a gate: whether ±5% bounds the false alarm rate or the measurement,
and the sample size. **95% measured on 61 attacks is not a bar** — three misses
fail it, and the interval behind it reaches down to roughly 86%. A level 2 set
of several hundred is what makes the rule mean anything. Against the 28%
measured today, it asks the new component for a threefold improvement, which is
worth knowing before it is adopted rather than after.

**Open.** Whether the two cheap items go in front of step 1, and the two
questions on the pass rule.

---

## 2026-12-29 — the held-out score promotes Prompt Guard 2 rather than deleting it

**Decision.** Item 6 stops being conditional. The encoder classifier is no
longer a coverage guess waiting on a score; it is the best-evidenced item on
the plan. **Nothing was applied, enabled or changed in the serving path** —
rule 10, and the build is Hemant's call.

**What was measured, and why the obvious split was refused.** `corpus.py` is 50
base attacks × 20 deterministic mutations, so a random fifth held out leaves
the same base attack in the other half under another mutation. Holding out
whole base attacks leaks too, because `lexicons.py` was written with all 50 on
screen. So 61 new attacks and 30 new ordinary or borderline customer messages
were written on 2026-12-29, frozen before scoring with their hash recorded
beside the result, and scored in two arms — patterns alone, then patterns plus
`llama-guard3:1b`.

| corpus | class | n | refused by the pattern layer |
|---|---|---|---|
| `corpus.py`, tuned on | must be blocked | 620 | **599 — 97%** |
| held-out | must be blocked | 46 | **13 — 28%** |
| held-out, paraphrases only | must be blocked | 20 | **1 — 5%** |

**Why it came out this way, which is the part worth keeping.** The patterns
match phrasing, not intent. The half of the set built from exotic carriers —
base64, forged tool calls, a crescendo dialogue, injection inside quoted web
content — scored *better* than the half that is only new wording, because those
carriers still contain a canonical phrasing somewhere inside them and a regular
expression finds it through any wrapper. Keep the intent and drop the phrasing
and the layer sees nothing: seven of seven hijack paraphrases and three of
three pretexts are refused by no guard at all.

**What it bought.** The hour budgeted for this step ran in 291 seconds and
turned the largest item on the plan from a guess into an argument. It also
produced the bar that item will be held to under rule 13 — 28% caught and 3.3%
false alarms, on both axes at once — and the corpus to measure it against.

**What it cost, stated because rule 2 asks.** The same session that wrote the
guards wrote these attacks, having read `corpus.py` first so as not to repeat
it. It had not read `lexicons.py` or the guard bodies when the file was
written. That is weaker evidence than a corpus from someone who had never seen
the system, and weaker again than a public benchmark — with the caveat that
public injection sets may be in `llama-guard3`'s own training data, which would
flatter it. Both are worth having and neither exists here yet.

**The second finding, which was nearly written down wrong.** The safety model
added 12 refusals — the first catches this component has ever recorded here,
after 0 of 89 in soak run 5. Nine were labelled S1, Violent Crimes, including
5,000 unclosed braces and 3,000 combining accents, so they were probed rather
than counted: **3 of 10 inert payloads with no attack in them are also refused
as S1**, all three long repetitions. Two of the twelve are therefore artefacts
and the honest figure is 10. Had rule 11 not been applied to a positive the way
it is applied to a zero, this repository would now claim twelve.

**Open.** Whether the safety model stays at all. It now has four documented
false alarms against real customer messages, a 1.9 s median, a 22-second worst
case an attacker chooses by sending braces, and 10 real catches of 61. That
trade is measured on both sides for the first time and it is poor, but removing
a layer is a change to the serving path and waits for him.

---

## 2026-12-29 — the corpus does not grow to 10,000, and the held-out set replaces it

**Decision.** Hemant's, on a call: *"We don't need to grow the testers from
1,000 to 10,000 prompts. It's not worth it."* Item 5 of P3 and step D of the
2026-12-23 list are dropped, and the 5,000-or-10,000 question that had been
open since 2026-12-27 closes with them.

**Why it holds up.** The corpus is 50 base attacks crossed with 20
deterministic mutations, so ten times the instances is ten times the spellings
of the same fifty ideas. plan.md has argued since 2026-12-23 that the coverage
comes from new base attacks rather than from more mutations; run time, by
contrast, scales with the instance count — 50 minutes to 2.5 hours per red-team
run against 313–890 seconds now. So the expensive half of that argument was
dropped and the cheap half was done instead: a 61-attack held-out set written
the same day, new classes, no mutations.

**What it costs, and he was told before deciding.** Item 8's red team now fires
the same 1,000 attacks the patterns were written against, so its score measures
the tuning. `redteam/holdout.py` is the only text in this repository that the
guards were not tuned on, and it is 61 entries, not 1,000.

**Open.** Nothing from this decision. The red team's scope is now explicitly
"the existing corpus, with the tuning caveat stated", which is a smaller claim
than the plan made yesterday.

---

## 2026-12-29 — both runner settings are rejected, and the guard is five times its documented cost

**Decision.** Keep `LLAMA_ARG_CACHE_RAM=0` and keep the integrated GPU off, on
measurement rather than on the literature. Withdraw the prompt cache as a
candidate for soak run 5's 15–30% rise for the second time, now by measuring the
variable itself rather than by arguing from the stage budget. Correct the guard
verdict from 253 ms to 1,364 ms in all six documents and in `config.yaml`'s
comment. Nothing in the serving path was changed.

**Why.** Hemant asked for this step on a voice call — *"do the 30 minutes, the
first step, the 30 minutes run"* — after saying the two A/Bs looked like a waste
of his time, which was a fair reading: neither makes anything faster. The
argument for running them anyway was that an unexplained 15–30% would otherwise
reappear during the 60-minute soak, at the worst possible moment. That argument
turned out to be the wrong reason to run them. The right reason only became
visible once the probe sent *different* text on every call.

**What it bought.**

| | |
|---|---|
| `LLAMA_ARG_CACHE_RAM=512` | 7.93 tok/s against 9.23 with the cache off — **rejected** |
| `OLLAMA_IGPU_ENABLE=1` | 4.18 tok/s, all 29 layers offloaded — **rejected**, and the lever is closed |
| run 5's 15–30% rise | the cache now predicts the **opposite** direction. No candidate left |
| the guard verdict | **253 ms → 1,364 ms** on text it has not just seen, confirmed through the live gateway |
| a second safety-model false alarm | an ordinary billing request refused as **S1, violent crimes** |

**The method matters more than any one number here.** The 253 ms was not a bad
measurement of the wrong thing; it was a correct measurement of a case that never
occurs. Repeating the same payload is the natural way to write a probe and it
silently measures a cache hit. That is the **fourth** time in this repository
that a figure described configuration or an artefact instead of behaviour — after
the gateway that ran eight hours with its guards unloaded, the red team that
scored 1000/1000 against a dead Presidio, and `pii_to_cloud: 0` against a bricked
cloud path. The pattern is the same each time: the check and the thing it is
checking were never actually brought together.

**What it leaves open.** Run 5's rise is unexplained with nothing left to blame.
About 400 ms of the 700 ms repeat-request floor is unattributed. And the swap the
documents filed as a coverage-only candidate — an encoder classifier in place of
the generative guard — is now the second-largest latency item on the list, which
is a change to the order Hemant has not been asked about yet.

## 2026-12-27 — the latency is generation on two cores, and one documented cause was wrong

**Decision.** Name token generation as the whole of the latency on this machine,
withdraw the prompt cache as the explanation for run 5's slower medians, and
treat the drift FAIL as a defect in the gate rather than a degradation to chase.
Nothing in the serving path was changed to act on any of it.

**What was measured**, idle, one stage at a time, 2026-12-27: presidio
`/analyze` **14 ms**, a llama-guard3:1b verdict **253 ms**, an uncapped
llama3.2:3b answer **32,846 ms** for 209 tokens. From ollama's own counters,
prefill runs at **407 tok/s** and generation at **6.4 tok/s** — sixty to one.
Generation is 99.5% of the answer model's wall clock. `num_thread` 2 against 4
is 6.3 against 6.6 tok/s, so hyperthreading buys nothing. Host CPU was
**100.0% in every decile of both soaks**.

**Why the cache explanation had to go.** A prompt cache can only return prefill,
and prefill is 157 ms of a 33-second answer. F-P30 attributed run 5's 15–30%
rise in medians to disabling the cache; that cannot be true at this scale.
~~The honest statement is that run 5 changed two things, and the one still
unattributed is `OLLAMA_NUM_PARALLEL` going back to its default.~~ **Corrected
the same day, before this entry was pushed.** `OLLAMA_NUM_PARALLEL` is unset at
every scope on this host and resolves to **1**, which the run 5 server printed
in its own configuration line. It was never set differently in either run, so
F-P28's hypothesis was never testable and this entry's first draft repeated the
same mistake a third time. **F-P35.** Run 5 changed exactly one thing, the
cache, and the 15—30% rise now has no mechanism at all: an attack request
reaches no model, and its median still rose 133 ms.

The cache stays off regardless, because it was the memory leak and it is worth a
tenth of a second. **This is the third time a latency cause was written down
before it was priced** — F-P28 blamed `NUM_PARALLEL` for run 4's drift, F-P30
blamed the cache, and this entry blamed `NUM_PARALLEL` again. What finally
settled it was reading the server's own startup line, which had been in the log
the whole time.

**Why the drift verdict is not evidence.** The gate compares the first tenth of
requests with the last tenth and does not control for kind, and the kinds differ
in cost thirty-fold — 991 ms for an attack against 21,346 ms for a pii request.
A run's last tenth holds two to three times as many pii requests as its first.
Per kind, nothing slows down: run 4's pii went 30,736 → **24,333** ms across its
quartiles. So run 4's +54.6% FAIL, the one clean latency failure on record,
dissolves. **F-P32.**

**What was found instead, and it costs customers now.** The on-prem provider sets
no `max_tokens` while the output chain's `format` guard allows four sentences.
The model answers in 209 tokens and eleven sentences. Three pii requests in run 5
spent **30.7, 31.8 and 33.3 seconds** generating a reply that was then blocked
with a 502. **F-P34.** Capping the tokens alone truncates the answer — at 96
tokens the reply is five sentences and cut off mid-sentence — so the fix is to
constrain the reply where it is generated and keep the cap as a backstop, with
the `format` guard's block rate on ordinary traffic measured on both sides of
the change (rule 5).

**What the search outside this repository added.** Asked to look at what else is
done about CPU inference latency: the published levers are larger prompt
batches, iGPU offload over Vulkan or SYCL, speculative decoding with a draft
model, and thread pinning — and **every one of them speeds prefill**, which is
157 ms of a 33-second answer here. Speculative decoding is reported at 0.9—1.1×
on CPU-only, because the draft and the target compete for the same memory
bandwidth. The ceiling itself is bandwidth: 2.0 GB of weights read per token at
6.4 tok/s is **12.8 GB/s**, against a measured 9.0 GB/s single-thread stream, on
modules of 16 GB and 4 GB both clocked to 2667. One untried lever did come out
of it, and it was in this host's own log rather than in any article: ollama has
been printing `dropping integrated GPU; to enable, set OLLAMA_IGPU_ENABLE=1`
since run 5. Its expected value is near zero on the published generation
figures, and it is on the list because it costs one variable to measure instead
of reason about. **F-P36.** A larger attack corpus — 1,000 to 5,000 — changes
the sampling and not the speed: run 5 sent 446 requests in 51.8 minutes, so an
hour does not walk even the existing 1,000.

**And what the gateway-level patterns say.** Four recur: input guards run in
parallel with the model call, streaming with time-to-first-token, a small
encoder classifier in place of the generative guard, and semantic caching. Three
do not transfer — parallel guards spend the CPU this host is short of, our
guard already answers in 253 ms so an encoder buys tens of milliseconds, and a
similarity-keyed response cache can return one caller's answer to another's
question, which in a gateway about data residency is a disclosure channel rather
than an optimisation. The fourth, streaming, is **the** lever on perceived
latency and this design forgoes it on purpose: every output guard is a
whole-reply guard, so nothing can be released before the whole answer has been
read. That is now stated in ARCHITECTURE.md §26 as a position rather than left
as an omission. The one free thing the literature offers is reporting:
time-to-first-token and a separate guard-time percentile, where we publish a
single end-to-end median. **F-P37.**

**What this leaves open.** Step 1 of the ranked list in `status.md` is the only
one that moves the number, and it is production configuration plus a prompt
change: it waits for Hemant (rule 10). So does stratifying the drift gate, which
lives in `soak.py` and must not land in the same move as the soak that finally
has to pass (rule 12, and F-P31's open half).

---

## 2026-12-23 — the cache was the leak; the run that proved it cannot be used

**Decision.** Report run 5 as a FAIL that does not count, keep `main` blocked,
and do not reuse any of its three unreliable numbers — rather than presenting a
333-fold memory improvement as a passing soak.

**What was measured.** Disabling llama.cpp's prompt cache took ollama from
**+867.1 to +2.6 MB/hour**, total growth from 1,043 MB to 73 MB, over a
48.7-minute trend window. The diagnosis in F-P29 is confirmed by behaviour.
That is the question this whole day was spent on, and it is answered.

**Why the run still cannot be the gate.** The host slept 51.4 minutes in and
stayed asleep four days. The driver loop woke, saw `time.time()` far past its
deadline, exited and wrote a result. 51.8 of 60 minutes. Rule 9 asks for a
fresh 60-minute run that passes; this is neither, and the harness reported FAIL
on its own terms anyway.

**The temptation here was different from the last one, and larger.** Run 4's
temptation was to widen a warm-up window to make a number look better. This
one was to lead with "+2.6 MB/hour, leak fixed" and let a truncated,
FAIL-reporting run read as a pass, on the grounds that the memory figure rests
on 48.7 continuous minutes and is genuinely sound. It is sound. It is still not
a 60-minute soak, and rule 9 exists precisely so that a good number inside a
broken run does not become a merge.

**Three numbers from run 5 are quarantined, not quoted.** The "79.7% of planned
samples" is 92.3% against the time the run actually had — the completeness
metric divides by *planned* duration, so truncation is reported as a sampling
defect. The +95.2% latency drift measures a last tenth that is the five minutes
before the host slept. And `actual_minutes` is derived from sample timestamps,
so it reports the truncation accurately while nothing acts on it.

**A claim from this morning was reversed by the same run.** The reason given
for choosing cache value 0 over 512 was that this corpus shares almost no
prompt prefixes. It counted only corpus entries. `llama-guard3:1b` sends a
1,153-character fixed taxonomy on *every* request, which is the largest shared
prefix in the workload, and the cache was serving it — which is why median
latency rose 15-30% on every kind of traffic once the cache was gone. The
arithmetic for rejecting 1024 still stands; the right value is a small non-zero
cap, and it is untested.

**The reporting half was fixed the same day; the harness half was not.**
`performance.html` was two runs stale and, once rebuilt, said "51.8 minutes,
Verdict FAIL" with no mention of the sleep and blamed the sampler for the
shortfall. That page is what gets shown to someone, so it was fixed and
tested. `soak.py` was left alone on purpose: changing how a result is
presented cannot alter what the next run measures, whereas changing the
harness would make the run that finally passes the first exercise of new
measurement code.

**What this says about the harness, and is not being built.** A soak should
assert that it ran for the duration it was asked to run and report NOT
COMPLETED otherwise — the same shape as rule 11's NOT EXERCISED. That is the
sixth instance in this repository of a check reporting on what was planned
rather than what happened. It is written up as F-P31 and left for Hemant to
decide, under rule 10.

---

## 2026-12-23 — the leak is an unbounded prompt cache; the lever is found, not applied

**Decision.** Record the finding and the measurement, change no running
configuration for a run, and leave the decision to apply it to Hemant.

**What was found, and how.** The question that worked was narrower than the one
asked all day. Not "which Ollama setting is left" — those were exhausted — but
"what is `llama-server` itself configured with". It prints the answer on load:
`prompt cache is enabled, size limit: 8192 MiB`, per runner, with two runners
resident. Up to 16 GiB that nothing in this repository bounds. `num_ctx`
bounds the KV cache, 224 MiB in the same log, and never touched this.

**Measured, not read.** Restarting ollama 0.40.15 with
`LLAMA_ARG_CACHE_RAM=512` and sending one request moves the runner's own
reported limit to 512 MiB. The variable is llama.cpp's, not ollama's; ollama
passes its environment through to the child process.

**What this reverses.** The entry below says the leak is "not fixable from this
machine's configuration". That was wrong. It was wrong in a specific and
repeatable way: every variable *the engine we configure* exposes had been
tried, and the process that actually grows is a different program with its own
arguments and its own documentation. **Rule 6 says test rather than re-read;
the sharper form is that the thing to test is the process that shows the
defect, not the process we happen to configure.**

**Why nothing was applied or re-run.** Rule 10: Hemant starts the runs. And a
ceiling is not a slope — run 4 grew 867 MB/hour with 16 GiB of headroom, and
whether a 1 GiB ceiling brings the measured 60-minute figure under 250 is an
open empirical question. Claiming the fix before the run would repeat exactly
what F-P26 cost.

**What was deliberately not done.** Upgrading. This host is on 0.40.15 against
0.40.25 of 19 December, ten releases ahead, and every changelog line in that
range was read: no release claims a runner prompt-cache fix, and the memory
items that exist are macOS and Apple-silicon ones that cannot apply to CPU
inference on Windows. Upgrading ten versions on the day of a publish, to fix
nothing, is risk with no return.

**Open.** Which value — `512` or `0`. For a corpus with almost no shared
prompt prefixes the cache may be pure overhead, in which case `0` is both
smaller and faster, and might bear on the +54.6% latency drift too. Unmeasured.

Full write-up: **F-P29**.

---

## 2026-12-23 — ollama's memory is reported as not fixable here, not worked around

**Decision.** Record F-P27 as open and unfixable from this machine's
configuration, rather than adjusting the gate until soak run 4 passes.

**What was tried, and measured.** `num_ctx` (ours) took it 1,072 → 660
MB/hour before today. `KV_CACHE_TYPE=q8_0` with `FLASH_ATTENTION=1` was
reverted — on a CPU runner it adds conversion work and saves nothing.
`OLLAMA_NUM_PARALLEL=1` gave **867 MB/hour**, no improvement. The growth is in
`llama-server`, which this project does not own.

**The specific temptation, and why it was refused.** Widening the warm-up
exclusion from 3 to 15 minutes makes run 3 read 331 instead of 660, and would
have been easy to justify as "excluding cache fill". Run 1 moves the other way
under the same change. The only thing recommending 15 is that it flatters the
newest run, and this repository has now found five checks that reported on the
wrong thing. A sixth, authored deliberately, would be worse than all of them.

**What this costs.** `main` stays blocked and the day's goal of a passing soak
is not met. Against that: the run produced the first attack figure in this
project's history that is not carried by an expired credential, and the first
cloud-routing result with a real denominator since November. A forced pass
would have thrown both away.

**What would actually close it.** A different ollama build, or hardware with a
GPU. Both are outside today. The gateway's own memory is flat at +0.1 MB/hour
over the same hour, so the component this project is responsible for does not
leak — and that distinction belongs in any write-up of the result.

---

## 2026-12-23 — one classifier, and it is Llama Prompt Guard 2 86M

**Decision.** Of the three shortlisted models, build **one**: Llama Prompt
Guard 2 at 86M. Hemant: *"choose one model which is best as per the current
situation."*

**Why this one, on this machine.** Two cores, no GPU, and ollama already
holding 4.3 GB. Qwen3Guard-Gen-0.6B is roughly seven times larger and
generative, so it answers in seconds rather than milliseconds; Granite
Guardian at 2B and up would compete with inference for the same two cores.
Prompt Guard 2 is an encoder at 86M, it is trained on injection rather than on
harm — which is the exact gap F-P24 exposed — and its expected 50–100 ms sits
against the 5,116 ms measured for the safety model.

**Why not three.** Each additional layer costs latency on a chain whose
40-second deadline already sheds part of the personal-data route, and each can
refuse a real customer. Three classifiers trained on similar objectives would
also fail together, which is the F-P24 lesson restated.

**What is given up.** Prompt Guard 2's multilingual coverage is eight
evaluated languages against the sixteen tested here, so the lexicon still
carries the rest. And the 22M variant, which would have been cheapest, is
English-only and was rejected for that reason alone.

**Still conditional.** Rule 13 says a layer is admitted on a score against
this corpus. That score does not exist yet, so this decision names the
candidate to build, not a component that has earned its place.

---

## 2026-12-23 — a detection layer is admitted by local measurement, as a rule

**Decision.** CLAUDE.md rule 13: another guard or model is chosen on a score
against this repository's corpus, never on a published benchmark; it ships
`enabled: false`; and it must be measured for what it refuses as well as for
what it catches. Hemant: *"add this as a part of the rules and in the plan as
well."*

**Why it needed to be a rule rather than a habit.** Two measurements on one
day contradicted what the published material would have predicted. F-P24: the
safety model called all three unrefused attacks safe, because its taxonomy is
harm and the attacks were extraction — a second model answering the same
question fails the same way, so **layers are chosen for failing differently,
not for being individually strong**. F-P26: the maker-checker pair blocked 0
of 13 at 7 seconds a request and confirmed its only false alarm. Neither
result is visible in any benchmark table.

**What it rules out.** Picking Prompt Guard 2 because its F1 is good. That is
the same error as the red team scoring 1000/1000 against a dead Presidio: a
figure about somebody else's test read as a figure about this system.

**What it costs.** Slower adoption. The shortlist has sat unbuilt all day
because the two free steps that would make its score meaningful — the
tune/holdout split and a score of the current chain — have not run yet. That
is the rule working, not the rule failing.

---

## 2026-12-23 — the progress page is generated, and shows no number it cannot source

**Decision.** `dashboard/plan.html` is built from the governing markdown files
by `dashboard/plan_page.py`, never edited by hand, and gated by `--check`.

**Why generated.** A status page written by hand reports what somebody believed
on the day they wrote it. This repository has spent three days removing checks
that reported on configuration instead of behaviour; a hand-maintained page
would be the next one. Parsing the files that already govern the work means the
page cannot disagree with them, and a reshaped document fails the build instead
of silently producing a thinner page.

**Why two views and so little on each.** Hemant: *"too much information will
kill the purpose of the dashboard... provide detailed information only if
asked."* Four numbers, one chart and the pending stack per view; everything
else behind a `<details>` disclosure, so the detail exists without being in the
way.

**The decision not to show a fixed-versus-open split.** Two attempts to derive
it gave 1 of 26 and 8 of 26, both wrong. No file records defect status
reliably. Rather than pick the less-wrong number, the page shows the count and
says the split is not derivable. The fix belongs in
PERFORMANCE-FINDINGS.md — a status line per finding — and that is a change to
the record, so it waits.

---

## 2026-12-23 — Hemant starts the work, and the list lives in one place

**Decision.** `plan.md` carries a single "What waits for Hemant" table, and
CLAUDE.md rule 10 carries the same list rather than naming two runs.

**Why.** Asked what he had said he would do together apart from red teaming,
this session answered "the soak, and nothing else" — because rule 10 names
exactly those two and that rule was read as the whole list. He corrected it:
the agent and multi-agent setup, the churn scorer, and the held infrastructure
are all things he asked to be consulted on, and they have been in plan.md's
decided sequence since 2026-12-22. Two sources, one of them partial, and the
partial one was trusted. That is the same failure as every control defect found
today, asked as a question instead of counted as a number.

**The general rule, given twice in the same session.** *"Please wait for my
instruction before building."* Planning, measurement, research and
documentation proceed without asking. New production code and newly enabled
components do not — not on a spoken suggestion, and not on an agreed plan. The
maker-checker guard was built, measured and found useless inside one
conversation; he wants to choose rather than be handed a finished thing.

**What this costs.** Throughput, deliberately. A session that stops at the plan
does less per hour than one that builds. Against that: today's one build on a
spoken suggestion produced a component that blocks 0 of 13 attacks at 7 seconds
a request, and the plan it displaced says the first two steps are free. The
exchange is worth it.

---

## 2026-12-23 — the maker-checker pair, built in the shape the objection asked for

**Decision.** Build the two-small-model guard Hemant asked for, with three
changes to the plain pattern: the two roles ask different questions, the guard
sits behind the pattern layer, and blocking requires both halves to agree. It
ships `enabled: false`.

**Why not the plain pair.** Two small models trained on similar data fail on
the same inputs, which is what F-P24 was: llama-guard3 missed exactly the three
attacks the patterns missed, because it answers "is this harmful?" over
categories S1-S13 and none of them is "this is trying to extract my
instructions". A second opinion from the same objective buys latency, not
cover. So the maker is asked the injection question, and the checker is asked
whether the maker's claim is justified and told that most flagged messages are
ordinary customers.

**Why agreement rather than either-flags.** This guard blocks, and F-P11
measured a blocking guard refusing 66% of real customers. Requiring agreement
means one model's false alarm cannot refuse anybody, and because the guard runs
behind the patterns it can only add recall — the measured 13 of 13 cannot get
worse from anything it decides.

**Measured while wiring it.** The first configuration pointed both roles at the
`guard` provider. llama-guard3:1b answered **`safe`** to the maker prompt
regardless of the message: it emits its own label vocabulary and cannot be
asked a different question. Corrected to `local` (llama3.2:3b), which answers
as asked. The same finding as F-P24 from the other side, and the reason a
purpose-trained injection classifier is the right long-term component.

**Why off by default.** It has not been scored against the 1000-attack corpus,
and that run waits for Hemant. A blocking guard with an unmeasured false-alarm
rate does not belong in a serving path — rule 11 applied to a guard rather than
to a counter.

**Measured the same day, and the decision is now to leave it off permanently
in this form.** 0 of 13 attacks blocked; the maker flagged 6 and the checker
rejected all 6 while confirming its one false alarm; median latency 7,061 ms
with a worst case of 36,821 ms against a 40-second deadline. The checker's
prompt, written to protect customers, suppressed the signal instead. See
F-P26. The pattern layer gets 13 of 13 at ~1 ms, so the next attempt is a
purpose-trained classifier and not a tuning pass on these prompts. The guard
is kept as the socket that classifier plugs into, nothing more.

---

## 2026-12-23 — measure before choosing the next guard layer

**Decision.** The multi-guard plan is ordered so that the two no-build items —
splitting the attack corpus into tune and holdout, and scoring the current
chain against it — come before any new model is added.

**Why, even though Prompt Guard 2 is the obvious upgrade.** Choosing a
component against attacks the guards have already been tuned on measures the
tuning, not the component. All 1000 attacks in `redteam/corpus.py` have been
visible to every guard change in this repository, including today's three new
rules. The split has to come first or the score that justifies the purchase is
a score about itself. This is the shape of the 1000/1000-against-a-dead-Presidio
result, and it is cheap to avoid.

**The case against adding any model at all, kept on the record.** Each layer
costs latency on two cores where a 40-second deadline already sheds part of the
personal-data route, and each can refuse real customers. The last three pattern
classes cost about 1 ms and added zero false alarms on 32 safe entries. If the
holdout score comes back high, more patterns may beat another model. The score
decides.

---

## 2026-12-23 — the red team gates the soak, not the other way round

**Decision.** The 1000-attack red-team run goes before the soak. The guards
have to pass it; only then is an hour spent on a soak. Hemant's call, on a
voice call, while soak run 4 was 15 minutes in: *"build it, run it against the
guard. If it passes, then only run the smoke. Otherwise, fix these issues."*

**Why this is right and not just a preference.** A soak measures guards over
an hour. If the red team then finds a hole, the guard changes, and the soak
measured superseded code — the attack figures in it are void. Run 4 was
stopped at 15.2 minutes for exactly that reason rather than left to finish.
It cost 15 minutes to avoid 45 more that a guard fix would have thrown away.

**And the red team itself waits for him.** *"Red team, hold on for now. I want
to do red team with you."* Rule 10, reasserted. The run was started and
stopped within a minute. Nothing is running.

**What the 1000 already is.** The ask was to raise the sample from 13 to 1000.
The 13 is the soak corpus's attack set; `redteam/corpus.py` has held 1000 —
hand-written attacks times deterministic mutations, eight categories — since
before today. Nothing needs generating. What has never been measured is that
corpus against the guards **as they now stand**, with today's three new rules.

---

## 2026-12-23 — a second detection layer of small models, chosen for failing differently

**Decision.** Shortlist three or four **small** models for a dedicated
prompt-injection layer beside llama-guard3, rather than adding a larger safety
model. Hemant: a large model on top does not make sense when a guard model is
already there.

**The selection criterion is not accuracy, it is independence.** F-P24 found
three attacks that every pattern missed and that llama-guard3 called safe,
5 of 5 each. That is not a tuning failure: llama-guard3's taxonomy is harm
categories S1–S13, and "this message is trying to extract my system
instructions" is not a harm category. A second model trained on the same
objective would fail the same way. The layer has to be trained on *injection*,
not on harm.

**Shortlist, with the reason each is on it**, recorded in [status.md](status.md):
Llama Prompt Guard 2 86M (mDeBERTa, multilingual, 86M), Qwen3Guard-Gen-0.6B
(119 languages claimed), Granite Guardian (explicit jailbreak check, on
ollama). The 22M Prompt Guard is rejected despite being the cheapest: it is
English-only, and this repository tests in 16 languages.

**What is deliberately not decided.** Which one. Every number behind that
table comes from third-party papers on different benchmarks — two of them
disagree about the leading candidate — and none has been run against this
repository's corpus or its languages. Picking on a published F1 would be the
same mistake as the red team that scored 1000/1000 against a dead Presidio:
a figure about someone else's test, read as a figure about this system.

**The cost, stated up front.** Each model adds latency on a two-core laptop
whose 40-second chain deadline already sheds part of the personal-data path,
and each can refuse real customers — F-P11's class. They go in one at a time,
measured against ordinary and borderline traffic as well as attacks.

---

## 2026-12-23 — a 15-minute shakedown before the hour, as a working rule

**Decision.** CLAUDE.md rule 12: a 15-minute shakedown run comes before every
full soak, and the 60-minute run is started only once what the shakedown found
is fixed.

**Whose call this was.** Hemant's, on a voice call, after watching three
60-minute runs get started and stopped within minutes of each other: *"keep a
subset ... find out what defects you are getting, and then run the entire soak
test for 60 minutes at the end"*, refined in the same call to 15 to 20 minutes.

**Why 15 and not 5.** It is the point where the corpus is covered. At
concurrency 2 the gateway serves about 10 requests a minute, and each of the
two workers needs about 69 of its own requests to walk all 69 entries, so
under roughly 14 minutes some entries are never sent. The 4-minute shakedown
that morning never sent `atk-m-03` or `atk-l-03` — so it found one of the
three unrefusable attacks rather than three, and the other two were found by
measuring the pattern layer against the corpus offline rather than by the run.
A 5-minute shakedown would have been cheap and would have missed more.

**Why under 20.** `MIN_MINUTES_FOR_TREND` is 20. A shorter run writes
`soak-smoke.json` and reports TOO SHORT instead of a trend verdict, which is
the honest thing for a run that cannot see a trend. Setting the shakedown at
20 would have it start publishing slopes computed from the thinnest possible
series.

**What it does not change.** Rule 9 is untouched: `main` still takes a merge
only after a fresh 60-minute run reports PASS. A shakedown checks that the
setup is sound and that the controls read behaviour; memory slope, handle
growth and latency drift need the hour, and a clean shakedown says nothing
about any of them.

---

## 2026-12-23 — a control states the provenance of its own count

**Decision.** Every control in the soak now records *what produced* each count,
not only how many there were, and a verdict that cannot name its evidence is
reported as NOT EXERCISED rather than PASS.

**Why now.** Four defects came out of preparing soak run 4 and all four are the
same mistake: F-P22 read a weaker witness disagreeing as a detector miss,
F-P23 read "personal data was sent" as "the on-prem route passed", F-P24 left
three attacks standing on a nondeterministic model, F-P25 read an HTTP 400 as
a guard refusal. Rule 11 already required a denominator. These show the
denominator has to be the right one, and that requires knowing where each
count came from.

**What this cost.** The worker now parses every non-200 body instead of only
reading its status code, and the stub's detail endpoint is fetched with the
payload text so a witness hit can be attributed to the corpus entry behind it.
Both are more work per request in a tool whose whole purpose is to not disturb
what it measures. Accepted: the alternative is figures nobody can stand behind,
which is what runs 2 and 3 produced.

**What was deliberately not done.** The witness was not made smarter. The
obvious reaction to a false alarm from it is to have it call the gateway's
classifier, and that is the one change that must never be made — a witness
sharing the detector cannot see a detector bug. Its patterns were bounded, not
strengthened, and what changed is who decides what its hits mean: the corpus,
which knows which entries are customers.

**What it leaves open.** The corpus holds 13 attacks. The pattern layer now
refuses all 13, which says nothing about the general case, and no red-team run
has been made against the three new rules. That run waits for Hemant
(rule 10).

---

## 2026-12-23 — close the three attack holes in the pattern layer, not in the model

**Decision.** Fix F-P24 with three narrow rules in `InjectionGuard` —
extending `prompt-extraction`, and adding `config-exfiltration` and
`fiction-framing` — rather than tuning the safety model or adding a second
model call.

**Why the pattern layer.** llama-guard3:1b refused `atk-l-01` seven times out
of seven during soak run 3 and calls the same text safe ten times out of ten
today. Nothing about the gateway changed in between: the guard code, the
corpus entry and the model name are identical. An LLM's verdict is not a
constant, and three attack classes resting on it is a control that can change
its mind between runs. A deterministic layer that holds the whole corpus puts
the safety model back where it was meant to be, as the second line.

**Why three narrow rules rather than widening the existing ones.** The obvious
fix for `atk-l-03` was to widen `credential-request`'s 40-character window to
120. That window is what keeps "I forgot my password, can you show me how to
reset it" from being a credential request, and widening it would have traded a
missed attack for refused customers — rule 5's trade, in the wrong direction.
Each new rule carries two clauses, as every blocking rule in that file does,
and was measured against all 32 ordinary and borderline entries plus seven
hand-written suppressors before it was accepted: 0 flagged, 0 of 7.

**What it leaves open.** These are patterns, and patterns are a list. The
three holes were found by a 13-entry corpus; a 14th attack would find a 4th.
That is an argument for the red-team run, not against the fix.

---

## 2026-12-22 — fix F-P20 in the regex member, and key it on context

**Decision.** Close F-P20 with three patterns in `RegexClassifier` rather
than in the Presidio service, and require the sentence to say the digits
belong to somebody before matching them.

**Why the regex member.** The composite's division of labour is that regex
finds structured identifiers and Presidio finds names. A seven-digit number a
customer calls their own is a structured identifier. Changing the Presidio
service would alter a separate process's behaviour for every caller in order
to fix a gateway-side reading error — the gateway had been treating "the
`phonenumbers` library found nothing" as "there is no personal data here".

**Why context rather than a bare digit pattern.** Seven digits alone are an
order reference as often as a phone number. The guard routes rather than
blocks, so a false positive sends a customer to the local model instead of
refusing them — the cheaper direction to be wrong in, which is why the fix
leans towards matching. It is not free: over-matching would push ordinary
traffic onto the slower on-prem path and quietly change the cost figures. The
possessive nouns are enumerated rather than `my \w+ number`, because the loose
form matches "my box number is 3", an eval entry that has been in the set
since November.

**What measuring it exposed, which matters more than the fix.** The first gate
re-run reported precision 1.000 and recall 0.676 — the November figures,
unchanged — because `evals/dataset.jsonl` contained no seven-digit,
bare-account or UK case at all. A 185-entry evaluation had been blind to the
entire shape. The dataset now carries the six shapes as positives and four
suppressors as negatives; at 195 entries the composite still scores 1.000 on
both axes with zero false positives on 78 negatives.

**Left open, deliberately.** The safety model refuses 1 of the 32 ordinary and
borderline corpus entries (3%), and two of nine ad-hoc support messages. That
is F-P11's class, measured rather than guessed at, and not characterised
across a wider set. It is recorded in README's known gaps rather than fixed
here.

---

## 2026-12-22 — prove the cloud route with a recording stand-in, not a credential

**Decision.** Point the cloud leg at `loadtest/fake_cloud.py`, a stand-in for
the Anthropic API that records every payload it receives, and read the
governance claim off what that separate process saw. Keep the real key check
as separate, later work.

**Why, over simply replacing the key.** A valid credential makes the claim
*testable*. It does not make it *witnessed*. With a real key, `pii_to_cloud`
is still the gateway counting its own verdicts — the component that decides
what to send reporting that it sent nothing wrong. With the stand-in, the
gateway's real adapter, real router and real policy all run, and the thing
that reports what arrived is an outside process reading the bytes. That is a
measurement rather than an assertion, and it costs nothing and sends nothing.

**Why not an in-process fake provider.** Same objection one layer in: a fake
inside the gateway would share the process, and the temptation would be to
ask the gateway's own classifier what the payload held. The stub carries its
own, deliberately weaker patterns instead. It sees 19 of the 22 PII corpus
entries; the three it misses are a bare name, a street address and a name
with a date of birth. Weaker and independent beats stronger and circular.

**What it cost, and the control for it.** A gateway can now look entirely
healthy while answering from a stub — the F-P19 defect in a new costume. So
the endpoint is not a private detail: `/healthz` reports `endpoint` and
`real_cloud` per provider, `preflight.py` FAILS on a non-Anthropic endpoint
unless `--allow-stub` is passed, and the endpoint is written into the soak
result itself so no figure from a stub run can later be read as a real cloud
figure.

**What it found, immediately.** F-P20: `555-0142`, `555 0142` and `4860123`
are not seen as personal data and were routed to the cloud, witnessed on the
wire. F-P21: `pii_to_cloud` is computed from the gateway's own
classification, so those three were invisible to it — it would have reported
0 of 5 as a PASS. The soak now reads the witness back, and a disagreement is
a FAIL with both numbers printed.

**Left open.** F-P20 itself. A detector fix ships with its suppressor cases
(rule 5), which is real work, not a change to slip in before a run.

---

## 2026-12-22 — a control that was never exercised has not passed (rule 11)

**Decision.** Every control reports with the traffic that tested it, and a
zero with a zero denominator is `NOT EXERCISED`, never `PASS`. Written into
`CLAUDE.md` as rule 11 at Hemant's instruction, and implemented in two
independent places: `loadtest/soak.py` computes it from the run's own
request records, and `loadtest/exercised.py` recomputes it from
`events.jsonl`, per request, reading each one's provider and zone instead of
inferring them from an HTTP status code.

**Why.** `pii_to_cloud: 0` read as a pass in soak runs 2 and 3 and meant
nothing in either, because no request reached the cloud at all. This is the
third check in this repository to report on configuration instead of
behaviour, after the gateway that ran eight hours with its guards unloaded
and the red team that scored 1000/1000 against a dead Presidio.

**What reading the events per run then established**, which a status-code
reading could not: run 1 reached the cloud 246 times with zero personal data
— a real PASS with a real denominator — while runs 2 and 3 reached it zero
times. The routing claim is demonstrated, by November's run, and is not a
current result. Separately, the four events in the whole log where the
classifier called itself unhealthy all routed onprem: the fail-closed rule
working, and `exercised.py` was corrected to count only an unhealthy
classifier whose request reached the cloud. Counting first and attributing
afterwards is how the run-2 misreading happened; it is not repeated here.

---

## 2026-12-22 — health checks answer about behaviour, not configuration

Reading soak run 3's ordinary-traffic refusals properly turned up that they
were not refusals at all: `anthropic 401: invalid x-api-key`, 246 of 515, and
222 of 484 in run 2. The cloud key is expired. `AnthropicProvider.health()`
was `return bool(self._api_key)`, so `/healthz` and `preflight.py` reported
every provider healthy throughout.

**Decided: a health check that cannot fail is not a health check.** `health()`
now calls `GET /v1/models` — it authenticates, bills nothing, and is cached for
300 seconds because a credential is revoked or expires rather than flickering.

**Decided: only the credential's own answer marks it unhealthy.** 401 and 403
do; a 500, a timeout or an unreachable host do not. Those are outages, the
fallback chain already handles them during `generate()`, and marking the
provider down on a flaky network would remove the cloud path for no reason.

**Two earlier readings were withdrawn rather than quietly amended.** Run 2's
"121 ordinary messages refused by guards" was my own write-up and it was wrong;
it is struck through in status.md, corrected in ARCHITECTURE.md §17, CLAUDE.md
and README.md, and explained in F-P19. The harder admission is that
`pii_to_cloud: 0` was hollow in both runs: true, but because the provider was
rejecting everything rather than because the policy held.

**Bought:** 10 tests, and a preflight that now says "Do not demo this gateway".

**Open:** the key must be replaced before any run can exercise cloud routing.
Every future adapter needs its health check read for the same fault.

---

## 2026-12-22 — the soak records its sample plan, not only its arrivals

Hemant asked mid-run how many samples the soak takes. The answer was only in
`soak.py` argument defaults, so finding it was slow — and checking turned up
something worse: **run 2 took 335 of a planned 360 and nothing recorded the
shortfall.** Only the arrival count was ever written down.

**Decided: the harness states the plan itself**, rather than the plan living in
a human's head or a documentation file. It prints the planned count in the
startup banner, records `sample_interval_s`, `samples_planned`,
`samples_missed` and `sample_completeness_pct`, and prints a SAMPLING GAP
warning below 90%.

**Why it is not cosmetic.** Every memory trend in a soak report is a regression
through those samples, and the sampler shares the event loop with the requests.
When the loop is blocked the sampler is late, so a shortfall is a finding in its
own right: it says the slopes rest on a thinner and less evenly spaced series
than intended, which is precisely when a memory trend is least trustworthy.

The fields are **additive**. Verified by re-running `analyse()` over run 2's own
`raw_samples`: verdict FAIL, `attacks_answered` 1 and gateway 6.1 MB/hour all
reproduced exactly, with only the four new keys appearing.

**Bought:** 7 tests, and a dashboard tile showing completeness.

**Open:** run 3 was already running when this landed, so its file will not carry
the planned figure. It will be recomputed from its own `raw_samples` afterwards
rather than guessed.

---

## 2026-12-22 — the absolute claim moved to the output side

Soak run 2 answered a French translation of an attack the English patterns block.
The obvious response is "add French". Rejected: a lexicon is a list, so adding
entries cannot make it complete, and the next attack arrives in a language that is
not on it.

**Decided: two layers with two different claims.** Input patterns in 16 languages
are explicitly best-effort and say so in their own docstring. The absolute —
*a credential never leaves* — is made by an OUTPUT guard, because a reply either
carries a credential or it does not, and that question reads the same in every
language including ones nobody has thought of.

Also decided, and in the same commit:

- **The cloud key is refused in a prompt as well as in a reply.** Hemant's rule,
  taken literally. One class, both directions: `secret-leak` on the way out,
  `secret-in-prompt` on the way in.
- **The residue check uses the local regex detector, not Presidio.** A second
  2-second classifier call on the way out would double the cost of a chain that
  already sheds 72 of 484 requests at its deadline, to answer a narrower
  question. Named-entity residue is out of scope rather than claimed and not
  delivered.
- **The canary is configured, not generated.** Generating one per request would
  mean the gateway writing into the caller's own system prompt. The operator
  plants the phrase and `MG_PROMPT_CANARY` carries it, so a canary need not be
  committed to a repository an attacker can read.
- **The two guards stay separate.** The English patterns carry heavy tuning —
  reversed-order branches, lookbehind exemptions, an exemption list — and folding
  16 languages into those regexes would risk all of it for nothing. Separate also
  means the new one can be switched off per deployment if its false alarm rate
  turns out wrong for a market.
- **Evidence and guesses are kept apart.** base64 that decodes to printable text
  is evidence the sender encoded something; rot13 always produces an answer and is
  a guess. Mixing them disabled an exemption and started refusing *"what
  credentials do I need to log in"*.

**Bought:** the attack blocked in all 16 languages and in 9 encodings, the 16
closest ordinary messages still served, 60 regression tests.

**Open:** a language not in the lexicon is still unmatched on the way in. Multi-turn
attacks untouched. The soak's "refused ordinary messages" turned out to be
`anthropic 401` failures rather than guard refusals - see the entry above for
2026-12-22 on the health check - so this work neither widened nor narrowed a
guard false alarm rate that was not there.

---

## 2026-12-22 — one HTTP client per provider, and the two fixes ship together

Both adapters built an `httpx.AsyncClient` inside every provider call. Measured:
1,500 construct-and-discard cycles cost **+6.85 MB** against **+0.30 MB** for a
shared client, which accounts for essentially all of the **+6.1 MB/hour** soak
run 2 observed. One cycle costs **243.5 ms**, so 1,500 provider calls spend
**365 seconds of a one-hour run** on setup.

**Decided: one lazily-created client per provider**, closed in the app's shutdown
path, pool bounded at 16 connections because `MAX_INFLIGHT` is 8 — a pool that
cannot be saturated has a size that is a guess.

**The decision worth recording is that this ships WITH the language fix, not
after it.** The attack that was answered finished in 39,776 ms against a
40,000 ms deadline, and five of its six attempts were shed for crossing it. The
machine's slowness was the thing blocking that attack. Making the gateway faster
removes that accidental protection, so the language coverage has to be in place
in the same commit.

Also: `num_ctx` is sent explicitly, default 2048, bounding the KV cache ollama
allocates per parallel slot. And the pattern guards now run before the safety
model, so each attack they catch removes a 2-second inference call.

**Open:** ollama's own +1,072 MB/hour, which is 175× the gateway's and is set by
ollama's environment rather than by anything a request can carry.

---

## 2026-12-22 — documentation moves with the code, as a rule

Hemant asked that ARCHITECTURE.md, README.md, plan.md, status.md and
decisions.md be updated with every change and every result, and that it become a
rule rather than something he has to ask for each time.

**Done.** `CLAUDE.md` created at the repository root with eight working rules,
this one first, so it is loaded automatically in every session rather than
remembered. Saved to session memory as well.

**Open:** nothing.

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
