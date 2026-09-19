# Astra / Fable effort benchmark and omc-pair model settings

Date of testing: 2026-09-17. Models: `gpt-6-astra` (OpenAI Responses API) and `claude-fable-5-1` (Anthropic Messages API, adaptive thinking). 100 graded calls plus 6 exploratory calls. Purpose: quantify what the `effort` parameter buys in latency, tokens, cost and correctness on coding work, then derive settings for omc-pair (Fable lead, Astra/Codex workers).

## 1. Summary

- Both APIs accept the same five effort values: `low`, `medium`, `high`, `xhigh`, `max`.
- Effort changed thinking budget only. Output write speed was flat across levels (Fable 116 visible tok/s, Astra 86 tok/s), and code length barely moved. Most additional latency preceded visible output; time to first text also includes network, queueing and input processing.
- Correctness barely responded to effort. Astra passed all hidden tests on 5/5 tasks at every level, including `low`. Fable passed 4/5 tasks at every level; within the failing regex task, one effort-associated difference exists at the test level: `a**` (double quantifier) was accepted at `low` and rejected from `medium` up. The other regex miss, `a{1`, was a spec-ambiguity edge case that 45k tokens of `max` thinking did not change. No correctness difference was observed above `medium` on any task.
- Astra's effort curve is roughly geometric: across the 20 adjacent-level transitions, reasoning tokens grew by a minimum of 1.60x, median 2.37x, maximum 4.06x (the 1.60x is regex `high`->`xhigh`). `xhigh` is 1.6-1.7x slower than `high` on non-trivial work; `max` is 3.5-4x slower than `high`.
- Fable's effort curve is adaptive and non-uniform: 0 thinking tokens at `low`/`medium` on easy tasks, `medium` and `high` often indistinguishable, then a 3-9x jump from `high` to `xhigh`.
- At `high`, Fable was faster than Astra on every non-trivial task (20 s vs 44 s, 44 s vs 70 s, 57 s vs 189 s). At `max`, Fable thought 1.4-2.5x more tokens than Astra.
- Fable wrote 1.5-2.2x more code tokens than Astra for the same spec.
- Prompt shape moved latency more than effort did at `high` and below: asking for code only instead of code + tests + prose cut Astra `high` output from ~3,000 to ~450 tokens and wall-clock from 55-160 s to 28 s.

## 2. Method

| Dimension | Detail |
| --- | --- |
| Design | 2 models x 5 effort levels x 5 tasks x 2 runs = 100 graded calls |
| Astra call | `POST /v1/responses`, `model: gpt-6-astra`, `reasoning.effort: <level>`, `stream: true` |
| Fable call | `POST /v1/messages`, `model: claude-fable-5-1`, `thinking: {type: adaptive}`, `output_config.effort: <level>`, `max_tokens: 64000`, `stream: true` |
| Prompt | Identical per task, ending: "Return ONLY a single python code block containing the implementation (standard library only, no tests, no prose)." |
| Thinking time | Wall-clock from request start to first visible text delta (`response.output_text.delta` / `text_delta`) |
| Write time | Remainder of wall-clock |
| Reasoning tokens | `usage.output_tokens_details.reasoning_tokens` (OpenAI), `usage.output_tokens_details.thinking_tokens` (Anthropic) |
| Grading | Code block extracted, written to `solution.py`, run under pytest against hidden tests the model never saw. Pass = every test function green. |
| Concurrency | 10 parallel. Anthropic rate-limited 12 long `max`/`xhigh` streams mid-flight; those were re-run at 3 parallel with error events captured. |
| Pricing | Both list at $10/M input, $50/M output. Cost per call = output tokens x $50/M + ~300 input tokens x $10/M. |

Tasks, in increasing difficulty:

| Task | Function | Hidden test focus |
| --- | --- | --- |
| easy | `roman_to_int` with canonical-form validation | 6 valid values, 12 invalid inputs (`IIII`, `VX`, lowercase, `MMMM`) |
| medium | ISO-8601 `parse_duration` (PnYnMnDTnHnMnS, PnW) | Fraction only in smallest unit, 365/30-day Y/M, 15 invalid forms |
| hard | Arithmetic `evaluate`: right-assoc `^`, unary minus binding looser than `^`, no `eval`/`ast` | `-2^2 == -4`, `2^3^2 == 512`, `2*-3`, 14 syntax errors, ZeroDivisionError |
| json | Strict RFC 8259 `parse_json`, no `json` module | Surrogate-pair combining, lone surrogates, raw control chars, leading zeros, `-0`, int vs float typing, 500-deep nesting, 35 invalid docs |
| regex | Backtracking `match` engine, no `re` module | `{n,m}`, alternation, classes with `]` first, `\d\w\s` and negations, `(a\|ab)(c\|bcd)(d*)` backtracking, `(a+)+` on 24 chars, 12 invalid patterns |

## 3. Results

Means of 2 runs. Total and Think in seconds; RTok = reasoning tokens; Code = visible output tokens; $ = cost per call.

| Task | Effort | Fable total | Fable think | Fable RTok | Fable code | Fable $ | Fable pass | Astra total | Astra think | Astra RTok | Astra code | Astra $ | Astra pass |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| easy | low | 6.2 | 2.2 | 0 | 352 | 0.02 | ok | 5.0 | 2.4 | 34 | 208 | 0.02 | ok |
| easy | medium | 5.9 | 2.0 | 0 | 352 | 0.02 | ok | 9.0 | 6.2 | 103 | 192 | 0.02 | ok |
| easy | high | 8.2 | 4.0 | 162 | 396 | 0.03 | ok | 8.8 | 7.0 | 219 | 198 | 0.02 | ok |
| easy | xhigh | 24.2 | 20.9 | 1,290 | 350 | 0.08 | ok | 11.4 | 9.0 | 452 | 212 | 0.04 | ok |
| easy | max | 37.2 | 34.5 | 3,030 | 342 | 0.17 | ok | 20.1 | 17.6 | 1,022 | 212 | 0.07 | ok |
| medium | low | 12.9 | 2.2 | 0 | 1,095 | 0.06 | ok | 11.8 | 6.6 | 152 | 459 | 0.03 | ok |
| medium | medium | 30.4 | 19.9 | 855 | 1,198 | 0.11 | ok | 18.2 | 12.5 | 380 | 467 | 0.05 | ok |
| medium | high | 28.8 | 20.2 | 1,219 | 992 | 0.11 | ok | 27.8 | 22.6 | 937 | 444 | 0.07 | ok |
| medium | xhigh | 53.3 | 45.2 | 3,820 | 1,016 | 0.24 | ok | 44.8 | 40.0 | 1,988 | 409 | 0.12 | ok |
| medium | max | 167.1 | 156.8 | 13,880 | 1,300 | 0.76 | ok | 107.4 | 102.6 | 5,578 | 409 | 0.30 | ok |
| hard | low | 15.3 | 3.1 | 0 | 1,311 | 0.07 | ok | 13.9 | 7.6 | 206 | 550 | 0.04 | ok |
| hard | medium | 18.6 | 8.2 | 484 | 1,167 | 0.09 | ok | 20.3 | 13.6 | 451 | 612 | 0.06 | ok |
| hard | high | 20.0 | 8.2 | 512 | 1,286 | 0.09 | ok | 44.4 | 37.5 | 1,654 | 628 | 0.12 | ok |
| hard | xhigh | 60.5 | 48.1 | 4,303 | 1,540 | 0.29 | ok | 75.0 | 66.6 | 3,262 | 686 | 0.20 | ok |
| hard | max | 173.1 | 160.9 | 14,570 | 1,516 | 0.81 | ok | 165.4 | 157.1 | 8,083 | 692 | 0.44 | ok |
| json | low | 32.1 | 16.9 | 1,186 | 1,832 | 0.15 | ok | 29.2 | 9.4 | 262 | 1,749 | 0.10 | ok |
| json | medium | 29.9 | 13.9 | 1,054 | 1,980 | 0.15 | ok | 44.5 | 19.4 | 640 | 1,624 | 0.12 | ok |
| json | high | 43.5 | 26.9 | 2,098 | 2,051 | 0.21 | ok | 69.5 | 51.8 | 2,602 | 1,546 | 0.21 | ok |
| json | xhigh | 95.2 | 76.4 | 7,106 | 2,344 | 0.47 | ok | 120.7 | 104.1 | 5,596 | 1,476 | 0.36 | ok |
| json | max | 186.9 | 171.2 | 16,206 | 1,989 | 0.91 | ok | 237.9 | 221.0 | 11,598 | 1,506 | 0.66 | ok |
| regex | low | 38.1 | 14.4 | 980 | 2,785 | 0.19 | 1 fail | 39.7 | 16.9 | 498 | 1,916 | 0.12 | ok |
| regex | medium | 44.5 | 18.4 | 1,240 | 3,066 | 0.22 | 1 fail | 74.7 | 51.5 | 2,010 | 1,876 | 0.20 | ok |
| regex | high | 57.2 | 31.6 | 2,502 | 3,049 | 0.28 | 1 fail | 188.6 | 165.9 | 7,627 | 1,926 | 0.48 | ok |
| regex | xhigh | 283.6 | 251.8 | 22,322 | 4,040 | 1.32 | 1 fail | 274.1 | 250.5 | 12,171 | 1,939 | 0.71 | ok |
| regex | max | 533.4 | 494.6 | 44,612 | 4,768 | 2.47 | 1 fail | 631.6 | 607.3 | 28,098 | 2,082 | 1.51 | ok |

Reasoning-token multiplier versus the previous level (median across the five tasks):

| Model | low->medium | medium->high | high->xhigh | xhigh->max |
| --- | --- | --- | --- | --- |
| Astra | 2.5 | 3.7 | 2.1 | 2.3 |
| Fable | 1.4 (from 0 on 3 tasks) | 2.0 | 8.0 | 2.3 |

Wall-clock relative to `high`, Astra, by task: easy 0.57 / 1.03 / 1.0 / 1.31 / 2.3; medium 0.43 / 0.66 / 1.0 / 1.61 / 3.87; hard 0.31 / 0.46 / 1.0 / 1.69 / 3.73 (low / medium / high / xhigh / max).

Worst single-call latencies observed: Astra `high` 191 s (regex), Astra `max` 677 s (regex); Fable `high` 65 s (regex), Fable `xhigh` 339 s (regex), Fable `max` 541 s (regex).

## 4. Interpretation

**Astra's effort behaves like a roughly geometric thinking budget that also compounds with difficulty.** The per-level ratio is not constant (1.60x to 4.06x across transitions) and the mechanism is inferred from reported token counts, not observed directly. From the easy task to the regex engine, thinking time at `low` grew 7x but at `max` grew 35x. The higher levels get proportionally more aggressive as problems get harder, which is why "how much slower is xhigh" has no single answer: 1.3x on trivial work, ~1.7x on real work, not bounded by this small experiment.

**Fable's effort is a ceiling on adaptive thinking, not a target.** At `low` it chose to think zero tokens on three tasks and still passed; at `low` on the two hard tasks it thought ~1,000 tokens because it judged them worth it. `medium` and `high` are frequently the same (hard: 484 vs 512 reasoning tokens). The cliff is `high` to `xhigh`. Practically, `high` is Fable's "think if you need to" mode and costs about what `medium` does.

**Correctness responded to effort at exactly one boundary, `low` to `medium`, and nowhere above it.** Astra at `low` wrote a strict RFC 8259 parser and a backtracking regex engine correctly in 30-40 s. Fable at `low` did the same for the JSON parser. The one effort-associated correctness difference in 100 calls is Fable accepting `a**` (double quantifier) at `low` in both runs and rejecting it from `medium` up; task-level pass/fail hides this because another regex test also fails. Above `medium`, no additional test passed at any level for either model. The benchmark could not construct a self-contained function-level task hard enough to separate `medium` from `max` on correctness; whether such separation appears on repository work is not established either way.

**The persistent failure was convention, not logic.** Every Fable regex solution, at every effort level and both runs, accepted `a{1` (unterminated brace) as a literal. That is what Python `re` and JavaScript do; the hidden test wanted ValueError; the prompt listed examples of invalid patterns but did not name unterminated braces. Astra resolved the same ambiguity strictly. 45k reasoning tokens at `max` did not move Fable off the Python convention.

**Output length is the cheaper lever.** Write speed is constant, so every 1,000 output tokens is ~9 s (Fable) or ~12 s (Astra) and $0.05. Fable's tendency to write 1.5-2.2x more code (docstrings, explicit error branches, helper functions) is a cost even at zero thinking.

## 5. Recommendations for omc-pair

omc-pair inverts the usual cost structure: the lead (Fable) does many short supervisory turns; the workers (Astra via Codex) do the long generation. The benchmark maps onto that split directly and exposes one interaction with `throttle.py`.

### 5.1 Lead: Fable at `high`; evaluate longer thinking against consult latency

Fable `high` spends nothing on routine turns and opens up only when a turn is hard, so it costs about the same as `medium` while keeping headroom for real decisions. Above `high` the thinking cliff collides with the throttle timers: claim lifetime 15 min, lease warning when 3 min remain, unanswered request 10 min. A single Fable `xhigh` thinking pass on the regex task was 252 s and `max` was 495 s, both before the first token. Those passes can delay a consult substantially and can exhaust a nearly expired claim, but do not necessarily exhaust a fresh 15-minute claim. The 3-minute value is a warning threshold, not the claim lifetime. The two-strike cap bounds attempts, not thinking per attempt, so high effort is a runaway amplifier for exactly the risk the first live run identified. `high` keeps the worst observed single pass near one minute.

### 5.2 Workers: Astra at `medium` for eligible work; `high` only as a logged exception or a diagnosed retry; never `xhigh` in the loop

Astra's correctness was flat from `low` to `max` on these tasks, so on a well-briefed, mechanically checkable step effort is pure latency. `medium` is 1.5x `low` and cheap insurance against the one `low`-only miss observed; `high` is another 1.5-2.5x; `xhigh` is 1.6-1.7x more for nothing observed. This is a controlled-trial default, not a proven production setting: the tasks hit a correctness ceiling and do not cover repository navigation, debugging, or multi-file changes.

Dispatch rules:

- Eligible work (see 5.8) starts at `medium`.
- Initial `high` is permitted for diagnosis or integration work where the lead judges the uncertainty warrants it, and every such dispatch is logged as an exception with its reason. It is an unproven hypothesis, and the count and outcomes of exceptions are an input to the next policy round.
- On a `blocked_record` or rejected done-artifact, the lead classifies the failure before re-dispatch: ambiguity (fix the brief), missing context (supply it), environment (fix it), or reasoning (raise effort to `high`). Effort is raised only when reasoning is the suspected cause; failure evidence accompanies every retry regardless of class.

Breakeven, stated as a trial hypothesis rather than a threshold: on the hard task `medium` was 20 s and `high` 44 s, so `medium`-then-`high` costs 20 + p x 44 and beats `high`-first while the `medium` failure rate p is below ~55% (40-57% across tasks). Real recovery adds verification, lead diagnosis, revised context, and undo, so the true breakeven p is lower; and undetected failures never enter this arithmetic at all. The workflow eval in 5.7 measures the actual figure.

The 25-min quiet-worker threshold is safe at `high` (worst observed single call 191 s) and marginal at `max` (677 s observed).

### 5.3 Fix ambiguity in the brief, not with effort

The two models resolve under-specified edges differently (Fable by language convention, Astra strictly), and effort does not change that. In a Fable-briefs-Astra pipeline this means the lead's verification can reject a worker's correct-by-its-reading output, burning a strike and possibly a consult. The done-artifact in every brief should pin conventions explicitly, ideally as the acceptance tests themselves: "done = these N tests pass" leaves nothing to resolve by convention, provided those tests cover the requested behavior (5.8). Tight specs are where the quality leverage is on these tasks; Astra `low` handled strict specs perfectly here, which is evidence about specification, not about repository work.

### 5.4 Constrain output shape on both sides

In `coordinator.txt`: cap brief length; verdicts quote the failing line rather than restating the worker's output. In worker briefs: "code and tests only, no narration." This moved latency more than effort did at `high` and below.

### 5.5 Cost shape

The lead's bill is input-dominated (reading worker output and state every turn), so put `coordinator.txt` and stable project context behind prompt caching; that saves more than any effort setting. The workers' bill is output-dominated, where `medium` vs `high` is the lever.

### 5.6 Settings table

| Role | Model | Default effort | Initial `high` | Retry | Never in loop | Constraints |
| --- | --- | --- | --- | --- | --- | --- |
| Lead | Fable 5.1 | `high` (adaptive) | n/a | change inputs, not effort | `xhigh`, `max` | brief length cap; verdicts quote, don't restate; cache system prompt |
| Worker | Astra (Codex) | `medium` on eligible work (5.8) | logged exception for diagnosis / integration uncertainty, with reason | classify first (ambiguity, context, environment, reasoning); raise to `high` only for reasoning; evidence attached always | `xhigh`, `max` | code + tests only; done-artifact is a mechanical acceptance check of the requested behavior |

### 5.7 Evaluation

The benchmark measured single-function generation in isolation. Whether its per-call savings survive the workflow is the open question, and the eval that answers it is the worker-policy trial, not a lead-effort comparison.

Primary metric: total wall-clock time and token usage (lead plus workers, including failed attempts, retries, and lead intervention) to an independently accepted repository change, under the 5.6 policy versus a `high`-first worker baseline on matched tasks.

Recorded per task:

- Effort at each dispatch, and for every initial `high`, the logged exception reason.
- Strikes consumed and the failure class assigned at each retry.
- Whether the acceptance check was mechanical, and whether it exercised the requested behavior (5.8).
- Failures discovered after acceptance, with the effort level of the attempt that produced the accepted change. This is the metric that catches errors the arithmetic in 5.2 cannot see.
- Throttle firings and their cause (busy, stalled, awaiting input), once the supervisor can distinguish them.

Secondary: lead at `high` vs `xhigh` on the same projects, recording decision differences, consult latency, and throttle interaction. If `xhigh` decides measurably better, the fix is a longer lease window for verification turns, not lower lead effort.

Policy outcome: the `medium` default stays if it matches the `high`-first baseline on accepted-change rate and post-acceptance failures at lower total time and usage. If it does not, the exception log shows which task classes should start at `high`.

### 5.8 Eligibility for the `medium` default

A step qualifies for the `medium` default only when both of the following hold; otherwise it is dispatched at `high` and logged as an exception.

- Mechanical acceptance check that tests the requested behavior. The done-artifact must be a check the lead can run without judgment (tests, a build, a reproducible command), and the check must exercise what the brief asked for. A passing command is not adequate coverage by itself: a step whose tests do not reach the requested behavior does not qualify, and the lead should say so in the brief rather than accept the gap.
- Revertible as a unit, including external effects. The worktree isolates filesystem changes, not anything the worker touches outside it: package installs, generated migrations applied to a database, network calls, files written outside the tree, credentials or environment mutations. A step with such effects qualifies only if the brief names them and the revert procedure covers them; otherwise the two-strike cap bounds attempts but not damage or recovery cost.

These conditions make recovery inspectable; two strikes still bound attempts, not wall-clock time or total cost. They belong in coordinator.txt as brief requirements.

Implementation: B explicitly selects the medium `omc-pair` profile; A retains `omc-worker/high`. The launcher verifies installed profile behavior. Escalation closes and archives the failed attempt before replacement, preserving logical step identity and cumulative attempts. `evals.json` specifies fresh matched fixtures, effective-effort checks and both launch commands.

## 6. Caveats

- n = 2 per cell. Same-effort wall-clock varied up to 2x at identical token counts (Astra `high`: 54 s, 64 s, 163 s in an exploratory run). Treat seconds as indicative and reasoning tokens as the reliable signal.
- Single-turn, single-function tasks with strict specs. No multi-file planning, tool use, ambiguous requirements, or debugging.
- Both models hit the correctness ceiling at `low` on 4/5 tasks, so the benchmark shows the absence of an effort-quality gain at this difficulty, not that one never exists.
- Time to first token includes ~2 s of network and queueing latency.
- Fable's regex failure is a spec-interpretation difference; the hidden test encoded one reading of an under-specified rule.
- 12 Anthropic cells were re-run at lower concurrency after rate limiting, which may have shifted their queueing latency.
- List pricing only; no caching, batch, or priority tiers.

## 7. Reproduction

Scripts in `bench/`: `bench2_tasks.py` and `round3_tasks.py` (prompts and hidden tests), `bench2.py` (Astra), `bench_fable.py` (Fable). Each reads its key from `OPENAI_API_KEY` or `ANTHROPIC_API_KEY`, runs 10 concurrent streamed calls, grades with pytest, and appends one JSON record per call to a `.jsonl` file. Reduce `max_workers` to 3 for Anthropic `max` runs to avoid rate limiting.
