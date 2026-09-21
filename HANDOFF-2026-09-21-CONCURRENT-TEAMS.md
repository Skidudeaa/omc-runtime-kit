# September 21: concurrent supervised Astra teams

## Reproduced failure

The user reported three independent opportunities queued behind a failed team. Team A's worker had stopped, but its dirty worktree was correctly preserved after forced shutdown. Dispatching B and C should not depend on deleting that evidence.

The regression reproduced both native launch paths rejecting another team with:

```text
Leader session already owns active team "team-a" and one_team_per_leader_session is enabled.
```

The native governance default was `one_team_per_leader_session: true`. Both `src/cli/commands/team.ts` (shorthand) and `src/cli/team.ts` (job launch) enforced it. Neither the preserved worktree nor the failed task was itself evidence that unrelated scope could not proceed.

## Repair

The managed candidate defaults to concurrent leader dispatch. Both launch paths admit a supervised lead without treating historical single-team manifest fields as a global lock. Worker nesting checks execute first and remain enforced. Existing manifests are not rewritten; failed work, dirty diffs, launch records and claims are retained. Outside a supervised session, an explicitly recorded single-team policy is still honored.

The lead protocol requires an inventory of all teams and pending decisions, supervision of every active mailbox/ledger, and disjoint registration in the same leader journal. Linked worktrees retain separate native identities; a separate journal is not an overlap bypass. Stale comparison instructions in the bundled team/autopilot overlays were replaced with the same supervised concurrency guidance. No new launcher command or user switch is required.

The native regression uses real on-disk team state with mocked process spawning and tmux liveness. Both admission cases fail on the old source and pass after the fix. It verifies preserved failed-team evidence, three simultaneous native claims with identical worker/task names, isolated mailboxes, worker nesting denials and the historical non-supervised policy. The Python ledger regression keeps a failed A step while B and C bind and claim disjoint linked workspaces, rejects overlapping ownership and rejects B acting on C's claim. These are controlled regression proofs, not a live three-model completion trial.

Builds now pin and test both CLI launch paths and governance modules as well as the existing runtime suites. Host logs were initially written under `~/.local/share/omc-pair/evaluations/multiteam-20260921/`; installation archived those unreferenced evaluation directories through the existing verified retention policy. Their indexed archive locations are recorded below. The Mac archive also retains the before/after reproduction logs.

## The reported O-002 work remains preserved

The supplied report says its typechecked implementation diff is at `.omc/baselines/recognition-ambition-20260921/.omc/handoff/media-item-identifier-init.attempt1.patch`, applicable to `a4ccb954`. It reports a false-positive acceptance regex discovered after implementation authorization. Those application findings and the claimed 263-file typecheck have not been independently verified in this repair.

This repair does not discard the dirty worker worktree, revert or push the application's acceptance commit, change product source or acceptance, reset a ledger, or mark O-002 complete. Its contract remains outside the existing pre-implementation amendment rule. Keep its diff, original test and failed-attempt evidence for an audited recovery that retains the spent attempt. Do not create a replacement work ID or hand-edit lifecycle state to escape that rule. B and C may proceed after runtime activation if their actual scope and dependencies are independent; they no longer need A's destructive cleanup to open a team slot.

The reported worker sandbox cannot run the Swift typecheck; briefs should identify that boundary. The lead-owned check must compile the exact worker tree. Before registration, prove each acceptance check rejects an intended defect and passes an appropriate reference, including cases the regex must allow. That is already part of the preceding [privacy and test-validity refinement](workflow/STEP_PROTOCOL.md#privacy-boundaries-and-test-validity).

## Rollout

This repair includes the earlier supervised-review/integration and privacy-protocol fixes on `codex/verification-flow`. Build separately on Mac and DigitalOcean. Recheck the live maintenance boundary before activation; source publication and passing tests do not update frozen sessions. Preserve the Mac's running lead while it finishes. Do not delete team A as an activation workaround.

Both hosts passed 142 workflow tests (Mac: 5 platform skips; Linux: none), 94 shared-runtime tests (Mac: 1 platform skip; Linux: 2), TypeScript compilation and all 362 native tests across 16 suites. The new focused native regression passed 7 tests; its old-source run failed both admission paths with the reported policy error. The additional ledger isolation regression also passed.

Candidates:

- Mac: `/Users/thomasamosson/.local/share/omc-runtime-kit/runtimes/20260921-015456-48bfdc0a/candidate.json`.
- DigitalOcean: `/root/.local/share/omc-runtime-kit/runtimes/20260921-015451-054a82bf/candidate.json`.

The user confirmed all teams were finished and explicitly requested activation on both hosts. **Both candidates above are now active**, with implementation commit `539391118a7baf9bfb42b081771f3e90e6000947` published to `main`. Canonical sources are `/Users/thomasamosson/jan25/omc` and `/root/jan25/omc`. These candidates include and supersede the earlier staged delivery/privacy builds. New `omc` sessions pick them up; no host reboot is required.

Both installers and activations succeeded; `omc --check` exited 0 on each host with `Supervised OMC runtime and shared worker profiles verified.` Selected manifests, compiled concurrency policy, complete candidate hashes and current source identity were checked. Maintenance blockers were empty. No user session was killed and no product worktree was cleaned. Existing untracked Mac `redline/` and droplet `.codex/` / `JOURNAL.md` remain untouched.

Deployment proof and final command logs are at `~/.local/share/omc-runtime-kit/deployment-evidence/multiteam-20260921/` on each host (`deployment-proof.json`, `activation.log`, `omc-check.log`). This directory is outside retention-managed evaluation units. The first activation shell command could not open its log because the preceding installation had archived the evaluation folder; it never invoked activation. The successful retry used this stable logging directory. Installation receipts remain in the managed transaction folders; the pre-archive installer stdout capture is not the installation proof.

Verified test-evidence archive IDs under `~/.local/share/omc-runtime-kit/archive/`:

- Mac: `4799552ef6d4b4eacfdbbb2ae204a1a5bb2e04d69fefc31e6450af669b427e5e`.
- DigitalOcean: `d6767aa73585ff36f88f16afbcd0f1b6fd33f355e9099a244531d18f6b7e602d`.

The corresponding `.json` files contain original paths and per-file hashes; `.tar.gz` files contain the preserved bytes. Deployment proof also indexes the archived earlier privacy and delivery-incident evidence. Use `python3 kit.py restore-archive --archive-id <id>` if the original directory is needed, without activating its runtime. Keep later deployment logs outside the collector's inputs.

Remaining validation boundary: no live three-model concurrent completion trial was run in this repair. The reproduced admission failures, native claim/mailbox isolation, ledger ownership controls, built artifacts and installed host checks are verified. O-002's post-implementation contract recovery remains separate and unresolved; do not report it completed merely because B/C can now dispatch.
