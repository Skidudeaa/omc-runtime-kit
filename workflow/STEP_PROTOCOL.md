# OMC step protocol

The supplied `bin/omc-pair-runtime` path is `R` below. `R step OP --input '<JSON>' --json` returns `{ok,data}`. Read `data.revision`; include that exact revision and `work_id` in every mutation after registration. A stale revision requires reading `step status`, understanding the intervening event, and deciding again. Never blindly repeat a rejected mutation.

`step status --input '{}'` lists steps. `step status --input '{"work_id":"fix-import"}'` returns one. Native task versions and step revisions are different counters. Every claim/reclaim invalidates previous decisions. A mailbox notification never advances the ledger.

## Lead setup

Use a clean, isolated Git baseline. Commit the fixture and independent acceptance checks before registration, or use an already committed baseline. Implementation steps support **repository-only, mechanically checkable changes**; independent review has its own read-only kind described below, and external effects require a separate workflow. These eligibility rules apply at every reasoning effort. Acceptance files must include the check itself and any local helpers or fixtures that define expected behavior. The check must exercise the requested behavior; a hash cannot establish coverage quality.

Before registration or team launch, run `R step preflight --input '{"workspace":"/absolute/git/root"}' --json` against the actual baseline. It reads Codex user-config trust and never changes it. An untrusted clone is rejected before consuming a worker attempt. A trust decision belongs to the user at that exact repository; do not answer the dialog with tmux or broadly trust temporary directories. For new work, prefer `git worktree add --detach /absolute/baseline HEAD` from an explicitly trusted repository. Preflight verifies the Git registration and backlink before using the main checkout trust; it never grants a new trust entry. Explicit distrust on the worktree still blocks. A separate clone does not inherit its parent or origin trust. Reuse the existing baseline and journal when resuming; creating a worktree is not a recovery escape. Keep the original journal and attempt history after any failure.

Register before workers edit:

On Linux, preflight also requires the live session observer. Its identity is carried by `OMC_PAIR_OBSERVER_SESSION`, independently of the launch, baseline, and worker directories. Keep this variable intact; do not copy old project observer markers or point the worker at an arbitrary directory. Registration, team dispatch, and binding recheck readiness. Workers receive access only to the session's validated private mailbox in addition to their normal workspace/team/ledger roots. macOS retains its existing process helper.

```json
{"work_id":"fix-import","workspace":"/absolute/git/root","scope":["src/importer.py"],"objective":"Imported events must appear once, in the order received.","brief":"Correct duplicate identity handling; preserve first-seen order.","acceptance_argv":["python3","-B","tests/acceptance_import.py"],"acceptance_files":["tests/acceptance_import.py"],"timeout_seconds":300,"rollback":"Restore src/importer.py from the recorded HEAD.","external_effects":[]}
```

### Execution authority and budgets

New registrations default to `execution_mode:"autonomous"`: a fresh bound claim enters `working`, authorizing the assignment without an initial consult/continue/ack exchange. Use `execution_mode:"consult-first"` when an unresolved decision warrants it. A released/reclaimed or adopted generation still needs a fresh decision. A material consultation pauses work normally, and finish always requires checked proof and acknowledgement.

Registration probes recognizable pytest commands against a temporary sibling test under the same clean environment used by `step check`. The probe runs pytest setup and package imports without executing the feature assertions, then removes its file. A plugin or root-package failure rejects registration before any worker claim. If baseline package setup intentionally depends on the unimplemented feature, provide a concrete `harness_probe_skip_reason` in the registration; the normal fixed acceptance still runs at `step check`. Runner flags and pytest import mode are part of the frozen contract, so correct them before dispatch.

`attempt_limit` is optional: omitted or null means no fixed cap, a positive integer sets an explicit ceiling. Honor any user budget. Failure classification and recovery are still required before revise/replacement, and attempts never reset across teams. Older contracts lacking these fields retain consult-first and the original two-attempt limit. There is no automatic retry loop; the lead must choose a changed approach from evidence.

### One tripwire, several falsifiers

The fixed `acceptance_argv` is always the first check. It can run the repository's existing type/build/functional acceptance suite. Optionally add `falsifiers` at registration for separately reported failure modes:

```json
{"falsifiers":[{"name":"storage-outage","invariant":"Every acknowledged event survives in primary storage or the replayable spill; close finishes within the deadline.","files":["tests/adversarial/test_outage.py","tests/adversarial/outage_fixture.py"],"argv":["python3","-m","pytest","-q","-c","/dev/null","--noconftest","-p","pytest_asyncio.plugin","tests/adversarial/test_outage.py"]}]}
```

These fields extend the registration above. Each check runs in a separate process group within the step's total timeout. A failure stops the run and leaves later checks unrun. Each result includes argv, invariant, exit status, elapsed time, output path and SHA256. Launch errors and timeouts produce failed proof and clear the pending check normally. Verification strips inherited Python/pytest injection variables, Node loader options, shell startup injection and Git overrides. Pytest plugin autoload is off: explicitly name required plugins in the pinned command. This does not isolate arbitrary source code or disable repository configuration by itself; use your language's independent test invocation where appropriate.

New registrations pin all named acceptance/falsifier files, existing `tests/adversarial/` files and verification configuration, retaining original bytes in the ledger evidence directory. Put dependent expectation helpers in `files`. A new plain test file is allowed within registered scope; it is not automatically promoted into the fixed contract. Existing pinned files remain immutable even after a commit. Changes outside scope are compared with the registered baseline, including committed edits. New test configuration requires baseline review. Existing journals without a tripwire extension retain their original contract.

The OMC cage gives immediate tool feedback for recognizable bypass flags, protected writes and patch moves. It resolves linked-worktree paths and appends bounded refusal metadata plus an input hash to `pair-ledger/cage.jsonl`, without logging raw commands. Fable receives a session-only hook. Astra admission asks its installed CLI for the exact hook identity/hash, trusts only OMC's immutable hook for that invocation, and disables unrelated non-managed hooks for that worker. User configuration and hook trust are not rewritten. Administrator-managed hooks remain in force. Hook errors do not authorize bypass; the ledger still independently checks integrity before completion.

Start native launch asynchronously and read team/task state while it runs; do not wait for the launch command to finish before binding. Native startup waits for worker status or claim evidence. The worker must immediately publish its truthful blocked/awaiting_step_binding status with current_task_id and exact launch_attempt_id before waiting.

For implementation use the explicit executor role: `team 1:codex:executor --no-decompose "<bounded brief>"` with the selected profile. The brief supplies the work_id and says to wait for binding. Use the actual worker cwd from native read-config, including named worktrees. OMC-generated root AGENTS.md is admitted only when it matches native backup metadata; its exact contents are then pinned for the attempt. Once native task/worker IDs exist, lead calls `step bind`:

```json
{"work_id":"fix-import","revision":1,"team":"team-name","task":"1","worker":"worker-1","workspace":"/absolute/worker/worktree","profile":"omc-routine"}
```

The workspace must share the registered Git repository and baseline. Use `omc-routine` for high (default), `omc-deep` for xhigh, or explicitly select `omc-pair` for medium. High and xhigh require no exception reason. The launch profile must match the binding; reviews alone use `omc-review`. A team has one effort profile. The ordinary first implementation attempt starts at binding. A new work_id cannot overlap unfinished scope to evade its attempt budget. After binding notify the worker using native send-message, including the work_id and current revision.

For notifications the native send-message schema is `{"team_name":"team-name","from_worker":"leader-fixed","to_worker":"worker-1","body":"Durable decision available: work_id ..., decision_id ..."}`. Workers send from their worker name to leader-fixed. Always inspect notification_outcome separately from persistence.

## Worker/lead loop

1. Worker reads native `team api read-task` and `step status`, then calls `step claim` with `work_id`, `revision`, and native `expected_version`. The gate observes the actual Codex process argv through native launch metadata and rejects missing/wrong effort. It then uses native claim-task and verifies readback. Keep OMC_TEAM_WORKER and OMC_TEAM_LEADER_CWD intact.
2. If claim returns `working`, worker orients and executes directly. If it returns `claimed`, or a material contradiction arises, worker calls `step request` with `kind:"consult"` and concrete `evidence`, and notifies leader-fixed via native send-message. The returned `request.id` is authoritative. It checkpoints tracked diffs and nonignored untracked files outside the team directory. Worker pauses and polls status/mailbox at safe boundaries.
3. Lead calls `step decide` with `request_id`, `decision` (continue, revise, hold, finish), `reason`, `next_action`, and `expected_proof`. Lead then notifies the worker with the work_id and decision id. Decision text is durable before delivery; do not resend uncertain notifications blindly.
4. Worker reads the durable decision and calls `step ack` with `decision_id`. Only its success permits the approved action. Duplicate/stale acknowledgements fail. `continue` permits the original attempt; `revise` consumes the next attempt and additionally requires `failure_class` (ambiguity/context/environment/reasoning) and `recovery` evidence. The recorded attempt_limit applies. `hold` pauses. `finish` permits finalization.
5. When implemented, worker sends `step request` with `kind:"step_ready"` and evidence, then pauses. Lead reads the diff and runs `step check`. This runs the fixed acceptance argv, saves output and duration, rejects changed check files/out-of-scope changes, and fingerprints the entire nonignored source tree before and after. It must not be run by a worker.
6. On passing proof, lead calls `step decide` with `decision:"finish"`; worker calls `step ack`, then `step complete`. Completion rechecks acceptance hashes, native lease, and the exact source fingerprint. Any intervening source change invalidates acceptance. From accepted state the worker may request step_ready again for a fresh check.

`step progress` from the worker records evidence without changing a decision. Describe what was learned and the next useful experiment, using the existing evidence field; do not add a report for every edit. An optional command_pid with expected_seconds (1..900) records a live descendant of the bound worker; the supervisor distinguishes this observable command from unknown progress and alerts if it exceeds the declared duration. It cannot infer productive thinking from process liveness.

### Direction supervision without another completion gate

Registration accepts an optional `objective` naming the user's outcome beyond this particular assignment; it defaults to brief for compatibility. It remains part of the preserved contract. The throttle reads the last 12 relevant events for the current native claim generation. It asks the lead to review direction after three identical worker evidence reports, three identical continue/revise instructions, or two failed checks with the same source fingerprint, exit results and output hashes. These are observable repetition signals, **not diagnoses of wasted work or attempt limits**. Different evidence does not trigger these signals merely because work takes a long time. An announced live command is handled by the existing deadline check. Terminal tasks and old claim generations are excluded.

The existing throttle_checkin carries `trigger:"direction_review"`, objective, assignment, cited revisions and a bounded recent evidence trail. Workers continue normally. The lead reads the actual evidence, considers whether repeated sampling is intentional and whether the approach still advances the objective, then records its judgment with the existing progress command:

```sh
R step progress --input '{"work_id":"fix-import","revision":12,"evidence":"The repeated sample is intentional: measuring nondeterminism requires the same input. New observations are in the captured output files.","next_action":"Continue the current sample, then compare the distribution against the objective."}' --json
```

Use the actual current revision. A leader progress entry is stored as an `assess` event and advances the review window through the evidence considered. It preserves worker progress/activity, phase, claim, attempt and outstanding decision; it cannot grant new authority, clear failed proof or replace a required acknowledgement. A worker cannot record a lead assessment. If a different approach or pause is needed, request a safe-boundary consultation and use the existing decide/ack path. Unrelated work keeps running. Notices use the existing delivery and rate limiting; uncertain sends are not blindly resent.

The monitor compares recorded facts, not private reasoning or semantic truth. Paraphrased repetition and irrelevant work with fresh-looking reports may escape it. The lead still evaluates mission relevance, and workers should challenge the lead's direction with concrete contrary evidence. A leader assessment is retained judgment, not proof that the judgment was right. Never manufacture novelty merely to avoid a notice.

`step fail` requires `failure_class` and `evidence`, records a checkpoint and uses the native failed transition. `step release` checkpoints and uses native release-task-claim; it does not renew the lease or reset attempts. The original worker can reclaim with a new expected_version and must get a new decision. Checkpoints and heartbeats do not renew the 15-minute lease.

## Concurrent independent teams

A supervised lead may launch several Astra teams concurrently. There is no one-team-per-session default in the managed candidate. Supervised leader admission also ignores the historical `one_team_per_leader_session=true` field on preserved teams, without rewriting their manifests. Worker contexts still pass nested-team governance first; workers cannot use this leader policy to spawn unauthorized teams.

Register disjoint work in the **same leader journal**, with separate work IDs, team names and exact workspace bindings. Isolated linked worktrees do not make overlapping logical ownership safe: scope overlap is checked by common Git repository within that journal. Separate journals are not a way to avoid that check. Each team has its own task/worker/claim and mailbox namespace, even when each uses `task=1` and `worker-1`. Address notifications with the team name and correlate ledger decisions normally. Supervise all active teams, including pending consultations and lease deadlines, instead of polling only the most recently launched team.

A failed step or preserved dirty worktree blocks its own unsafe recovery/integration; it must not serialize unrelated work behind it. Keep the diff, failed contract and termination evidence intact. Do not discard a dirty worktree to permit another team to start. A faulty acceptance check can follow the audited correction path below; concurrent admission itself does not amend a contract or mark a blocked step complete. Use native shutdown for each named team and preserve any unresolved cleanup independently.

When every native task and its bound step in a team is completed, the lead should call native `team shutdown TEAM` from that team's leader workspace promptly. The session monitor reads the lead's recorded ledger index so linked baseline teams receive the same supervision as the original checkout. If a completed team remains running for two minutes, or its lead pane exits, the monitor confirms native `phase=completed` and `leader_next_action=shutdown` before calling the native shutdown gate. A dirty worker worktree is preserved. Failed, held, unbound, and uncertain teams remain for deliberate recovery; automatic cleanup does not decide their fate.

## Replacement and recovery

Supervised startup rollback stops the provider but retains the task, launch evidence and worker worktree. If launch dies before claiming, the lead uses `step startup-failed` with evidence before shutdown. It requires the native task still pending and the recorded provider terminal proof to show cleanup complete and the PID gone. It closes the ledger binding without inventing a native failed claim. A startup binding still consumes its launch attempt budget; report its effective effort as unavailable.

After failure, stop the old team through native shutdown. `step bind` for the replacement requires the old process to be gone, a new unclaimed native task, `recovery` describing rollback or the retained validated changes, and remaining attempt budget. It preserves the contract and prior evidence. Raising effort (medium to high or xhigh, or high to xhigh) requires the recorded failure class to be reasoning; `exception_reason` is optional context. Supply missing context or repair environment faults rather than treating them as reasoning deficits. New team/task IDs do not reset attempts or an explicit budget.

### Correcting a contradictory acceptance test

Treat an acceptance defect as a falsifiable diagnosis. Preserve the original failure, exact counterexample and worker patch. Close the attempt as `ambiguity` and verify native shutdown; the old claim must be closed and its provider termination proven.

Create a clean linked correction worktree from the registered baseline. Commit changes **only to already pinned acceptance files**. Keep the requested behavior, scope and acceptance argv intact. Demonstrate the false positive (or contradictory requirement), and show the corrected check still rejects the actual defect. Review the test's judgment, not just its syntax.

After execution was authorized, register a separate `kind:"review"` step on that exact correction commit. Supply the old contract, preserved implementation, original failure and counterexample in the brief. A completed independent reviewer must approve the correction; its structured verdict and checked digest are retained by the amendment. Then call:

```sh
R step amend-contract --input '{"work_id":"fix-import","revision":9,"workspace":"/absolute/linked/correction","baseline":"FULL_CORRECTED_COMMIT","review_work_id":"review-import-check","reason":"Why the original test rejects valid behavior","evidence":"Paths and decisive counterexample results; why the corrected check still detects the real defect","rollback":"Keep the original checkpoint and restore from the corrected baseline"}' --json
```

Use actual revisions and commits. The gate checks common repository identity, original pinned provenance, acceptance-only ancestry, closure receipts, exact reviewed commit and independent launch. It snapshots the corrected protected inputs and appends the old contract, failure checkpoint and review to history. Old proof and decisions are invalidated. The step stays failed at its existing attempt number; replacement consumes the next attempt under its retained limit. Carry the saved implementation patch into the replacement workspace, then run the corrected check there. A correction never refunds a failed attempt or bypasses an exhausted explicit budget. Further acceptance defects can use this same reviewed path after the next failed attempt; do not rewrite an already recorded amendment in place.

The narrower legacy path remains for attempt-one consult-first work with no prior implementation authorization, no changed worker source and no previous amendment: a reviewed acceptance-only commit in the original clean baseline may omit review_work_id. Older checkpoints without saved HEAD or closure evidence cannot use either path. Do not fabricate old evidence, edit the database, reset a ledger or create a successor work ID to evade ownership or budgets.

### Unclaimed binding when shutdown is needed first

If the provider is still running but cannot claim, use the supplied runtime's native `team shutdown <team> --force` deliberately to stop it. Force does not waive termination proof or ledger protection. After verified provider stop, shutdown returns `preserved` / `step_recovery_required` and retains even a clean worker worktree and its native launch records.

Read the current step revision, then run `R step startup-failed --input '{"work_id":"fix-import","revision":2,"evidence":"Provider terminated; claim never succeeded; describe the actual startup fault."}' --json`, substituting the actual work ID and current revision. Only a successful transition to `failed` retires the binding. Repeat native shutdown to archive the receipts and perform final cleanup. If any proof is missing or cleanup is uncertain, leave the state intact.

This does not refund an attempt or release scope to a new work ID. Resume the same work ID with its remaining budget and explicit recovery evidence. Old incidents already stripped of their launch receipts/workspace cannot be made valid by this repair; preserve those journals for recovery review rather than inventing state.

After native authenticated worker recovery/adoption, the lead can use `step adopt` with work_id/revision, worker, profile, failure_class and recovery. This validates native adoption metadata and the replacement process launch, invalidates decisions and consumes the next attempt. If that proof is unavailable, hold rather than rewriting native state.

A lost native response leaves a durable pending intent. When its dispatcher has exited, lead uses `step reconcile`; native readback either confirms the single intended generation/transition, confirms no change, or leaves the ambiguity blocked. It never repeats the native mutation. An interrupted acceptance uses `step cancel-check` after both runner and recorded command have exited, then a new check. A live runner cannot be cancelled through this API.

## Boundary and evidence

The journal is SQLite with an append-only event history under the **native state directory's `pair-ledger/`**, alongside `team/`, outside team cleanup. Native leases remain authoritative. Use `step status` to resume; do not edit the database or lifecycle files.

The tool cage is an early guardrail and the journal is a workflow gate, not protection against a malicious process with the same OS account. Encoded shell programs, later stdin and direct lifecycle edits are outside the cage's complete coverage. Arbitrary source code may detect a test harness. Review remains necessary. Role checking uses the normal OMC process environment. Repository-only eligibility and clean-baseline requirements are explicit limits. Independent final review and integration remain separate. A passing check proves only the tested behavior, not absence of all defects. Retain post-acceptance failures in the evaluation.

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

```json
{"work_id":"review-import","kind":"review","workspace":"/absolute/review/worktree","reviewed_commit":"<full commit SHA>","brief":"Independently inspect the exact diff and verification evidence; report concrete findings.","rollback":"Read-only review; preserve findings.","external_effects":[]}
```

When the host opted the repository into Abide (`~/.config/claude-omc/abide.json`), registration also requires `review_base`: the full SHA the reviewed change is based on, an ancestor of `reviewed_commit`. The runtime runs `abide check` on `review_base..reviewed_commit` and records `contract.abide_report`, a JSON file of act/flag verdicts with the rule text and source each quotes, or an `error` when the check could not run. Name that path in the reviewer's brief. The verdicts are leads to confirm or dismiss against the diff, never a verdict of their own; an `error` means the rules were not checked.

Launch `OMC_CODEX_WORKER_PROFILE=omc-review R team 1:codex:code-reviewer --no-decompose "<work_id and bounded review brief>"` asynchronously from that review baseline. Here `R` means the supplied runtime path, as above. The runtime marks the native review task `role=code-reviewer, requires_code_change=false`. Bind its actual worker cwd with `profile=omc-review`; observed effort must be xhigh. The normal claim, execution-mode, decision, acknowledgement and lease rules still apply. Review does not exempt a task from native ownership.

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
