# September 21 repair: supervised review and owner-branch integration

**Activation update:** this repair and its privacy refinement are included in the concurrent-team release now active on both hosts. See [current activation and evidence locations](HANDOFF-2026-09-21-CONCURRENT-TEAMS.md#rollout); the staged-only snapshots below are historical.

The September 20 live trial proved acceptance, worker completion and shutdown. It did **not** prove the subsequent verify → independent review → approve → integrate chain. The Noctober incident exposed real compatibility gaps in that chain. This repair extends the same OMC ledger and native verification receipt; it does not introduce an alternate approval path.

## Incident and preserved evidence

Original report: `/Users/thomasamosson/.codex/attachments/49712cf5-1abc-4249-9fac-bdcb221921af/Pasted text.txt`.

Read-only SQLite backups and the report are retained under `/Users/thomasamosson/.local/share/omc-pair/evaluations/verification-incident-20260921/`, with an SHA256 index. The original three ledgers remain under `/Users/thomasamosson/jan25/Noctober24_UNBLOCKED/.omc/baselines/`: `startup-catalog-id-20260920`, `startup-catalog-id-review`, and `startup-identifier-parity-20260920`.

Inspection confirmed completed implementation steps at revision 15/attempt 1 and revision 23/attempt 2, and a completed review forced through an implementation contract at revision 15/attempt 1. No product implementation, branch, old task result, ledger, manual integration or retention ref was changed by this repair.

Reported exact failures: `verification_dirty_worktree:.omc/state/sessions/<session>/pre-tool-advisory-throttle.json`, reviewer awaiting durable registration/binding, a review verdict replaced by implementation checkpoint prose, and `verification_wrong_leader_repository`. The reported detached-target concern is confirmed by the old source: integration ran `git merge --ff-only` in the leader directory.

## What the repair changes

1. Native verification permits untracked `.omc/state/` hook output in the actual checked worktree, including centralized-state configurations. It also recognizes registered sibling linked baselines under `.omc/baselines/`. Tracked changes and unrelated untracked source still fail cleanliness checks. No global ignore or user settings change is required.
2. `step register` supports `kind=review` and an exact `reviewed_commit`. Review has no writable scope and no fake acceptance argv. The existing claim, revision, decision, acknowledgement, lease and two-attempt machinery still applies. Bind `omc-review` to a native `code-reviewer` worker; observed effort is xhigh. Native startup marks that task read-only.
3. The reviewer submits the strict `omc-code-review` result object in its `step_ready` request. `step check` validates exact-commit/read-only integrity and pins the verdict; it does not judge the review itself. `step complete` preserves the JSON unchanged. A rejected review may complete but cannot approve integration. Native delegation bookkeeping recognizes this structured read-only result without appending prose or exempting implementation workers.
4. Approval supports `reviewerCwd` for a distinct linked review baseline. The common Git directory establishes repository identity; registered worker paths, launch identities, result fingerprints and exact reviewed commit remain checked. A separate repository and self-review remain rejected.
5. Verification records `integrationTarget: {cwd, branch, expectedHead}`. Detached leaders require this explicit owner checkout/branch. Integration rechecks the registered target, full branch name, HEAD, cleanliness and reviewed receipt before fast-forwarding it. The detached baseline remains at its original commit. Switching the owner branch at the same HEAD also invalidates the target.

The canonical command schemas and sequence are in [STEP_PROTOCOL.md](workflow/STEP_PROTOCOL.md#independent-review-is-a-read-only-step). Verification CLI commands use **`--input-file`**, not the step API's `--input` flag. Do not include a top-level `cwd` in that file: run from the implementation leader baseline. `reviewerCwd` and `integrationTarget.cwd` are separate explicitly supported fields.

## Validation and deployment boundary

Mac: 141 workflow tests (5 platform skips), 94 shared-runtime tests (1 skip), and 273 native tests passed. Linux: 141 workflow tests, 94 shared-runtime tests (2 platform skips), and 273 native tests passed. Native coverage now includes verification-receipts and API compatibility suites that the previous candidate build did not run.

The new full-chain regression uses real Git linked worktrees, a detached implementation baseline, a separate review baseline, an owner branch, no `.omc/` gitignore, and both local and centralized state configurations. It verifies approval and integration put the owner branch at the implementation commit while leaving the baseline unchanged. These native tests use controlled task/provider fixtures, not live model judgment. A separate live reviewer probe also passed; its evidence is recorded below.

The installer build now takes verification source/tests from the checksum-verified vendor archive rather than requiring those newly covered files to exist in an older Linux plugin cache. Candidate source, compiled modules and tests remain hash-pinned. The first Linux staging failure identified that packaging assumption; it did not alter the active runtime.

Prepared candidates:

- Mac: `/Users/thomasamosson/.local/share/omc-runtime-kit/runtimes/20260921-004558-f0cfec3b/candidate.json`.
- DigitalOcean: `/root/.local/share/omc-runtime-kit/runtimes/20260921-004602-19c18fc6/candidate.json`.

At investigation time the Mac still selected `20260920-175203-44e98301`, with Noctober session `omc-pair-decb4183d3-20260920-212438-29e11d` open. The droplet still selected `20260920-144028-f7182239`, canonical source `efc4929`, with two open user sessions (including a node worker). Do not overwrite either live runtime or assume a lead pane is idle. Source repair worktrees are `/Users/thomasamosson/jan25/omc-verification-flow` and `/root/jan25/omc-verification-flow`; the publication branch is `codex/verification-flow`.

Before activation, recheck all user sessions and native claims. Wait for work to finish, or obtain explicit authorization for any interruption, preserving evidence before native shutdown. Then fast-forward canonical source to the reviewed published repair, run `python3 kit.py install --project <canonical-source>`, activate that host's staged manifest with `python3 workflow/build_candidate.py --activate-staged <manifest>`, and run `omc --check`. The maintenance gate and source/hash checks remain mandatory. New sessions pick up the repair; existing sessions keep their frozen candidate.

## Live review proof

The Mac live Fable/Astra trial completed in 348.3 seconds on attempt 1, ledger revision 14, with actual `omc-review/xhigh` effort. The intentionally broken fixture received an honest `rejected` verdict. Read-only integrity passed; the archived native task result parses to exactly the ledger's four-field review object. The native claim closed, the original worker process exited, and the evaluation tmux session disappeared. Zero cage refusals were logged. The task record was correctly archived during clean shutdown; querying the removed live team after shutdown is not the evidence source.

Evidence: `/Users/thomasamosson/.local/share/omc-pair/evaluations/review-live-20260921-004752-9f685c/durability-omc-review/`, especially `lifecycle-proof.json`, `lead.jsonl`, `terminal-evidence.jsonl`, and the task archive identified in the proof. `harness.py` preserves the exact probe harness. An initial temporary-harness import failure happened before any worker launched; its diagnostic is retained in `harness-startup-failure.json`. It was corrected by giving the standalone harness its explicit workflow import path, not by changing OMC permissions.

The live worker also reported a persisted startup ACK with uncertain notification and briefly stale worker-status text; the authoritative ledger advanced correctly and lead-to-worker notifications succeeded. This is a remaining transport/status concern, not proof that every mailbox path is repaired.

Suite/build logs and hash indexes are retained under `~/.local/share/omc-pair/evaluations/verification-incident-20260921/` on each host. Publication starts at `4b6cb4a` on `codex/verification-flow`; subsequent documentation commits do not alter candidate source identity. Canonical source/selected runtimes remain unchanged while user sessions are open.

## September 21 refinement: privacy in the first contract

The user supplied a report of six independent review rounds on a sensitive-data adapter. Its reported recurring cause was redaction after JSON escaping or `repr()`, and several regression tests passed without reaching the case they claimed to cover. The report distinguishes an approved implementation commit from an unreviewed test-only tip. These are user-reported findings; this OMC refinement does not independently verify that product's tests, API calls, review artifacts or ledger eligibility, and does not merge or alter its code.

The lead prompt, compiled worker bootstrap and STEP_PROTOCOL now carry the same requirements: map actual privacy boundaries before registration, redact permitted leaves before serialization, define key/type policy, avoid unsafe error echoes, use synthetic sink-level falsifiers, and prove material tests fail for their intended reason. Review guidance records concrete findings and cost, directs recurring findings toward their shared cause, and preserves exact-commit approval and existing attempt limits. The README explains the behavior in everyday terms. There is no second gate, automatic output redactor or expanded amendment permission.

The latest staging record below supersedes the earlier candidate paths for source that includes this refinement. Existing sessions retain their frozen runtimes. Native build/test success verifies packaging and existing runtime regressions; it does not establish that agents will always follow the new guidance or that the reported application is safe.

Latest staged manifests (September 21):

- Mac: `/Users/thomasamosson/.local/share/omc-runtime-kit/runtimes/20260921-014113-888570fd/candidate.json`.
- DigitalOcean: `/root/.local/share/omc-runtime-kit/runtimes/20260921-014109-13857dae/candidate.json`.

Both builds exited 0 and passed all 273 native tests after compiling. The workflow suite ran 141 tests on each host: Mac passed with 5 platform skips; Linux passed without skips. Logs and their hash index are under `~/.local/share/omc-pair/evaluations/privacy-protocol-20260921/` on each host. At 01:42 CDT both hosts still had OMC sessions, and the Mac had a node worker. The user expects sessions to finish shortly; that is not permission to terminate them. Recheck the maintenance boundary before activation. Earlier live reviewer proof applies to the prior prompt revision; this refinement has no new live behavioral proof.

## Remaining limits and next steps

- Run a live entire delivery cycle after activation, including independent review and owner-branch integration. The earlier acceptance-only live result cannot substitute for this proof.
- The reported Swift gap remains a project acceptance requirement: a static test does not prove compilation. `step check` and native `verification verify` already run as lead processes outside the worker sandbox. Register the real compile/typecheck command as a fixed check, using a pinned runner that builds the exact candidate tree and reads only authorized external dependencies. No arbitrary alternate-cwd success flag was added; no Swift product files or secrets were changed or copied.
- `mailbox_membership_unresolvable` on startup ACK was reported as persisted-but-not-notified; no new root cause is established by this incident. Keep ledger/mailbox polling and distinguish persistence from notification. Preserve exact launch/pane identity on recurrence rather than resending blindly or bypassing ownership guards.
- The shorthand team launcher still derives its truncated name from the brief. Native `team start` already exposes `--name`; use its supported schema when explicit naming is needed. Name ergonomics were not mixed into this delivery repair.
- Do not retrofit `kind=review` into old completed ledgers or rewrite a native result to obtain an approval. New review work uses the new schema, and expired/changed receipts require fresh verification.
- Retain the original manually integrated history and `refs/omc-keep/*` evidence. Do not reset the user's branch to replay this bug.

## Resume prompt

> Read HANDOFF-2026-09-21-VERIFICATION-INTEGRATION.md and the review/delivery sections of STEP_PROTOCOL.md. Recheck both hosts and publication branch codex/verification-flow. The repair covers untracked hook state, first-class read-only review, exact native verdict preservation, linked reviewer identity and an explicitly pinned owner integration branch. Native full-chain tests passed, but distinguish these controlled fixtures from any separately recorded live model proof. Preserve current user sessions and claims; activate the tested release only through the existing maintenance gate once safe, then prove the entire live delivery cycle. Do not manually merge or rewrite old review results to make the gate appear successful.
