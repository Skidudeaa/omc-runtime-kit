# Direct implementation is the default

The build tool exposes `start`, `push`, `challenge`, `diff`, `integrate`, `status`
`stop` and `observe`. `/omc-push [target or id]` queues an implementation continuation in
the current conversation; `/omc-challenge [target or id]` queues a rival
implementation. Both appear as complete commands in autocomplete. The argument
forms `/omc push` and `/omc challenge` call the same handlers. Captured
patches accompany rivals automatically. Push retains source, provider/model/effort and
remaining job allowance; each attempt has separate completion notices. The HUD
shows source activity and delivery. The lead reads actual patches and integrates
useful source while workers continue. See the root README for the CLI contract.

New `omc` sessions use `mcp__omc__build` to launch the configured Codex or Antigravity worker
in an isolated worktree. Use `astra` for GPT-6.3 Astra XHigh and `neon` for Gemini 4 Neon XHigh on the signed-in Google account. A worker can send the lead a discovery and a time-bounded follow-up during the run or at completion. The lead decides whether to commission it. Focused product checks can run through the existing observation tool. The lead builds and integrates alongside workers. Existing
sessions remain on their frozen runtime.

The Conductor and hill documentation below describes explicitly selected
`--workflow managed` and `--workflow hill` modes, not the default.

## Historical workflow reference

# OMC inside Claude Code

OMC's native mod is a thin operator surface for the Conductor and standalone `koth.py` daemon. It issues control requests and displays replayed evidence. The daemon owns candidate execution, scoring, promotion and stopping independently of the Claude session. Codex is the current pluggable CLI runner and uses the saved Astra model unless overridden. Opus is a read-only referee only when all ordered metrics tie exactly.

## Use

Start `omc` from your project. The launcher loads the mod from the same immutable candidate as its Conductor and restores that path when the lead resumes. Open `/omc` to see the mission, current champion and epoch, fixed scores, occupied candidate slots, fresh consecutive losses, eliminated approach count and worker evidence. The compact band shows completed candidates, fresh losses toward the stopping threshold and the champion. It updates every five seconds without a model call.

Tell the lead the result you want and the constraints that matter. It records these with `mcp__omc__mission`, then uses `mcp__omc__work` to add work, inspect evidence, answer consultations, amend contradictory acceptance or cancel an assignment. `work` with `operation: "help"` returns the existing full protocol. The original CLI remains available for diagnosis and integration.

`mcp__omc__hill` controls a completion-driven pipeline. Call it with `operation: "help", request: {}` for the full contract. Its operations are:

| Operation | Result |
| --- | --- |
| `start` | Freeze the contract and detach a bounded pipeline; resume the saved contract when the id already exists |
| `status` | Read measured scores, champion, active entrant and contest state |
| `stop` | Signal the standalone daemon to stop |
| `close` | Deliver the contest result through the engine |

Each challenger starts from the original **seed commit**. The champion's diff and measurements are the rival target; dead mechanisms arrive as summaries. A slot receives a new challenge when its candidate completes. Slot constraints rotate through half the champion's lines, no added dependency, removal of a layer, inversion of data flow, and double the primary metric's performance. Each candidate reports a structured mechanism fingerprint. The contract rejects a repeated eliminated mechanism before scoring.

A new start requires explicit `slots`, `max_launches`, `max_tokens` and `max_seconds` ceilings alongside its workspace, objective, scope, smoke command/files and metric command/files. Scoring consists of the metric command's JSON output, containing exactly the named finite numeric metrics, and a successful smoke command. The ordinary work tool keeps its own registration protocol outside the hill.

Every completed candidate competes against the current champion. A winner is promoted before the next candidate starts; other in-flight candidates continue. Losing candidate branches are removed and their mechanism summaries are retained. Slots determine K = slots + 2; seven explicit slots give K = 9. A loss counts toward K only when the candidate's `spawn_epoch` equals the champion's current `epoch` at the decision. A stale loss cannot prove stability, while a stale candidate can still win. A win resets the count and advances the champion epoch. The pipeline stops after K fresh consecutive losses or when a ceiling is reached.

The runner interface uses Codex with the saved Astra worker model by default. The optional Opus referee reads code only for an exact tie across every ordered metric and performs no candidate edits. Each verdict is pinned to both candidate and champion commits and the champion epoch. If the champion changes during refereeing, discard the stale verdict and compare cached measurements again without rescoring. A failed referee preserves the champion and leaves the pipeline running.

## Operator state

- **Evidence:** mission context names original evidence and the observable outcome. Competitors see the rival diff, measurements and dead mechanism summaries. Work status returns the existing ledger's evidence.
- **Cut waste:** the Conductor sends actionable notices into Claude's native prompt queue. The lead no longer writes shell polling loops or waits for terminal keystroke injection.
- **Continuity:** mission context and the competition contract are recomposed into the lead's system prompt. The standalone daemon retains competition state across mod reload and lead recovery.

The native mod checks verify control forwarding, drawing and reload continuity. Engine evidence establishes how the competition contract behaved in a particular run.

## Implementation and API research

Verified on Claude Code **2.1.287**. Read the [October 1 mods guide](https://claude.dev/blog/getting-started-with-claude-code-mods/) and [Anthropic's published built-in mods](https://github.com/anthropics/claude-code/tree/main/mods). The declarations generated by the installed build in `.claude-plugin/types/claude-code/index.d.ts` are authoritative; they include APIs beyond the published tutorial.

| API | OMC use |
| --- | --- |
| `tool.register` / `tool.call` | Native mission, work and hill tools with JSON schemas |
| `prompt.compose` | Restore current mission context for each composed prompt |
| `prompt.submit` | Queue Conductor notices when Claude can handle them |
| `process.run` | Short argv/stdin bridge calls; no shell interpolation |
| `process.spawn` | Stream long registration and amendment preflights without imposing the ten-minute `run` limit |
| `state.get/set` | Reactive status drawing, retained across hot reload |
| `clock.every` | Refresh and notice delivery independent of model turns |
| `command.register`, `ui.open`, `ui.render` | `/omc`, mission pane and compact status band |

The bridge is `workflow/mod_bridge.py`. Work operations call the existing Conductor functions. Hill operations call `koth.control(operation, request, session_root)`; the drawing uses `koth.summaries(session_root)`. The mod owns no hill lifecycle or arbitration. Native claims, frozen acceptance, worker profiles, subscription routing, explicit user limits and integration receipts retain their existing semantics. An unmanaged Claude session that loads the plugin registers no tools and starts no polling. Closing or reloading the mod does not stop the standalone daemon.

### Notice durability

The launcher assigns a private per-session directory. Conductor notices are atomically written under `notices/`; after `prompt.submit` accepts a notice, the mod writes its acknowledgement under `acks/`. The Conductor records the notice as sent only after that acknowledgement. Pending notices survive mod reload and lead restart. Old sessions keep the original terminal transport; mod sessions use the queue.

This is **at least once** submission: a crash between queue acceptance and acknowledgement may replay a notice. Its stable ID remains in the text. An acknowledgement means Claude's queue accepted the message; it does not prove the model acted on it. The ledger's request/decision/acknowledgement protocol remains the proof of action. Mission updates affect subsequent assignments; existing workers keep their registered contracts.

If the bridge fails, the band says it is unavailable and the pane labels retained rows as stale. No automatic permission or tool-policy rewrite occurs. No separate model API call is used for supervision; a delivered notice can start a normal subscription-backed lead turn.

## Development

```sh
claude plugin validate mods/omc
claude plugin test mods/omc
cd workflow
python3 -m unittest test_mod_bridge test_conductor test_launcher
```

The native test harness covers inactive sessions, argv/stdin separation, mission continuity, bounded pipeline control routing, replayed score redraw, competition context after reload, notice acknowledgement and refusal, bridge failure and pane rendering. Python bridge tests mock only the engine API to verify forwarding and replayed summaries; engine tests prove scoring and lifecycle separately. Generated Claude type declarations are ignored by Git and excluded from frozen source identity.

Build and activate through the normal kit workflow. Merely editing this folder does not update an installed OMC candidate:

```sh
python3 kit.py install --project "$PWD"
python3 workflow/build_candidate.py
omc --check
```

Active sessions retain their prior candidate. The existing maintenance check determines when activation is possible.
