# Conductor interface (native runtime ⇄ Conductor)

Contract for the Conductor rework. Plan: `f6db47f9-041c-4f54-8065-04018fc9b1c0`. Evidence: `.state/somanotes-run-audit-20260930/`.
Both sides build against this document. A deviation must be reported to the orchestrator before it is relied on.

Paths below: `TS` = native team state root `<workspace>/.omc/state/team/<team>`; `LA` = `TS/workers/<worker>/launch-attempts/<attempt_id>/`.
Existing receipts in `LA` (`expected.json`, `provider-started.json`, `provider-started.json.terminal`, `...termination-complete`) keep their current schema.

## N1. Codex startup: argv prompt, zero send-keys injection
- For `agentType === 'codex'`, the initial launch appends the startup trigger message (`generateTriggerMessage(...) [launch:<id12>]`) as the **final positional argv element** (`codex [OPTIONS] [PROMPT]`). The interactive TUI stays alive after the first turn.
- The runtime no longer calls `deliverStartupInbox` for codex. No pane readiness recognition gates codex admission.
- Codex was verified to accept this form: pinned Mac 0.155.0-alpha.9.2 and 0.159.2 (Mac and droplet).

## N2. Admission outcomes (`LA/admission.json`)
Written once per attempt by the spawn path:
```json
{"schema_version":1,"attempt_id":"…","outcome":"admitted|admitted_active|startup_provider_dead|startup_evidence_missing","at":"ISO","evidence":"ready_marker|worker_status|claim|pane_active|none","provider_pid":123}
```
- `admitted`: durable evidence for this attempt exists (`.ready`, worker status newer than launch, or a claim carrying this `launch_attempt_id`).
- `admitted_active`: the budget elapsed, but the provider is alive and the pane or rollout shows activity. **Never killed.** `startupAssigned` stays true.
- `startup_provider_dead`: the provider exited. N5 exit evidence must exist first.
- `startup_evidence_missing`: the provider is alive, but its pane is idle and unchanged for the whole budget with no evidence. This is the only outcome that permits `cleanupStartedLaunch`.
- Budget: `OMC_STARTUP_EVIDENCE_TIMEOUT_MS`, default `180000`. A readiness timeout, `pane_busy` or a failed notify is never by itself a reason to kill a live provider.

## N3. Mailbox nudge gating
- `notifyMailboxTarget` / broadcast nudges must not type into a pane while that worker's current launch attempt has no `admission.json` with an `admitted*` outcome. The message stays durable with `notified=false`.
- Right after writing an `admitted*` outcome, the spawn path flushes one nudge for any pending unnotified messages.

## N4. `team api renew-task-claim`
Input:
```json
{"team_name":"…","task_id":"1","worker":"worker-1","claim_token":"…","launch_attempt_id":"…"}
```
- Under `withTaskClaimLock`, sets `claim.leased_until = now + 15 min`, `claim.renewed_at = now` and `claim.renewal_count += 1`.
- Does **not** change `version` or `token`, so worker-held claim tokens and versions stay valid.
- Success: `{ok:true, data:{task_id, leased_until, renewal_count}}`.
- Error codes: `task_not_found`, `claim_conflict` (status not `in_progress`, owner or token mismatch), `lease_expired`, `already_terminal`, `recovery_reserved`, `launch_attempt_mismatch`. The last applies when the claim carries a different `launch_attempt_id`, or the worker's current launch attempt in team config differs.
- Callable from the leader context. No worker env auth is required.
- Remove the worker-bootstrap instruction that tells workers to release before lease expiry (`worker-bootstrap.ts` ≈303). Replace it with: "The supervisor renews your claim while you are alive; keep working."

## N5. Exit evidence (`LA/exit.json`, `LA/scrollback.txt`, `LA/stderr.txt`)
Written by the provider supervisor on terminal, **before** pane kill, temp cleanup, or any `termination-complete`:
```json
{"schema_version":1,"attempt_id":"…","pid":123,"exit_code":101,"signal":null,"ended_at":"ISO","rust_panic":true,"scrollback_path":"LA/scrollback.txt","stderr_path":"LA/stderr.txt"}
```
- `rust_panic = exit_code === 101`.
- Scrollback: `capture-pane -p -J -S -500` of the worker pane. Worker panes set `remain-on-exit on`, so the capture includes the panic text.
- Provider env gains `RUST_BACKTRACE=1`.

## N6. `team api recover-worker` launch prompt (warm/cold continuity)
New optional field `launch_prompt`:
```json
{"team_name":"…","worker":"worker-1","request_id":"…","launch_prompt":{"mode":"resume","thread_id":"<uuid>","prompt":"…"}}
{"team_name":"…","worker":"worker-1","request_id":"…","launch_prompt":{"mode":"fresh","prompt":"…"}}
```
- `mode:"resume"` (codex only): the replacement provider argv is `[binary, 'resume', ...descriptor.args, thread_id, prompt]`, with cwd = the dead worker's `working_dir` (the existing recovery behaviour keeps the same worker name and worktree). `thread_id` must be a UUID. `prompt` is at most 16000 chars.
- `mode:"fresh"`: `[binary, ...descriptor.args, prompt]`, which is N1 applied to recovery.
- The recovery gate spawns exactly that argv. Profile, sandbox, model and `-c` overrides are identical to the original descriptor.
- New errors: `resume_unsupported_provider` and `invalid_launch_prompt`.
- The result gains `launch_prompt_mode: "resume" | "fresh" | null`.
- The Mac wrapper passes `"$@"` through its helper (`runtime/codex.sh`), so `resume` must survive it. The runtime child verifies that.

## N7. Worker windows
When a split would leave any worker pane under `OMC_WORKER_MIN_PANE_ROWS` (default 24), the worker is placed in a new window of the same session. Ownership and membership checks accept `session:window` provider targets. Timeboxed fallback: a `tiled` layout with at most 4 worker panes per window. The Conductor does not depend on which variant ships.

## C1. Journal and identity (Conductor side)
- Exactly one journal per OMC session, at the path in `OMC_PAIR_JOURNAL`, which the launcher sets to the leader project's `.omc/state/pair-ledger`. `work add` never selects a journal by cwd.
- Each step records `workspace`, `team_state_root`, `team` and `worker`. The Conductor derives team names; the lead never supplies them.
- Attempt record fields: `launch_attempt_id`, `provider_pid`, `process_start_identity`, `thread_id`, `rollout_path`, `exit` (N5 path), `continuity` (`initial|resume|fresh_distilled|fresh_cold`), `admission` (N2 outcome).
- `retire-orphan` is permitted only when the runtime owner process is verified dead by process identity. It closes the attempt with `failure_class:"environment"` and moves the step to `failed`, so it can be rebound in the same journal.
- Acceptance `timeout_seconds` maximum is raised from 900 to 3600. Anything above 3600 is rejected at `work add` with an explicit error, not silently clamped.

## C2. Thread and lead identity
- Worker `thread_id`: the `rollout-*.jsonl` open in the provider pid or its descendants (`/proc/<pid>/fd` on Linux, `lsof -p` on Mac). Fallback: the newest `$CODEX_HOME/sessions/**/rollout-*.jsonl` whose `session_meta.payload.cwd` equals the worker worktree and whose timestamp is at or after `provider-started.json.created_at`. The ID is `session_meta.payload.id`.
- Lead: the launcher starts Claude with `--session-id <uuid>` and passes that ID to the Conductor. Lead relaunch uses `claude --resume <uuid>` with the original model and coordinator arguments.

## Validation commands
- Python: `cd workflow && python3 -m unittest discover -s . -p 'test_*.py'` and `python3 -m unittest discover -s tests` from the repo root.
- Native: build tree from `vendor/omc-source-5.4.0.tar.gz` + `git apply workflow/runtime.patch`. Symlink `node_modules` from the installed candidate (`~/.local/share/omc-pair/candidate.json` → `root`). Run `node node_modules/typescript/bin/tsc --noEmit -p .` and `node node_modules/vitest/vitest.mjs run <VITEST list in build_candidate.py> <new tests>`.
