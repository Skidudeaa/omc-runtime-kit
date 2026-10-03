# OMC work protocol

The supplied `bin/omc-pair-runtime` path is `R` below. The lead states intent with five verbs; the session **Conductor** performs every lifecycle transition. Each verb prints `{ok,data}` or `{ok:false,error}`:

In mod-enabled sessions, use `mcp__omc__work` with `operation` and the corresponding `request` JSON below. Use `mcp__omc__mission` to retain the user's objective, outcome, evidence pointers and constraints; these accompany new worker briefs. `/omc` displays live status. Notices arrive through Claude's native prompt queue with stable IDs; a replayed ID is a delivery retry, not new work. The CLI examples remain equivalent.

```sh
R work add    --input '<registration JSON>'      # or --input-file FILE
R work status [WORK_ID] [--json]
R work decide --input '{"work_id":"fix-import","decision":"continue","reason":"…","next_action":"…","expected_proof":"…"}'
R work amend  --input '{"work_id":"fix-import","reason":"…","evidence":"…","rollback":"…"}'
R work cancel --input '{"work_id":"fix-import","reason":"…"}'
```

You pass `work_id` only; revisions, team names, task IDs and workspaces are resolved internally. Do not run `omc team`, `step bind`, `step adopt`, `step startup-failed`, `team shutdown` or `recover-worker` yourself, and do not script launch, bind or polling loops. `R work help` prints this file.

## Lead setup

Use a clean, isolated Git baseline. Commit the fixture and independent acceptance checks before registration, or use an already committed baseline. Implementation work supports **repository-only, mechanically checkable changes**; independent review has its own read-only kind described below, and external effects require a separate workflow. Acceptance files must include the check itself and any local helpers or fixtures that define expected behavior. The check must exercise the requested behavior; a hash cannot establish coverage quality.

Choose a demonstration or focused existing check that observes the feature's outcome. Add tests only for a material failure mode or a question that changes the route. A full suite, coverage target and generic SWE checklist are not registration requirements. Existing protected checks remain intact; this is proportionate evidence, not permission to manufacture a pass. Competing prototypes may use disjoint owned source paths and the same outcome criteria, then converge into one delivered implementation.

Codex trust is checked at registration against the actual baseline; it reads user-config trust and never changes it. An untrusted clone is rejected before any worker starts. A trust decision belongs to the user at that exact repository; do not answer the dialog with tmux or broadly trust temporary directories. For new work, prefer `git worktree add --detach /absolute/baseline HEAD` from an explicitly trusted repository. A separate clone does not inherit its parent or origin trust. On Linux, registration also requires the live session observer carried by `OMC_PAIR_OBSERVER_SESSION`; keep it intact.

### work add

```json
{"work_id":"fix-import","workspace":"/absolute/git/root","scope":["src/importer.py"],"objective":"Imported events must appear once, in the order received.","brief":"Correct duplicate identity handling; preserve first-seen order.","acceptance_argv":["python3","-B","tests/acceptance_import.py"],"acceptance_files":["tests/acceptance_import.py"],"timeout_seconds":300,"rollback":"Restore src/importer.py from the recorded HEAD.","external_effects":[],"profile":"omc-routine"}
```

`profile` is `omc-routine` (high, default), `omc-deep` (xhigh) or `omc-pair` (medium); reviews use `omc-review`. `timeout_seconds` is 1..3600; a larger value is rejected, never clamped.

**Preflight.** Before freezing the contract, `work add` runs the acceptance in a throwaway worktree of the baseline with the clean check environment. It rejects acceptance files that do not exist, pytest usage/collection failures, a missing module outside the registered scope, a check that times out, and a check that already passes. A missing symbol or module the worker is asked to create is an honest red. The response carries `preflight.acceptance_output`: read it and confirm the check fails for the reason the work will fix. A check that legitimately passes on the baseline (for example a regression guard paired with falsifiers) needs an explicit `acceptance_passes_reason`. A check allowed more than 900 s that is still running after 900 s is reported as unverified rather than blocking you.

After `work add` the Conductor launches the team from the registered workspace with the chosen profile, waits for the native admission record, binds the actual worker worktree to this work_id, and sends the worker its binding. You do nothing between `work add` and the first notice.

### Execution authority and budgets

New registrations default to `execution_mode:"autonomous"`: a fresh bound claim enters `working`, authorizing the assignment without an initial consult/continue/ack exchange. Use `execution_mode:"consult-first"` when an unresolved decision warrants it. A material consultation pauses work normally, and finish always requires checked proof and acknowledgement.

Registration probes recognizable pytest commands against a temporary sibling test under the same clean environment used by `step check`. The probe runs pytest setup and package imports without executing the feature assertions, then removes its file. A plugin or root-package failure rejects registration before any worker claim. If baseline package setup intentionally depends on the unimplemented feature, provide a concrete `harness_probe_skip_reason` in the registration; the normal fixed acceptance still runs at `step check`. Runner flags and pytest import mode are part of the frozen contract, so correct them before dispatch.

`attempt_limit` is optional: omitted or null means no fixed cap, a positive integer sets an explicit ceiling. A `revise` decision or a relaunch after a failed attempt consumes an attempt. A supervised crash recovery, a dead-runtime-owner rebind or a relaunch after a provider died before claiming does **not**: it is recorded in history with its continuity mode and exempt from the budget. The same launches are recorded as `recovery_launches` in `omc --budget` and are exempt from the default team/worker allowances and the per-team startup limit; explicit owner ceilings still count them. Attempts never reset across teams or work IDs. There is no automatic retry loop for failed work; choose a changed approach from evidence.

### One tripwire, several falsifiers

The fixed `acceptance_argv` is always the first check. It can run the repository's existing type/build/functional acceptance suite. Optionally add `falsifiers` at registration for separately reported failure modes:

```json
{"falsifiers":[{"name":"storage-outage","invariant":"Every acknowledged event survives in primary storage or the replayable spill; close finishes within the deadline.","files":["tests/adversarial/test_outage.py","tests/adversarial/outage_fixture.py"],"argv":["python3","-m","pytest","-q","-c","/dev/null","--noconftest","-p","pytest_asyncio.plugin","tests/adversarial/test_outage.py"]}]}
```

These fields extend the registration above. Each check runs in a separate process group within the step's total timeout. A failure stops the run and leaves later checks unrun. Each result includes argv, invariant, exit status, elapsed time, output path and SHA256. Launch errors and timeouts produce failed proof and clear the pending check normally. Verification strips inherited Python/pytest injection variables, Node loader options, shell startup injection and Git overrides. Pytest plugin autoload is off: explicitly name required plugins in the pinned command. This does not isolate arbitrary source code or disable repository configuration by itself; use your language's independent test invocation where appropriate.

`files` must be nonempty for every falsifier, including `argv:["npm","test","--silent"]`: name the actual repository-relative test files and helpers that define its expectations. Suite commands do not identify those inputs for you. A registration field error means no worker was dispatched; correct the named field and retry the same assignment. Preserve the check and invariant. Running the whole suite again does not repair a malformed payload.

New registrations pin all named acceptance/falsifier files, existing `tests/adversarial/` files and verification configuration, retaining original bytes in the ledger evidence directory. Put dependent expectation helpers in `files`. A new plain test file is allowed within registered scope; it is not automatically promoted into the fixed contract. Existing pinned files remain immutable even after a commit. Changes outside scope are compared with the registered baseline, including committed edits. New test configuration requires baseline review. Existing journals without a tripwire extension retain their original contract.

The OMC cage gives immediate tool feedback for recognizable bypass flags, protected writes and patch moves. It resolves linked-worktree paths and appends bounded refusal metadata plus an input hash to `pair-ledger/cage.jsonl`, without logging raw commands. Fable receives a session-only hook. Astra admission asks its installed CLI for the exact hook identity/hash, trusts only OMC's immutable hook for that invocation, and disables unrelated non-managed hooks for that worker. User configuration and hook trust are not rewritten. Administrator-managed hooks remain in force. Hook errors do not authorize bypass; the ledger still independently checks integrity before completion.

## Decisions and notices

The Conductor sends you one concise notice per event through the leader mailbox:

- **consult**: the worker's evidence and the exact `work decide` command.
- **step_ready**: the Conductor has already run the fixed acceptance (`step check`); the notice says PASSED or FAILED with the output tail and integrity errors.
- **failed**, **blocked**, **completed**, and advisory **direction** signals.

Answer an outstanding request with `work decide`: `continue` permits the original attempt; `revise` consumes the next attempt and also requires `failure_class` (ambiguity/context/environment/reasoning) and `recovery` evidence; `hold` pauses; `finish` requires the passing check and permits completion. The decision is durable before the Conductor delivers it, and it reminds the worker if the acknowledgement is late. Raising effort is allowed only after a reasoning failure. `work status` shows each item's phase, attempt, worker liveness, continuity mode, lease and pending request; `work status WORK_ID --json` returns the step, its attempts and the Conductor's record.

`work decide` with `decision:"retry"` clears a Conductor block (repeated crashes, failed recovery, repeated launch failures) or relaunches a failed attempt; supply `recovery` or `reason` describing what changed. `work cancel` is explicit abandonment: the Conductor stops the team; native shutdown still preserves a dirty worktree and its evidence.

## Worker steps

Workers use `R step OP --input '<JSON>' --json` with the current `work_id` and `revision`; a stale revision requires reading `step status` and deciding again. Keep OMC_TEAM_WORKER and OMC_TEAM_LEADER_CWD intact.

1. After the binding message, the worker reads `step status` and native `team api read-task`, then calls `step claim` with native `expected_version`. The gate checks the actual Codex argv effort against the binding.
2. If claim returns `working`, the worker executes directly. If it returns `claimed`, or a material contradiction arises, it calls `step request` with `kind:"consult"` and concrete `evidence`, then pauses at a safe boundary. The request checkpoints tracked diffs and nonignored untracked files.
3. The worker reads the durable decision and calls `step ack` with `decision_id`. Only its success permits the approved action; duplicate or stale acknowledgements fail.
4. When implemented, the worker calls `step request` with `kind:"step_ready"` and evidence, then pauses. Only the lead side runs `step check`; it runs the fixed acceptance, rejects changed check files and out-of-scope changes, and fingerprints the nonignored source tree before and after.
5. After an acknowledged `finish`, the worker calls `step complete`. Completion rechecks acceptance hashes, the native claim and the exact source fingerprint. Any intervening source change invalidates acceptance.

`step progress` records evidence and an optional `next_action` without changing a decision; an optional `command_pid` with `expected_seconds` (1..900) declares a live command. `step fail` requires `failure_class` and `evidence`. The supervisor renews the native claim while the worker's provider is alive and active; workers keep working and never release a claim to beat its lease.

### Direction supervision without another completion gate

Registration accepts an optional `objective` naming the user's outcome beyond this assignment; it defaults to brief. The Conductor reads recent events for the current claim generation and sends an advisory notice after three identical worker evidence reports, three identical continue/revise instructions, or two failed checks with the same source fingerprint and outputs. These are observable repetition signals, **not diagnoses of wasted work or attempt limits**; workers are never paused by them. Read the evidence; if a different approach is needed, decide it at the next request. An optional judgment can be recorded with `R step progress --input '{"work_id":"…","revision":N,"evidence":"…","next_action":"…"}' --json`; it cannot grant authority, clear failed proof or replace an acknowledgement. Never manufacture novelty merely to avoid a notice.

## Survival and recovery (Conductor-owned)

- **Startup.** A worker is bound only after native admission (`admitted` or `admitted_active`). A provider that dies or stays idle without evidence is shut down and relaunched without spending an attempt; three launch failures block the item for you.
- **Liveness.** The Conductor watches the provider pid by process identity. On death it reads the exit record (exit code, signal, Rust panic flag, last scrollback) and asks the live runtime owner to recover the worker into the **same** worktree and step.
- **Continuity.** The replacement resumes the dead worker's own Codex thread with a notice of what happened. If a resumed thread dies again with the same exit class within 2 minutes, the next replacement starts a fresh thread carrying a distilled tail of the old one (plan, messages, commands, files). A missing or unreadable rollout takes the cold path, recorded explicitly.
- **Orphans.** If the runtime owner itself is verified dead, the attempt is closed as `environment` in this journal and the same work_id is relaunched with the retained edits re-applied. A second journal is never created.
- **Lead.** If your pane exits while work is live, the Conductor resumes your Claude session by its ID with a summary of what happened meanwhile. Run `work status` before deciding anything.
- More than 3 crash recoveries of one item within 30 minutes (resumes, fresh replacements and startup or owner relaunches), a failed native recovery or an unadopted replacement block the item for you with the evidence path.

## Correcting a contradictory acceptance test

Treat an acceptance defect as a falsifiable diagnosis. Preserve the original failure, exact counterexample and worker patch. In the registered baseline (or a linked correction worktree of it), commit changes **only to already pinned acceptance files**, keeping the requested behavior, scope and acceptance argv intact. Demonstrate the false positive or contradictory requirement, and show the corrected check still rejects the actual defect.

```sh
R work amend --input '{"work_id":"fix-import","reason":"Why the original test rejects valid behavior","evidence":"Decisive counterexample results; why the corrected check still detects the real defect","rollback":"Restore the original acceptance commit"}'
```

`baseline` defaults to the workspace HEAD and `workspace` to the registered baseline; pass either explicitly for a linked correction worktree. The corrected acceptance is preflighted like `work add`. While the worker is live, the amendment keeps the same worker, claim and attempt; its worktree moves to the corrected commit with its own edits intact, and old proof is invalidated. A correction that names `review_work_id` records that approved review. After a failed attempt, the same verb uses the reviewed amendment path: it requires the failure classified as `ambiguity`, verified closure, and—once implementation was authorized or after a previous amendment—an approved independent review of the exact corrected commit. A correction never refunds a failed attempt or bypasses an exhausted explicit budget. Do not fabricate old evidence, edit the database or create a successor work ID to evade ownership or budgets.

## Concurrent items and the journal

Register disjoint work as separate work IDs; scope overlap is checked per common Git repository across the session journal, and isolated linked worktrees do not make overlapping ownership safe. Each item has its own team, worker, claim and mailbox namespace. A failed item or preserved dirty worktree blocks only its own recovery or integration.

There is exactly one journal per OMC session, at `OMC_PAIR_JOURNAL` (the leader project's `.omc/state/pair-ledger`, outside team cleanup), with an append-only event history. Native claims remain authoritative. Do not edit the database or lifecycle files. The tool cage is an early guardrail and the journal is a workflow gate, not protection against a malicious process with the same OS account. Repository-only eligibility and clean-baseline requirements are explicit limits. A passing check proves only the tested behavior, not absence of all defects.

## Privacy boundaries and test validity

For modules handling sensitive text or structured state, make privacy part of the **first acceptance contract**. Before registration, the lead names the allowed data types and maps raw input → normalization → redaction → serialization → outbound or durable sinks. This applies to requests, logs, errors, caches and ledger evidence that the module actually produces. Use synthetic identifiers; never copy real sensitive values or credentials into reproductions.

Redact permitted string leaves before JSON escaping, `repr()` or string interpolation. Redacting an already serialized blob can miss an identifier containing a newline, quote or backslash. Define the mapping-key policy as well: schema keys may be allowed, while sensitive dynamic keys need explicit handling. Define supported scalar/container conversions before traversal; refuse unsupported values with a safe type/category error, rather than falling back to `str()` or `repr()`. A refused nested value must not leak through its exception. Provider response bodies, credentials and raw keys must not be echoed into errors. Use safe status/category metadata instead.

Choose falsifiers for actual boundaries, not a generic security checklist. For example, pin a synthetic identifier containing newline/quote/backslash characters; place it in a supported nested list or mapping; intercept the final request and durable output; assert the identifier is absent after decoding the serialized output as well as from error/log evidence. Separately test rejected types and malformed provider responses. Use the real configured redactor in a local integration test when available; a stub proves only the adapter's handling of that stub. A live API success does not prove all sinks are safe. OMC does not automatically redact arbitrary subprocess output: fixtures and runners must keep sensitive data out of captured evidence.

For each material regression, prove the test reaches its named behavior and fails for the intended reason on the prior defect or a narrowly targeted mutant. Record the tested commit/mutant, command, exit status and decisive assertion. A syntax error, missing import or unrelated earlier exception is not a successful falsifier. Split refusal cases: an unsupported top-level value must not prevent execution of the nested-container case. Test isolated cases independently before aggregating results. Run mutants in disposable copies with synthetic data, never by editing frozen acceptance files or a read-only review checkout. Preserve the existing scope, amendment and attempt rules; this guidance adds no new gate or override.

## Review rounds and stopping conditions

Give the independent reviewer the exact commit, intended behavior and evidence without steering its verdict. Retain each round's commit, concrete finding/severity, runnable synthetic reproduction (or explicitly unverified concern), affected invariant, test-validity result and elapsed cost in the existing review evidence. Within the strict four-field verdict below, use `summary` to identify evidence paths and limits; do not invent extra result fields. Severity labels alone do not determine the runtime verdict.

When multiple findings share a cause, such as redaction after serialization, consult on that boundary and fix the class within authorized scope, with a falsifier covering the affected sinks. Do not silently broaden the task, polish unrelated code, or treat declining finding counts as proof of safety. Before another correction, state what remains, its user impact, cost so far and the concrete exit condition. A completed rejected review is evidence, not another implementation allowance: the recorded budget and overlap checks still apply. If correction or amendment is ineligible, preserve the blocked record for authorized recovery; a new reviewer, team, baseline or work ID cannot replenish implementation attempts.

Approval covers exactly `reviewedCommit`. Even a test-only follow-up produces an unreviewed tip and requires fresh exact-commit verification and review before that tip can be integrated. Distinguish implementation tests, real-redactor integration, live provider paths, human judgment and deployment; leave untested paths explicitly unverified. This protocol aims to catch defect classes earlier, not mandate six rounds or claim that a green test suite proves privacy.

## Independent review is a read-only step

Register a clean linked review baseline checked out at the exact committed implementation. Do not register a fake implementation check or writable scope for a judgment:

For a substantial feature, the lead should also seek early independent challenge of the current mechanism. Register `kind: review` at the current baseline's exact commit and ask for raw findings, stronger alternatives and the next discriminating experiment in `summary`. Give the objective and original evidence before the favored explanation. The verdict concerns the inspected baseline; proposed designs remain hypotheses. Use the findings to improve direction while independent work continues. This early challenge cannot approve a future implementation: delivery still requires review of the actual implemented commit. An obvious local subtask needs no duplicate challenge round.

```json
{"work_id":"review-import","kind":"review","workspace":"/absolute/review/worktree","reviewed_commit":"<full commit SHA>","brief":"Independently inspect the exact diff and verification evidence; report concrete findings.","rollback":"Read-only review; preserve findings.","external_effects":[]}
```

When the host opted the repository into Abide (`~/.config/claude-omc/abide.json`), registration also requires `review_base`: the full SHA the reviewed change is based on, an ancestor of `reviewed_commit`. The runtime runs `abide check` on `review_base..reviewed_commit` and records `contract.abide_report`, a JSON file of act/flag verdicts with the rule text and source each quotes, or an `error` when the check could not run. Name that path in the reviewer's brief. The verdicts are leads to confirm or dismiss against the diff, never a verdict of their own; an `error` means the rules were not checked.

Add it with `R work add` (`kind:"review"`). The Conductor launches the `code-reviewer` role with the `omc-review` profile from that review baseline; the native review task is marked `role=code-reviewer, requires_code_change=false` and observed effort must be xhigh. The normal claim, execution-mode, decision and acknowledgement rules still apply.

The reviewer's `step request` with `kind=step_ready` includes `result`:

```json
{"work_id":"review-import","revision":5,"kind":"step_ready","evidence":"Inspected the diff and verification receipt; findings follow.","result":{"kind":"omc-code-review","reviewedCommit":"<full registered commit SHA>","verdict":"approved","summary":"Specific review findings and any limits."}}
```

Use the actual current revision, not the illustrative number. `verdict` is `approved` or `rejected`. `step check` verifies the exact unchanged reviewed commit and the structured verdict; it does not independently validate the reviewer's judgment. Lead may finish a rejected review: the review task is complete but integration remains blocked. `step complete` preserves precisely this JSON as the native task result, without appending implementation prose. Changed source, commit or verdict invalidates the checked review. Reviews cannot amend implementation acceptance or escalate into implementation.

## Verify, approve and integrate into the owner's branch

Use `R verification verify|approve|integrate --input-file <json-file>` from the implementation team's baseline. Top-level `cwd` is supplied by the CLI, not the input file. Keep these input files outside the source checkout. Step completion alone does not approve integration. The lead owns committing an authorized accepted result; the worker must not bypass its no-commit rule.

For `verify`, retain the existing fields `teamName`, `taskId`, `workerName`, `expectedCommit`, `expectedLeaderHead`, `expectedChangedFiles`, and `checks` (each `{id,argv,timeoutMs}`). Add `integrationTarget: {cwd,branch,expectedHead}` where `cwd` is the owner's checkout, `branch` is its full `refs/heads/...` name, and `expectedHead` is the same baseline SHA as `expectedLeaderHead`. An attached leader defaults to its current branch for backward compatibility. A detached leader requires an explicit integration target; OMC never guesses which owner branch to advance. Diverged branches must be reconciled and reverified rather than forced.

For `approve`, use `teamName`, `taskId`, `expectedReceiptDigest`, `reviewerTeamName`, `reviewerWorkerName`, `reviewTaskId`, `reviewedCommit`, `verdict`, and `summary`. Supply `reviewerCwd` when the reviewer was launched from another clean linked baseline. Repository identity is the validated common Git directory, while each team's actual leader/worker paths and launch identity remain checked. The verdict/summary must match the native structured result exactly; the caller cannot manufacture approval prose.

For `integrate`, use `teamName`, `taskId`, `expectedReceiptDigest`, and `expectedLeaderHead`. OMC rechecks receipt, review identity, source commit, owner target's registered worktree, current branch, expected HEAD and cleanliness under the repository lock, then fast-forwards the **recorded owner target**. The detached implementation baseline stays at its original HEAD. Receipt metadata records the target and resulting commit. Do not replace this operation with a manual merge after a gate refusal.

Untracked local `.omc/state/` hook output is runtime metadata, including when state is otherwise centralized. Registered sibling baselines under `.omc/baselines/` are admitted as worktrees. Tracked changes, arbitrary untracked source and unexpected files remain dirty. Do not edit `.gitignore` or user settings just to bypass verification.

### Compile checks requiring lead resources

`step check` and `verification verify` already execute from the lead process, outside the worker's sandbox. Register the real compile/typecheck argv as acceptance or as a named falsifier; a static source check does not certify compilation. A project-specific pinned runner may read authorized dependencies such as an existing SDK, DerivedData or a gitignored secret file, but it must compile the bound candidate tree and report failure normally. Use explicit source/build paths and keep outputs out of the source tree. Do not run an unrelated owner HEAD and attach its success to the worker commit. There is no arbitrary alternate-cwd pass flag: an external build workspace needs an explicit, verifiable connection to the tested commit. Do not read or copy secrets into OMC evidence.

## Jev evidence context

An opted-in project's background observer evaluates fresh ledger evidence every two seconds.
Ordinary step responses may include an optional top-level `evidence_context` beside `data`.
It contains original selected evidence, source journal/work/revision, model judgments and the
audit path. It is omitted when decision inputs or ownership have changed, when older than
one hour, or in shadow mode. It is never saved into the step or used for acceptance.

Worker `progress` optionally accepts `next_action`; supply it when describing the next
experiment. Jev can connect prior results to that action and to `step_ready` claims.
No new progress report, acknowledgement, pause, approval or assessment is required.
The source records remain authoritative over Jev's proposed relationships.
