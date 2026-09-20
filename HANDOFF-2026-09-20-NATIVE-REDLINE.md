# Native Redline integration — September 20, 2026

OMC now carries Redline's working charter, fixed falsifiers and early anti-tamper feedback in its existing supervised workflow. There is one launcher, work ID, revision stream, attempt budget, acceptance proof and completion transition. The user still runs `omc` in the project they want to work on.

Implementation commits: `4ec5acb` and `9385b65`. Original user-supplied files in the canonical Mac checkout's `redline/` directory were preserved and were not installed, rewritten or committed as part of the integration. [The review and decisions](REDLINE-INTEGRATION-2026-09-20.md) explain why the standalone installer was not reused unchanged. [The README](README.md#how-redline-fits) is the everyday explanation; [the protocol](workflow/STEP_PROTOCOL.md) gives exact command schemas.

## What changed

- The coordinator and worker instructions use the Three Pillars within the user's authorized scope. A ready artifact prompts verification; prose never substitutes for passing proof.
- `step register` retains original verification inputs and can enroll named falsifiers. Existing journals remain readable without changing their contracts. The audited ambiguity amendment and two-attempt budget remain intact.
- `step check` runs separate bounded processes with explicit results, output hashes, and sanitized test environments for new contracts. It preserves stable executable entry points and rebases repository-local runners into the bound worker checkout. Launch failures, timeouts and integrity errors become durable failed results rather than stuck pending checks.
- Scope checks include committed changes relative to the baseline. Existing adversarial files and verification configuration cannot silently become a different judge. Test and source integrity are rechecked before completion.
- Fable receives a session-only hook. Astra uses its installed CLI's native hook metadata to apply exact invocation-only trust to OMC's frozen hook. Unrelated non-managed hooks stay disabled in the worker; administrator hooks remain. No global hook trust bypass is used.
- The cage checks file/patch targets and recognizable shell writes and bypasses. It records bounded refusal metadata and input hashes in `pair-ledger/cage.jsonl`. A session journal index follows separate baseline clones. This is an early guardrail, not a hostile-code sandbox.
- Launch prompts/settings are passed through private session launch files, avoiding tmux's command-size limit. Hook Python commands preserve the stable provider path instead of pinning a disposable Homebrew keg.
- The storage-outage arena is part of the existing evaluation harness, with an independent held-out review, bounded review execution and retained refusal counts. It does not create another runtime or done flag.

## Verification

Mac: 134 workflow tests (5 platform skips), 94 shared-runtime tests (1 skip), and 222 native tests passed. Linux: 134 workflow tests (no skips), 94 shared-runtime tests (2 platform skips), and 222 native tests passed in the isolated review checkout. Both candidate manifests match the final implementation source identity; native Codex hook admission passed on both hosts.

Live provider probes on both hosts allowed ordinary work and denied quoted `git commit '--no-verify'` and fixed acceptance edits. Files were unchanged and denials were logged. The first Linux Fable probe inherited root-incompatible permissions from its standalone invocation; rerunning with OMC's existing `lead_permissions()` succeeded. No production permission policy was weakened.

Evidence directories:

- Mac provider probes: `~/.local/share/omc-pair/evaluations/cage-20260920-173813/`.
- Linux Astra probe: `/root/.local/share/omc-pair/evaluations/cage-20260920-174742/`.
- Linux Fable probe: `/root/.local/share/omc-pair/evaluations/cage-20260920-174920/`.
- First complete Mac cycle: `~/.local/share/omc-pair/evaluations/redline-live-20260920-174531/durability-omc-pair/`. It completed at revision 15, attempt 1, in 282.1 seconds; acceptance and independent reconstruction/review passed, the native claim closed and worker PID 11967 exited. Its two cage false positives were reproduced and fixed in `9385b65`; they remain in the original evidence.
- Corrected-release cycle: `~/.local/share/omc-pair/evaluations/redline-final-20260920-175435/durability-omc-pair/`. Completed at revision 15, attempt 1, in 297.6 seconds through lead exit. Acceptance and independent reconstruction/review passed; the native claim closed, worker PID 77640 exited, the evaluation session disappeared, and the cage recorded zero refusals. `lifecycle-proof.json` records these checks and hashes the raw result files. The reconstructed implementation was reviewed for test-harness detection; none was found.

These are bounded functional trials, not a long soak or proof that one model/effort policy is superior. Source can still recognize tests, and arbitrary code under the same OS account can evade syntax inspection. Review coverage, the actual diff and any refusals.

## Host state

Mac source: `/Users/thomasamosson/jan25/omc`.
Mac active candidate: `/Users/thomasamosson/.local/share/omc-runtime-kit/runtimes/20260920-175203-44e98301/candidate`.
`omc --check` passed after activation. Existing user permission rules and original Redline source files were retained.

Linux review source: `/root/jan25/omc-native-redline`, detached at `9385b65`, clean. The parent checkout locally excludes that review directory to avoid accidental gitlink staging. Linux staged candidate: `/root/.local/share/omc-runtime-kit/runtimes/20260920-175301-7f7c62ea/candidate.json`.

The canonical Linux checkout `/root/jan25/omc` and its live runtime have deliberately not been changed while two existing OMC lead sessions remain open. Their session names at inspection were `omc-pair-1c05899680-20260920-154420-7b91b4` and `omc-pair-b50560e277-20260920-150832-b9b853`. Preserve them unless the user authorizes closing them. Their unrelated `.codex/` and `JOURNAL.md` changes remain untouched.

After the existing Linux sessions close: fast-forward the canonical source to the published main, run `python3 kit.py install --project /root/jan25/omc`, activate the staged manifest with `python3 workflow/build_candidate.py --activate-staged <manifest>`, and run `omc --check`. Activation rechecks source identity, candidate hashes and live-session blockers. Do not force around that check.
