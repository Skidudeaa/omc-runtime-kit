# Jev operational expansion — September 28, 2026 UTC

## Running now

The expanded observer is live in **advise** mode through a separate frozen companion
on Mac and DigitalOcean. It attaches to current and future OMC sessions for explicitly
configured projects. Existing workers, runtime manifests and lifecycle supervision
were left intact.

- Mac: Noctober24_UNBLOCKED, swiftMaps/theater6, and the OMC checkout.
- DigitalOcean: somaNotes and the OMC checkout.
- Mac service: `~/Library/LaunchAgents/com.thomasamosson.omc-jev.plist`.
- DigitalOcean service: `/etc/systemd/system/omc-jev.service`.
- Deployment receipts: `~/.local/share/omc-pair/jev/deployment.json` on each host.
- The service's frozen runtime is protected from retention by
  `~/.config/claude-omc/omc-jev.json`, a reference consumed by the existing retention planner.
- Private configuration backups and the exact deployment helper are recorded beside
  those receipts. Keys remain outside Git and never appear in launch commands.

New calls can start two seconds apart. The old 40-call lifetime cutoff is removed;
observations instead have a configurable rolling input-plus-output token allowance
(default 2,000,000 per observer per hour). The allowance is not a hard dollar ceiling.

Jev now sees the proposed next action, completion claim and acceptance definition,
retrieves older and other-work evidence across session-registered journals, ranks
original records and classifies their relationship to current work. It also checks
whether a proposed experiment repeats an existing result and whether a completion
claim exceeds the supplied verification. Exact source records accompany advice.
No new acknowledgement, pause, permission or completion requirement was added.

## Observed production behavior

At 2026-09-28 03:04:48 UTC the somaNotes companion discovered one eligible work item,
four journals and six retrieved records. `jev-1.13.0` returned in 0.215 seconds using
9,398 input and 1,081 output tokens. It selected three related-evidence records.

At 03:04:51 UTC the native mailbox send succeeded and notified the lead pane:

- Session: `omc-pair-1c05899680-20260927-210608-2958b5`.
- Team: `work-id-review-adm-triage-2026`.
- Message ID: `9fd39b54-1030-4e24-9623-cd1819ee0f1d`.
- Monitor log: `/root/.local/share/omc-pair/throttle/omc-pair-1c05899680-20260927-210608-2958b5.jev.jsonl`.
- Request/response audit: same directory, `omc-pair-1c05899680-20260927-210608-2958b5.jev.typesafe.jsonl`.

This proves live retrieval, inference and native delivery. It does not prove the lead
used the evidence or changed a decision. Both Mac companions report `available:true`;
they initially had no eligible registered work, so no provider calls were forced.

## Verification

- Mac workflow suite: 223 tests, 5 platform skips, passed.
- DigitalOcean workflow suite: 222 tests, passed. The Mac has one pre-existing local
  launcher test not present on the droplet; unrelated local edits were preserved.
- Both frozen builds: TypeScript and 362 native tests across 16 files passed.
- Bundle integrity verification passed on both hosts.
- Live synthetic scenarios: cross-worker contradictory evidence selected; unsupported
  device verification flagged; productive sampling generated no notice.
- Live synthetic SQLite-to-context-to-message pipeline on both hosts: context was
  written, one observation assembled, ledger unchanged, no pause or acknowledgement.
  Synthetic fixture messages were not delivered to real teams.
- Evidence: `~/.local/share/omc-pair/evaluations/jev-expanded-20260928/` on each host.
- Mac build log: `/tmp/omc-jev-expanded-build-local.log`.
- Droplet build log: `/tmp/omc-jev-expanded-build-remote.log`.

## Full runtime activation still pending

The companion delivers mailbox evidence now. Automatic `evidence_context` fields in
ordinary step responses and persistence of optional worker `next_action` fields
require starting a session with the new full runtime. Existing lead decisions already
contain next actions and are available to the companion.

Verified full candidates:

- Mac: `/Users/thomasamosson/.local/share/omc-runtime-kit/runtimes/20260927-220205-97fdb1d5/candidate.json`.
- DigitalOcean: `/root/.local/share/omc-runtime-kit/runtimes/20260927-220304-94932f6e/candidate.json`.

When the existing sessions finish, activate through `workflow/build_candidate.py
--activate-staged` with the host's exact manifest, subject to the normal source and
maintenance checks. Rebuild if source has changed. No running frozen runtime was
edited and no automatic full-runtime activation was scheduled.

## Operations and rollback

Configuration: `~/.config/omc/typesafe-direction.json`. Each observer reads it when
starting. To change current observers, stop the host companion service, close only
the `jev` observer windows, update the configuration, then restart the service.
The original `throttle` and lead/worker windows must remain intact.

- Mac service stop/start: `launchctl bootout` / `launchctl bootstrap` in the current
  user's GUI domain using the recorded LaunchAgent plist.
- Droplet service stop/start: `systemctl stop omc-jev.service` /
  `systemctl start omc-jev.service`.
- To retire the companion, disable/remove its service, close its observer windows,
  restore the configuration backup, and remove its retention reference only after
  nothing uses that frozen bundle. Existing OMC execution continues independently.

See `workflow/TYPESAFE.md` for evidence selection, thresholds, budget behavior and
proof limits. No real-world precision or delivery-improvement claim has been made.
