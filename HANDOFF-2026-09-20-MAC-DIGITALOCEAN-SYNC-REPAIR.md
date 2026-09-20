# OMC Mac and DigitalOcean sync repair — 2026-09-20

## Latest: live completion and shutdown verified on both hosts
On September 20 at approximately 00:45–00:52 CDT, isolated native Fable/Astra workflows completed on both hosts. Each `eval-events` step reached revision 15, phase `completed`, attempt 1, with the native task also completed and actual worker effort verified as medium. Independent reconstruction from the saved checkpoint passed the withheld review. Worker and supervisor PIDs, worker panes, and evaluation sessions were gone afterwards. Public `omc --check`, `omc step status`, and `omc step cleanup-check` then passed on both hosts; cleanup reported `preserve:false, steps:[]`.

Shutdown returned `preserved: worktrees_preserved` because the fixture deliberately left its accepted changes uncommitted. That nonzero result preserved artifacts; it did not leave workers alive or an unresolved step binding. Both hosts reproduced sandbox-denied mailbox notification (`mailbox_membership_unresolvable`), while durable consultation, lead decisions, worker acknowledgements, acceptance and completion continued successfully. Do not describe the transport warning itself as fixed.

The evaluation harness had captured its child environment before entering the Linux observer context. Fixed it to capture the live observer descriptor after entry and to remove `ANTHROPIC_API_KEY` only from the child environment, matching production subscription routing. Its regression passes. Both workflow suites passed 88 tests (Mac 5 platform skips); both rebuilt candidates passed 222 native tests and TypeScript compilation. Shared source identities match. Original `dictation-machine` ledger SHA256 remains `7175471f1fcd0cf1b4e2b118e14eda6241a8f8ec4933aab38986cd53b33e7e5a`.

Current candidates: Mac `~/.local/share/omc-runtime-kit/runtimes/20260920-004435-c8d8dff0/candidate`; droplet `~/.local/share/omc-runtime-kit/runtimes/20260920-004436-e83e49ed/candidate`. Builds also enforced retention: Mac archived 2 evidence trees, 14 unused helpers and 16 old transactions into the verified index; no historical Mac runtime was removed. Droplet archived one superseded runtime. All recovery references remain protected.

Evidence and exact run paths: [the checked-in verification summary](VERIFICATION-2026-09-20.md), with original logs under `.state/lifecycle-repair-20260920/` and the fixture paths recorded there. The Mac also holds copies of droplet raw logs and proofs. This is one live completed cycle per host plus version-drift and recovery regression tests, not a multi-day soak or proof of a live forced-recovery cycle. Earlier sections are historical checkpoints; their candidate paths and statements that no live run has occurred are superseded. Publication uses the canonical Mac checkout and `origin/main`; the droplet fast-forwards to the identical repair commit while preserving unrelated local files.

## Latest: managed storage and retention
The installer/build lifecycle now enforces the policy in [STORAGE.md](STORAGE.md): canonical source registration, new runtime builds under `~/.local/share/omc-runtime-kit/runtimes`, explicit `active.json`/`inventory.json`, changed-only vendor payloads, reuse of a verified matching active build, and automatic reference-aware archival after installation/activation.

Droplet consolidation is complete for unreferenced copies. Combined allocated storage in `omc-pair` and `omc-runtime-kit` is 1,857,183,744 bytes (1.73 GiB), including 726,437,888 bytes of indexed archives, versus the previous rounded 2.6 GiB + 1.7 GiB. Six runtimes remain expanded: active, previous, and four recovery dependencies. Three transactions remain: current, previous, and one prepared plan under its seven-day grace period. The new installation transaction is 376,832 allocated bytes instead of the former approximately 114 MiB. The old source tree is retained solely because that prepared plan references it; the canonical installation source is `/root/jan25/omc`.

Active droplet runtime: `/root/.local/share/omc-runtime-kit/runtimes/20260920-002946-80b3327d/candidate`; previous: `20260920-002713-c9d2027c`. Active Mac runtime: `/Users/thomasamosson/.local/share/omc-runtime-kit/runtimes/20260920-002941-27cec75e/candidate`. Historical Mac cleanup was not applied; only intermediate builds created by this repair were archived. Recovery references are retained at their original paths. Native team state and the actual SQLite step ledger both participate in retention. Completed sessions stop pinning runtimes only after positive native cleanup and terminal ledger proof, saved before archival; original records remain.

Validation: both hosts pass `omc --check` and bundle verification; shared suites 85 discovered per host (Mac 1 skip, Linux 2), workflow suites 87 (Mac 5 skips, Linux all passed), and rebuilt candidates each passed 222 native tests. All six retained droplet candidates' pinned files and both retained successful transactions' payload/backup hashes were checked. A repeated build reused the active runtime and archived zero additional trees. A real archive restoration preserved an evaluation with a bound SQLite step and its original runtime; both are now retention roots. Four unrelated Blink sessions remain untouched.

Evidence: `/Users/thomasamosson/.codex/visualizations/2026/09/20/01a0bd2a-bf56-7651-bcb4-5bb918f00cca/omc-storage-evidence/`. On the droplet, archive metadata and restore IDs are in `/root/.local/share/omc-runtime-kit/archive/index.json`. Source changes remain synchronized but uncommitted; original version-failure evidence is untouched.

## Latest: recurring client-version veto repaired
At approximately 05:06–05:08 UTC on September 20, the client-version policy repair was installed and activated on both hosts. This section supersedes the unresolved version/prompt-gate statements in the historical checkpoints below.

The recorded DigitalOcean failure was `versions.codex_npm` and `versions.codex_worker`: locked `codex-cli 0.154.0`, observed `codex-cli 0.155.1`. It came from the coordinator's `UserPromptSubmit` runtime-lock hook, after task review/Stop activity, and blocked even a subsequent `omc-check` prompt. These are software versions, not ledger/task revisions. The earlier Mac worker mismatch was `0.155.0-alpha.9` versus `0.155.0-alpha.9.2`.

- Removed the prompt-time runtime gate. New-session admission retains compatibility and integrity checks; continuation, handoff, and cleanup do not acquire a new prompt-time runtime veto.
- Codex client release-label changes now produce notices after actual capability checks. Managed OMC versions, paths/configuration and hashes remain strict, including the immutable Mac worker. Normal checks never rewrite the saved lock.
- Installation observes updated npm clients instead of requiring source-pin edits or downgrades, and still probes compatibility before activation.
- The actual installed checker passed stale-lock reproductions on both hosts, including the exact DigitalOcean versions and Mac worker versions. It still rejected an intentionally incorrect wrapper hash. Installed prompt-policy probes allowed continuation, handoff and shutdown requests. Production locks were unchanged by these probes; no model requests were made.
- Shared suites: Mac 70 discovered/1 skip; Linux 70 discovered/2 skips. Workflow suites: Mac 85 discovered/5 skips; Linux 85 passed. Each rebuilt candidate passed TypeScript and 222 native tests. Installed `omc --check` passed on both hosts.

Active candidates: Mac `/Users/thomasamosson/.local/share/omc-pair/staged-20260920-000656/candidate`; DigitalOcean `/root/.local/share/omc-pair/staged-20260920-000657/candidate`. Shared installation backup transactions: Mac `1d0d714be02b4468b6a8af162b503766`; DigitalOcean `231f610760174da1bb36a04065e7006f`, under each host's `~/.local/share/omc-runtime-kit/transactions/`.

Original forensic evidence and live repair proofs are preserved on the Mac under `/Users/thomasamosson/.codex/visualizations/2026/09/20/01a0bd2a-bf56-7651-bcb4-5bb918f00cca/omc-failure-evidence/`. See `REPAIR.md`, `mac-version-policy-proof.json`, and `linux-version-policy-proof.json`. This repair remains uncommitted on both source checkouts atop `97090ab`; unrelated remote `.codex/`, `JOURNAL.md`, and four Blink sessions were preserved. No long-duration model-driven completion/shutdown soak has been run. Linux still uses the mutable npm executable; this repair removes release-label vetoes, not the possibility of a genuinely incompatible future CLI.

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
