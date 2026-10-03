# Direct implementation is the default

New `omc` sessions use `mcp__omc__build` to launch the configured Codex worker
in an isolated worktree. No dev servers or tests are written or run. No
acceptance registration or required independent review precedes implementation
or integration. The lead builds and integrates alongside workers. Existing
sessions remain on their frozen runtime.

The Conductor and hill documentation below describes explicitly selected
`--workflow managed` and `--workflow hill` modes, not the default.

## Historical workflow reference

# Supervised workflow

This is the default behind `omc`. Historical A/B terminology below refers to the legacy fallback (A) and supervised workflow (B).

## Supervised Fable/Astra collaboration

The supervised workflow is `omc`; `omc-pair` is a legacy alias that execs it. The unsupervised fallback is `omc --legacy`. Independent projects may run concurrently.
Standalone Claude Code and Codex sessions may run alongside OMC in the same repository. Launch locks cover OMC ownership of both the Git common-directory and native team-state identity. A second OMC session sharing either resource is blocked, including linked worktrees.
`omc` without arguments reattaches only to the current project's session. New session names include a project hash and random suffix; recorded ownership survives a lead changing directories. An unclassifiable OMC runtime blocks launch; ordinary agent processes do not require ownership inspection.
Shared runtime upgrades keep the machine-wide maintenance guard. A registered Git worktree of the canonical OMC source may build with `--stage-only` while sessions run; activation still requires merging into canonical source and passing the idle-runtime gate. Existing sessions continue with their loaded instructions; direct absolute CLI invocations bypass the shell launcher.

## What B changes
- `pair_runtime.py` gates B lifecycle commands with a durable SQLite step journal: fixed acceptance, owned scope, native claim identity, revision checks, decisions/acknowledgements, autonomous authority on fresh claims, and explicit optional attempt budgets. Older records keep their original limits. See [STEP_PROTOCOL.md](STEP_PROTOCOL.md).
- Acceptance runs independently of the worker and binds completion to unchanged check files and source contents. Checkpoints survive team cleanup; uncertain native transitions use readback reconciliation.
- The supervisor distinguishes awaiting lead, awaiting acknowledgement, explicit hold, uncertain transition, expiring claim and unknown progress. It also surfaces repeated evidence, unchanged failed checks and repeated lead directions with the objective and recent ledger events. These nonblocking notices request judgment; they do not fail work or consume attempts. Reported live child commands have a deadline; silence alone is not diagnosed as a stalled model.
- Worker protocol (Codex only): consult at material obstacles, correlated `decision`/`decision_ack`,
  recorded attempt budgets, named done-artifact per step, respond to `throttle_checkin`.
- Lead prompt (`coordinator.txt`): active supervision and evidence-driven revision,
  an observable finish in every brief and nonblocking direction observations.
- Runtime: `teamCleanup` archives mailboxes/events/tasks/worker status to `.omc/state/team-archive/`.
- `throttle.py`: external check-in timer inside the B tmux session (unanswered request ~10 min,
  lease within 3 min, quiet worker ~25 min). Surfaces pending lifecycle obligations and advisory direction evidence; never kills or edits lifecycle.

The shared [execution charter](OPERATING_CHARTER.md) is injected into the installed lead instructions, frozen coordinator and worker overlay. Acceptance defects after execution authority can use a completed independent review and an acceptance-only baseline amendment; see [the correction protocol](STEP_PROTOCOL.md#correcting-a-contradictory-acceptance-test).

## Dependency
Uses the shared runtime in the parent directory (`../runtime/release_manager.py`). No second checkout is required. `OMC_KIT` remains an advanced override.
Both variants use the shared Codex worker wrapper. Legacy defaults to `omc-worker/medium`; supervised implementation defaults to `omc-pair/medium`. Select `--worker-policy high-first` for `omc-routine/high`, or `deep-first` for `omc-deep/xhigh`. Independent review uses `omc-review/xhigh`; high and xhigh implementation need no exception reason. `--worker-model astra|sol` selects builders; `--review-model astra|sol` independently selects critic and reviewer roles. Omitted review selection follows the builder. Startup verifies every managed profile. Workers receive no automatic skills catalog or plugin MCPs; include a relevant skill path only when needed. `omc --check` verifies candidate integrity and shared runtime isolation without inference. Existing sessions retain the context loaded at startup.

## Files
- `typesafe_direction.py` — optional background TypeSafe observations; see [configuration and evidence limits](TYPESAFE.md). It adds no lifecycle gate or acknowledgement requirement.
- `launcher.py` — supervised `omc` and explicit `omc --legacy` fallback. Reattaches to a live B session.
- `build_candidate.py` — rebuilds B from the installed plugin, the kit's reviewed source archive, and `runtime.patch` and pins hashes.
- `coordinator.txt` — lead system prompt appended at B launch.
- `throttle.py`, `test_throttle.py` — watchdog and its decision-logic tests.
- `test_launcher.py` — guard/manifest tests.
- `runtime.patch` — full source diff of the B runtime against plugin 5.4.0.
- `evals.json` — comparison protocol and observation checklist.

## Where B lives at runtime (not in git)
- `~/.local/share/omc-pair/staged-<timestamp>/{baseline,candidate}` — captured baseline and rebuilt candidate; the manifest selects the active candidate.
- `~/.local/share/omc-pair/candidate.json` — sha256 pins; `omc --check` verifies.
- `~/.local/share/omc-pair/throttle/<session>.jsonl` — throttle log per B session.
- `~/.local/bin/omc` — supervised entry point; `~/.local/bin/omc-pair` is a two-line legacy alias that execs it. `omc --legacy` explicitly selects the old mode.

## Rebuild the candidate
```sh
python3 build_candidate.py            # refuses while a B session is live
```
Copies the installed plugin (node_modules symlinked), restores the kit checksum-verified source archive, applies `runtime.patch`, builds the bridge
bundles and `dist/`, runs the targeted vitest suites, and atomically publishes `~/.local/share/omc-pair/candidate.json`. Each candidate freezes its coordinator, protocol, gate and throttle, binds runtime commands to its own directory, and embeds that same policy in its team/autopilot instructions. Existing sessions retain their frozen snapshot. Each candidate also freezes the kit source into `kit/`; `~/.local/bin/omc` runs that launcher, so checkout edits take effect only after a rebuild.

## Test
```sh
python3 -m unittest discover -s . -p 'test_*.py'
cd "$(python3 -c 'import json,pathlib; print(json.loads((pathlib.Path.home()/".local/share/omc-pair/candidate.json").read_text())["root"])')"
node node_modules/vitest/vitest.mjs run \
  src/team/__tests__/pair-startup.test.ts src/team/__tests__/tmux-session.test.ts \
  src/team/__tests__/worker-bootstrap.test.ts src/team/__tests__/team-cleanup-archive.test.ts \
  src/team/__tests__/recovery-reservation-claim.test.ts src/team/__tests__/api-interop.dispatch.test.ts \
  src/team/__tests__/mailbox-notification-guard.test.ts src/team/__tests__/task-recovery-checkpoint.test.ts
```

## Build provenance
The installed plugin's TypeScript source can lag its patched compiled runtime. Recompiling that source restored a stale-banner readiness bug during live testing. The builder now takes source from the kit's reviewed archive and pins that archive in the candidate manifest. A regression test exercises retained loading output followed by a ready Codex prompt, and rejects a genuinely loading latest prompt.

## Effort trial
`effort_eval.py prepare` creates fresh committed fixtures and narrowly trusts only those generated repositories. Use `launch <arm-folder>` then `collect <arm-folder>` in the order recorded by `order.json`. Raw model logs, native state, checkpoints and usage stay under `~/.local/share/omc-pair/evaluations/`, outside this repo. Read [LIVE_EVALUATION.md](LIVE_EVALUATION.md) for actual outcomes and limits.
`coordinator.txt` defines eligibility, failure classification and claim-safe replacement. Changing a profile does not change an existing worker. Close the failed attempt, retain its checkpoint and cumulative attempt number, and confirm shutdown before replacement. `evals.json` requires fresh matched fixtures, actual worker-argv effort, total workflow usage/time, and independent post-acceptance checks; a profile launch is not evidence of better workflow outcomes.

## Validation history
Supervised work is the installed default; `omc-pair` is a legacy alias for `omc`. Reliability and comparative efficiency remain under evaluation. First live run (2026-09-18, team inc37) confirmed the consult/decision loop; the lead,
not the worker, was the runaway risk, which motivated the throttle and two-strike cap. Whether the lead
obeys `throttle_checkin` under real hyper-focus is not yet observed. The root HANDOFF contains current deployment state and supersedes historical A/B setup instructions.

## Host portability

Node and Claude are resolved from the configured host PATH. The builder pins the installed `omc` launcher's interpreter into the frozen gate wrapper, falling back to its own; the supervisor uses the launch interpreter. Linux process ownership uses `/proc`; a session-owned read-only observer carries identity queries across worker PID namespaces through the existing journal write grant. Mac uses `lsof` and its existing sandbox process helper. Root Linux leads use `acceptEdits`, preserving the prior root-compatible policy. The fallback never resolves `omc` through PATH, preventing recursion into the supervised launcher. See [validation](../PORTABILITY.md).
