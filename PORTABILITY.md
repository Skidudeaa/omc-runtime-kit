# Supervised OMC on macOS and Linux

The same source tree supports Apple Silicon macOS and Ubuntu x86_64. On both hosts, `omc` starts supervised work, `omc-pair` is a compatibility alias, and `omc --legacy` selects the preserved fallback. Node and Claude come from the host PATH; the candidate wrapper pins the resolved Python interpreter used to build it, avoiding a dependency on a project virtualenv symlink. The supervisor uses the launcher interpreter.

Linux root leads explicitly use `acceptEdits`. Mac lead permissions are unchanged. Linux activation preserves the reviewed root-compatible wrapper as `~/.local/bin/omc-legacy`, hashes it in the runtime lock, and verifies it on subsequent activation. The supervised command never resolves itself as its own fallback.

Linux process ownership uses `/proc/<pid>/cwd`. Worker identity uses the native supervisor's descendant tree and exact NUL-delimited `/proc/<pid>/cmdline`, retaining long executable paths and argument boundaries. This avoids terminal-width truncation of `ps args` inside tmux. A session-owned Linux observer reads this metadata on the host and translates caller PIDs by namespace and process start ticks. Workers communicate through a file mailbox inside the existing narrow pair-ledger write grant, so networking remains disabled and filesystem permissions do not expand. The observer accepts fixed read-only metadata operations, not commands, arbitrary file reads, or signals. If it is missing or stops responding, worker operations fail closed. Like the step ledger, it assumes cooperative same-user agents; it is not a malicious-agent security boundary. Mac keeps its sandbox-compatible process helper and separately pinned Codex/code-mode-host bundle.

Provider shutdown can remove a pane before an owned-pane kill. The supervised runtime rechecks liveness after that race, accepts a confirmed dead pane, and preserves state if the probe remains unknown. It does not assume every kill error means success.

## Validation — 2026-09-18

| Check | MacBook | DigitalOcean |
| --- | --- | --- |
| Shared runtime Python tests | 53 pass | 53 pass |
| Workflow Python tests | 61 pass, 2 Linux-only skips | 63 pass |
| Rebuilt native runtime tests | 131 pass | 131 pass |
| Installed runtime / candidate integrity | pass | pass |
| Legacy command resolves without recursion | pass | pass |
| Activation rollback and reactivation | Prior release coverage; activation checked | passed on the actual host |

A real Linux Fable-high / Astra-medium run completed the event-normalization fixture on its first attempt. The journal recorded claim, consultation, acknowledged continue, step-ready, independent acceptance, acknowledged finish, and native completion. Reconstructing the accepted checkpoint in a separate worktree also passed the withheld tests. The lead ran for 273.76 seconds; launch through collection/review took 287.77 seconds. This is functional portability evidence, not a performance comparison.

Actual worker argv confirmed `medium`, `service_tier="default"`, `features.fast_mode=false`, and `workspace-write`. Native terminal evidence confirmed `cleanup_verified` and `child_reaped`; worker PID 1338809 and supervisor PID 1338779 were absent, the evaluation tmux session ended, and the observer record was removed. Shutdown retained the dirty worktree with `worktrees_preserved`, deliberately preserving the uncommitted solution. All five pre-existing Blink sessions remained.

Private raw evidence: `/root/.local/share/omc-pair/evaluations/linux-port-verified-20260918-230738/events-omc-pair/` (`result.json`, `steps.json`, `effective-worker.json`, `shutdown-proof.json`, and the native journal). A compact repository record is [evidence/portability-validation.json](evidence/portability-validation.json). No new paid Mac trial was run; Mac evidence is regression/build/integrity coverage.

After the live run, the final builder additionally resolved the Python executable symlink, removing dependence on an unrelated project virtualenv path. The final candidates were rebuilt with the same runtime code and all native tests; the model-driven run above used the preceding candidate with identical observer/gate logic.

## Live Linux diagnostics

The first bounded disposable-repository run launched a real Fable lead and medium Astra worker. Claim was correctly blocked because terminal width truncated the old Linux process inspection before the effort override. Direct procfs inspection confirmed the intended medium effort and default service tier. The evaluator stopped this diagnostic through native shutdown and terminated its headless lead; native terminal evidence proved provider cleanup and the gate recorded an environment failure before claim. Its costs and evidence remain under `/root/.local/share/omc-pair/evaluations/linux-port-20260918-225200/` and are excluded from performance comparisons.

An isolated pane experiment also reproduced `owned_pane_membership_unverified` after the provider had removed its pane, while an independent probe reported dead. The shutdown-race fix has tests for both confirmed-dead and still-unknown outcomes. The second diagnostic confirmed successful native shutdown with the fix, but exposed the Linux sandbox PID namespace: sandbox PID 2 cannot identify a host worker directly. Its evidence remains under `/root/.local/share/omc-pair/evaluations/linux-port-final-20260918-225814/`. No solution was accepted. A no-model Codex sandbox probe then verified that the observer resolves the real host PID/start identity while networking remains disabled. The completed-task trial uses a fresh fixture after both fixes.

## Boundaries

This is an adaptation of the existing installed stacks, not a clean-machine installer. The host must already have compatible pinned OMC clients, provider logins, Node, Python 3.11+, tmux and the plugin build dependencies. Mac still uses Codex 0.155.0-alpha.9.2; Linux still uses Codex 0.154.0. No credentials are copied between hosts.

Worker reasoning settings remain medium for supervised implementation, high for the lead and justified exceptions, and xhigh for explicitly requested independent review. Fast mode is disabled and the service tier remains default on both hosts. Linux deployment does not change unrelated droplet services or tmux sessions.

A bounded single-worker fixture cannot certify long-running recovery, multiworker contention, all projects, or a better reasoning-effort policy. Native lease and acceptance safeguards remain in force; uncertain state is preserved for inspection.
