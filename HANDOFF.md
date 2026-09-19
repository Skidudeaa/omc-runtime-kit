# Startup admission/recovery repair — active on Mac and DigitalOcean, 2026-09-19

- Incident and repair details: [STARTUP_RECOVERY.md](STARTUP_RECOVERY.md). The previous trusted-fixture evaluation missed a fresh scratch clone's interactive trust prompt; startup rollback then erased evidence needed to retire its bound step.
- Added read-only `step preflight`, checks before register/team launch, conservative canonical trust resolution, retained supervised startup state/worktrees, and explicit instructions against resetting a stuck journal or accepting broad temporary-directory trust.
- Mac validation: 70 workflow tests pass, 2 Linux-only skips; Linux: all 72 pass. Native candidate: 214 tests across 10 files pass on each host, including legacy rollback and supervised clean-worktree preservation. A real no-model CLI probe rejects untrusted temporary baselines before OMC state or workers exist; exact fixture trust passes.
- Active Mac candidate: `/Users/thomasamosson/.local/share/omc-pair/staged-20260919-001222/candidate`. Active Linux candidate: `/root/.local/share/omc-pair/staged-20260919-001224/candidate`. Both were rebuilt from published repair `171e4e8` through normal guarded activation; 214 native tests passed again on each host.
- The user terminated the unwanted Theater6 session. Before activation, Mac tmux reported no server running, including no leftover throttle pane. No session was killed by this activation. Installed `omc --check` passed on both hosts, verifying candidate integrity and shared worker profiles; medium effort and Fast disabled remain in force.
- The active lead independently renamed its stuck journal and launched a replacement. Preserve both `pair-ledger` and `pair-ledger.stuck-attempt1-20260919T0503Z` under `/private/tmp/theater6-omc-baseline/.omc/state/`. The original failed launch must count; the replacement's local attempt counter alone is incomplete. Private incident snapshots and the admission probe are under `~/.local/share/omc-pair/incidents/20260919-000431-theater6-startup/`.
- No-model CLI probes against both active candidates rejected untrusted scratch baselines at `step preflight` and raw `team` launch before creating `.omc` state. Exact trust in an isolated fixture config passed. No user trust settings, application source, or old ledgers were modified. The old attempt's deleted native proof cannot be reconstructed honestly by this patch.
- New launches use the repaired frozen coordinator. No shared runtime re-lock or reinstall was needed. The next paid end-to-end Mac workflow and interrupted-start recovery remain validation work; the deterministic checks do not establish flawless operation.

## Previous portable deployment (shared installation remains active; candidate paths superseded above)

# Portable supervised OMC — active Mac and DigitalOcean installations, 2026-09-18

- Source: `/Users/thomasamosson/jan25/omc` on Mac; `/root/jan25/omc` on DigitalOcean. Same source, separate host pins and credentials.
- `omc` starts/reattaches supervised work on both hosts; `omc-pair` remains an alias. `omc --legacy` preserves the reviewed fallback. Linux root leads use `acceptEdits`; Mac permission behavior is unchanged.
- Mac activation: `ece97fc267b54dbeb5ae1ad0d0222ac7`, plan digest `8575cec777b1142b91181a5d78692ec1a671acb21f7a0bf743ccc7e9bc54271b`.
- Linux activation after verified rollback/reactivation: `f664f08cf0834b0cb8a3e66d4ea08270`, plan digest `333716e41e675fa767b44241c7a487c62e8a82bb01a82fde539671aa347374db`.
- Transaction folders remain under each host's `~/.local/share/omc-runtime-kit/transactions/`. Workflow candidates are rebuilt and integrity-pinned separately under `~/.local/share/omc-pair/`.
- Validation and live trial limitations: [PORTABILITY.md](PORTABILITY.md). Shared runtime: 53 tests on each host. Workflow: 61 Mac tests plus 2 Linux-only skips; all 63 pass on Linux. Native candidate: 131 tests on each host.
- Linux PID namespaces require the session-owned read-only observer; invoke the supervised launcher rather than manually constructing a worker environment. No additional sandbox write roots or network access are granted.
- Worker efforts remain medium for supervised implementation, high for the lead/justified exceptions, and xhigh for explicit independent review. Fast mode stays disabled with default service tier.

## Re-entry and publication

- Implementation is committed and pushed as `7abe79b` on `main` in `Skidudeaa/omc-runtime-kit`. Both active source checkouts were verified clean at that commit before this documentation handoff. No implementation edits remain pending.
- Active Mac candidate: `/Users/thomasamosson/.local/share/omc-pair/staged-20260918-230925/candidate`.
- Active Linux candidate: `/root/.local/share/omc-pair/staged-20260918-231239/candidate`. The gate uses `/usr/bin/python3.12`, independent of project virtualenv symlinks.
- Linux live proof: `/root/.local/share/omc-pair/evaluations/linux-port-verified-20260918-230738/events-omc-pair/`. One medium worker completed on its first attempt; fixed acceptance and withheld reconstruction tests passed. Native terminal evidence confirmed cleanup and child reaping; the worker, supervisor, evaluation session and observer record were gone. The uncommitted solution/worktree remains intentionally preserved. Five unrelated Blink sessions remained.
- The two earlier failed diagnostic fixtures are retained as documented in [PORTABILITY.md](PORTABILITY.md). They are not successful workflow evidence or performance measurements. No new paid Mac trial was run.
- From the intended project, run `omc --check`, then `omc`. Use `omc --status` to inspect readiness/ownership without launching. No reinstall, lock acceptance or candidate rebuild is needed to resume ordinary use.
- For maintenance, first inspect the actual checkout and live OMC sessions. Preserve unrelated changes and security settings. Rebuild only after workflow changes and with supervised sessions closed; shared runtime changes use the guarded transactional installer. Do not overwrite a running candidate or silently accept version drift.
- For future Mac-to-Linux source copies, preserve the receiving user's ownership (`rsync --no-owner --no-group`); prefer normal Git updates for this now-published checkout. Do not add a broad Git `safe.directory` exemption to hide cross-host ownership errors.
- Remaining evaluation: multiworker contention, longer runs, interrupted-lead/recovery scenarios, and a new live Mac workflow. These are follow-up validation opportunities, not claims established by the single Linux fixture. Medium-first efficiency remains unproven; automatic comparison runs remain disabled.

## Historical consolidation handoff (superseded above)

# Consolidated OMC — active Mac installation, 2026-09-18

- One source checkout: `/Users/thomasamosson/jan25/omc`. Shared runtime at root; supervised source under `workflow/`.
- `omc` starts/reattaches supervised pair work. `omc --legacy` is explicit fallback; `omc-pair` remains an alias. Fresh shells use the new function; existing shells should reload `~/.zshrc` or invoke `~/.local/bin/omc` directly.
- Active transaction: `/Users/thomasamosson/.local/share/omc-runtime-kit/transactions/d585190d9cc8457a9b1b4db7b453e7eb`; plan digest `a1b40cc683c989019e8b790060676dd8533ef3ace17fa74ed30acf1139f56f85`. Both entry commands are included in transactional activation.
- 53 shared-runtime and 55 workflow tests pass, including the real isolated tmux smoke test with inert agents. Installed `omc --check`, `omc-check`, default/legacy version routing and fresh-login-shell resolution passed.
- Frozen worker candidate and paid-trial evidence are unchanged; only its source-archive reference moved after digest verification. No model calls or new behavioral certification were made for this migration.
- Git history, original index and dirty files preserved; pair history retained at `refs/history/omc-pair/heads/main`. Linked runtime worktree repaired. See MIGRATION.md for backups, publication and reversal. The consolidated publication includes the original pair ancestry.
- Local default promotion does not update the separate DigitalOcean installation. Cache and rollback directory names remain stable intentionally.
- Worker efforts are unchanged: supervised medium, lead high, legacy high, opt-in independent review xhigh. Fast mode disabled for every worker.

The entries below predate consolidation; use the active path and transaction above.

# Handoff — Linux port and Mac activation, 2026-09-18

## Active Mac overhaul — 2026-09-18
- Activated transaction `~/.local/share/omc-runtime-kit/transactions/f06bba953aa6457292661f60628c9383`, plan digest `20557d4f0b957f4508fd6c667e89647a0b510861056d8f4956788e2e5af03957`. Older Mac transactions below are historical.
- Mac OMC uses a separate SHA256-addressed copy of Codex `0.155.0-alpha.9.2` **and its matching codex-code-mode-host**. Both hashes and executable startup are checked; app updates cannot replace either. The missing companion was found by a real native worker that could answer but could not run tools. Interactive Codex still uses the app bundle.
- All Astra OMC profiles now pin `service_tier="default"` and `features.fast_mode=false`; the checker probes effective Codex features and launch overrides cannot enable Fast mode. Reasoning efforts are unchanged.
- A remains `omc-worker/high`; B explicitly selects `omc-pair/medium`; `omc-routine/high` supports exceptions/control and `omc-review/xhigh` remains separate review. The checker exercises every profile and verifies no automatic skills catalog or enabled MCP servers.
- Workers receive only their native team state and, when present, canonical sibling pair-ledger as extra writable roots. Both platforms suppress inherited raw/inline TUI preferences. The B builder restores the reviewed kit source archive before recompiling, preserving native startup fixes absent from installed plugin source.
- Ordinary Claude/Codex sessions no longer inherit unconditional OMC-only delegation. The scoped instructions preserve user dirty files; an installed Claude PreToolUse hook rejects accidental orchestration, with explicit user-invocation grants scoped to session and directory. Codex has the same written entry policy; its normal sessions do not have the Claude hook. Automatic studies are off.
- Mac process inspection uses a bounded ancestor chain inside the worker sandbox to locate actual Codex argv under its native supervisor. A no-model Codex sandbox probe passed.
- Maintenance excludes unrelated standalone Claude processes. OMC panes/runtime processes, registered workers, unresolved starts, and inspection failures still block activation.
- Kit: 53 tests pass. Companion workflow tests: 52 pass. Live B evaluation findings and candidate test counts are maintained in `../omc-pair/LIVE_EVALUATION.md` and its HANDOFF.md. No workflow-savings claim follows from runtime verification.
- Rollback (requires no active OMC work): `PATH="$HOME/.local/bin:$PATH" python3 kit.py rollback --transaction "$HOME/.local/share/omc-runtime-kit/transactions/f06bba953aa6457292661f60628c9383"`. The cached worker bundle is retained for reproducibility; rollback restores the previous wrapper/checker/configuration.

## Linux v1.1.0
- Installed on `digitalocean` at `/root/jan25/omc-runtime-kit`; source changes remain uncommitted locally.
- Existing Linux pins: OMC 5.4.0, Codex 0.154.0, tmux 3.4; provider credentials remain on the droplet.
- `omc-check` passes. From a target Git checkout, run `omc-check && omc`.
- 41 tests pass on Mac and Linux. Fable answered; an Astra native worktree task claimed, committed `846cf0b390a974f91d9ea51d7bf3ea1674566a76`, and completed. Output and leader integration were independently checked.
- Fixed stale loading-banner detection and carried the droplet's ignored-stdin Git probe fix into every packaged runtime copy and source. Workers suppress upgrade prompts and isolate Linux terminal preferences.
- Native wake notifications still report `mailbox_membership_unresolvable`; durable task status works.
- Native shutdown removed the worker pane but reported `worker_pane_liveness_unknown`. Test session closed; maintenance blockers cleared. Final Linux fix transaction rollback/reactivation passed; unattended cleanup remains uncertified.
- Droplet transaction/proof details: `.codex/workstream/install.json` and `linux-proof.json`. Private backups remain under `/root/.local/share/omc-runtime-kit/transactions/`.
- The pre-port baseline had a drifted CLI bundle and stale Claude version pin; full rollback to that original baseline is not certified healthy.

## Historical Mac activation handoff (superseded above)

## State
- v1.0.2 source is prepared; no v1.0.2 tag or installed-release claim.
- Worker-only profiles disable plugin loading, automatic skill instructions, bundled skills, skill search, and skill MCP installation. Desktop preferences are unchanged.
- The revised checker probes Codex's effective prompt and MCP inventory instead of trusting argv alone.
- `runtime_blockers(..., team_roots=...)` supports scoped launcher checks; omitted scope retains global maintenance exclusion.
- The companion `omc-pair` launcher uses this checkout directly. Its project-concurrency changes are active for new invocations.
- Worker wrapper/profile/checker activation remains pending. Existing workers still have their original context.

## Verified
- 38 kit tests; 29 companion tests, including two sessions on a private tmux server with inert agents and mixed A/B admission.
- Staged no-model probes: zero automatic skill catalogs and zero enabled MCP servers; repository instructions retained.
- 19 worker-profile regression tests; ordinary Codex argument/PATH passthrough preserved.
- `python3 kit.py verify` passes. A complete model-driven task under the revised profile is not yet verified.

## Next activation
The private six-file transaction and backups are outside Git at `~/.local/share/omc-fixes/worker-isolation-20260918`.
It replaces the worker wrapper, checker, three profiles, and reviewed runtime lock; installed OMC binaries and the B candidate are unchanged.
After active OMC sessions and unresolved starts have finished, inspect before activating:
```sh
stage="$HOME/.local/share/omc-fixes/worker-isolation-20260918"
python3 runtime/release_manager.py check --release-dir "$stage"
python3 runtime/release_manager.py activate --release-dir "$stage" --plan-digest 09e76a5ac016e24cf53721508821f266a009eaf974ea079c9b557b35b5081127
omc-check
omc-pair --check
```
Do not stop other teams, bypass the maintenance gate, or re-accept unrelated lock drift. Review fresh worker startup and a full task before tagging v1.0.2. Rollback uses the same transaction and digest with `rollback` in place of `activate`.
The broad kit install also restores coordinator/settings content; use the targeted transaction for this startup fix. Codex version pins and unresolved supervision/notification observations remain as documented in the companion handoff.
