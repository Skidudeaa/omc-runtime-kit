# OMC execution authority and acceptance recovery — September 21

## Latest activation: prompt consistency correction

Follow-up commit `967eec8` fixes a stale sentence in the deployed coordinator that still called two attempts a hard budget. The preceding cleanup claim was too broad: the runtime had the new behavior, but one lead instruction contradicted it. The sentence now delegates to the registered contract's budget. Two unused skill-prompt patch blocks (128 lines) were removed; `finalize_candidate` already generates both overlays from the canonical coordinator. A direct rendered-output comparison confirmed no other instruction change from removing those blocks.

This correction is committed, pushed and active on **both hosts**. The active paths below supersede the initial rollout paths later in this document:

- Mac: `/Users/thomasamosson/.local/share/omc-runtime-kit/runtimes/20260921-043814-aa76e577/candidate`.
- DigitalOcean: `/root/.local/share/omc-runtime-kit/runtimes/20260921-043843-aef1b370/candidate`.

Both native builds passed all 362 tests across 16 suites and TypeScript compilation. Both installed checks passed; deployment proof verifies source identity, candidate hashes, the generated worker charter and removal of the contradictory lead sentence from the coordinator and both skill overlays. Logs and proof: `~/.local/share/omc-runtime-kit/deployment-evidence/charter-consistency-20260921/` on each host. The first Mac activation refused a live runtime-owner PID; a later inspection found no blocker, and activation then succeeded without killing a process or bypassing the maintenance gate. Its refusal log is retained as `activation-first-attempt.log`.

Assessment boundary: the runtime now permits immediate execution and audited correction, but still requires fixed, mechanically checkable implementation assignments. That restriction can bias the lead toward prematurely narrow tasks. There is no live evidence yet that the revised charter reliably produces ambitious alternatives or reduces decision-wait time. The next real task should assess that behavior; passing instruction/build checks does not establish it.

## What changed

The prior workflow required an initial consultation/continue/ack exchange even when the lead had already assigned the work, imposed two attempts on everything, and refused to correct a bad acceptance check after implementation had been authorized. Global instructions also retained a two-worker cap after the native single-team lock had been removed. These restrictions caused useful work to wait or become permanently stranded.

New registrations default to `execution_mode=autonomous`. A fresh binding's first claim enters `working`; the worker can inspect, choose a design and implement immediately within the registered assignment. `consult-first` is available for a real unresolved decision. Consultation still pauses its step, and reclaimed/adopted claim generations require a fresh decision. Completion still requires passing proof, finish acknowledgement and the native transition.

New registrations have an optional positive `attempt_limit`, defaulting to no fixed cap. Each revise/replacement still needs a classified failure and recovery decision, and attempts remain monotonic. Existing records without the new fields retain consult-first and their original two-attempt ceiling. Explicit limits are not reset by correction, replacement, new teams or worktrees. The historical effort-comparison runner now explicitly requests its original consultation mode and two-attempt budget.

`amend-contract` now accepts an acceptance-only correction after implementation authority when a completed independent read-only review approves that exact corrected baseline. It preserves the failed worker checkpoint and original contract, records the review, snapshots corrected protected files and invalidates old proof/decisions. The original worktree is untouched. The replacement uses the same work ID and the next attempt. The narrower pre-implementation correction remains available for eligible old records. Missing historical HEAD or native termination evidence remains a recovery limitation.

The lead, frozen coordinator, worker overlay and skill overrides receive the same `workflow/OPERATING_CHARTER.md`. The installer/build pins its contents; source identity now includes global coordinator instructions too. Stale initial-consult, two-strike and global two-worker instructions were removed from the live prompts and throttle messages. The charter encourages replacing internal designs, taking ambitious useful swings, treating tests as fallible evidence and discarding procedural busywork. It does not activate OMC in ordinary sessions or grant new external-effect permissions.

## Using it

Start a new `omc` session from the project directory after activation. No new command, override or host reboot is needed. Old sessions keep the runtime/context they loaded. Do not move an active session to a new release underneath its workers.

For a bad check after implementation: retain the checkpoint; close the owning attempt as ambiguity; verify native shutdown; prepare an acceptance-only correction from the original baseline in a clean linked worktree; independently review that exact commit; call `step amend-contract` with workspace, baseline, review_work_id, reason, evidence and rollback; bind a replacement and carry the saved implementation patch forward. Full schemas and limits are in [STEP_PROTOCOL.md](workflow/STEP_PROTOCOL.md#correcting-a-contradictory-acceptance-test).

This enables recovery of the reported class of O-002 failure. It does not modify, approve or integrate the real Noctober patch. Its actual check and evidence still need the project team's review. Named falsifier-only inputs outside `acceptance_files`, changes to scope/argv and exhausted historical attempt budgets are not widened by this API.

## Evidence and rollout

**Active on Mac and DigitalOcean.** Implementation commit `7c36c638a1ce13e369489e6d067797f56f60c742` is published on `origin/main`. Both canonical checkouts contain it. Installation, activation and `omc --check` exited 0 on each host; no OMC sessions or unresolved launch blockers were found, and no user session was terminated.

| Host | Active runtime | Validation |
| --- | --- | --- |
| Mac | `/Users/thomasamosson/.local/share/omc-runtime-kit/runtimes/20260921-042713-fb8074fa/candidate` | 149-test workflow run (5 platform skips), then all 9 focused execution/recovery tests after adding 2 more cases; 94 shared tests (1 skip); TypeScript build and 362 native tests across 16 suites |
| DigitalOcean | `/root/.local/share/omc-runtime-kit/runtimes/20260921-042858-d228cf36/candidate` | Full 151-test workflow suite; 94 shared tests (2 platform skips); TypeScript build and 362 native tests across 16 suites |

`deployment-proof.json` on each host verifies all candidate hashes, matching source identity, the active release receipt, absence of maintenance blockers and the same charter in installed `~/.claude/CLAUDE.md`, frozen coordinator, both skill overlays and the generated compiled worker prompt. Logs are hashed in that proof.

Canonical sources remain `/Users/thomasamosson/jan25/omc` and `/root/jan25/omc`; launch wrappers remain `~/.local/bin/omc`. The existing repair worktree was reused on each host. Unrelated Mac `redline/` and droplet `.codex/` / `JOURNAL.md` remain untouched. No product worktree, patch or task ledger was changed.

The central regression creates a correct `answer = 42` implementation that a bad textual assertion rejects. It preserves the failed patch, reviews a correction in another worktree, proves the corrected assertion still rejects the original `answer = 0`, reapplies the original patch and completes attempt two. Additional regressions reject wrong-commit, rejected, non-independent or changed reviews and require review even when an autonomous worker found the defect before editing. Tests cover autonomous first claim, consultation on reclaim, retained historical limits and revisions beyond attempt two.

These are real Git/process/acceptance executions with simulated native worker identities, not a live Fable/Astra trial. Native tests cover launch, claim, review, recovery and cleanup plumbing. Passing these checks does not prove that a model follows every prompt or that the broader creative posture produces better product outcomes.

Logs belong under `~/.local/share/omc-runtime-kit/deployment-evidence/execution-mandate-20260921/` on each host, outside the installer's retention-managed evaluation directories. Preserve failed test output and source history; do not clean product worktrees or unrelated files to make deployment pass.

## Next technical work

1. Run one real project assignment through dispatch → autonomous work → check → independent review → integration. Record time spent working versus waiting for decisions, exact reviewed/integrated commits and any false acceptance. Use the outcome to choose the next change; do not add another protocol layer by reflex.
2. Recover the actual bad-check incident with its existing work ID and retained patch. Independently review the check correction against both the allowed Song identity path and the prohibited media-item path. Run the Swift typecheck from the lead against the exact replacement tree; sandbox limitations do not justify pretending a static regex proves compilation.
3. Exercise several independent live teams through completion. Admission/claim/mailbox isolation is tested, but an end-to-end multi-model trial remains distinct. Preserve a failed team's diff while another team finishes.
4. If scope itself repeatedly blocks a better design, investigate an audited ownership-transfer operation on the same work record. Current correction deliberately changes acceptance bytes only; do not conceal implementation or scope changes in that commit.
5. Consider broader falsifier correction only from an actual blocked case. Reuse the existing contract history and review result; avoid a new override mechanism or parallel ledger.
