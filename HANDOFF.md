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
