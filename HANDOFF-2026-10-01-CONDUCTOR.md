# Conductor rework — October 1, 2026

Response to the September 30 somaNotes incident (`.state/somanotes-run-audit-20260930/REPORT.md`, private). Plan `f6db47f9-041c-4f54-8065-04018fc9b1c0`; contract `workflow/CONDUCTOR_INTERFACE.md`.

## Root causes found in raw evidence
- **Startup kills were an injection race.** The killed workers' first prompt was the lead's mailbox nudge (13–22 s after launch). The worker went busy, the startup inbox never saw an idle prompt, and `readiness_timeout` led to SIGKILL of a working worker.
- **Exit 101 is a Rust panic.** Both panics came about 2 s after `task_complete`. The text was lost because the pane and the provider temp dir were deleted.
- **Fixed 15-minute leases.** Leases never renewed, and workers were told to stop working and release.
- **Recovery needed the process the lead had shut down.** With the runtime owner gone, the journal refused `fail`/`bind`, and the lead opened a second journal.
- **The lead was the lifecycle state machine.** It ran 179 Bash calls and used hand-written launch/bind/poll scripts.

## What changed
**Native runtime (`workflow/runtime.patch`)**
- Codex receives its startup prompt as argv, so nothing is typed into the pane at startup.
- Admission is decided from durable evidence (`admission.json`), and a live provider is never killed for a readiness or busy result.
- Mailbox nudges are held until admission, then flushed.
- New `renew-task-claim` op.
- `recover-worker` accepts `launch_prompt` (`resume` = `codex resume <thread>`, or `fresh`), with the native trigger first.
- Exit evidence (`exit.json` plus scrollback) is written before cleanup, with `RUST_BACKTRACE=1`.
- Worker windows replace slivers.
- `OMC_PAIR_JOURNAL` is propagated on initial and recovery launches.

**Conductor (`workflow/conductor.py`)**
- A per-session daemon in the `conductor` window. It owns launch, admission, binding, renewal, death detection, recovery, completion and team shutdown.
- Notices are typed into the lead pane, with the mailbox as the durable copy.

**Lead surface:** `R work add|status|decide|amend|cancel`. `coordinator.txt` and `STEP_PROTOCOL.md` were rewritten around those verbs.

**Continuity**
- The Conductor captures each worker's thread via the open rollout file.
- Every death gets a Conductor-authored recovery checkpoint, then a warm `resume` on the same thread and worktree.
- A poison-pill guard falls back to a fresh start carrying a distilled tail of the dead thread.
- If the lead pane dies while work is live, the lead is relaunched with `claude --resume <session-id>`.

**Budgets:** crash recoveries and startup relaunches are exempt from default allowances and `attempt_limit`. More than 3 crashes in 30 minutes blocks the item for the lead.

**Acceptance preflight at `work add`:** rejects collection/import errors, missing files, timeouts over 3600 s and already-passing checks, and returns the red output.

## Deployment state
- **DigitalOcean: active.** Candidate `/root/.local/share/omc-runtime-kit/runtimes/20260930-214651-3d887972`, source `e23afa8`, kit transaction `c72e183b08364ceca18b09e4168f056e`. `omc --check` passes with no blockers. Files were transferred one by one onto the dirty checkout after confirming each matched the last reviewed version (`8eaa8f9`). Droplet-local docs and redline were left untouched.
- **Mac: staged, not active.** Two live OMC sessions (Noctober24_UNBLOCKED, keychron-k17-max-firmware) block activation. When they're closed, run from `/Users/thomasamosson/jan25/omc`:
  ```sh
  python3 kit.py install --project /Users/thomasamosson/jan25/omc
  python3 workflow/build_candidate.py
  ```

## Proof
**Tests**
- Python: 282 workflow tests (Mac) / 280 (droplet, before the last two additions) and 115 kit tests.
- Native: tsc, plus 18/18 vitest files on both hosts.
- One cursor-provider fake-timer harness is skipped on Linux. Its provider probe does real I/O there; Codex admission is covered and proven live.

**Live P1/P1b (droplet, real Opus lead plus Astra worker, fixture `/root/jan25/omc-conductor-proof-p1`)**
- `work add` preflight was red for the right reason.
- The worker was admitted via the ready marker, with no kill.
- The worker wrote edits and requested `step_ready`.
- `kill -9` of the codex process: death detected in under 1 s, checkpoint #2 published, `recover-worker` in `resume` mode.
- The replacement ran `codex resume`, with the same session ID and the same rollout file. Its prompt had the trigger first and then the facts. It reported its prior work and did not restart from the brief. The claim was re-adopted and the edits stayed intact.
- `tmux kill-pane` on the lead: the Conductor relaunched it with `claude --resume`, using the same session and model and keeping the full conversation. It decided finish.
- The worker acked, the item completed, and the team shut down automatically.

**Defects found by the live proof and fixed:** mailbox-only lead notices (`da12849`), and a test that was nondeterministic on slower hosts.

## Not yet proven
- P2: 4 concurrent workers, a deliberate startup mailbox race, a claim held over 20 minutes (renewal), and a live amendment.
- The poison-pill second kill, live.
- P3: the somaNotes intent-cache run through deploy.
- Mac live run.
- Worker windows rendered under real concurrency.
- The Codex panic cause. The next panic now leaves `exit.json` plus scrollback with a backtrace.
