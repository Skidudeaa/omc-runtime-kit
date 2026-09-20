# OMC Mac and DigitalOcean sync repair — 2026-09-20

## Correction and recovery follow-up
The earlier broad statement that both installations were "repaired" was too strong. Source synchronization and green checks did not establish that the user's recurring post-task version failure was resolved. The user reports recurrence during Astra shutdown/recovery after a few successful sessions. The exact error remains unidentified: software-version mismatch and task revision/claim-version conflict are distinct paths.

Confirmed additional defects and fixes:
- Plain `omc team shutdown` selected the legacy runtime, whose installed CLI lacks the supervised `step_recovery_required` cleanup gate. A regression test reproduced that route; public team management and step recovery now use the frozen supervised runtime.
- Recovery validates that frozen runtime's own integrity without requiring current working source or separately installed legacy/plugin baseline to match. New launches retain stricter source and baseline checks.
- An isolated test proved activation could occur after a launch's marker check but before the provider existed. A stable shared/exclusive maintenance lock now coordinates session creation, shared installation and candidate activation. This test passes for the corrected path.

Remaining reliability boundaries: Linux workers still execute the mutable global npm Codex package; the checker pins that package version. The prompt-time check can label several prerequisite failures as requiring version-lock review. No new live Claude/Astra completion-and-shutdown cycle has been demonstrated. Do not represent these known fixes as proof that all recurring version failures are resolved.

Follow-up validation: Mac shared suite 63 discovered (1 skip), workflow 85 discovered (5 skips); Linux shared suite 63 discovered (2 skips), workflow all 85 passed. A real public `omc step cleanup-check` invocation succeeded in an isolated repo while source intentionally differed from the active candidate, without launching a provider. Both follow-up candidates passed TypeScript and 222 native tests per host. Follow-up candidates are active at `/Users/thomasamosson/.local/share/omc-pair/staged-20260919-234919/candidate` and `/root/.local/share/omc-pair/staged-20260919-234957/candidate`. The previous activation paths below are historical. Publication and host revisions must be verified from Git; the original uncommitted-state statement below describes the earlier checkpoint.

## Previous activation result
The reconciled repair is installed and active on both hosts. Installed `omc --check` passed on both after candidate activation. Both active manifests record the same shared source identity: `a033816f814b22b55f2b8ffa988002ddf1bbbc555d7ef95fec8152b5b16e8ff2`.

- Mac source: `/Users/thomasamosson/jan25/omc`
- DigitalOcean source: `/root/jan25/omc`, accessed with `ssh digitalocean`
- Mac active candidate: `/Users/thomasamosson/.local/share/omc-pair/staged-20260919-233922/candidate`
- Droplet active candidate: `/root/.local/share/omc-pair/staged-20260919-234000/candidate`
- Git baseline: `07151175c97b25d4acb1f400974ccedc829a8182`. Repair changes remain uncommitted on both hosts; no push was performed.

## Why the installations diverged
Both checkouts had the same Git HEAD but different uncommitted repairs. The Mac had improved authentication diagnostics; the droplet had observer, preflight, shutdown-recovery and Node-shim fixes. Both still selected older frozen runtime candidates. The old check passed because it verified candidate integrity without comparing the candidate to current source.

## Repairs now active
- Combined the two working trees with a three-way merge, retaining both sets of changes.
- Deployed the Linux session-owned observer and readiness checks, recovery-preserving shutdown and archive receipts, and Node shim fix. Original lost dictation-machine evidence remains lost; its ledger was not altered.
- Deployed the Mac authentication diagnostics on both hosts.
- Candidate builds record the shared source hashes. New supervised launches, status and checks reject missing/stale source identity. A source edit during a build also prevents activation.
- Candidate activation uses the shared maintenance marker and runtime lock, checks live runtime/startup blockers, and saves the previous manifest plus an activation receipt. New `--activate-staged` supports verified activation without rebuilding.
- Kept each host's credentials, paths, and platform-specific pins. No provider packages were installed or upgraded.

## Validation
- Mac: 62 shared-runtime tests discovered, 61 passed and 1 platform skip; 84 workflow tests discovered, 79 passed and 5 platform skips.
- Droplet: 62 shared-runtime tests discovered, 60 passed and 2 platform skips; all 84 workflow tests passed.
- Each native candidate passed TypeScript compilation and 222 tests across 10 files, including recovery-preserving shutdown.
- Fresh Mac login-shell and droplet interactive Bash checks both resolved managed OMC routing and passed `omc --check`.
- Both active candidates rejected untrusted workspaces before worker state creation; exact trust in an isolated fixture passed and its config remained unchanged.
- Active Linux candidate rejected missing observer for both step preflight and raw team launch before state creation; a live observer launched outside the baseline allowed preflight.
- Active candidates passed cleanup-check with no ledger. No model calls were made by these checks.

## Rollback and evidence
Shared runtime transactions:
- Mac: `/Users/thomasamosson/.local/share/omc-runtime-kit/transactions/23008948b9fb4a3abff086cdb003b1f9`
- Droplet: `/root/.local/share/omc-runtime-kit/transactions/d9bf72426ef8413aaebc3b9bf4029e6e`

Each candidate's parent stage has `activation-receipt.json` and its named `previous-candidate-*.json` backup. Old candidate directories remain. For rollback, first stop supervised sessions and reconcile any startup holds. Use the shared runtime transaction's guarded rollback. Candidate rollback must be coordinated with its matching source revision; the freshness gate intentionally rejects an old candidate against new source. Do not copy a manifest over the active selection manually.

Original working-tree snapshots, diffs and build/probe artifacts are retained in `/Users/thomasamosson/Documents/Codex/2026-09-19/please-save-the-dam-file-as/work/omc-repair` on the Mac. Droplet install/build/probe records are under `/root/jan25/omc/.state/cross-host-*`. Both original handoffs are retained: [Mac pre-repair](HANDOFF-2026-09-20-MAC-PRE-REPAIR.md) and [droplet prior repair](HANDOFF-2026-09-20-OMC-REPAIR.md).

## Next use and limits
Run `omc --check` and then `omc` from the intended project on either host. Keep shared source synchronized through a reviewed Git change, and install/build on each host; do not copy host configurations or built runtime directories between systems.

No fresh paid end-to-end Claude/Codex task was run. Authentication/readiness, deterministic lifecycle tests and inert active-candidate probes passed; they do not establish a new model-driven job, long-running recovery, or multiworker reliability. Four unrelated Blink sessions remained untouched.
