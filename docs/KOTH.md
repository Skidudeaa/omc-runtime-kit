# Continuous OMC competition

Use `omc` for a serious feature session. When the outcome has measurable metrics, the lead can operate the standalone Codex hill through `mcp__omc__hill`. The mod is an operator shim: it sends controls and displays journal evidence. The engine continues independently of the Claude session.

The hill needs the project's actual outcome measurements. Starting `omc` opens the operator; it does not invent metrics or automatically launch inference. Ordinary `mcp__omc__work` assignments retain their existing Conductor protocol outside the hill.

## Prepare the two-command contract

Choose a clean, committed project baseline and writable source scope. Preserve existing work when selecting that baseline. Supply exactly two commands:

1. **Metric command:** emits a JSON object containing exactly the declared metric names with finite numeric values. The ordered directions compare lexicographically.
2. **Smoke command:** exits successfully when the candidate is usable for the task.

The command files and inputs are frozen. Scope must exclude those evaluator inputs. The hill has no separate acceptance, falsifier or repeated-sample fields. Static slot constraints inspect Git blobs without launching additional evaluator programs.

For example, adapt the following spec to real commands and existing files in the target project. Both declared values must come from that project's metric program; this example supplies no measurement implementation.

```json
{
  "objective": "Reduce importer latency while reducing source size",
  "scope": ["src/importer.py"],
  "metric_files": ["bench/importer.py", "fixtures/importer.json"],
  "metric_argv": ["python3", "bench/importer.py"],
  "smoke_files": ["scripts/importer_smoke.py", "fixtures/importer.json"],
  "smoke_argv": ["python3", "scripts/importer_smoke.py"],
  "metrics": [
    {"name": "latency_ms", "direction": "min"},
    {"name": "source_lines", "direction": "min"}
  ],
  "timeout_seconds": 300,
  "external_effects": []
}
```

## Operate from Claude Code

Run `omc` in the target project's folder. The lead first reads `mcp__omc__hill` with `operation: "help", request: {}`. A new `start` request supplies `workspace` as the current project’s absolute Git root and combines the contract above with:

```json
{
  "id": "importer-v1",
  "slots": 7,
  "max_launches": 30,
  "max_tokens": 1500000,
  "max_seconds": 3600,
  "runner": "codex",
  "referee": true
}
```

The numbers are explicit example ceilings; choose them for the actual session. `slots` controls concurrent remote inference and has no CPU-derived default. Codex uses the session’s selected builder model and effort, defaulting to Astra/medium for direct CLI starts. `model` and `effort` can explicitly override them. Launches, reported tokens and elapsed time have separate limits. Interrupted usage retains its token reservation; complete usage returns unused reserved tokens. A provider reaching its reserved slice stops the run as `budget_exhausted`, even if the aggregate ceiling has headroom; that event is not evidence of stability.

Open `/omc` for the champion, epoch, measured values, active entrants and fresh-loss count. Use hill `status` for the journal's fuller evidence. `start` with the same id resumes the saved run without resetting its budget. `stop` signals owned cancellation and cleanup. After the engine is stopped and cleanup completes, `close` releases its reserved scope and creates a champion delivery branch. The returned delivery workspace and commit are the result to inspect.

## Operate from the CLI

The installed mod uses the immutable active candidate. To run its same engine directly, resolve that candidate once:

```sh
OMC_KOTH_ENGINE=$(python3 -c 'import json,pathlib; p=pathlib.Path.home()/".local/share/omc-pair/candidate.json"; print(pathlib.Path(json.loads(p.read_text())["root"])/"koth.py")')
```

Save the two-command contract outside the project as `/tmp/omc-koth.json` (or commit it into the seed), then start with explicit ceilings:

```sh
python3 "$OMC_KOTH_ENGINE" start --id importer-v1 --workspace "$PWD" --spec /tmp/omc-koth.json --slots 7 --max-launches 30 --max-tokens 1500000 --max-seconds 3600
python3 "$OMC_KOTH_ENGINE" status --id importer-v1 --workspace "$PWD"
python3 "$OMC_KOTH_ENGINE" stop --id importer-v1 --workspace "$PWD"
```

Wait for `status` to report the terminal phase and completed owned cleanup before closing:

```sh
python3 "$OMC_KOTH_ENGINE" close --id importer-v1 --workspace "$PWD"
```

The start response also gives `run_dir`; `--run-dir /absolute/run/path` can identify the run for later controls. Use `--model` and `--effort` for explicit challenger configuration or `--no-referee` to disable tie refereeing. The engine uses the same host's Codex and Claude authentication. Connecting with `ssh digitalocean` and running these controls on the droplet places execution there.

## Competition rules and proof limits

Every challenger starts from the original **seed commit**. Its rival packet contains the current champion's actual diff and measurements plus dead mechanism summaries. Slot contracts rotate through:

- Half the champion's nonblank scoped lines.
- No imported module identifiers beyond the seed.
- Removal of a named layer.
- Reversal of a named call edge.
- Twice the primary metric's performance.

Constraints carry concrete bounds or source anchors. Unsupported or impossible anchors advance to a feasible constraint. Named Python definitions and call edges, whole module paths, and Python/literal JS/TS imports support static checks. They establish those concrete changes; they do not prove an abstract architectural claim. Mechanism identity uses a normalized structured declaration. Repeated eliminated declarations and identical source trees are rejected before measurement; a renamed description plus differently written code can still express the same idea. Semantic mechanism identity remains a limitation.

Completion drives decisions. A winner is promoted before the next entrant starts; other in-flight entrants continue. A late candidate can still beat the current champion. Only a loss whose `spawn_epoch` matches the champion's epoch at decision counts toward stability. The stopping threshold is K = slots + 2, so seven explicit slots need nine fresh consecutive losses. Infrastructure faults and stale losses do not establish stability.

An exact tie across all ordered metrics may invoke read-only Opus. Its verdict is pinned to both commits and the champion epoch. A changed champion invalidates that verdict; the engine compares cached measurements again without rescoring. Failed refereeing keeps the champion. A referee cannot edit candidate source.

The append-only journal records decisions and supports replay. The engine owns its candidate branches. Captured source commits and receipts precede decisions; owned worktrees and branches are then deleted. Untracked build and cache files outside source scope stay disposable; only scoped source enters the capture. Native mod checks establish forwarding and drawing. An actual engine run's journal, command evidence and delivery commit establish what happened in that run; the metric and smoke commands determine the practical limits of the claimed result.
