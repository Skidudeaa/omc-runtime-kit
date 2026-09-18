# omc-pair — supervised Fable/Astra collaboration (experiment B)

A is `omc`; B is `omc-pair`. Independent projects may run concurrently.
Launch locks cover both Git common-directory and native OMC team-state identity. Sessions sharing either resource are blocked, including linked worktrees; same-repository concurrency requires further explicit isolation.
`omc-pair` without arguments reattaches only to the current project's session. New session names include a project hash and random suffix; recorded ownership survives a lead changing directories. Unclassifiable live runtimes block launch.
Shared runtime upgrades keep the machine-wide maintenance guard. Existing sessions continue with their loaded instructions; direct absolute CLI invocations bypass the shell launcher.

## What B changes
- Worker protocol (Codex only): consult at material obstacles, correlated `decision`/`decision_ack`,
  two-strike attempt cap with `blocked_record`, named done-artifact per step, respond to `throttle_checkin`.
- Lead prompt (`coordinator.txt`): active supervision, two-strike cap on its own verification,
  done-artifact in every brief, hard interrupt on `throttle_checkin`.
- Runtime: `teamCleanup` archives mailboxes/events/tasks/worker status to `.omc/state/team-archive/`.
- `throttle.py`: external check-in timer inside the B tmux session (unanswered request ~10 min,
  lease within 3 min, quiet worker ~25 min). Forces a re-decision; never kills or edits lifecycle.

## Dependency
Requires the OMC runtime kit (`~/jan25/omc-runtime-kit`) for runtime inspection (`runtime/release_manager.py`).
Override the location with `OMC_KIT`, e.g. `OMC_KIT=$HOME/src/omc-runtime-kit omc-pair`.
Both variants use the shared Codex worker wrapper. Workers receive no automatic skills catalog or plugin MCPs; include a specific skill path in a brief when required. `omc-pair --check` verifies candidate hashes and the shared runtime's effective prompt/MCP isolation. Existing sessions retain the context loaded at startup.

## Files
- `launcher.py` — `omc-pair` (B) and `omc --baseline` guard (A). Reattaches to a live B session.
- `build_candidate.py` — rebuilds the B runtime from the installed plugin + `runtime.patch` and pins hashes.
- `coordinator.txt` — lead system prompt appended at B launch.
- `throttle.py`, `test_throttle.py` — watchdog and its decision-logic tests.
- `test_launcher.py` — guard/manifest tests.
- `runtime.patch` — full source diff of the B runtime against plugin 5.4.0.
- `evals.json` — comparison protocol and observation checklist.

## Where B lives at runtime (not in git)
- `~/.local/share/omc-pair/staged-20260918/{baseline,candidate}` — plugin copies; candidate = baseline + `runtime.patch`, rebuilt.
- `~/.local/share/omc-pair/candidate.json` — sha256 pins; `omc-pair --check` verifies.
- `~/.local/share/omc-pair/throttle/<session>.jsonl` — throttle log per B session.
- `~/.local/bin/omc-pair` — entry point; `~/.zshrc` defines `omc` → `omc-pair --baseline`.

## Rebuild the candidate
```sh
python3 build_candidate.py            # refuses while a B session is live
```
Copies the installed plugin (node_modules symlinked), applies `runtime.patch`, builds the bridge
bundles and `dist/`, runs the targeted vitest suites, and writes `~/.local/share/omc-pair/candidate.json`.

## Test
```sh
python3 -m unittest discover -s . -p 'test_*.py'
cd ~/.local/share/omc-pair/staged-20260918/candidate && node node_modules/vitest/vitest.mjs run \
  src/team/__tests__/worker-bootstrap.test.ts src/team/__tests__/team-cleanup-archive.test.ts \
  src/team/__tests__/recovery-reservation-claim.test.ts src/team/__tests__/api-interop.dispatch.test.ts \
  src/team/__tests__/mailbox-notification-guard.test.ts src/team/__tests__/task-recovery-checkpoint.test.ts
```

## Status
Experimental. First live run (2026-09-18, team inc37) confirmed the consult/decision loop; the lead,
not the worker, was the runaway risk, which motivated the throttle and two-strike cap. Whether the lead
obeys `throttle_checkin` under real hyper-focus is not yet observed. Not a release; A is unchanged.
