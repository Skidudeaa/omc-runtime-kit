# omc-pair — supervised Fable/Astra collaboration (experiment B)

Sequential comparison against the installed OMC (A). A is `omc`; B is `omc-pair`.
Never run both on the same work item or at the same time; the launchers refuse overlap.

## What B changes
- Worker protocol (Codex only): consult at material obstacles, correlated `decision`/`decision_ack`,
  two-strike attempt cap with `blocked_record`, named done-artifact per step, respond to `throttle_checkin`.
- Lead prompt (`coordinator.txt`): active supervision, two-strike cap on its own verification,
  done-artifact in every brief, hard interrupt on `throttle_checkin`.
- Runtime: `teamCleanup` archives mailboxes/events/tasks/worker status to `.omc/state/team-archive/`.
- `throttle.py`: external check-in timer inside the B tmux session (unanswered request ~10 min,
  lease within 3 min, quiet worker ~25 min). Forces a re-decision; never kills or edits lifecycle.

## Files
- `launcher.py` — `omc-pair` (B) and `omc --baseline` guard (A). Reattaches to a live B session.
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
cp -R ~/.claude/plugins/cache/omc/oh-my-claudecode/5.4.0 candidate  # minus node_modules; symlink it
git -C candidate apply runtime.patch
cd candidate && node scripts/build-cli.mjs && node scripts/build-runtime-cli.mjs && node node_modules/typescript/bin/tsc
```
Then regenerate `candidate.json` hashes (see launcher `verify_candidate` for the file list).

## Test
```sh
python3 -m unittest discover -s experiments/supervised -p 'test_*.py'
cd ~/.local/share/omc-pair/staged-20260918/candidate && node node_modules/vitest/vitest.mjs run \
  src/team/__tests__/worker-bootstrap.test.ts src/team/__tests__/team-cleanup-archive.test.ts \
  src/team/__tests__/recovery-reservation-claim.test.ts src/team/__tests__/api-interop.dispatch.test.ts \
  src/team/__tests__/mailbox-notification-guard.test.ts src/team/__tests__/task-recovery-checkpoint.test.ts
```

## Status
Experimental. First live run (2026-09-18, team inc37) confirmed the consult/decision loop; the lead,
not the worker, was the runaway risk, which motivated the throttle and two-strike cap. Whether the lead
obeys `throttle_checkin` under real hyper-focus is not yet observed. Not a release; A is unchanged.
