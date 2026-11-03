# Make observed product behavior drive OMC

Revised October 12, 2026 UTC after the Three Pillars review. This document describes the narrowed first implementation in source and distinguishes it from deferred expansion. Candidate publication and ordinary-task value evidence are separate milestones.

## The change being implemented

Extend the existing direct-build loop with one bounded project-recipe operation:

```text
requested situation → captured source → project recipe → actual observation
→ consequential gap → same-worktree push → repeat observation → deliver and stop
```

The lead chooses a check or product interaction that can resolve a consequential question. The recipe uses existing project tooling. OMC captures the source, command, outputs and declared artifacts, then carries the finding into existing status and continuation. Lead-authored work can use a workspace directly; it does not need a fabricated worker job.

A successful collection does not establish that the feature is good. A recipe's finding and runtime identity remain reported claims. Source application, runtime observation, deployment and owner acceptance retain their distinct meanings.

## Three Pillars scope

- **Raw grounding:** original source and observed behavior can overturn the current approach. A useful check should discriminate between competing explanations or expose a consequential failure.
- **Tollbooth kill-switch:** no mandatory verification phase, generic collector framework, required reviewer or receipt-only rollout. Reuse an existing tool or write one small recipe that earns its cost.
- **Macro-driven execution:** the lead fixes the largest concrete gap within the requested outcome. Missing evidence alone does not manufacture a defect, and passing a process is never the deliverable.

The first implementation permits focused regression checks and scoped development servers. Observation stays within existing permissions and allowance. Processes started for observation must be cleaned up. Do not repeat a check without changed source, new evidence or a discriminating question.

## Request and recipe contract

Use the existing build control in the native mod, or:

```sh
omc build observe --input '{"id":"navigation","outcome":"Selecting a result opens its exact passage","argv":["python3","scripts/observe_search.py"],"timeout_seconds":60}'
```

Supply `id` for a stopped job or `workspace` for lead-authored source. `outcome` and an explicit `argv` string array are required. `timeout_seconds` accepts 1..300 seconds and defaults to 60. A job's existing remaining allowance also bounds observation. `--input -` reads the request from stdin.

The recipe runs in the source workspace with supplied capture paths and identity:

- `OMC_OBSERVATION_DIR`: scoped capture directory.
- `OMC_OBSERVATION_RESULT`: the JSON result file to write.
- `OMC_OBSERVATION_SOURCE_TREE`: the captured starting source tree identity.

The result contract is:

```json
{
  "finding": "contradicted",
  "observed": "Selecting result 17 opened the chapter start instead of passage 42.",
  "runtime": {"target": "http://127.0.0.1:4317", "build_id": "local-preview"},
  "artifacts": ["selection.png", "response.json"]
}
```

`finding` is `supported`, `contradicted` or `inconclusive`; `observed` is required. Optional `runtime` requires `target` and accepts optional `build_id` and `source_tree`. Optional artifact paths must remain relative to and inside the supplied capture directory. Exit zero without a structured result remains inconclusive.

An existing HTTP, browser or CLI tool can supply the recipe. No built-in browser engine or HTTP collector is introduced in this first implementation. Its transcript and artifacts may establish behavior at the observed target, but a reported build/source match is not independent proof that a server ran the pending change.

Source is captured again after the recipe. If source changes during collection or cannot be recaptured, the result is downgraded to inconclusive while the reported finding and evidence remain available. Capture files belong in the supplied observation directory, outside source.

## Evidence and continuation

Capture content identity using the existing source snapshot mechanism. The activity signature based on paths, sizes and modification times remains an activity heuristic; it does not bind evidence to source bytes. Preserve source, command, bounded timing, output, result and artifact references together.

A concrete contradiction enters the next push with the expected result, actual result and evidence reference. Recheck whether it still applies to current source. A supported observation addresses the named scenario on the observed artifact and environment; it does not certify the whole feature. An unavailable tool or inconclusive observation stays an explicit limitation.

Example: search returns a saved item, but selecting it opens a generic page. Record that result, preserve passage identity in the implementation, repeat the same journey, then deliver source and observation links. Stop when no concrete in-scope gap remains. Keep the short decision rationale in the existing conversation and brief.

## Implementation surface

| Area | First implementation |
| --- | --- |
| `workflow/build_observation.py` | Bounded recipe execution, source capture, structured results and scoped evidence |
| `workflow/build_worker.py` | Observe control, job allowance, observation references in status and continuation |
| `workflow/mod_bridge.py` | Existing build transport and observation context, including lead-owned work |
| `mods/omc/hooks/omc.mjs` and types | Observe arguments and compact evidence display in the existing surface |
| Charter, coordinator and launcher | Consistent permission for proportionate product observation |
| Candidate builder | Pin and copy the observation module in full and refresh builds |

Source identity already includes non-test workflow Python. Existing jobs without observations remain usable. Immutable candidates continue to separate checkout edits from installed behavior; active sessions retain their frozen code.

## Focused proof

Use one controlled runtime scenario that fails, produces a useful correction and succeeds after that correction. Exercise the transport and evidence path without launching models merely to test plumbing. Also cover misleading exit zero, exhausted allowance, interrupted collection, artifact boundaries, and lead-authored source without a job where those contracts can invalidate a claim or lose work.

These checks prove the mechanism. They do not establish net value on ordinary tasks. After activation, assess which observations changed consequential decisions, whether the changes resolved the gap, later owner corrections, and the known cost. Remove capture that consumes time without helping decisions.

## Deferred until actual tasks justify them

The broader proposal remains a direction, not the first-release contract: generic command/HTTP/browser collectors, managed browser dependency packaging, device adapters, stable mission-wide event schemas, a decision-history interface, `/omc why`, `/omc value`, cohort dashboards, automatic evidence imports and an improvement-proposal pipeline. Add each only when real work demonstrates a limitation that it would remove.

Existing optional improvement machinery can eventually consume linked failures. Favor a product fix or better recipe when that addresses the cause. Instruction changes require concrete supporting examples and should enter immutable candidates between runs. No automatic comparison campaign is introduced.

Publish a reviewed candidate on Mac and DigitalOcean as a separate rollout. A source check, candidate publication, deployment observation and physical-device result support different claims; report exactly which one occurred.
