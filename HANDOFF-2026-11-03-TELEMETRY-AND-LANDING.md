# Telemetry-driven repairs, wrap-up turn and provider retry: November 2–3, 2026

Status at handoff (2026-11-03): **active on Mac and DigitalOcean**. Both checkouts are at
`3b26559` on `main`, matching GitHub. New sessions run the candidates below; existing sessions
keep their frozen runtime.

| Host | Source | Active candidate | Notes |
|---|---|---|---|
| Mac | `~/jan25/omc` | `20261102-232626-629bb82b` | Jev LaunchAgent runs candidate `20261102-201420-95370a05` (`typesafe_service.py` unchanged since) |
| DigitalOcean | **`/root/omc`** (moved out of the music server 2026-11-03) | `20261102-233842-1a6af4b4` | `layout.json` `canonical_source` = `/root/omc`; no Jev service installed |

## What changed and why (evidence first)

Source: 46 Mac and 25 droplet build jobs (`~/.local/share/omc-build/jobs/*`), 78 attempts.

1. **Token allowance charges fresh tokens** (`koth_runner._usage` / `charged` / `charged_tokens`).
   `tokens` = processed minus cache re-reads; the raw total is kept as `processed_tokens`. 21 of 78
   attempts ended at `token_limit` with only 3–12% of the cap in fresh work; 95% of input was cache
   reads. Codex reports usage only at `turn.completed`, so most of those "kills" labeled finished
   turns as failed. Replays of all 21 now charge under their caps. The same rule covers Codex,
   Claude, Antigravity, the build budget and the hill. Old receipts are charged the same way.
2. **Recovered `Reconnecting... n/5` events are not failures**, and a runner stop reason outranks
   an earlier provider error (`provider_error` keeps the original). 3 Mac attempts that exited 0
   with full results had been recorded as "Provider reported a failure".
3. **Worker isolation:** `features.memories=false`, `features.apps=false`. Global memories had
   injected other projects' sessions into workers. Plugin hooks stay ON on purpose: OMC's worker
   policy hooks run through them.
4. **`capture_source` excludes `.omc/` and `.abide/`.** In repositories that don't ignore them,
   hook state changed every observation's source tree and would have been delivered by
   `integrate`. 27/46 Mac worker trees contained `.omc/`.
5. **Jev runaway root cause** (2026-10-03, ~15k observers over 42 h, one every 10 s):
   - native team `remain-on-exit` worker panes kept a lead-less tmux session alive after the
     conductor was SIGTERMed;
   - its bare `sys.exit` skipped `kill_session`;
   - `typesafe_service.tick()` attached observers without `throttle.lead_alive()`;
   - each observer exited in 75 ms.

   Fix: predicate parity, exponential backoff (60 s doubling, capped at 1 h), and a SIGTERMed
   conductor kills an orphaned session.
6. **Wrap-up turn** (`3b26559`). At 90% of a job's time, the runner stops the worker and resumes
   the same Codex conversation once via `codex exec resume <thread_id>`. The job still ends
   `wall_clock_limit`, now with `landed: true` and a summary of what is done, unfinished and
   unverified.
   - Scope: Codex build/hill jobs ≥ 600 s; the reserve is 10% (120–600 s).
   - Live proof: a real worker interrupted mid-`sleep 240` returned an honest summary at 98 s of
     170 s, with writers stopped.
7. **One provider retry.** On capacity, 5xx or dropped-stream errors, or a run that died before
   any model work, the runner waits 30 s and resumes the same thread once (a fresh relaunch if
   there is no thread). It never retries login, permission or rate-limit failures, and never
   retries twice. Proven with a fake provider only: a real capacity error can't be triggered on
   demand.
8. **Test-only repairs:**
   - `test_conductor`'s verb check moved to `STEP_PROTOCOL.md` (it was already failing on the
     old HEAD).
   - `test_build_observation` stubs build storage (it wrote real job folders on hosts with a
     storage volume).
   - `tests/test_shell_routing.py` detaches its interactive shells from the terminal (the kernel
     stopped the suite whenever the runner was a background job).

## Invariants (measured against Codex 0.159.2 / 0.160.0; re-measure after CLI upgrades)

- `exec resume` accepts the `thread_id` from `thread.started`.
- `exec resume` reports **cumulative** conversation usage (it equals the rollout's
  `total_token_usage`), so it replaces earlier counts; a fresh relaunch adds.
  `_merge_usage` encodes this.
- `exec resume` has no `--sandbox`/`--cd`. The sandbox travels as `-c sandbox_mode=...`; a
  home-folder write was blocked in both the original and the resumed turn.
- Codex emits no mid-run usage events. Wrap-up is time-based; the token cap binds only at turn
  ends.
- The policy is frozen into `launch.json` as `resilience` at admission. Launches without it keep
  the single run.
- Crash safety is unchanged: after the first `provider.json`, a restarted supervisor never
  launches again. Follow-up turns leave `provider-<turn>.json`, `events-<turn>.jsonl` and
  `followup-<turn>.txt`.
- `omc` re-verifies the active manifest's `baseline_files` at every launch. Moving the source
  checkout requires rewriting the vendor-tarball path in every manifest **and** `layout.json`
  `canonical_source`.

## Droplet layout (do not repeat the 2026-11-02 confusion)

- `/root/jan25` on the droplet is the **music server** (`Skidudeaa/feb8Quart`, `feb8.py`). It is
  not a projects folder like the Mac's `~/jan25`. It is now OMC-free.
- OMC moved `/root/jan25/omc` → `/root/omc`. The following were repointed:
  - `~/.local/bin/omc` fallback;
  - `~/.config/claude-omc/abide.json`, `omc-jev.json`, `~/.config/omc/typesafe-direction.json`;
  - 9 manifests' vendor path;
  - `layout.json`.

  Backups: `/root/scratch/20261103-omc-move-backup/`.
- **Relocation follow-up (2026-11-03):** `~/.config/claude-omc/runtime-lock.json` still pinned
  the launcher's old fallback path, causing `omc` to fail its shared runtime integrity check.
  Substituting `/root/jan25/omc/workflow/launcher.py` back into the installed launcher reproduced
  the locked hash `ad6d9986…` exactly, confirming the path-only change.
  Updated only `integrity.omc_entry_sha256` to the installed launcher's SHA-256:
  `1d1e32adb6ee1a5fd89b60293eb3623ab915e0f4f9af9346d5cd4176c9b20280`.
  Backup: `~/.config/claude-omc/runtime-lock.json.bak-20261103-entry-relocation`.
  Verified with `env -u ANTHROPIC_API_KEY /root/.local/bin/omc-check --json`: `ok: true`,
  no failures. An actual `omc` session launch was not tested. Future checkout moves must also
  reconcile the installed launcher's integrity pin; do not blindly accept a changed hash.
- Archived out of the music server: `/root/archive/jan25-omc-artifacts-20261103/`
  (`omc-runtime-proof-aiax8078/`, `dot-omc/`). A Claude session with the oh-my-claudecode plugin
  working in `/root/jan25` recreates `.omc/` there; it's gitignored.
- The droplet's pre-sync working tree is on local branch `droplet-presync-20261103` (`6ba818d`).
  Reviewed: nothing to keep; it held only older copies and duplicate ports. 8 droplet-only local
  files were restored to disk as untracked (`.agents/skills/typesafe-ai/`, `.codex/workstream/`,
  `JOURNAL.md`, `skills-lock.json`). The branch can be deleted.

## Commands

```bash
# deploy a source change (each host, from its canonical checkout)
python3 workflow/build_candidate.py --refresh-from-active --publish-next
# suites (droplet: unittest; Mac: pytest also works)
cd workflow && python3 -m unittest discover -p 'test_*.py'
python3 -m unittest discover -s tests -p 'test_*.py'
# replay a job's real events through the current Events (accounting/classification check)
python3 -c "import json,sys; sys.path.insert(0,'workflow'); import koth_runner as r; e=r.Events('codex'); [e.feed(json.loads(l)) for l in open(sys.argv[1])]; print(e.snapshot()['tokens'], e.snapshot()['error'])" JOB/runner/events.jsonl
```

## Open items

- **Retry path is unproven against a real provider failure.** Watch new results for
  `phases: [main, retry]` and `retried_errors`.
- **Wall clock is now the binding limit.** Watch for `landed: true` frequency and the quality of
  wrap-up summaries before tuning the 10% reserve.
- `~/.claude.json` on the droplet still keys a project and `githubRepoPaths` by
  `/root/jan25/omc`. That was left on purpose because live Claude sessions rewrite the file; the
  only cost is one trust prompt in `/root/omc`.
- `overwatch/` in the Mac checkout is a separate project (Bun HUD deployed to `/root/overwatch`)
  and stays untracked.
- `agent-skills` (`8dcfe69`) is synced on both hosts. `adjudicate` now exists both there and in
  its own repo; edit it in `agent-skills`.

## Restart prompt

> Resume OMC from `HANDOFF-2026-11-03-TELEMETRY-AND-LANDING.md` in `~/jan25/omc` (droplet:
> `/root/omc`). First confirm both checkouts and the active candidates match the table at the top.
> Then pull fresh telemetry from `~/.local/share/omc-build/jobs/*/runner/result.json` on both
> hosts. Report `phases`, `landed`, `stop_reason` and `retried_errors` since 2026-11-03, and name
> the dominant remaining stop cause before changing anything.
