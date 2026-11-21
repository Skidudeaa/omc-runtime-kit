# OMC: ambitious feature sessions

Invoke `omc` when you want a serious feature, difficult problem or architectural leap. The Claude lead and Codex workers develop independent reasoning, challenge each other's assumptions and compete with working alternatives when the route matters. The lead turns that collaboration into a delivered result. Raw evidence decides the approach. The default workflow builds product source directly and uses bounded checks or product interactions to resolve consequential uncertainty.

OMC is installed on your Mac and DigitalOcean droplet. **You do not need a separate Bash script.** Start it with a terminal command from the project you want to work on.

## Default execution

`omc` now exposes `mcp__omc__build`: direct Codex implementation in an isolated
worktree, with source and receipts retained when the operator exits. There is no
acceptance registration, reference implementation, scoring setup or required
review before dispatch. The lead implements and integrates alongside workers.
Focused checks, regression tests and scoped development servers are available
when they serve the requested outcome. Observation stays within existing
permissions and allowance; it adds no universal verification phase. Unexercised
behavior is reported as unverified.

Use `omc --workflow hill` or `omc --workflow managed` only to explicitly select
the older workflows. Running sessions retain their frozen instructions; plain
`omc` reattaches to them. New sessions use the new default.

CLI access: `omc build start --input '<JSON>'`, `omc build status`, and
`omc build stop --input '{"id":"…"}'`. Start requires `workspace`, `objective`
and `scope`; optional `brief`, `seed`, `model`, `effort`, `max_tokens` and
`max_seconds` customize the job. The committed seed defaults to HEAD; unrelated
uncommitted owner changes stay untouched. Plain directories and repositories
without commits also work: omit `seed`, and OMC captures current non-ignored
files into a private Git store under the job directory. It respects `.gitignore`
and keeps the project directory, Git index and history unchanged. No project
`git init` or baseline commit is required. Folder rivals reuse the original
snapshot; integration refuses to overwrite paths changed since that snapshot.
Defaults per job: selected model and
effort (Astra 6.2 high, Neon xhigh, Argon high or Sol medium), 30 minutes and 2 million allowance-charged tokens. Jobs retain
source in `~/.local/share/omc-build/jobs/<id>/tree` for operator integration.

### Subscription-backed workers

New direct builds default to GPT-6.2 Astra at high effort through the ChatGPT-backed Codex CLI. Select Gemini 4 Neon XHigh with `neon`. OMC runs the signed-in Antigravity CLI (`agy`) from the job's isolated worktree. It checks the requested model in the account catalog, requires AI Credit Overages to be disabled and rejects a configured API provider. The worker's source, observations and delivery use the same build operations as Codex.

```sh
omc --worker-model neon "Implement the requested feature"
omc build challenge --input '{"id":"navigation","model":"neon","target":"Implement the alternative the runtime trace suggests"}'
```

Use the first command for a fresh session or the second for an existing job. `start`, `push` and `challenge` accept provider and model overrides. Omitting them on push or challenge retains the job's selection. Neon resolves to the catalog slug `gemini-4-neon-xhigh`. Exact Neon effort slugs are supported when listed by the signed-in account. The existing `argon` and `sol` options remain available. Antigravity is a direct-build worker. Managed teams and hill runs have their own routing.

### Deploy on the MacBook and DigitalOcean

From the Mac's kit checkout, run `./deploy-mac-and-droplet.command` in Terminal. It targets the current Mac installation and the existing `digitalocean` SSH host with its checkout at `/root/omc`. Each machine builds and tests its own candidate. Shared-profile installation and candidate activation require an idle OMC runtime on that host.

Each host uses its own signed-in clients. If the droplet needs Google authorization, run `ssh -t digitalocean '~/.local/bin/agy'`, open the displayed URL on the Mac with the Google AI Ultra account, and paste the returned code into that SSH terminal. [Google's remote sign-in instructions](https://antigravity.google/docs/install?tab=cli)

On either host, `omc --check` checks Astra against the managed Codex client's model catalog. `omc --worker-model neon --check` checks the signed-in Antigravity catalog for the exact XHigh slug. Both operations run without inference.

### Worker-proposed follow-ups

During a direct build either worker can tell the lead what it discovered, which decision it could change, what experiment would settle it and how many seconds it proposes to spend. The lead sees the proposal in job status and the native OMC view. A useful proposal can be commissioned through the ordinary build controls within the authorized scope and budget. Workers continue their original assignment while the lead considers the proposal.

Use separate `start` jobs with the same committed seed for an independent comparison. Use `challenge` to give a new worker the current patch as evidence, `push` to continue a stopped writer in its original worktree, or `observe` to run a project-specific check.

### Push an implementation further

Inside an OMC-launched Claude Code session, **`/omc-push`** asks the lead to inspect the current source,
identify the largest concrete gap within your objective, and continue its
implementation. You can name a job and target: `/omc-push navigation connect
the new route to the main screen`. **`/omc-challenge navigation`** asks for an
independent implementation with that job's actual diff as rival evidence.
Both are complete command names in autocomplete. `/omc` remains the status
panel; `/omc push` and `/omc challenge` remain compatible argument forms.
These commands queue work in the same conversation with its project, mission,
current jobs and existing decisions. No restated brief or job id is required.
If the lead built the current feature directly, push continues that work in
place; challenge asks the lead to give the rival the current diff and source.
They do not silently change models or effort. Running sessions retain their
loaded command definitions; fresh OMC sessions get newly installed commands.

The same controls are available directly in the CLI:

```sh
omc build diff --input '{"id":"navigation"}'
omc build push --input '{"id":"navigation","target":"Connect the new route to the main screen and remove the duplicate navigation state"}'
omc build challenge --input '{"id":"navigation","target":"Implement a single source of navigation state across the existing entry points"}'
omc build integrate --input '{"id":"navigation"}'
```

- **Push** keeps the same worktree and selected model/effort. Each attempt has
  separate receipts. The original token/time allowance covers all attempts;
  explicit `max_tokens`/`max_seconds` overrides set a new **total** ceiling.
  Time counts active runner execution across attempts, excluding idle time.
  Incomplete token accounting reserves the unreported allowance.
- **Challenge** starts a separate job from the original committed seed, with
  an automatically captured rival patch and receipt. It gets its own allowance;
  the lead must keep combined launches within your overall budget. `start` and
  `push` also accept `rivals: ["job-id"]`. Snapshot refs and patch files retain
  the evidence without changing the worker's Git index or creating commits.
- **Integrate** applies source to the owner's worktree after its writer stops.
  It preserves unrelated work, refuses overlapping owner changes and instruction/
  security-file changes, and does not stage or commit. Subsequent deliveries
  apply the advance beyond that job's previous integration. Read the patch first.
- **Progress** shows changed implementation paths, delivery and remaining
  allowance. Filename classification measures activity, not quality or whether
  the feature is wired correctly. After five minutes with no observed source
  advance and repeated provider activity, one notice asks the lead to inspect
  the situation. No writer is automatically cancelled.

Completion notices ask the lead to inspect and integrate the actual source,
then push a concrete unfinished part of the requested outcome within the
remaining allowance. There is no new scoring, review or planning phase.

### Continue from evidence about the requested outcome

Build requests accept optional `outcomes`: a few concrete situation/result
examples inside the user's objective. The engine retains them in job status,
worker prompts and attempt receipts, inheriting them on push and challenge when
omitted. An explicit list replaces the examples; `[]` clears them. Existing jobs
without examples still work. The lead gathers examples while reading and building;
they are not an exhaustive acceptance contract or a prerequisite to implementation.

For annotation search, examples could be “find a saved annotation,” “select a
result and open its exact passage,” and “show an empty result for no matches.”
The brief supplies actual interfaces, relevant known failures and evidence
pointers. On completion or `/omc-push`, the lead traces these outcomes through
current source and separates implemented outcomes, concrete gaps and unverified
behavior. A missing navigation call becomes the next target, with its location
and consequence in the continuation brief. The worker's summary reports the
same distinctions within the existing result receipt; it remains a claim for
the lead to inspect, not an automatic quality verdict.

The largest evidenced gap drives the next push. Old gaps must be rechecked, and
missing behavioral evidence alone does not justify another rewrite. Stop when
no concrete in-scope gap remains and report uncertainty. Source inspection does
not establish that behavior works. Bounded observation can overturn a completion
claim or resolve a material uncertainty; it adds no mandatory ledger, scoring
phase, reviewer or automatic model run.

### Exercise one consequential outcome

`omc build observe --input '<JSON>'` runs a project recipe in the captured source
workspace. Supply a stopped build `id`, or a `workspace` for source written by
the lead without a worker job, along with the concrete `outcome` and an explicit
`argv` array:

```sh
omc build observe --input '{"id":"navigation","outcome":"Selecting a search result opens its exact passage","argv":["python3","scripts/observe_search.py"],"timeout_seconds":60}'
```

`timeout_seconds` defaults to 60 and accepts 1..300 seconds. A job observation
also consumes its existing remaining time allowance. Do not enlarge explicit
ceilings or permissions to obtain evidence. Use `--input -` to read the request
from stdin.

The runner supplies `OMC_OBSERVATION_DIR` for scoped capture files and
`OMC_OBSERVATION_RESULT` for the recipe's structured JSON result.
`OMC_OBSERVATION_SOURCE_TREE` contains the captured starting Git tree identity;
a recipe can report it only when it actually knows the observed runtime used
that source. For example:

```json
{
  "finding": "contradicted",
  "observed": "Selecting result 17 opened the chapter start instead of passage 42.",
  "runtime": {"target": "http://127.0.0.1:4317", "build_id": "local-preview"},
  "artifacts": ["selection.png", "response.json"]
}
```

`finding` is `supported`, `contradicted` or `inconclusive`; `observed` is required.
`runtime` is optional and requires `target` when present; `build_id` and
`source_tree` are optional. `artifacts` is optional; paths are relative to and
must remain inside the supplied observation directory. A successful command
exit without a structured result is inconclusive. The receipt binds collection
to captured source and retains output and evidence links; any runtime/source
identity supplied by the recipe remains a reported claim. It does not establish
that an arbitrary server ran the pending change.

The runner captures source again after collection. Changed source, or inability
to recapture it, downgrades the finding to `inconclusive` while preserving the
reported finding and evidence. Write capture files to the supplied observation
directory so the recipe does not accidentally modify the source it is assessing.

Choose an existing tool or small project recipe that can answer the actual
question. It can exercise a CLI, HTTP request or browser journey; OMC does not
require a new test framework. Observe an existing runtime or start a scoped
preview, record its identity, and clean up processes the recipe starts. Retain
only relevant capture files and preserve existing execution authority.

Read a contradiction and its evidence before making it the next same-worktree
push. Re-observe after correction when it resolves the remaining question.
Do not repeat a check without changed source, new evidence or a discriminating
question. Missing tools or inconclusive evidence remain explicit limitations;
they do not manufacture a product defect. Deliver the source and evidence links
with their limits, then stop when no concrete in-scope gap remains.

## Start here

On your **Mac**, open a terminal and go to your project's folder. For example, replace `your-project` below with the actual folder name:

```sh
cd /Users/thomasamosson/jan25/your-project
```

On the **droplet**, connect first, then enter that project's folder:

```sh
ssh digitalocean
cd /root/jan25/your-project
```

You do not need to run tasks from the OMC source folder. Run the commands below in the terminal; once OMC opens, talk to the lead in its chat.

## Your chosen setup

**Your selected Claude model leads; Astra implements at high effort. No mandatory review stage.**

Start a new session with this one command:

```sh
omc --model 'claude-fable-5-1[1m]' --worker-model astra --worker-policy high-first "Describe what you want accomplished"
```

Replace the quoted description with your task. You can also omit that last quoted description and explain the task after OMC opens. Keep the quotes around the model name as shown.

| Part of the command | What it chooses |
| --- | --- |
| `--model 'claude-fable-5-1[1m]'` | Fable as the lead |
| `--worker-model astra` | GPT-6.2 Astra to implement the work |
| `--worker-policy high-first` | High reasoning effort for implementation |
| `--review-model sol` | Reviewer selection for an explicitly selected managed workflow |

If you see a longer example spread over several lines with a backslash (`\`) at the end of each line, it is still one command. The backslashes join those lines. The one-line version above does exactly the same thing.

These choices apply to the new session. They do not change your saved defaults or switch an already running team.

## What plain `omc` does

```sh
omc
```

From a project's folder, this returns to that project's running OMC session, or starts one if none is running on that host.

For a new session, plain `omc` uses your saved Claude lead, Astra implementation at high, and the direct build workflow. The lead can differ between your Mac and droplet. The droplet's saved selection was Opus at the September 30 installation check. Fresh installations default to Fable; updates preserve your saved selection.

**All runtime updates apply with plain `omc` too.** The longer command is how you explicitly choose the Fable/Astra/Sol combination. To return to an existing session, use plain `omc` without model options.

## Changing the mix

Use these changes when starting a new session:

| You want | Change in the command above |
| --- | --- |
| Opus 5.5 to lead | Replace the lead with `--model 'claude-opus-5-5[1m]'` |
| Sol to implement and Astra to review | Use `--worker-model sol --review-model astra`; omit `--worker-policy` for Sol's medium default |
| Xhigh implementation for a particularly difficult task | Replace `high-first` with `deep-first` |
| Medium implementation effort | Replace `high-first` with `medium-first` |

Astra defaults to high implementation effort; Sol defaults to medium when no worker policy is supplied. Explicit managed-mode review remains xhigh when you change implementation effort. If you omit `--review-model`, the reviewer uses the same model as the builder in a separate review context. Fable and Opus are lead choices; managed teams use Astra and Sol. Direct builds additionally support Neon and Argon through Antigravity.

## Give it a useful task

Describe the result you want, the evidence you already have, and the constraints that actually matter. Give the agents room to replace an ineffective design.

For example:

> Imports sometimes create duplicate entries. Find the actual cause using the failing input and current code. Make imports reliable and demonstrate that the duplicate case is fixed. You can replace the import pipeline if that is the stronger solution. Preserve the existing stored data and public API.

The lead should organize implementation and review, resolve routine worker questions, and continue through ordinary fixes. Useful ways to redirect it are:

- “Show me the raw evidence that supports this diagnosis.”
- “What assumption would the next experiment disprove?”
- “This side issue is consuming the task. Return to the outcome.”
- “The current architecture is disposable. Consider replacing the mechanism.”

The three pillars mean: let facts overturn the design, stop work that buys no useful result, and judge each action by its effect on the overall goal. A long experiment can be worthwhile. Repeating the same failed approach without learning is a reason to change direction.

## What the lead does now (October 2026)

A native Claude Code mod now supplies mission memory, direct Conductor tools and a live `/omc` view. The lead records your objective and observable finish, then dispatches work through the native tools. That mission accompanies Astra's new assignments and survives lead compaction or recovery. Conductor notices enter Claude's prompt queue. See [the mod guide](mods/omc/README.md) for behavior and verification boundaries. This requires Claude Code 2.1.287 or newer and a rebuilt OMC candidate.

For structural competition, the lead operates the standalone Codex hill through `mcp__omc__hill`. You supply actual outcome metrics, one smoke command and explicit launch, token, time and slot ceilings. Challengers start from the seed, read the champion as their rival, and rotate concrete structural constraints. Completion selects the champion from measured results. Starting `omc` does not invent a metric or automatically launch a comparison. See [the continuous competition guide](docs/KOTH.md) for the CLI/mod workflow and proof limits.

A session supervisor, the **Conductor**, runs in its own `conductor` window for ordinary managed assignments outside the hill. It launches workers, keeps their task claims alive, restarts a crashed worker on the same Codex thread with its edits intact, and relaunches the lead with its conversation if the lead's pane dies. Those assignments use `work add`, `work status`, `work decide`, `work amend` and `work cancel`. The hill has its own standalone engine lifecycle. Details: [Conductor handoff](HANDOFF-2026-10-01-CONDUCTOR.md).

## Leave, return, or stop

To **leave it running**, press **Ctrl-b**, release both keys, then press **d**. This detaches the terminal; the agents can keep working.

To **return**, reconnect to the same machine, enter the same project folder, and run `omc`.

To **stop work**, tell the lead to checkpoint unfinished work, shut down its worker teams, and report anything still running before you exit. Detaching or closing an SSH window does not mean the session has stopped. If cleanup reports a problem, keep that message for recovery; the [operations guide](OPERATIONS.md#what-updates-and-shutdown-mean-for-you) explains preserved worktrees and shutdown state.

## Check the installation

| Command | What it tells you |
| --- | --- |
| `omc --check` | Whether the installed runtime, authentication and worker profiles pass their checks |
| `omc --status` | Readiness and active-session information for this project |
| `omc --help` | Available command options |

To check your chosen combination without starting agents:

```sh
omc --model 'claude-fable-5-1[1m]' --worker-model astra --worker-policy high-first --review-model sol --check
```

This inspects configuration and model availability; it does not run a coding task or make a model inference request.

| If you see this | What to do |
| --- | --- |
| A session is already running | Use plain `omc` in that project to return to it. Select different models when starting a new session. |
| Claude is signed out | Run `claude auth login` in that terminal, then retry the check. |
| Codex is signed out or using an API key | Sign Codex in with ChatGPT, then retry the check. |
| Installation is blocked by an active session | Finish or checkpoint and close the named session before updating. |
| Runtime files differ, trust is missing, or shutdown is uncertain | Keep the exact diagnostic and ask for that specific repair. See [operations and recovery](OPERATIONS.md). |

## Which subscription pays?

Astra and Sol workers use your ChatGPT subscription through managed Codex. Fable and Opus use your Claude subscription. ChatGPT does not cover Claude usage.

OMC removes inherited API credentials from its managed launches and blocks recognizable direct OpenAI API calls. It does not intentionally fall back to API billing when a subscription runs out. These controls are not complete isolation from every credential on the machine; the [billing-control details](OPERATIONS.md#subscription-billing-controls) explain the boundary. Login checks do not establish what caused past charges.

Raw token notices are advisory and do not pause work. The lead handles normal continuation. Any explicit limit you set still applies. Raw token totals are not a reading of your remaining subscription allowance.

## Updates and further reading

Runtime updates are installed separately on each host and apply to new sessions. Existing sessions retain the runtime they started with. Editing documentation does not require reinstalling OMC.

- [What should change next](HANDOFF-NEXT-ADAPTATIONS.md): the handoff for future development, with concrete first work and proof requirements.
- [Current deployment and verification](HANDOFF-2026-09-29-THREE-PILLARS.md): active Mac and droplet runtimes.
- [Configuration audit and reasoning](OMC-CONFIGURATION-RECOMMENDATIONS.md): why the current model and workflow choices were made.
- [Operations and internals](OPERATIONS.md): installation, spending limits, storage and recovery.
- [Agent step protocol](workflow/STEP_PROTOCOL.md): detailed instructions for the lead and workers.
- [Handoff history](HANDOFF.md): earlier changes and incident records.
