# Measuring OMC value and expanding the loop

Assessment: October 11, 2026. This is a proposal, not a runtime change or an acceptance result.

OMC has demonstrated working mechanisms and real adoption. The evidence inspected does not yet establish that the current modifications produce better accepted outcomes, reduce owner effort, or beat a simpler workflow. Expand the existing loop around outcome feedback before importing another orchestration stack.

## Observed baseline

Read-only inspection covered the current checkout, selected Mac candidate, local job metadata, existing evaluation artifacts, and public upstream sources. No new model runs, comparisons, tests, installations, or droplet inspection occurred. Existing dirty files were preserved.

- The selected Mac candidate is `20261007-182659-f5399657`. Its build worker, mod bridge, execution charter, and native mod match the corresponding checkout files byte for byte. Running sessions can still use older candidates.
- There are 20 local direct-build job records, 24 attempt result receipts, and 14 integration receipts. Nine jobs contain outcome examples; all nine have integration receipts. Three of those nine used two attempts. These are related/selected local jobs, not nine independent successes.
- Integration records source application to the owner worktree. It does not certify commitment, deployment, behavioral verification, or owner acceptance. The raw evidence is under `~/.local/share/omc-build/jobs/`.
- The [historical effort pilot](../workflow/LIVE_EVALUATION.md) contains one matched pair in the older supervised workflow. Both arms passed held-out checks. Medium used 13.5% fewer raw tokens but took 14.6% longer. This does not evaluate today's direct-build mode or establish an effort-policy winner.
- A September live review fixture completed with `verdict=rejected` and read-only integrity preserved. That demonstrates a working rejection path, not reviewer accuracy across product work. Its record is `~/.local/share/omc-pair/evaluations/review-live-20260921-004752-9f685c/durability-omc-review/lifecycle-proof.json`.

The key distinction is capability → adoption → useful outcome → causal benefit. Evidence at one level does not automatically establish the next.

## What to measure

Primary question: does this configuration deliver useful, accepted outcomes with less owner effort, while preserving quality and keeping total cost visible?

| Measure | Definition | Avoid substituting |
| --- | --- | --- |
| Accepted outcome | Intended situation works, with an observation or explicit owner acceptance | Worker completion, integration, reviewer score |
| Owner effort | Active minutes spent explaining, steering, checking, repairing, and maintaining OMC | Agent wall time alone |
| Corrections and reopens | Material interventions, with cause and affected outcome | Every conversational turn |
| Escaped defects | Consequential failures discovered after declared completion, over a recorded follow-up period | An absence of reported defects without follow-up |
| Total workflow cost | Lead, workers, challengers, reviewers, retries, recovery, plus maintenance time | Worker-only totals; raw tokens translated into dollars |
| Unnecessary continuation | Work continued after no concrete in-scope gap remained | More pushes treated as progress |

Start with the next 8–12 ordinary tasks as a diagnostic sample, not a statistical proof. Record missing observations as unknown. Preserve task class, model, effort, candidate/instruction identity, and baseline difficulty so configuration changes are not confused with task differences.

Do not combine everything into a single weighted score. Look for fewer owner interventions or better accepted outcomes, with no observed increase in material failures and an acceptable cost tradeoff.

For attribution, compare the current stack with one component removed or added, keeping the rest fixed. A deliberate matched experiment uses the same starting artifact and brief, fresh independent contexts, fixed acceptance, and a reviewer blind to the favored configuration. Include failures and setup overhead. Separate benchmark campaigns remain explicitly opt-in.

## Architecture to retain

OMC already owns the substrate:

- `workflow/mod_bridge.py` writes mission objective, outcome, evidence, and constraints.
- `mods/omc/hooks/omc.mjs` recomposes mission context and owns OMC's turn/notice lifecycle.
- `workflow/build_worker.py` owns job state, attempts, outcomes, source snapshots, budgets, and integration receipts.
- Managed mode already has exact-commit review and verified integration; see [STEP_PROTOCOL.md](../workflow/STEP_PROTOCOL.md). Direct-build mode deliberately bypasses that protocol.
- `workflow/build_candidate.py` already publishes immutable candidates and preserves existing sessions and previous selection.

Keep one authority per fact. A readable plan can project mission and job state; it should not become another writable copy of execution status. Multiple files are acceptable when they own different facts. Conflicting ownership is the failure.

The intended loop is:

```mermaid
flowchart LR
    M[Mission and sourced facts] --> B[Build and integrate]
    B --> E[Task-specific evidence]
    E --> R[Outcome receipt]
    R --> O[Warm observer after the run]
    O --> D[Proposed source or skill diff]
    D --> H[Human promotion decision]
    H --> C[Next immutable candidate]
    C --> M
    B --> J[Cold review when warranted]
    J --> E
```

## First implementation slice: join outcomes to existing receipts

Add an outcome record associated with the existing job, attempts, and integration signature. It is evaluation metadata; it cannot authorize execution or override mission/job state.

Minimum fields:

```text
identity: task_id, job_ids, candidate_id, model/effort, instruction_identity
artifact: delivered_source_signature, integration_receipt_refs
outcomes: situation, expected_result, status, evidence_refs
feedback: owner_acceptance, correction_causes, reopen_reason, owner_minutes
followup: observation_period, material_defects, unknowns
cost: total_elapsed, lead_usage, worker_usage, reviewer_usage, accounting_complete
```

Useful outcome states are `implemented_unverified`, `observed_pass`, `observed_fail`, and `unknown`. Owner acceptance is separate from observed behavior. Generated summaries cannot mark themselves accepted. If the delivered artifact changes, old evidence remains associated with its old signature.

Auto-fill existing identities, attempts, signatures, and available usage. Collect only the missing acceptance/correction information from the owner. Count shared lead time once at task level. Do not create a dashboard, another daemon, or a mandatory planning phase for this slice.

The slice is useful when it can answer, for an actual task: what was delivered, what was observed, what the owner had to correct, and which OMC configuration incurred the total work.

## Expand according to observed failures

| Failure that recurs | Addition | Evidence it earns its place |
| --- | --- | --- |
| Constraints lost after restart/compaction | Small mission-facts block | Fewer repeated constraints and contradictions |
| Source declared done but intended behavior missing | Proportionate behavioral check | Fewer false completions and reopens |
| Consequential design or logic defect survives execution | Fresh independent review | Confirmed defects prevented relative to review cost and false objections |
| The same correction recurs across tasks | Warm observer proposing one targeted diff | Correction recurs less on future tasks without broader regression |

Facts should carry a source, observation/version, and `observed`, `assumed`, or `disputed` status. Recompose them through the existing mod; resolve contradictions against raw evidence. Copying stale prose into a top-of-plan block is not grounding.

The current [execution charter](../workflow/OPERATING_CHARTER.md) forbids tests and mandatory review in default build mode. Adding a behavioral gate is therefore an explicit policy change. Recommended direction: permit the cheapest meaningful check for the task, with a bounded verification allowance. Keep external/device acceptance pending when it has not occurred. Do not make exhaustive testing a prerequisite to useful implementation.

Cold review should receive the frozen artifact, objective, constraints, and raw evidence, without the author's confidence or advocacy. Shared immutable evidence is necessary; shared evolving reasoning is not. Bind the verdict to the artifact and actual reviewer identity. Different model names alone do not establish different families, and different families do not make a verdict true.

## Upstream patterns checked

Public moving-branch sources were inspected; no version-pinned compatibility test or installation was performed. These appear to be the four projects referenced in the request.

- [Planning with Files](https://github.com/OthmanAdi/planning-with-files/blob/master/skills/planning-with-files/scripts/check-complete.sh): its completion script parses declared phase markers. Blocking is optional and bounded, and can release on stalled progress or a cap. It does not independently verify tests or product artifacts. Permission to stop must remain distinct from acceptance.
- [D&D](https://github.com/neuralinitiative/claude-dnd-skill/blob/main/skills/dnd/SKILL.md): Live State Flags supply a compact claim-checking entry point. Import that pattern into mission facts; omit its separate RPG state and optional autosave hook.
- [ARIS](https://github.com/wanshuiyin/Auto-claude-code-research-in-sleep/blob/main/skills/auto-review-loop/SKILL.md): the general auto-review loop retains reviewer context; the [paper improvement loop](https://github.com/wanshuiyin/Auto-claude-code-research-in-sleep/blob/main/skills/auto-paper-improvement-loop/SKILL.md) uses fresh review rounds. Specify coldness explicitly. Documented reviewer-backend overlays do not establish arbitrary personal override precedence.
- [Task Observer](https://github.com/rebelytics/one-skill-to-rule-them-all/blob/main/references/skill-authoring.md): current instructions prohibit in-place skill edits and require distinct staged copies. Its [review workflow](https://github.com/rebelytics/one-skill-to-rule-them-all/blob/main/references/weekly-review.md) leaves activation to user installation. Preserve that separation and translate an accepted proposal through OMC's candidate publisher.

Give each capability a clear trigger and owner; do not delete useful complementary skills solely because descriptions share words. Keep observations out of the cold review packet until that review completes. A repeated correction after adoption is a trigger to verify activation and the counterexample, then disable or revert the failing change when the connection is established.

## Before unattended expansion

Per-job caps are insufficient when each challenge or reviewer gets another allowance. One session-level supervisor must account for lead, builders, challengers, reviewers, and retries; enforce explicit total limits and a no-progress/failure stop policy; and preserve recoverable work when stopping. Missing accounting cannot imply free capacity.

Keep upstream-owned paths and active candidates immutable. Stage proposed personal changes separately with source provenance and a reversible diff. Promote only between runs. Isolate untrusted review inputs with actual process/filesystem/network controls and scoped credentials; prompt instructions alone do not establish that boundary.

Recommended build order: outcome receipts first; then the single addition indicated by observed failures; then staged improvement proposals; then unattended operation after aggregate limits and recovery have been exercised. Calendar time alone, including two weeks of observation, does not establish readiness.
