# Gitlink acceptance repair — September 20, 2026

Production fix: `217ba91` (`Fingerprint gitlink checkouts without blocking acceptance`). Published on GitHub main. The Mac has activated the fix. DigitalOcean has built and tested it in an isolated review checkout; activation is deliberately pending because the user authorized leaving its live sessions/workers running.

## Cause and correction

The installed `tree_hash()` treated every tracked directory as unsupported. Noctober has two Git index entries of mode `160000`: `mcp-servers` and `mcp-servers-repo`. Running the installed fingerprint against the actual checkout reproduced `unsupported acceptance input: mcp-servers` even though general `omc --check` passed.

The fix fingerprints gitlink index commit IDs and, for initialized checkouts, recursively fingerprints their actual contents and HEAD. It distinguishes missing and empty uninitialized submodules, as created by native Git worktrees. Dirty tracked files, nonignored untracked files, changed checkout commits, staged gitlink identities, and nested gitlink edits affect the result. Ordinary directories replacing tracked files still fail closed. Gitlinks are not silently skipped.

## Mac: active and verified

- Canonical source: `/Users/thomasamosson/jan25/omc`.
- Active runtime: `/Users/thomasamosson/.local/share/omc-runtime-kit/runtimes/20260920-154628-9c5754b8/candidate`.
- The user authorized closing the idle Noctober OMC session and trusting the exact existing clone. The tmux session had already ended when activation began. Existing Claude transcript references were recorded; no transcript or ledger was deleted.
- Exact trusted baseline: `/Users/thomasamosson/jan25/Noctober24_UNBLOCKED/.omc/baselines/reading-proto-b-20260919`. No parent or broad temporary-directory trust was granted.
- The active frozen runtime computes stable fingerprints for both the main Noctober checkout and that baseline. Both pass frozen `step preflight`, and public `omc --check` passes.
- The original Reading and hero-polish ledger hashes are unchanged. Reading `reading-proto-1a` is still **failed, revision 3, attempt 1**. No worker was launched or attempt spent by this repair.

Start a new `omc` session to receive the repaired runtime path. Resume the existing baseline and work ID through the normal recovery/binding protocol, with its remaining attempt; do not create a fresh journal or reset history. General runtime readiness does not waive claim, recovery, scope, or acceptance requirements. Product/branch decisions remain the project owner's decisions.

## DigitalOcean: tested and staged, not active

- Canonical checkout and running sessions remain on the prior production source (`efc4929`).
- Review checkout: `/root/jan25/omc-gitlink-acceptance`, at `217ba91`.
- Staged manifest: `/root/.local/share/omc-runtime-kit/runtimes/20260920-154655-cd7dde3f/candidate.json`.
- All 109 workflow tests and 222 native runtime tests passed there.

After the owner finishes the live sessions, update the canonical checkout from GitHub main and activate that staged manifest with `python3 workflow/build_candidate.py --activate-staged <manifest>`. The normal activation guard must pass. If production source has changed since this repair, rebuild rather than bypassing source identity verification. Do not replace manifests or patch a running frozen runtime by hand.

## Verification

- Mac: 109 workflow tests (five platform skips), 93 shared tests (one platform skip), 222 native tests passed.
- Five added gitlink regressions cover initialized contents/index changes, empty submodules in real linked worktrees, nested gitlinks, unsupported ordinary directories, and step acceptance/completion with post-acceptance mutation rejection—even when Git's submodule-ignore configuration hides dirt from ordinary status.
- Frozen-runtime verification passed on the real Mac checkout and existing baseline, with source/candidate integrity verified.
- No new model-driven application implementation or live forced-recovery test was performed. The earlier droplet model-driven proof applies to its unchanged prior runtime.

Private evidence: `.state/gitlink-repair-20260920/` in the canonical Mac checkout and both review checkouts. Mac `verification.json` records the active paths, actual workspace fingerprints, preflight results, original ledger preservation, and remaining Reading attempt. The Codex configuration backup is private and must not be committed.
