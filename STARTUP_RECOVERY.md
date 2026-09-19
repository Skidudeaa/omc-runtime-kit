# Trust preflight and recoverable worker startup — 2026-09-19

The Theater6 lead created `/private/tmp/theater6-omc-baseline` outside its original checkout's trust boundary. Codex waited for interactive directory trust instead of publishing worker startup evidence. Native startup rollback then removed clean worktrees and team state, leaving the supervised ledger bound without the native proof needed by `step startup-failed`.

The prior portability trial did not cover this: its harness explicitly trusted the generated fixture. Passing that trial did not establish admission behavior for an untrusted scratch clone.

## Repair

- `step preflight` reads Codex user-config trust before registration or a team launch. It does not modify configuration or start a model. Untrusted baselines fail with an actionable error before a worker attempt is allocated. The nearest configured canonical ancestor governs admission; conflicting aliases, explicit distrust, and blanket trust at the filesystem/OS temporary root fail closed. A project-local config cannot trust itself.
- The check is deliberately conservative. A user can review trust interactively for the exact repository; no automatic trust or broader sandbox permissions are granted.
- Supervised startup rollback still stops the provider and cleans its session, but retains native state and the worker worktree so the original ledger can verify termination, checkpoint the baseline and record an environment failure. Normal legacy rollback is unchanged.
- Missing native evidence now produces an explicit hold instruction. Renaming/deleting the ledger, inventing native state, or using a new work ID does not constitute recovery.
- `build_candidate.py --stage-only` builds and tests a separate candidate without replacing the active manifest. Normal activation still refuses while a supervised session is live.

## Incident boundary

The active Theater6 lead continued independently during diagnosis. It added trust entries and renamed its stuck journal before launching a replacement. Those are incident observations, not actions taken by this repair. The original and replacement journals were copied with SQLite's backup API, and lead terminal output was retained privately under `~/.local/share/omc-pair/incidents/20260919-000431-theater6-startup/`.

The first attempt's deleted native evidence cannot be honestly recreated by this patch. Preserve both journals and count the original failed launch when reviewing the replacement attempt. Do not silently present the replacement journal's `attempt: 1` as the full history.

## Validation and activation

See the current HANDOFF entry for active candidate paths and validation results. After the user terminated the unwanted Theater6 session, normal guarded builds activated the repair on both Mac and DigitalOcean. Each build passed 214 native tests; installed runtime/profile checks passed on both hosts. No-model probes against each active CLI rejected untrusted scratch repositories before worker state existed and accepted exact trust in an isolated fixture config.

No paid model evaluation was launched by these admission tests, and no application source, user security settings, or incident ledgers were edited. Real interrupted-start recovery and a new end-to-end Mac task remain unverified.
