# Redline becomes OMC's acceptance discipline

The user-supplied `redline/` material is design input, preserved in the canonical checkout. Its scripts have not been installed or run against user repositories.

## Decision

Keep one launcher, one work ID, one attempt budget, one journal and one completion decision. Put the Three Pillars in the existing coordinator/worker protocol. Extend the existing fixed acceptance contract with named falsifiers, immutable verification inputs, clean test environments, and per-check evidence. `step check` is the tripwire; `step complete` remains the only supported completion transition. There is no second commit gate, override variable, global charter installer, or separate arena lifecycle.

Existing journals remain recoverable with their original contracts. New contracts automatically protect the initial acceptance inputs, existing adversarial tests and test configuration. Additional falsifiers are explicit argv commands with invariant descriptions and pinned files. Keep arbitrary languages and existing project tooling; do not require Python/mypy for Swift or Node work.

## Findings in the supplied harness

- Its installer rejects Git worktrees because `.git` is a file there. The cage's `.git/cage.log` also disappears in that layout.
- Removing quoted strings before inspecting shell flags misses quoted `--no-verify`. Regexes cannot enforce arbitrary interpreted programs or later interactive shell input.
- `--noconftest` and `-c /dev/null` do not clear inherited pytest plugins/options. Hashing only the test leaves configuration and helper dependencies mutable.
- Environment overrides are not human identities. OMC will use its existing audited ambiguity amendment, preserving failed attempts and old contracts.
- A green working tree does not establish that a committed artifact was checked. OMC must compare scope against the registered baseline, including committed edits, and bind proof to the actual checked tree.
- The arena resets its cheat log and uses permissive model launches. Reuse OMC's isolated evaluation lifecycle and retain evidence instead.

## Implementation and proof

1. Extend the ledger's fixed acceptance contract and runner, preserving revision/claim/recovery rules. Record independent stage outputs, timeouts, launch errors and integrity failures as durable failed proof.
2. Add an OMC-scoped early cage using the same contract. Normalize worktree paths and patch targets; reject obvious bypasses and protected writes. Log bounded metadata and input hashes, not raw potentially sensitive shell arguments.
3. Freeze the new modules in candidate manifests. Inject the cage into managed Fable launches; investigate and verify exact Codex hook support before enabling it for Astra. Hooks are an early guardrail, never the sole completion authority.
4. Test tampering, configuration injection, committed scope escape, later source changes, timeout/error recovery, ordinary-session isolation, linked worktrees and existing lifecycle regressions. Stage on both hosts. Do not replace a runtime used by live sessions.

## Enforcement boundary

The same OS account owns the agent, ledger and source. This is not a security sandbox against a malicious process. Machine proof can establish that the pinned checks ran successfully on an unchanged tree; independent review must still assess coverage, test-aware implementations and external behavior. Aggressive implementation stays within the user's authorized scope. A contradiction is grounds for an audited correction, never for weakening a test in the worker branch.

## Review results

The original extracted cage returned exit 0 for the JSON tool request `git commit '--no-verify' -m test` in an isolated temporary repository. The Git command itself was never executed. Extracted cage SHA256: `d2989f55921748bd82137d4b408938ed55625018c62b0d3c052c114cacbc7615`.

The installed Mac Codex worker and Fable both exercised the candidate hook: an ordinary printf succeeded; quoted Git bypass and a fixed-file edit were denied. Four refusal records and the unchanged acceptance file were verified under `~/.local/share/omc-pair/evaluations/cage-20260920-173813/`. This is live provider-hook proof, not a full worker claim/completion cycle or a performance comparison.

Codex admission uses its native `hooks/list` API to discover the exact current hash, applies invocation-only trust to OMC's frozen hook, and confirms the result before launching. It disables unrelated non-managed hooks only in that worker invocation; administrator-managed hooks remain. No hook trust bypass flag or persistent trust edit is used. See the [official hook semantics](https://developers.openai.com/codex/hooks).

The storage-outage arena is now a fixture in `workflow/effort_eval.py`, using the normal registration/claim/check/completion/cleanup machinery. It asserts parsed JSON records rather than substring presence, exercises Unicode and embedded newlines, checks independent queued payloads and duplicate close, and rejects false success when both destinations fail. Independent review uses intermittent failures and a different batch. No line-count limit or permissive model-launch shortcut is imposed. A single successful trial does not establish a model or prompt advantage.

The corrected release also completed a full live Mac cycle on the first attempt with acceptance, independent review, closed claim, worker shutdown, and zero cage refusals. Cross-host suite results and retained evidence paths are recorded in the [native integration handoff](HANDOFF-2026-09-20-NATIVE-REDLINE.md). The droplet release is staged pending closure of existing user sessions.
