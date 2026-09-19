# Live workflow evaluation — 2026-09-18

The effort policy remains experimental. Passing runtime tests is not evidence that medium-first saves time or tokens on repository work.

## Method

`effort_eval.py` prepares separate clean, committed copies of fixed Python repository fixtures. The real Fable 5.1 high lead runs one native Astra worker per arm through the frozen B runtime, with `omc-pair/medium` or `omc-routine/high`. The running worker's argv supplies the observed effort; requested profiles alone do not qualify.

Both arms receive the same brief, scoped implementation files, and fixed visible acceptance. After native completion and shutdown, the evaluator reconstructs the durable checkpoint in an independent worktree and runs withheld checks fixed before launch. Raw provider usage, lead time, native state, step events, checkpoint diffs and changed terminal screens remain outside Git under `~/.local/share/omc-pair/evaluations/`. Missing usage is null, never zero. Total tokens include input, cached input and output; they are a workload count, not billed dollars. Raw cached context can dominate that total. Provider pricing and actual cost are not inferred from it.

The first pilot uses event normalization: input preservation, source-qualified duplicate identity, first occurrence, UTC conversion and stable chronological ties. A settings-merging fixture and reversed arm order are also available for replication. The pilot uses medium first and high second; that order is another limitation. A single matched pair cannot establish an effort policy; larger tasks, retries, two-worker contention, recovery and delayed post-acceptance failures need separate evaluation.

## Startup diagnostics

Initial runs did not reach an accepted change and are excluded from the effort comparison. They exposed real infrastructure defects, not reasoning-effort failures:

- Generated worktree AGENTS.md needed validation against native metadata before admitting it as runtime scaffolding.
- Fresh fixture repositories required narrowly scoped Codex trust.
- Rebuilding from installed plugin source reverted a fix present only in its compiled runtime. The builder now restores and pins the kit's reviewed source archive before applying the B patch.
- The isolated Codex executable was missing its code-mode companion. The kit now captures, pins, verifies and startup-probes both executables together. The worker could previously answer but could not use tools.
- The worker waited for a binding while synchronous team launch waited for startup task/status evidence. The B inbox now requests truthful waiting-for-binding status before any wait; the lead starts launch asynchronously and binds during startup. Implementation trials explicitly select the executor role.
- Native launch metadata identifies the containment shell, not necessarily Codex. The gate locates the actual worker and effort through the bounded parent chain using a sandbox-compatible process helper.
- Native completion of broad tasks requires a plain-text delegation-compliance line; a checkpoint JSON alone did not satisfy it. Completion now records why nested workers are prohibited, plus independent acceptance evidence.
- Native launch retirement removes current.json. Startup failure recording now accepts an unambiguous retired attempt with matching identity, terminal cleanup proof and no live PID; ambiguous histories remain held.

These diagnostic costs are retained in raw results. They are development costs, not silently discarded failures of a frozen, functioning policy. The pilot starts afresh after the fixes; it cannot estimate deployment-wide reliability from this small sample.

## Results

One matched pair on the event fixture, fresh sessions and separate repositories, no evaluator intervention in either successful arm:

| Observed worker effort | Native completion | Withheld review | Attempts | Full elapsed | Lead tokens | Worker tokens | Total tokens |
|---|---|---|---:|---:|---:|---:|---:|
| medium | passed | passed | 1 | 252.7 s | 853,694 | 709,420 | 1,563,114 |
| high | passed | passed | 1 | 220.6 s | 698,292 | 1,109,716 | 1,808,008 |

**Inconclusive for policy:** medium used 13.5% fewer total tokens but took 14.6% longer. Both produced accepted changes in one attempt and passed the fixed withheld review. There were no detected post-acceptance failures on these checks; that is not a longitudinal defect-rate measurement. Baseline A remains high; B medium-first remains an explicit experiment. The data do not meet the policy's requirement for lower total time and usage.

Full elapsed is derived from the recorded launch timestamp through the original result-file write timestamp, including collection and independent-review reconstruction. `pilot-summary.json` preserves both timestamps. The original raw result files retain their narrower timing field: 250.85 s for medium and 220.03 s for high, covering lead execution through shutdown plus the withheld test command. The harness now directly records full elapsed on future runs. Fixture preparation is excluded from both arms.

Both native shutdowns stopped the workers and retained their uncommitted worktrees/state rather than deleting useful output. The evaluator rebuilt each solution from the durable checkpoint in a separate review worktree. No solution was committed, merged or deployed.

Evidence: `~/.local/share/omc-pair/evaluations/pilot-20260918-214319/pilot-summary.json`, and each arm's `result.json`, `steps.json`, `lead.jsonl`, `terminal-evidence.jsonl`, `post-acceptance-output.txt`, and repository `state/pair-ledger` evidence. Candidate: `staged-20260918-214224/candidate`.

The separate A-versus-B behavioral experiment, reversed-order replication on the settings fixture, actual recovery/adoption, multiworker contention and live throttle-response trials remain unrun. The runtime gate has 52 Python tests and the rebuilt candidate has 113 native tests; those do not substitute for these behavioral trials.
