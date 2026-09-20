# Authentication diagnostic repair — 2026-09-19, Mac installed

The user reported `omc-pair: Shared worker runtime check failed` followed by `ERROR RuntimeError: claude inspection exited 1` in `leapMotionControl`. The installed Claude client returns exit 1 with valid signed-out JSON; the old checker discarded that JSON, and the launcher then hid the checker's diagnostic. An isolated Claude configuration reproduced this behavior. The user's current Max login was already valid when inspected; no claim is made about who restored it or the exact original credential state.

- `runtime/omc-check.py` now handles signed-out status explicitly, identifies the authentication recovery command, rejects unexpected account/routing states, and emits structured failures even when inspection raises. Raw auth output and account identities are not forwarded. `workflow/launcher.py` passes the sanitized failure through to `omc`.
- The standalone installed checker was backed up and atomically replaced after confirming its previous bytes exactly matched the tracked template. Backup: `~/.local/share/omc-fixes/claude-auth-status-1789864359308075000/`. This diagnostic-only update did not activate a worker release. Runtime lock, active candidate manifest, Claude settings and Codex configuration stayed byte-identical; existing sessions were preserved. The installed launcher already reads this source checkout.
- Validation: 61 runtime tests pass; 74 workflow tests pass with 2 Linux-only skips. Installed `omc-check`, `omc-check --json`, and `omc --check` correctly reject an isolated signed-out configuration with the recovery message. Installed authenticated checks pass in `leapMotionControl`; no model request or replacement worker was launched.
- An ordinary interactive Claude process in `leapMotionControl` was observed as the remaining launch-ownership blocker. Leave that session intact; its owner must exit it before starting supervised work there. This repair is local and uncommitted; DigitalOcean was not modified. The older staged Mac worker candidate remains outside this diagnostic repair.

# Current repair — 2026-09-19 (DigitalOcean active; Mac staged)

The user requested fixes for the nested polish-clone trust failure, stuck shutdown, inconsistent command routing, and interactive Codex startup errors. This entry supersedes older active-state claims below. Runtime repair commit `7dc91c8` is pushed to `origin/main`.

- The validated Mac candidate is `~/.local/share/omc-pair/staged-20260919-010955/candidate`; its sibling `candidate.json` is staged, not the active manifest. Theater6 and Noctober OMC sessions still use the prior candidate. The user has been asked whether to stop both sessions for normal guarded activation; do not infer approval from no response.
- Exact canonical repository trust replaces ancestor trust. The staged command path rejects a nested clone before registration/team dispatch or state allocation. User trust settings were not changed.
- Pane and attempt identity are saved before provider dispatch. Shutdown reconciles incomplete pre-repair config using the current initial-launch record and validates termination separately from live-provider lookup. Missing, conflicting or uncertain proof still preserves state. Source is packaged in `workflow/runtime.patch`.
- The reported Theater6 team `omc-pair-b-supervised-step-wor` was successfully shut down using the staged CLI. Its native evidence was backed up before cleanup under `~/.local/share/omc-fixes/polish-cleanup-1789798306176619000/`. All three ledger tables match that backup exactly: deck attempt 1 / failed; reader-map attempt 0 / registered. No replacement worker or application work was launched.
- Managed command routing is installed in marked blocks in `.zshenv` and `.zprofile`; backups are under `~/.local/share/omc-shell-routing/`. `zsh -c` and `zsh -lic` both resolve `~/.local/bin/omc` and `~/.local/bin/codex`. The launcher normalizes inherited PATH without shadowing the worker process helper. Reapply via `python3 runtime/shell_routing.py --install`.
- Mac validation: 55 kit tests; 72 workflow tests pass with 2 Linux-only skips (74 discovered); TypeScript compilation and 220 native tests pass. Staged manifest integrity and actual CLI admission probes pass. This is not a new paid model journey or proof of every launch/bind/recovery scenario.

## DigitalOcean activation

- `ssh digitalocean` reaches `ubuntu-bigtime`; checkout `/root/jan25/omc` was clean and fast-forwarded to repair commit `7dc91c8` before activation. New active candidate: `/root/.local/share/omc-pair/staged-20260919-012247/candidate`. The guarded build found no OMC sessions and activated normally.
- 53 kit tests pass with 2 zsh-only skips; all 74 workflow tests and 220 native tests pass. Installed `omc --check`, candidate integrity, matching source/candidate preflight, nested-clone rejection before state allocation, exact fixture trust, and bash command/login routing all pass. Codex and Claude authentication checks succeed. Codex stays at the host-pinned 0.154.0; no credentials or Mac-specific plugin caches were copied.
- All five pre-existing Blink panes and their working directories are unchanged. No paid model run was launched; this validates installation, authentication, deterministic startup/recovery behavior and admission, not a new complete model-driven task. Compact evidence: `evidence/startup-repair-deployment-20260919.json`.

## Interactive Codex repair on this Mac

- OMC's Codex plugin used a literal `${CLAUDE_PLUGIN_ROOT}` MCP argument, which Codex passed unexpanded. Its `.mcp.json` now names the installed bridge by absolute path. Missing runtime dependencies are linked from `~/.local/share/omc-codex-plugin-deps/5.4.0-node25/`; the dependency manifest/lock remain there. Native SQLite opens successfully, and the MCP initialize/tools-list handshake returns 55 tools.
- The Codex Companion and OMC Codex-plugin SessionEnd declarations now use the already-enforced 3-second synchronous behavior. Twilio Agent Connect's skill now has valid YAML frontmatter. Cache-file backups are under `~/.local/share/omc-fixes/codex-hooks-1789798172554978000/` and `codex-startup-1789798293921708000/`. Plugin updates can replace these local compatibility fixes.
- Chronicle remains enabled. Its informational development notice is acknowledged with `suppress_unstable_features_warning = true`; config backup is `~/.local/share/omc-fixes/codex-config-1789798186539584000.toml`. Existing model, Fast, approval, sandbox and project-trust settings are preserved.
- A fresh ordinary Codex TUI startup and transcript had no startup issues after these repairs (session `01a0b84a-cced-79d3-b8ec-320c003c93cd`). Hooks were explicitly left untrusted during this no-model check; their execution is not certified by it. Both probe TUIs were closed. Interactive high/Fast/YOLO comes from the user's global preferences; it is not the supervised medium/default/sandboxed worker profile.

## Remaining boundary

Mac candidate activation is still waiting on its live OMC sessions and the user's response. Do not overwrite the active candidate, kill Noctober workers, reset journals, resume the polish lap, or unpark LiveUAMap to complete maintenance. The broader launch/register/bind transaction recommended in the older handoff remains future work.

# Resume here — reliability overhaul handoff, 2026-09-19

The user requested a handoff after reviewing the remaining reliability gaps. This is a documentation checkpoint, not completion of those gaps. Do not resume the terminated Theater6 application task or launch workers merely to read this handoff.

## Current deployment and source

- Canonical Mac checkout: `/Users/thomasamosson/jan25/omc`; DigitalOcean: `ssh digitalocean`, `/root/jan25/omc`. The task's older `omc-runtime-kit` working directory can be stale; set the working directory explicitly.
- Branch `main`, origin `Skidudeaa/omc-runtime-kit`. Repair implementation is `171e4e8`; activation record is `2d78e25`. Both hosts were clean and synchronized at `2d78e25` before this handoff edit. Earlier authorization covered committing, pushing and activation on both hosts.
- Both repaired candidates are active; exact paths and evidence are in the next section. No reinstall, re-lock or candidate rebuild is needed for this documentation update.
- Supervised Astra implementation uses medium; lead and justified exceptions use high; explicit independent review uses xhigh. Fast stays disabled and service tier stays default. Keep separate host pins and credentials.
- User terminated the unwanted Theater6 session. Preserve its abandoned work, both incident journals and private snapshots. The already-deleted native evidence cannot be reconstructed. Do not reset attempt history or count the replacement journal as the full history.

## Remaining engineering gaps

1. Launch/bind coordination is still agent-driven. The lead launches asynchronously, discovers the native task, then binds during startup. Startup expects worker status/claim, while claim requires binding. Instructions mitigate this dependency but do not remove it.
2. Step transitions, acceptance and attempt counts are gated; every file edit/tool call is not. Worker pause and private retries still rely on cooperative instruction following. Do not describe the ledger or same-user observer as a malicious-agent security boundary.
3. Claims expire after 15 minutes; heartbeats/checkpoints do not renew them. Interrupted-lead recovery, adoption/replacement and long-delay supervision need a complete live failure-and-recovery proof. Preserved startup evidence and unit coverage are not that proof.
4. Trust preflight catches the observed scratch-clone hang. It is not a complete readiness check for authentication, spend limits, other interactive prompts or provider availability. Do not automatically answer trust dialogs or broaden trust to temporary roots.
5. Baseline preparation and safe integration still require lead judgment. The supported workflow is a clean Git baseline with repository-only reversible changes and fixed mechanical acceptance. Preserve dirty user files and security settings; never silently restore, stash or commit them to satisfy admission.
6. Documentation still contains old active-state headings, paths and A/B experiment terminology. The newest root handoff takes precedence; historical entries are evidence, not current setup instructions.

## Next implementation target (recommended, not implemented)

Build one supervised launch operation that owns preflight, registration, native launch, binding and failed-start cleanup. Replace the lead's manual launch/discover/bind sequence with a durable operation that can resume or reconcile an interrupted invocation without duplicate workers or resetting the logical work's attempt budget.

Ground the design in `workflow/pair_runtime.py`, `workflow/workspace_preflight.py`, `workflow/runtime.patch`, `workflow/launcher.py`, and `workflow/coordinator.txt`. Inspect existing native task/launch evidence before adding another state store. Preserve the authoritative native claim lifecycle and existing ledger rather than inventing approval from a timeout or missing output.

Acceptance for that work should exercise the actual command path with inert providers first: successful launch/binding; rejection before dispatch for untrusted baselines; failure before and after task creation; interruption between launch and binding; safe repeat/reconciliation; proven provider termination with retained state/worktree; and uncertain cleanup producing a recoverable hold. Include two simultaneous invocations so a retry cannot create overlapping owners. Then perform bounded real journeys on Mac and Linux and capture outcomes and costs separately from deterministic tests. Do not silently repeat paid trials or increase effort to diagnose environment failures.

## Evidence limits and maintenance

- Latest repair: 70 Mac workflow tests pass with 2 Linux-only skips; all 72 pass on Linux. Both activation builds passed 214 native tests; installed `omc --check` passed on both hosts.
- Active CLI probes on both hosts rejected untrusted repositories before `.omc` state existed and accepted exact trust only in an isolated fixture config. No model calls were made by those probes.
- The prior successful Linux single-worker journey is recorded in `PORTABILITY.md`. It does not certify the newly repaired failure path. A fresh end-to-end Mac journey, live interrupted-start recovery, multiworker contention and long-running supervision remain unverified. Medium-first workflow savings remain unproven.
- Recheck Git state and actual OMC ownership before maintenance; unrelated Claude sessions and droplet Blink sessions must remain undisturbed. Stage-only builds can run before activation; normal candidate activation requires supervised sessions closed. Shared runtime changes use the guarded installer, not an ad hoc lock acceptance.
- Refresh `checksums.json` for any changed tracked package files, run `python3 kit.py verify` and relevant behavioral tests, review the diff, then publish. Prefer Git fast-forward updates on the droplet; if copying files, preserve receiving ownership with `--no-owner --no-group`.

The sections below retain deployment evidence and historical context. Their older active-state claims are superseded by the latest deployment entry immediately below.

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


## Interactive Bash Max routing follow-up (2026-09-19)

The previous DigitalOcean validation covered command and login shells but missed interactive `.bashrc`, which loads an API key from the user's secrets file. Its existing `claude()` function strips that key, but OMC's direct Claude subprocess bypasses shell functions. The Linux shell-routing installer now adds scoped functions for omc, omc-pair, and omc-check. The parent shell and SDK credentials remain unchanged. The supervised lead command also strips the key after entering tmux, including keys retained by an existing tmux server. Other provider overrides and project settings remain checked normally. Regression coverage exercises repeated sourcing, argument and exit-status preservation, and an inert lead that refuses any inherited API key.
