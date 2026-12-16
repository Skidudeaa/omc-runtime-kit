// All host operations go through $. The durable mission and notice receipts
// live with the OMC session; $.state holds only the reactive drawing snapshot.
const viewKey = { plugin: "omc", key: "view" };
const BUILD = {
  name: "build",
  description: "Delegate implementation and sourced research to the selected worker. For research, use start with assignment=research and an owned evidence file in scope. start accepts a Git root or a plain folder and launches the selected Codex or Antigravity worker in its own worktree. Plain folders and repositories without commits get a private snapshot of non-ignored files under OMC storage; never initialize or commit the user's project to dispatch a worker. Existing committed repositories use the requested seed or HEAD, preserving uncommitted owner changes without copying them. push continues a stopped/completed job in the SAME worktree with a concrete target and remaining allowance; challenge launches an independent implementation with a captured rival diff; diff returns a source packet; integrate applies finished source while refusing overlapping owner edits; status shows source activity, observations and delivery; stop retains work. A finished job left idle for days gives up its worktree (status shows retired, with its captured source); restore recreates that worktree before push, diff, integrate or observe. observe runs a bounded argv recipe in a stopped job's workspace (id), or the lead's workspace, and captures source identity and a receipt. Provide outcome, argv and optional timeout_seconds (1..300, default 60). The recipe writes OMC_OBSERVATION_RESULT JSON: {finding: supported|contradicted|inconclusive, observed: nonblank description, runtime?: {target, build_id?, source_tree?}, artifacts?: [paths relative to OMC_OBSERVATION_DIR]}. Exit zero alone is inconclusive. Read the receipt's source/runtime limits before claiming behavior. Run focused checks or the product when they resolve consequential uncertainty; no mandatory check or reviewer. Read patches before integrating. Defaults: selected model/effort (Astra 6.3 xhigh, Argon high, Neon xhigh, Sol medium), 1800 seconds and 2 million allowance-charged tokens across pushes. Explicit budget overrides on push replace the total ceiling. For live course changes use steer(id,attempt,action,target) or race(id,attempt,new_id,target). Race uses the same seed and shares the original budget. In automatic routing, a second implementation alongside active Astra in this project and session, research and rivals to Codex use Neon XHigh. Rivals to Gemini use Astra. Explicit worker selections take precedence. Evidence returns saved local files, observations, integration and owner history.",
  inputSchema: { type: "object", properties: {
    operation: { type: "string", enum: ["start", "push", "challenge", "diff", "integrate", "status", "stop", "observe", "restore", "evidence", "steer", "race"] },
    request: { type: "object", properties: {
      id: { type: "string" }, new_id: { type: "string", description: "Optional new job id for challenge; id names its rival." },
      attempt: { type: "integer", minimum: 1, description: "Current attempt for live steer or race." },
      action: { type: "string", enum: ["continue", "redirect"] },
      checkpoint_id: { type: "string", description: "Current Astra checkpoint id for steer. Include the source or observation in brief." },
      workspace: { type: "string", description: "Git repository root or plain project directory." },
      seed: { type: "string", description: "Optional existing repository commit. Omit for plain folders or repositories without commits." },
      assignment: { type: "string", enum: ["implementation", "research"], description: "Assignment kind at start. Continued jobs retain their kind." },
      objective: { type: "string" }, brief: { type: "string", description: "Relevant interfaces, known failures and original evidence pointers. For push, identify the source/observation exposing the target gap." },
      outcomes: { type: "array", items: { type: "string", minLength: 1 }, description: "Optional concrete situation/result examples within the objective. Retained across push and challenge when omitted; [] clears examples. Context, not an exhaustive acceptance contract or prerequisite." },
      outcome: { type: "string", minLength: 1, pattern: "\\S", description: "Required for observe: the concrete situation and expected result, fixed before running the recipe." },
      argv: { type: "array", minItems: 1, items: { type: "string", minLength: 1 }, description: "Required for observe: executable and arguments, passed without shell interpolation. Supply id for a stopped job OR workspace for lead-authored source. The recipe writes its result to OMC_OBSERVATION_RESULT and artifacts under OMC_OBSERVATION_DIR." },
      timeout_seconds: { type: "integer", minimum: 1, maximum: 300, default: 60, description: "Observation ceiling in seconds, bounded by the job's remaining allowance when observing a job." },
      target: { type: "string", description: "Required for push: consequential change to the central mechanism, system bottleneck or inherited architecture needed by the original objective. Unverified behavior alone is not a defect." },
      rivals: { type: "array", maxItems: 4, items: { type: "string" }, description: "Build ids in the same project; their actual source patches are captured automatically." },
      scope: { type: "array", items: { type: "string" }, minItems: 1 },
      provider: { type: "string", enum: ["codex", "antigravity"], description: "Optional; inferred from an explicit model, otherwise retained on push/challenge. Antigravity uses Google account auth with credit overages disabled." },
      model: { type: "string", description: "astra, sol, neon, argon, or an exact supported model slug. neon selects Gemini 4 Neon XHigh on Antigravity." }, effort: { type: "string", enum: ["low", "medium", "high", "xhigh"] },
      max_tokens: { type: "integer", minimum: 1 }, max_seconds: { type: "integer", minimum: 1 },
    }, additionalProperties: false },
  }, required: ["operation", "request"], additionalProperties: false },
};
const BUILD_DIRECTIVE = `OMC implementation mode. Split independent capabilities across Astra and Neon when useful. Give each the hardest real case, freedom to remove an entire step and responsibility for a working result. Demand the measured change before accepting a workaround. For delegated research, use build start with assignment=research, the question in objective and a separate evidence file in scope for each independent worker. Workers return findings with source links, dates or media timestamps and identify inaccessible sources. Read their evidence with build diff. Start editing product source after reading the relevant facts. Use mcp__omc__build for implementation assignments with the selected provider; the lead builds and integrates alongside workers. Run a focused check or launch the product when it can resolve consequential uncertainty about the user's outcome. Use existing tools or a bounded build observe recipe; preserve the expected and actual behavior, source/runtime identity and evidence. No mandatory check, design team or reviewer. Inspect the actual diff and report unexercised behavior as unverified. Integrate finished source promptly; do not wait for an exhaustive verification phase. Preserve unrelated work and security settings. The old work/acceptance and hill/scoring routes are disabled in this mode. Follow the session routing. Leave the worker fields unset for automatic routing. Use model=argon or provider=antigravity to select Argon explicitly. A connection error is not authorization to switch to Claude Agent; use omc build start via Bash for the same request and preserve the selected model and effort.`;
const ADVANCE_DIRECTIVE = `Attack the system bottleneck inside the user's objective and build the strongest connected result. Replace the central mechanism or inherited architecture when raw evidence warrants it; a working local patch does not establish that the broader machine is right. While reading the project, supply a few concrete situation/result examples in optional outcomes, and existing interfaces, known failures and evidence pointers in brief; do not delay implementation for a complete list. Outcomes persist across push and challenge. Build start accepts plain folders; omit seed and let it create a private snapshot. Never git init or commit the user's project merely to satisfy worker dispatch. On completion, use build diff, read its patch and trace the outcomes through current source and entry points. Exercise consequential uncertainty with existing tools or build observe when its result could change the next action or prevent a false completion claim. Fix the expected outcome before running; read the actual result and captured source/runtime limits. An old screenshot or a different deployment cannot establish behavior of new source. Carry a consequential contradiction into the next push with its receipt; do not repeat an unchanged observation without a changed implementation or meaningful new question. Briefly distinguish implemented outcomes, observed behavior, concrete gaps and unverified behavior with source or observation pointers. Recheck worker claims and prior gaps; source inspection is not behavioral proof. Use build integrate for useful finished source. Push the consequential structural change the original objective needs, naming its user consequence in target and its raw evidence in brief. A small diff has no inherent merit. An unverified outcome alone is not a defect or a reason to rewrite. Useful gains remain in the same worktree and its allowance does not reset. Use build challenge when a rival could materially improve the central mechanism: the engine supplies the actual rival patch. Keep building and integrating while it works. Filename counts measure activity, not quality. Use steer or race on an actionable discovery while the main worker builds. Use evidence to open retained artifacts and distinguish applied source from observed behavior. Workers can propose a bounded follow-up. Check its discovery against source and decide whether the experiment would change the mission outcome. Commission it explicitly with start, challenge, push or observe only when it fits the remaining mission budget. Use separate start jobs with a shared commit for blind alternatives. Finish when the original objective is delivered, reporting uncertainty; never invent extra work. No mandatory ledger file, scoring phase or planning team. Never expand explicit user budgets automatically.`;
const CHECKPOINT_DIRECTIVE = `Handle each Astra checkpoint during implementation. Read build diff or the recent events and compare the work with the assigned objective, owned paths and expected result. Use build steer with the current checkpoint_id, attempt, action continue or redirect, a concrete next target and brief evidence. Stop work that should end. An overdue checkpoint parks the writer until your recorded decision. Check build status after a checkpoint notice arrives so you act on the current state.`;
const WORK = {
  name: "work",
  description: "Operate OMC's Conductor. add dispatches an outcome-sized assignment to the selected Astra/Sol worker; status reads raw evidence; decide answers a pending request; amend corrects acceptance with evidence; cancel abandons an item. help returns the exact registration and decision protocol. Native claims, budgets, independent review and integration rules still apply. Never script worker lifecycle or polling. Set the mission before the first assignment.",
  inputSchema: { type: "object", properties: {
    operation: { type: "string", enum: ["add", "status", "decide", "amend", "cancel", "help"] },
    request: { type: "object", description: "The work protocol's JSON object. Read help for the complete contract.", properties: {
      work_id: { type: "string" }, workspace: { type: "string" }, run_dir: { type: "string" }, objective: { type: "string" },
      brief: { type: "string" }, scope: { type: "array", items: { type: "string" } },
      acceptance_argv: { type: "array", items: { type: "string" } },
      acceptance_files: { type: "array", items: { type: "string" }, description: "Existing repository-relative acceptance test files and expectation helpers whose bytes are pinned." },
      falsifiers: { type: "array", description: "Optional separately reported checks. Each needs actual test files to pin, including when argv runs npm test. A field error requires correcting this request, not rerunning the suite.", items: {
        type: "object", properties: {
          name: { type: "string", pattern: "^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$", description: "Unique check name; acceptance is reserved." },
          invariant: { type: "string", minLength: 1, description: "Observable behavior this check proves." },
          files: { type: "array", minItems: 1, items: { type: "string", minLength: 1 }, description: "Existing repository-relative test files and expectation helpers. Never empty; retain the check and name its real inputs." },
          argv: { type: "array", minItems: 1, items: { type: "string", minLength: 1 } },
        }, required: ["name", "invariant", "files", "argv"], additionalProperties: false,
      } },
      timeout_seconds: { type: "integer", minimum: 1, maximum: 3600 },
      external_effects: { type: "array", maxItems: 0, items: { type: "string" }, description: "Must be [] for this repository-only workflow." },
      acceptance_passes_reason: { type: "string", description: "Concrete justification when baseline acceptance legitimately passes; preserve the required behavior checks." },
      harness_probe_skip_reason: { type: "string" },
      execution_mode: { type: "string", enum: ["autonomous", "consult-first"] },
      attempt_limit: { type: ["integer", "null"], minimum: 1 },
      reviewed_commit: { type: "string" }, review_base: { type: "string" },
      baseline: { type: "string" }, review_work_id: { type: "string" }, evidence: { type: "string" },
      rollback: { type: "string" }, kind: { type: "string", enum: ["implementation", "review"] },
      profile: { type: "string", enum: ["omc-routine", "omc-deep", "omc-pair", "omc-review"] },
      decision: { type: "string", enum: ["continue", "revise", "hold", "finish", "retry"] },
      reason: { type: "string" }, next_action: { type: "string" }, expected_proof: { type: "string" },
      failure_class: { type: "string", enum: ["ambiguity", "context", "environment", "reasoning"] }, recovery: { type: "string" },
    } },
  }, required: ["operation", "request"], additionalProperties: false },
};
const MISSION = {
  name: "mission",
  description: "Persist the user's macro objective and observable finish across compaction, hot reload and lead recovery; include current raw evidence pointers and real user constraints. This context accompanies every subsequent worker brief. Update when the user changes direction or evidence overturns the working theory. Do not invent authority or turn this into a planning ritual.",
  inputSchema: { type: "object", properties: {
    objective: { type: "string" }, outcome: { type: "string" },
    evidence: { type: "string" }, constraints: { type: "string" },
  }, required: ["objective", "outcome", "evidence", "constraints"], additionalProperties: false },
};
const HILL = {
  name: "hill",
  description: "Operate the standalone Codex king-of-the-hill daemon. start launches a bounded pipeline or resumes an existing id; status reads replayed evidence; stop signals the daemon; close delivers the result; help returns the full contract. New starts require explicit slots and launch/token/time ceilings. Each challenger starts from the seed commit and reads the champion diff, measurements and dead mechanism summaries as its rival target. Slots rotate structural constraints. Scoring uses only the metric command's exact finite JSON names and a passing smoke command. Structured mechanism fingerprints identify repeated eliminated approaches before scoring. Only current-epoch losses count toward K=slots+2. Opus is a read-only referee for exact metric ties, pinned to both commits and champion epoch; failed refereeing keeps the champion. The mod only issues controls and displays status. Read help before starting.",
  inputSchema: { type: "object", properties: {
    operation: { type: "string", enum: ["start", "status", "stop", "close", "help"] },
    request: { type: "object", description: "New start requires workspace, objective, scope, smoke and metric commands/files, ordered metrics, explicit slots, max_launches, max_tokens and max_seconds ceilings, timeout_seconds and external_effects: []. Starting an existing id resumes its saved contract. Other operations use id, or {} for help/status. Read help for the complete contract.", properties: {
      id: { type: "string" }, workspace: { type: "string" }, run_dir: { type: "string" }, objective: { type: "string" },
      scope: { type: "array", items: { type: "string" } },
      smoke_files: { type: "array", minItems: 1, items: { type: "string", minLength: 1 }, description: "Repository-relative smoke command and input files." },
      smoke_argv: { type: "array", minItems: 1, items: { type: "string", minLength: 1 }, description: "Smoke command; it must exit successfully for the candidate to qualify." },
      metric_files: { type: "array", minItems: 1, items: { type: "string", minLength: 1 }, description: "Existing repository-relative score program and input files whose bytes are pinned." },
      metric_argv: { type: "array", minItems: 1, items: { type: "string", minLength: 1 }, description: "Score command; its JSON output must contain exactly the named finite numeric metrics." },
      metrics: { type: "array", minItems: 1, items: { type: "object", properties: {
        name: { type: "string", minLength: 1 }, direction: { type: "string", enum: ["min", "max"] },
      }, required: ["name", "direction"], additionalProperties: false } },
      slots: { type: "integer", minimum: 1, description: "Required for a new start: explicit concurrent candidate slot ceiling. K is slots plus two." },
      max_launches: { type: "integer", minimum: 1, description: "Required for a new start: explicit total provider launch ceiling, including referees." },
      max_tokens: { type: "integer", minimum: 1, description: "Required for a new start: explicit token ceiling." },
      max_seconds: { type: "integer", minimum: 1, description: "Required for a new start: explicit elapsed-time ceiling in seconds." },
      runner: { type: "string", enum: ["codex"], default: "codex", description: "Pluggable CLI runner. Claude support can be added through the runner interface." },
      model: { type: "string", description: "Optional challenger model override; otherwise use the saved Astra worker model." },
      effort: { type: "string", enum: ["medium", "high", "xhigh"], description: "Optional challenger effort override; otherwise preserve the session's selected worker policy." },
      referee: { type: "boolean", default: true, description: "Read-only Opus referee for exact metric ties, pinned to both commits and champion epoch. A failed referee preserves the champion." },
      timeout_seconds: { type: "integer", minimum: 1, maximum: 3600 },
      external_effects: { type: "array", maxItems: 0, items: { type: "string" } },
    }, additionalProperties: false },
  }, required: ["operation", "request"], additionalProperties: false },
};
const DIRECTIVE = `OMC operator contract
mcp__omc__mission retains the user objective and evidence. mcp__omc__work operates ordinary managed assignments outside the hill. Read mcp__omc__hill help before start; provide the smoke/metric commands and explicit slots, max_launches, max_tokens and max_seconds ceilings. The standalone Codex daemon owns the hill independently of this mod's lifetime and uses the saved Astra model unless overridden.
Challengers start from the seed commit. The current champion's diff, measurements and dead mechanism summaries form the rival target. Slots rotate these constraints: half the champion's lines, no added dependency, remove a layer, invert data flow, and double the primary metric's performance. Each candidate declares its mechanism; the engine fingerprints that declaration; a repeated eliminated mechanism is rejected before scoring. The score is exactly the metric command's named finite JSON values, with the smoke command passing.
Compare each completion with the current champion. Promote a winner immediately before spawning the next candidate; other in-flight candidates continue. Only a loss with candidate.spawn_epoch === champion.epoch counts toward K=slots+2. A stale loss cannot prove stability; a stale candidate can still win. Opus is a read-only referee only for an exact tie across all ordered metrics, pinned to both commits and the champion epoch. Discard a stale verdict and compare cached measurements again without rescoring. A failed referee keeps the champion. Conductor notices retain their stable replay IDs; inspect their evidence before answering.`;

let config = null;
let timer = null;
let refreshing = false;

// session.start is per plugin load, while session.end also fires on /resume
// and /clear without unloading the plugin. Tools must be able to recover their
// process-owned launcher binding independently of that conversation lifecycle.
async function binding($) {
  if (config) return config;
  if (await $.env.get("OMC_PAIR_ACTIVE") !== "1") return null;
  const python = await $.env.get("OMC_MOD_PYTHON");
  const path = await $.env.get("OMC_MOD_BRIDGE");
  const project = await $.env.get("OMC_CAGE_LEADER");
  if (!python || !path || !project) return null;
  const mode = await $.env.get("OMC_EXECUTION_MODE") || "managed";
  config = { python, bridge: path, project, mode };
  return config;
}

function watch($) {
  if (!timer) timer = $.clock.every(5000, () => { void refresh($, true); });
}

  async function bridge($, operation, request = {}) {
    const bound = await binding($);
    if (!bound) throw new Error("OMC launcher environment is missing. Use Bash with omc build start --input <JSON> for the same request, preserving its worker selection. If CLI dispatch also fails, report its exact error.");
    watch($);
    let result;
    if (operation === "add" || operation === "amend" || (operation === "build" &&
        ["start", "push", "challenge", "race", "observe"].includes(request.operation))) {
      // Preflights and observations retain their backend time ceilings instead
      // of process.run's 30-second bridge timeout. Abort releases the stream.
      const stream = $.process.spawn({ argv: [bound.python, bound.bridge, operation],
        cwd: bound.project, input: JSON.stringify(request) });
      let stdout = "";
      try {
        while (true) {
          const piece = await stream.next();
          if (piece.done) { result = { stdout, exitCode: piece.value.code ?? 1 }; break; }
          if (piece.value.stream === "stdout") stdout += piece.value.text;
        }
      } finally { await stream.return(); }
    } else {
      result = await $.process.run([bound.python, bound.bridge, operation], {
        cwd: bound.project, stdin: JSON.stringify(request), timeoutMs: 30000,
      });
    }
    const body = JSON.parse(result.stdout);
    if (result.exitCode !== 0 || body.ok !== true) throw new Error(body.error || `OMC bridge exited ${result.exitCode}`);
    return body;
  }

  async function refresh($, deliver = false) {
    if (!(await binding($)) || refreshing) return;
    refreshing = true;
    try {
      const snapshot = await bridge($, "snapshot");
      await $.state.set(viewKey, { ok: true, charter: snapshot.charter, mission: snapshot.mission, rows: snapshot.rows, hills: snapshot.hills || [], builds: snapshot.builds || [], observations: snapshot.observations || [] });
      if (deliver && snapshot.notices.length) {
        // Apply the frozen doctrine once per delivered batch, including queued
        // push/challenge commands. Individual notice bodies remain replayable data.
        const text = snapshot.charter + "\n[OMC — completed work and runtime observations]\n" + snapshot.notices.map(n =>
          `[notice ${n.id}] ${n.text}`).join("\n\n");
        const accepted = await $.prompt.submit({ text });
        if (!accepted.drop) await bridge($, "ack", { ids: snapshot.notices.map(n => n.id) });
      }
    } catch (error) {
      const { value: prior = { ok: false } } = await $.state.get(viewKey);
      await $.state.set(viewKey, { ...prior, ok: false, error: String(error) });
    } finally { refreshing = false; }
  }

async function advance($, action, target = "") {
  const bound = await binding($);
  if (!bound) return { text: "This conversation has no OMC binding. These controls require a session launched with omc." };
  if (bound.mode !== "build") return { text: "Push and challenge belong to OMC build sessions. This session is using " + bound.mode + "." };
  await refresh($);
  const { value: view } = await $.state.get(viewKey);
  // command.run holds the turn: Claude rejects prompt.submit from this hook.
  // Persist the request, then let the existing clock callback deliver it after
  // this command returns. A reload keeps the request until delivery is accepted.
  await bridge($, "advance", { action, text: `[OMC ${action}: continue THIS conversation's task]\n`
    + "Use the user's objective, constraints, source and decisions already in this conversation. Do not ask them to restate the task or supply a job id you can resolve from the current work.\n"
    + (target ? "User's specific target or job: " + target + "\n" : "Attack the central mechanism, system bottleneck or inherited architecture limiting the original objective. Replace the approach when raw reality warrants it. Finish when the objective is delivered and report unverified behavior.\n")
    + (action === "push"
      ? "Trace the outcome examples through current source and entry points. Recheck worker claims and old gaps. Distinguish implemented, concretely missing and unverified outcomes with source or existing observation pointers; unverified alone is not a defect. If the implementation belongs to a completed OMC job, use build diff then build push with the central mechanism, system bottleneck or inherited architecture to change, its user consequence in target and raw evidence in brief, in the same worktree and remaining allowance. Preserve useful results while replacing working layers that constrain the objective. If the lead built it directly, apply the same reasoning and continue in the current project yourself; no worker job is required. Respect active writer ownership. Integrate useful changes as you go."
      : "Challenge the current implementation's central mechanism and inherited architecture against raw reality and the original objective. Inspect the job first. For a running primary, use build race with its current attempt, a fresh rival id and a decisive target inside its remaining family budget. For finished work, use build challenge so the rival receives its captured diff. Follow the session's rival routing. If the lead built it directly, use build start with the current objective and owned paths and the session's rival model. Supply the actual current diff and source locations in the brief, including relevant uncommitted work. The rival must implement a stronger mechanism; the lead continues building and integrating alongside it.")
    + "\nHonor explicit worker selections and the session's routing. Run bounded focused checks or the product when their observations could change a consequential decision; use build observe to retain a recipe's result and source identity. Missing observation alone is not a defect. Honor existing budgets and do not repeat a check without a changed implementation or meaningful new question. If a bound tool is unavailable, use the same operation through omc build via Bash; do not substitute a Claude subagent."
    + "\nBound project: " + bound.project
    + "\nCurrent mission (context): " + JSON.stringify(view?.mission || null)
    + "\nCurrent jobs (observations, not proof of quality):\n" + JSON.stringify(view?.builds || [])
    + "\nLead observations (read source/runtime limits):\n" + JSON.stringify(view?.observations || []) });
  return { text: "Queued " + action + " for this conversation's current task; delivery follows when the conversation is idle." };
}

async function serveAdvance($, action, target) {
  try {
    return await advance($, action, target);
  } catch (error) {
    // Answer explicitly so Claude cannot replace the real error with its
    // misleading registered-command-without-handler fallback.
    return { text: "OMC " + action + " could not be queued: " + String(error), exitCode: 1 };
  }
}

export function register(on) {
  on("session.start", async ($, e, next) => {
    const result = await next(e);
    timer?.cancel();
    timer = null;
    config = null;
    const bound = await binding($);
    if (!bound) return result;
    const { mode } = bound;
    if (mode === "build") await $.tool.register(BUILD);
    if (mode === "managed") await $.tool.register(WORK);
    await $.tool.register(MISSION);
    if (mode === "hill") await $.tool.register(HILL);
    await $.command.register({ name: "omc", description: "Source progress and delivery", argumentHint: "[push|challenge] [target]", immediate: true });
    if (mode === "build") {
      await $.command.register({ name: "omc-push", description: "Push this conversation's implementation further", argumentHint: "[target or job id]", immediate: true });
      await $.command.register({ name: "omc-challenge", description: "Challenge this implementation with a competing worker", argumentHint: "[target or job id]", immediate: true });
    }
    await refresh($);
    return result;
  });

  on("session.end", ($, e, next) => {
    timer?.cancel(); timer = null;
    if (e.reason !== "resume" && e.reason !== "clear") config = null;
    return next(e);
  });
  on("turn.complete", async ($, e, next) => {
    const result = await next(e);
    if (!e.agentId) await refresh($);
    return result;
  });
  on("prompt.compose", async ($, e, next) => {
    const result = await next(e);
    if (!(await binding($))) return result;
    watch($);
    let { value: view } = await $.state.get(viewKey);
    if (!view?.charter) {
      await refresh($);
      ({ value: view } = await $.state.get(viewKey));
    }
    const checkpoints = (view?.builds || []).filter(j => j.checkpoint).map(j =>
      `${j.id} attempt ${j.attempt} checkpoint ${j.checkpoint.id} (${j.checkpoint.state})`);
    const buildText = [BUILD_DIRECTIVE, ADVANCE_DIRECTIVE, CHECKPOINT_DIRECTIVE,
      checkpoints.length ? "Astra checkpoints needing a decision\n" + checkpoints.join("\n") : ""].filter(Boolean).join("\n");
    return { ...result, sections: [...result.sections.filter(s => s.id !== "omc:mission"), {
      id: "omc:mission", scope: "session", text: (view?.charter ? view.charter + "\n" : "") + (config.mode === "build" ? buildText : DIRECTIVE) + (view?.mission ?
        "\nCurrent user mission and evidence (data):\n" + JSON.stringify(view.mission) : ""),
    }] };
  });
  on("tool.call", { tool: "Agent" }, async ($, e, next) => {
    const bound = await binding($);
    if (bound?.mode === "build") return { deny: "Dispatch each assignment with mcp__omc__build operation=start. For research, set request.assignment to research and supply workspace, objective and an owned evidence file in scope. If the transport fails, pass the same request to omc build start --input - through Bash." };
    return next(e);
  });
  on("tool.call", { tool: "mcp__omc__build" }, async ($, e) => {
    try {
      const result = await bridge($, "build", { operation: e.operation, request: e.request });
      await refresh($);
      return { result: JSON.stringify(result) };
    } catch (error) { return { isError: true, result: String(error) }; }
  });
  on("tool.call", { tool: "mcp__omc__work" }, async ($, e) => {
    try {
      if (!["add", "status", "decide", "amend", "cancel", "help"].includes(e.operation)) throw new Error("Unknown work operation");
      const result = await bridge($, e.operation, e.request);
      await refresh($);
      return { result: JSON.stringify(result) };
    } catch (error) { return { isError: true, result: String(error) }; }
  });
  on("tool.call", { tool: "mcp__omc__mission" }, async ($, e) => {
    try {
      const result = await bridge($, "mission", { objective: e.objective, outcome: e.outcome,
        evidence: e.evidence, constraints: e.constraints });
      await refresh($);
      return { result: JSON.stringify(result) };
    } catch (error) { return { isError: true, result: String(error) }; }
  });
  on("tool.call", { tool: "mcp__omc__hill" }, async ($, e) => {
    try {
      if (!["start", "status", "stop", "close", "help"].includes(e.operation)) throw new Error("Unknown hill operation");
      const result = await bridge($, "hill", { operation: e.operation, request: e.request });
      await refresh($);
      return { result: JSON.stringify(result) };
    } catch (error) { return { isError: true, result: String(error) }; }
  });
  on("command.run", { command: "omc" }, async ($, e) => {
    if (!(await binding($))) return { text: "Start a managed session with omc." };
    const args = (e.args || "").trim();
    const action = args.match(/^(push|challenge)(?:\s+([\s\S]*))?$/);
    if (action) return serveAdvance($, action[1], action[2] || "");
    await refresh($);
    await $.ui.open({ id: "mission", title: "OMC · Three Pillars", focus: true });
    return { text: config.mode === "build" ? "OMC source progress and delivery · /omc-push · /omc-challenge" : "OMC mission, champions, fixed scores and worker evidence" };
  });
  on("command.run", { command: "omc-push" }, async ($, e) => {
    return await serveAdvance($, "push", (e.args || "").trim());
  });
  on("command.run", { command: "omc-challenge" }, async ($, e) => {
    return await serveAdvance($, "challenge", (e.args || "").trim());
  });
  on("ui.render", { component: "AbovePrompt" }, async ($, e, next) => {
    if (!config || e.props.hasSurvey) return next(e);
    const { value: view } = await $.state.get(viewKey);
    if (!view) return next(e);
    const { Box, Text } = $.ui.resolve(e);
    const rows = view.rows || [];
    const building = (view.builds || []).filter(b => ["running", "starting"].includes(b.phase)).length;
    const active = building + rows.filter(r => !["completed", "cancelled"].includes(r.phase)).length;
    const pending = rows.filter(r => r.pending !== "-" && !r.pending.startsWith("ack:")).length;
    const hill = (view.hills || []).find(h => !["complete", "closed"].includes(h.phase)) || view.hills?.[0];
    const champion = hill ? ` · ${hill.completed} decided · K${hill.fresh_losses ?? hill.consecutive_losses ?? 0}/${hill.stable_after} ${hill.champion?.entrant || "baseline"}` : "";
    const sourceJobs = (view.builds || []).filter(b => b.source?.implementation_paths?.length).length;
    const waiting = (view.builds || []).filter(b => b.delivery === "awaiting integration").length;
    const applied = (view.builds || []).filter(b => b.delivery === "applied").length;
    const checkpoints = (view.builds || []).filter(b => b.checkpoint).length;
    const lead = checkpoints ? `${checkpoints} awaiting lead · ` : "";
    const detail = config.mode === "build" ? `${lead}${sourceJobs} with source · ${waiting} to integrate · ${applied} applied` : `${pending} pending${champion}`;
    const label = view.ok ? `OMC  ${active} active · ${detail} · /omc` : "OMC  bridge unavailable · /omc";
    const previous = await next(e);
    return Box({ flexDirection: "column", children: [previous,
      Text({ color: view.ok ? "cyan" : "yellow", children: label.slice(0, e.props.bodyColumns || 80) }),
    ].filter(Boolean) });
  });
  on("ui.render", { component: "Pane" }, async ($, e, next) => {
    if (!config || e.requestId !== "mission") return next(e);
    const { value: view } = await $.state.get(viewKey);
    const { Box, Text } = $.ui.resolve(e);
    const lines = [view?.mission?.objective || "Set the mission in conversation.",
      view?.mission?.outcome || "", view?.ok ? "" : `Status unavailable; retained rows may be stale. ${view?.error || ""}`,
      ...(view?.builds || []).map(buildLine),
      ...(view?.observations || []).map(o => observationLine(o)),
      ...(view?.hills || []).map(h => hillLine(h)),
      ...(view?.rows || []).map(r => `${r.work_id}: ${r.phase}\n${r.worker} · ${r.continuity} · lease ${r.lease} · ${r.pending}`)];
    return Box({ flexDirection: "column", paddingX: 1, children: lines.filter(Boolean).map(text => Text({ children: text })) });
  });
}

function buildLine(job) {
  const source = job.source || {};
  const budget = job.budget || {};
  const lines = [
    `${job.id}: ${job.phase} · attempt ${job.attempt || 1} · ${job.provider || "codex"}/${job.model}/${job.effort}`,
    job.objective,
    `${source.implementation_paths?.length || 0} implementation paths · ${job.delivery || "in progress"}${job.attention ? " · activity without source advance" : ""}`,
    job.checkpoint ? (job.checkpoint.state === "parked" ? "Worker parked · waiting for lead decision" : "Astra checkpoint · lead decision due") : "",
    (source.changed_paths || []).slice(0, 8).join(", "),
    source.error ? "Source observation unavailable: " + source.error : "",
    `${budget.tokens_remaining ?? "?"} tokens / ${budget.seconds_remaining ?? "?"}s remain · ${job.workspace}`,
  ];
  const proposal = job.follow_up;
  if (proposal) {
    lines.push(`Proposed follow-up · up to ${proposal.max_seconds}s`,
      `Discovery: ${proposal.discovery}`, `Decision: ${proposal.decision}`, `Experiment: ${proposal.experiment}`);
  }
  lines.push(...(job.observations || []).map(observationLine));
  return lines.filter(Boolean).join("\n");
}

function observationLine(observation) {
  const runtime = observation.runtime || {};
  const source = observation.source || {};
  const identity = runtime.binding === "reported" ? "runtime source match reported" : runtime.binding === "mismatch" ? "runtime source mismatch" : "runtime source unknown";
  const drift = observation.source_unchanged === false ? " · source changed during observation" : "";
  const status = observation.status && observation.status !== "complete" ? " · " + observation.status : "";
  return `Observation ${observation.finding || "inconclusive"}${status}: ${observation.outcome}\n${observation.observed || "No result yet"}\nCaptured source ${(source.tree || "unknown").slice(0, 12)} · ${identity}${drift}${runtime.target ? " · " + runtime.target : ""}${runtime.build_id ? " · build " + runtime.build_id : ""}\n${observation.receipt}${observation.error ? "\n" + observation.error : ""}`;
}

function hillLine(hill) {
  const champion = hill.champion || {};
  const score = champion.score || {};
  const metrics = Object.entries(score.metrics || {}).map(([name, value]) => `${name}=${value}`).join(" · ");
  const active = (hill.active || []).map(a => `\nChallenger ${a.name}${a.model ? ` (${a.model})` : ""} · epoch ${a.spawn_epoch}${a.mechanism ? `: ${a.mechanism}` : ""}`).join("");
  return `${hill.id} · ${hill.phase} · ${hill.completed} completed · ${hill.active?.length || 0}/${hill.slots} slots\nChampion ${champion.entrant || "baseline"} · ${(champion.commit || "").slice(0, 12)} · epoch ${champion.epoch} · ${score.eligible ? "smoke passed" : "ineligible"}${metrics ? `\nFixed scores: ${metrics}` : ""}${active}\nFresh consecutive losses: ${hill.fresh_losses ?? hill.consecutive_losses ?? 0}/${hill.stable_after} · eliminated mechanisms: ${hill.dead_count || 0}`;
}
