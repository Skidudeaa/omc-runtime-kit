# Notify on changed work, not elapsed time

## Incident

On DigitalOcean, `adm-desk-2026-09-27` remained held at revision 14 after
its team stopped. The ordinary monitor sent fresh `held` and `claim_expired`
messages every five minutes. Each native mailbox delivery woke the Claude lead.
No worker was running and no budget review was pending. Jev did not cause this.

## Change

- Stopped teams emit no routine hold, lease, mailbox, quiet-worker or budget notices.
  An uncertain native transition still produces a recovery notice after two minutes.
- Held steps do not produce lease alarms. The explicit hold is the relevant state.
- Every successful ordinary notice is deduplicated by issue, recipient and team.
  Budget notices retain their existing session-wide leader deduplication.
- Successful delivery history is recovered from the existing JSONL log at restart,
  including old lease records. The log is operational state and must be retained.
- A changed step revision, lease warning becoming expiry, renewed lease, new request,
  or a new quiet period can produce a new notice. Failed delivery retries retain
  the five-minute backoff. There is no repeat timer for successful delivery.

No ledger state, claims, acceptance rules, budget limits or worker permissions change.
Delivery deduplication does not acknowledge, complete or resolve the underlying work.

## Validation and activation

`python3 -m unittest discover -s workflow -p test_throttle.py` exercises stopped-team
suppression, pending-transition preservation, durable deduplication, delivery retry,
lease warning/expiry and budget scope. The real droplet ledger replay produces zero
routine findings and zero replayed hold notices, with unchanged SQLite bytes.

Build immutable candidates on each host with:

```sh
python3 workflow/build_candidate.py --stage-only
```

Use `--activate-staged` with that host's resulting candidate manifest only after the
existing maintenance gate permits it. Do not patch frozen active runtimes or move
live workers between candidates. Existing sessions retain their original monitor.

The noisy droplet throttle was already absent when this fix began; its final recorded
notifications were at 2026-09-28 04:22:54 UTC. Its lead and Jev companion remain open.
This is immediate containment, not proof that the new monitor is active.

## Completed proof

- Mac workflow suite: 231 tests, 5 skips, no failures.
- Focused monitor suite: 26 tests passed on both hosts.
- TypeScript compilation and 362 native runtime tests passed on both hosts.
- Mac manifest: `/Users/thomasamosson/.local/share/omc-runtime-kit/runtimes/20260927-232956-d2d3ebe4/candidate.json`.
- DigitalOcean manifest: `/root/.local/share/omc-runtime-kit/runtimes/20260927-233204-48089080/candidate.json`.
- Both candidates remain staged. Per-host `~/.config/claude-omc/omc-notification-fix.json`
  records the manifest and keeps it referenced for retention.
