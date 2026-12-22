import { describe, expect, mock, test } from "claude-code/testing";

// The Python bridge integration test supplies the real canonical file. Here the
// opaque bytes prove the native host carries its snapshot verbatim.
const charter = "Frozen operating doctrine — RAW facts, disposable theories.\nArchitectural ambition survives reload.\n";

function world(on: any, options: { active?: boolean; failSubmit?: boolean; mode?: "managed" | "build" | "hill"; streamFailure?: string } = {}) {
  const clock = mock.clock(on);
  mock.env(on, options.active === false ? {} : {
    OMC_PAIR_ACTIVE: "1", OMC_MOD_PYTHON: "/python", OMC_MOD_BRIDGE: "/runtime/mod_bridge.py", OMC_CAGE_LEADER: "/project",
    OMC_EXECUTION_MODE: options.mode || "managed",
  });
  const calls: any[] = [];
  const prompts: string[] = [];
  const registered: string[] = [];
  const schemas: Record<string, any> = {};
  let mission: any = null;
  let notices: any[] = [];
  let hills: any[] = [];
  let builds: any[] = [];
  let observations: any[] = [];
  const streams = { started: 0, closed: 0 };
  let failBridge = false;
  on("session.start", ($: any, e: any) => ({ cwd: e.cwd }));
  on("session.end", ($: any, e: any) => ({ sessionId: e.sessionId }));
  on("turn.complete", () => ({ text: "ok" }));
  on("tool.register", ($: any, e: any) => { registered.push(e.name); schemas[e.name] = e.inputSchema; return { value: { tool: `mcp__omc__${e.name}` } }; });
  on("command.register", ($: any, e: any) => ({ value: { command: e.name } }));
  on("prompt.compose", () => ({ sections: [{ id: "intro", scope: "shared", text: "Core instructions" }] }));
  on("prompt.submit", ($: any, e: any) => {
    if (options.failSubmit) return { drop: "test refusal", text: e.text };
    prompts.push(e.text); return { text: e.text };
  });
  on("process.run", ($: any, e: any) => {
    calls.push({ ...e, transport: "run" });
    if (failBridge) return { value: { exitCode: 1, stdout: '{"ok":false,"error":"bridge offline"}', stderr: "" } };
    const op = e.argv[2];
    const request = JSON.parse(e.init.stdin);
    let body: any = { ok: true, data: request };
    if (op === "mission") mission = request;
    if (op === "snapshot") body = { ok: true, charter, mission, notices, hills, builds, observations, rows: [{ work_id: "build", phase: "working", pending: "-", worker: "alive", continuity: "initial", lease: "14m" }] };
    if (op === "advance") notices.push({ id: "advance-" + notices.length, text: request.text });
    if (op === "ack") notices = notices.filter(n => !request.ids.includes(n.id));
    return { value: { exitCode: 0, stdout: JSON.stringify(body), stderr: "" } };
  });
  on("process.spawn", async function* ($: any, e: any) {
    calls.push({ argv: e.argv, init: { stdin: e.input }, transport: "spawn" });
    streams.started++;
    try {
      yield { stream: "stderr", text: "Running bounded recipe\n" };
      if (options.streamFailure) {
        yield { stream: "stdout", text: JSON.stringify({ ok: false, error: options.streamFailure }) };
        return { value: { code: 1, signal: null } };
      }
      const text = JSON.stringify({ ok: true, data: JSON.parse(e.input) });
      yield { stream: "stdout", text: text.slice(0, 12) };
      yield { stream: "stdout", text: text.slice(12) };
      return { value: { code: 0, signal: null } };
    } finally { streams.closed++; }
  });
  on("ui.render", ($: any, e: any) => $.ui.resolve(e).Box({ children: [] }));
  return { clock, calls, prompts, registered, schemas, streams, notice: () => { notices = [{ id: "abc", text: "work build: acceptance PASSED" }]; },
    hills: (snapshot: any[]) => { hills = snapshot; },
    builds: (snapshot: any[]) => { builds = snapshot; },
    observations: (snapshot: any[]) => { observations = snapshot; },
    offline: () => { failBridge = true; } };
}

describe("omc", () => {
  test("the frozen charter reaches composed and queued advances once across resume", async ($, on) => {
    const w = world(on, { mode: "build" });
    await $.session.start({ surface: "terminal", isInteractive: true, cwd: "/project" });
    const compose = () => $.prompt.compose({ model: "claude-fable-5-1", promptModel: "claude-fable-5-1", surfaces: ["terminal"], tools: [], outputStyle: null, traits: [] });
    let instructions = (await compose()).sections.find(s => s.id === "omc:mission").text;
    expect(instructions.startsWith(charter + "\n")).toBe(true);
    expect(instructions.split(charter).length - 1).toBe(1);
    await $.command.run({ command: "omc-push", args: "Replace repeated scans" });
    await $.command.run({ command: "omc-challenge", args: "" });
    expect(w.prompts).toEqual([]);
    const advances = w.calls.filter(c => c.argv[2] === "advance");
    expect(advances.length).toBe(2);
    expect(JSON.parse(advances[0].init.stdin).text).toContain("system bottleneck or inherited architecture");
    await $.session.end({ reason: "resume", sessionId: "prior-session" } as any);
    await $.session.start({ surface: "terminal", isInteractive: true, cwd: "/project" });
    instructions = (await compose()).sections.find(s => s.id === "omc:mission").text;
    expect(instructions.startsWith(charter + "\n")).toBe(true);
    expect(instructions.split(charter).length - 1).toBe(1);
    await w.clock.advance(5000);
    await w.clock.settle();
    expect(w.prompts.length).toBe(1);
    expect(w.prompts[0].startsWith(charter + "\n")).toBe(true);
    expect(w.prompts[0].split(charter).length - 1).toBe(1);
    expect(w.prompts[0]).toContain("[OMC push: continue THIS conversation");
    expect(w.prompts[0]).toContain("[OMC challenge: continue THIS conversation");
    w.offline();
    await $.session.start({ surface: "terminal", isInteractive: true, cwd: "/project" });
    expect((await compose()).sections.find(s => s.id === "omc:mission").text.startsWith(charter + "\n")).toBe(true);
  });

  test("visual dispatch, event waits, receipt reuse and critique use the bounded streaming transport", async ($, on) => {
    const w = world(on, { mode: "build" });
    await $.session.start({ surface: "terminal", isInteractive: true, cwd: "/project" });
    const schema = w.schemas.build.properties;
    expect(schema.request.properties.provider.enum).toContain("claude");
    expect(schema.request.properties.assignment.enum).toContain("visual");
    for (const [operation, request] of [
      ["start", { workspace: "/project", assignment: "visual", objective: "Improve contrast", scope: ["view.ts"] }],
      ["wait", { id: "view", timeout_seconds: 90, seen_discoveries: ["first"] }],
      ["observe", { id: "view", outcome: "Readable", argv: ["render"], reuse: true,
          inputs_sha256: "a".repeat(64), runtime_target: "tablet", build_id: "v2" }],
      ["critique", { id: "view", observation_id: "1".repeat(32) }],
    ] as const) {
      expect(schema.operation.enum).toContain(operation);
      const reply = await $.tool.call({ tool: "mcp__omc__build", operation, request } as any);
      expect(JSON.parse(reply.result as string).data).toEqual({ operation, request });
    }
    expect(w.calls.filter(c => c.argv[2] === "build").map(c => c.transport)).toEqual(Array(4).fill("spawn"));
    expect(w.streams.closed).toBe(4);
  });

  test("Argon provider and model survive the native build transport", async ($, on) => {
    const w = world(on, { mode: "build" });
    await $.session.start({ surface: "terminal", isInteractive: true, cwd: "/project" });
    expect(w.schemas.build.properties.request.properties.provider.enum).toContain("antigravity");
    const request = { id: "navigation", provider: "antigravity", model: "argon", effort: "high", target: "Connect navigation" };
    const reply = await $.tool.call({ tool: "mcp__omc__build", operation: "challenge", request } as any);
    expect(JSON.parse(reply.result as string).data).toEqual({ operation: "challenge", request });
  });
  test("a live Neon follow-up is visible without launching another worker", async ($, on) => {
    const w = world(on, { mode: "build" });
    w.builds([{ id: "importer", phase: "running", provider: "antigravity", model: "gemini-4-neon-xhigh", effort: "xhigh",
      follow_up: { discovery: "The parser already streams input", decision: "Reuse the parser or replace it",
        experiment: "Replay the largest fixture", max_seconds: 45 } }]);
    await $.session.start({ surface: "terminal", isInteractive: true, cwd: "/project" });
    const pane = await $.ui.mount({ plugin: "omc", surface: "terminal", component: "Pane", requestId: "mission",
      props: { title: "OMC", isFocused: true, bodyColumns: 100, placement: "inline", scroll: { offset: 0 }, view: {} } } as any);
    expect(await pane.find({ type: "Text", text: /Proposed follow-up · up to 45s/ })).toBeDefined();
    expect(await pane.find({ type: "Text", text: /Replay the largest fixture/ })).toBeDefined();
    expect(w.calls.filter(c => c.argv[2] === "build")).toHaveLength(0);
    const request = { id: "importer", model: "neon", target: "Replay the largest fixture", max_seconds: 45 };
    const reply = await $.tool.call({ tool: "mcp__omc__build", operation: "challenge", request } as any);
    expect(JSON.parse(reply.result as string).data).toEqual({ operation: "challenge", request });
    await pane.unmount();
  });

  test("build observations preserve recipe arguments and stream beyond the short bridge timeout", async ($, on) => {
    const w = world(on, { mode: "build" });
    await $.session.start({ surface: "terminal", isInteractive: true, cwd: "/project" });
    expect(w.registered).toEqual(["build", "mission"]);
    expect(w.schemas.build.properties.operation.enum).toContain("observe");
    const fields = w.schemas.build.properties.request.properties;
    expect(fields.assignment.enum).toContain("research");
    expect(fields.outcome.pattern).toBe("\\S");
    expect(fields.argv.minItems).toBe(1);
    expect(fields.timeout_seconds.minimum).toBe(1);
    expect(fields.timeout_seconds.maximum).toBe(300);
    expect(fields.timeout_seconds.default).toBe(60);
    const job = { id: "navigation", outcome: "Selecting a search result opens its associated passage",
      argv: ["python3", "observe.py", "$(touch /bad)", "quoted\nargument"], timeout_seconds: 90 };
    const reply = await $.tool.call({ tool: "mcp__omc__build", operation: "observe", request: job } as any);
    expect(JSON.parse(reply.result as string).data).toEqual({ operation: "observe", request: job });
    const lead = { workspace: "/project", outcome: "The lead's implementation opens the associated passage", argv: ["python3", "observe.py"] };
    await $.tool.call({ tool: "mcp__omc__build", operation: "observe", request: lead } as any);
    const calls = w.calls.filter(c => c.argv[2] === "build");
    expect(calls.map(c => c.transport)).toEqual(["spawn", "spawn"]);
    expect(calls[0].argv).toEqual(["/python", "/runtime/mod_bridge.py", "build"]);
    expect(JSON.parse(calls[0].init.stdin)).toEqual({ operation: "observe", request: job });
    expect(JSON.parse(calls[1].init.stdin)).toEqual({ operation: "observe", request: lead });
    expect(w.streams.closed).toBe(2);
    await $.tool.call({ tool: "mcp__omc__build", operation: "status", request: { id: "navigation" } } as any);
    expect(w.calls.filter(c => c.argv[2] === "build").at(-1).transport).toBe("run");
    const composed = await $.prompt.compose({ model: "claude-fable-5-1", promptModel: "claude-fable-5-1", surfaces: ["terminal"], tools: [], outputStyle: null, traits: [] });
    const instructions = composed.sections.find(s => s.id === "omc:mission").text;
    expect(instructions).toContain("Run a focused check or launch the product");
    expect(instructions).toContain("An unverified outcome alone is not a defect");
    expect(instructions).toContain("do not repeat an unchanged observation");
    expect(instructions).not.toContain("No dev servers");
    expect(instructions).not.toContain("No writing or running tests");
  });

  test("an Astra checkpoint reaches the lead prompt and accepts a correlated decision", async ($, on) => {
    const w = world(on, { mode: "build" });
    w.builds([{ id: "search", attempt: 2, phase: "running", provider: "codex", model: "gpt-6.3-astra",
      effort: "high", checkpoint: { id: "checkpoint-one", state: "parked" } }]);
    await $.session.start({ surface: "terminal", isInteractive: true, cwd: "/project" });
    const prompt = await $.prompt.compose({ model: "claude-fable-5-1", promptModel: "claude-fable-5-1",
      surfaces: ["terminal"], tools: [], outputStyle: null, traits: [] });
    expect(prompt.sections.find(s => s.id === "omc:mission").text).toContain("search attempt 2 checkpoint checkpoint-one (parked)");
    expect(w.schemas.build.properties.request.properties.checkpoint_id.type).toBe("string");
    const request = { id: "search", attempt: 2, checkpoint_id: "checkpoint-one", action: "redirect",
      target: "Use the caller's lookup", brief: "search.py duplicates the existing lookup" };
    const reply = await $.tool.call({ tool: "mcp__omc__build", operation: "steer", request } as any);
    expect(JSON.parse(reply.result as string).data).toEqual({ operation: "steer", request });
  });

  test("a failed observation closes its stream and returns the backend error", async ($, on) => {
    const w = world(on, { mode: "build", streamFailure: "observation interrupted" });
    await $.session.start({ surface: "terminal", isInteractive: true, cwd: "/project" });
    const reply = await $.tool.call({ tool: "mcp__omc__build", operation: "observe", request: {
      workspace: "/project", outcome: "Selecting a result opens a passage", argv: ["python3", "observe.py"], timeout_seconds: 90,
    } } as any);
    expect(reply.isError).toBe(true);
    expect(reply.result).toContain("observation interrupted");
    expect(w.streams).toEqual({ started: 1, closed: 1 });
    expect(w.calls.filter(c => c.argv[2] === "snapshot").length).toBe(1);
  });

  test("the existing pane retains job and lead observation identity limits after reload", async ($, on) => {
    const w = world(on, { mode: "build" });
    const observation = { id: "obs-1", outcome: "Selecting a search result opens its passage", finding: "contradicted",
      observed: "The generic page opened", receipt: "/session/builds/navigation/observations/obs-1/receipt.json",
      source: { tree: "0123456789abcdef", workspace: "/worktree" },
      runtime: { target: "http://localhost:3000", build_id: "old-build", binding: "mismatch" },
      source_unchanged: true, status: "complete", elapsed_seconds: 0.2 };
    w.builds([{ id: "navigation", phase: "complete", model: "gpt-6-astra", effort: "medium", workspace: "/worktree", objective: "Open the right passage", observations: [observation] }]);
    w.observations([{ ...observation, id: "obs-2", finding: "supported", observed: "The passage opened",
      receipt: "/session/observations/obs-2/receipt.json", source_unchanged: false,
      runtime: { target: "http://localhost:4000", binding: "reported", source_tree: "0123456789abcdef" } }]);
    await $.session.start({ surface: "terminal", isInteractive: true, cwd: "/project" });
    const pane = await $.ui.mount({ plugin: "omc", surface: "terminal", component: "Pane", requestId: "mission",
      props: { title: "OMC", isFocused: true, bodyColumns: 100, placement: "inline", scroll: { offset: 0 }, view: {} } } as any);
    expect(await pane.find({ type: "Text", text: /Observation contradicted.*Selecting a search result opens its passage/ })).toBeDefined();
    expect(await pane.find({ type: "Text", text: /Captured source 0123456789ab · runtime source mismatch/ })).toBeDefined();
    expect(await pane.find({ type: "Text", text: /\/session\/builds\/navigation\/observations\/obs-1\/receipt.json/ })).toBeDefined();
    expect(await pane.find({ type: "Text", text: /runtime source match reported · source changed during observation/ })).toBeDefined();
    await $.session.start({ surface: "terminal", isInteractive: true, cwd: "/project" });
    expect(await pane.find({ type: "Text", text: /\/session\/observations\/obs-2\/receipt.json/ })).toBeDefined();
    w.observations([{ ...observation, finding: "inconclusive", runtime: { binding: "unknown" }, status: "interrupted", error: "Recipe timed out" }]);
    await $.tool.call({ tool: "mcp__omc__build", operation: "status", request: {} } as any);
    expect(await pane.find({ type: "Text", text: /Observation inconclusive · interrupted/ })).toBeDefined();
    expect(await pane.find({ type: "Text", text: /runtime source unknown/ })).toBeDefined();
    expect(await pane.find({ type: "Text", text: /Recipe timed out/ })).toBeDefined();
    await pane.unmount();
  });

  test("the lead receives the falsifier contract and forwards a complete registration", async ($, on) => {
    const w = world(on);
    await $.session.start({ surface: "terminal", isInteractive: true, cwd: "/project" });
    const fields = w.schemas.work.properties.request.properties;
    expect(fields.falsifiers.items.required).toEqual(["name", "invariant", "files", "argv"]);
    expect(fields.falsifiers.items.properties.files.minItems).toBe(1);
    expect(fields.timeout_seconds.maximum).toBe(3600);
    const request = { falsifiers: [{ name: "heading-boundary", invariant: "Avoid heading lines",
      files: ["test/diff.test.js"], argv: ["npm", "test", "--silent"] }], timeout_seconds: 1500,
      external_effects: [], acceptance_passes_reason: "Existing suite is a regression guard" };
    const reply = await $.tool.call({ tool: "mcp__omc__work", operation: "add", request } as any);
    expect(JSON.parse(reply.result as string).data).toEqual(request);
    expect(JSON.parse(w.calls.find(c => c.argv[2] === "add").init.stdin)).toEqual(request);
  });

  test("ordinary Claude sessions remain untouched", async ($, on) => {
    const w = world(on, { active: false });
    await $.session.start({ surface: "terminal", isInteractive: true, cwd: "/project" });
    expect(w.registered).toEqual([]);
    expect(w.calls).toEqual([]);
    expect((await $.prompt.compose({ model: "claude-fable-5-1", promptModel: "claude-fable-5-1", surfaces: ["terminal"], tools: [], outputStyle: null, traits: [] })).sections.length).toBe(1);
  });

  test("native tools preserve argv boundaries and mission through session reload", async ($, on) => {
    const w = world(on);
    await $.session.start({ surface: "terminal", isInteractive: true, cwd: "/project" });
    expect(w.registered).toEqual(["work", "mission"]);
    await $.tool.call({ tool: "mcp__omc__mission", objective: "Replace the importer", outcome: "No duplicates", evidence: "fixture.json", constraints: "Preserve stored data" } as any);
    const reply = await $.tool.call({ tool: "mcp__omc__work", operation: "add", request: { brief: "$(touch /bad)\n'quoted'", objective: "Build" } } as any);
    expect(typeof reply.result).toBe("string");
    expect(JSON.parse(reply.result as string).ok).toBe(true);
    const add = w.calls.find(c => c.argv[2] === "add");
    expect(add.argv).toEqual(["/python", "/runtime/mod_bridge.py", "add"]);
    expect(JSON.parse(add.init.stdin).brief).toBe("$(touch /bad)\n'quoted'");
    await $.session.start({ surface: "terminal", isInteractive: true, cwd: "/project" });
    const composed = await $.prompt.compose({ model: "claude-fable-5-1", promptModel: "claude-fable-5-1", surfaces: ["terminal"], tools: [], outputStyle: null, traits: [] });
    expect(composed.sections[0].id).toBe("intro");
    expect(composed.sections.filter(s => s.id === "omc:mission").length).toBe(1);
    expect(composed.sections[1].text).toContain("No duplicates");
    expect(composed.sections[1].text).toContain("Challengers start from the seed commit");
    expect(composed.sections[1].text).toContain("The score is exactly the metric command's named finite JSON values");
  });

  test("the thin hill control shim forwards bounded starts and redraws daemon evidence after reload", async ($, on) => {
    const w = world(on, { mode: "hill" });
    await $.session.start({ surface: "terminal", isInteractive: true, cwd: "/project" });
    const fields = w.schemas.hill.properties.request.properties;
    expect(fields.metrics.items.required).toEqual(["name", "direction"]);
    expect(fields.metrics.items.properties.min_delta).toBeUndefined();
    expect(fields.slots.minimum).toBe(1);
    expect(fields.stable_after).toBeUndefined();
    expect(fields.contact_margin).toBeUndefined();
    expect(fields.slots.default).toBeUndefined();
    expect(fields.round_limit).toBeUndefined();
    expect(fields.timeout_seconds.maximum).toBe(3600);
    expect(w.schemas.hill.properties.operation.enum).toEqual(["start", "status", "stop", "close", "help"]);
    expect(fields.max_launches.minimum).toBe(1);
    expect(fields.max_tokens.minimum).toBe(1);
    expect(fields.max_seconds.minimum).toBe(1);
    expect(fields.runner.enum).toEqual(["codex"]);
    expect(fields.model.default).toBeUndefined();
    expect(fields.referee.default).toBe(true);
    expect(fields.acceptance_argv).toBeUndefined();
    expect(fields.acceptance_files).toBeUndefined();
    expect(fields.falsifiers).toBeUndefined();
    expect(fields.samples).toBeUndefined();
    const request = { id: "importer", workspace: "/project", objective: "Halve import latency", scope: ["src/importer.ts"],
      smoke_files: ["scripts/importer-smoke.ts"], smoke_argv: ["npm", "run", "smoke-importer"],
      metric_files: ["bench/importer.ts"], metric_argv: ["npm", "run", "bench", "--", "$(touch /bad)"],
      metrics: [{ name: "latency_ms", direction: "min" }], slots: 7,
      max_launches: 30, max_tokens: 100000, max_seconds: 1500, runner: "codex", referee: true,
      timeout_seconds: 1500, external_effects: [] };
    const initial = { id: "importer", completed: 0, stable_after: 9, consecutive_losses: 0, fresh_losses: 0,
      slots: 7, active: [{ name: "astra-1", model: "gpt-6-astra", spawn_epoch: 0, mechanism: "Replace repeated scans with an index" }],
      phase: "working", champion: { commit: "1234567890abcdef", entrant: "baseline", epoch: 0,
        score: { eligible: true, metrics: { latency_ms: 80 } } }, dead_count: 0 };
    w.hills([initial]);
    const started = await $.tool.call({ tool: "mcp__omc__hill", operation: "start", request } as any);
    expect(JSON.parse(started.result as string).data).toEqual({ operation: "start", request });
    const hill = w.calls.find(c => c.argv[2] === "hill");
    expect(hill.argv).toEqual(["/python", "/runtime/mod_bridge.py", "hill"]);
    expect(JSON.parse(hill.init.stdin)).toEqual({ operation: "start", request });
    const pane = await $.ui.mount({ plugin: "omc", surface: "terminal", component: "Pane", requestId: "mission",
      props: { title: "OMC", isFocused: true, bodyColumns: 100, placement: "inline", scroll: { offset: 0 }, view: {} } } as any);
    const band = await $.ui.mount({ plugin: "omc", surface: "terminal", component: "AbovePrompt",
      props: { hasSurvey: false, isWorking: false, maxRows: 10, bodyColumns: 120 } } as any);
    expect(await pane.find({ type: "Text", text: /Champion baseline.*1234567890ab/ })).toBeDefined();
    expect(await pane.find({ type: "Text", text: /Fixed scores: latency_ms=80/ })).toBeDefined();
    await $.tool.call({ tool: "mcp__omc__hill", operation: "start", request: { id: "importer" } } as any);
    expect(await pane.find({ type: "Text", text: /Challenger astra-1 \(gpt-6-astra\) · epoch 0.*Replace repeated scans with an index/ })).toBeDefined();
    expect(await pane.find({ type: "Text", text: /1\/7 slots/ })).toBeDefined();
    const completed = { ...initial, completed: 3, consecutive_losses: 1, fresh_losses: 1, dead_count: 2,
      champion: { commit: "abcdef1234567890", entrant: "astra-1", epoch: 1,
        score: { eligible: true, metrics: { latency_ms: 42 } } } };
    w.hills([completed]);
    await $.tool.call({ tool: "mcp__omc__hill", operation: "status", request: { id: "importer" } } as any);
    expect(JSON.parse(w.calls.filter(c => c.argv[2] === "hill").at(-1).init.stdin)).toEqual({ operation: "status", request: { id: "importer" } });
    expect(await pane.find({ type: "Text", text: /Champion astra-1.*abcdef123456/ })).toBeDefined();
    expect(await pane.find({ type: "Text", text: /Fixed scores: latency_ms=42/ })).toBeDefined();
    expect(await pane.find({ type: "Text", text: /Fresh consecutive losses: 1\/9 · eliminated mechanisms: 2/ })).toBeDefined();
    expect(await pane.find({ type: "Text", text: /Champion astra-1.*epoch 1/ })).toBeDefined();
    expect(await band.find({ type: "Text", text: /3 decided · K1\/9 astra-1/ })).toBeDefined();
    await $.session.start({ surface: "terminal", isInteractive: true, cwd: "/project" });
    const composed = await $.prompt.compose({ model: "claude-fable-5-1", promptModel: "claude-fable-5-1", surfaces: ["terminal"], tools: [], outputStyle: null, traits: [] });
    const instructions = composed.sections.find(s => s.id === "omc:mission").text;
    expect(instructions).toContain("Challengers start from the seed commit");
    expect(instructions).toContain("standalone Codex daemon owns the hill");
    expect(instructions).toContain("half the champion's lines, no added dependency, remove a layer, invert data flow");
    expect(instructions).toContain("a repeated eliminated mechanism is rejected before scoring");
    expect(instructions).toContain("The score is exactly the metric command's named finite JSON values, with the smoke command passing");
    expect(instructions).toContain("candidate.spawn_epoch === champion.epoch");
    expect(instructions).toContain("A stale loss cannot prove stability; a stale candidate can still win");
    expect(instructions).toContain("Opus is a read-only referee only for an exact tie across all ordered metrics");
    expect(instructions).toContain("Discard a stale verdict and compare cached measurements again without rescoring");
    expect(instructions).toContain("A failed referee keeps the champion");
    expect(instructions.toLowerCase()).not.toContain("test");
    expect(instructions).toContain("Promote a winner immediately before spawning the next candidate");
    expect(await band.find({ type: "Text", text: /3 decided · K1\/9 astra-1/ })).toBeDefined();
    w.hills([{ ...completed, phase: "stopped", active: [] }]);
    await $.tool.call({ tool: "mcp__omc__hill", operation: "stop", request: { id: "importer" } } as any);
    expect(await pane.find({ type: "Text", text: /importer · stopped · 3 completed · 0\/7 slots/ })).toBeDefined();
    await pane.unmount();
    await band.unmount();
  });

  test("notices enter the queue once and then receive an acknowledgement", async ($, on) => {
    const w = world(on);
    await $.session.start({ surface: "terminal", isInteractive: true, cwd: "/project" });
    w.notice();
    await w.clock.advance(5000);
    await w.clock.settle();
    expect(w.prompts.length).toBe(1);
    expect(w.prompts[0]).toContain("[notice abc]");
    expect(w.calls.filter(c => c.argv[2] === "ack").length).toBe(1);
    await w.clock.advance(5000);
    await w.clock.settle();
    expect(w.prompts.length).toBe(1);
  });

  test("a refused queued prompt keeps its notice pending", async ($, on) => {
    const w = world(on, { failSubmit: true });
    await $.session.start({ surface: "terminal", isInteractive: true, cwd: "/project" });
    w.notice();
    await w.clock.advance(5000);
    await w.clock.settle();
    expect(w.calls.filter(c => c.argv[2] === "ack")).toEqual([]);
  });

  test("status redraws and reports bridge failure without claiming current evidence", async ($, on) => {
    const w = world(on);
    await $.session.start({ surface: "terminal", isInteractive: true, cwd: "/project" });
    const ui = await $.ui.mount({ plugin: "omc", surface: "terminal", component: "AbovePrompt",
      props: { hasSurvey: false, isWorking: false, maxRows: 10, bodyColumns: 120 } } as any);
    expect(await ui.find({ type: "Text", text: /1 active/ })).toBeDefined();
    w.offline();
    await $.turn.complete({ reason: "answer", answer: "ok", durationMs: 1 } as any);
    expect(await ui.find({ type: "Text", text: /bridge unavailable/ })).toBeDefined();
    await ui.unmount();
  });

  test("the mission pane draws at its actual instance ID", async ($, on) => {
    world(on);
    await $.session.start({ surface: "terminal", isInteractive: true, cwd: "/project" });
    await $.tool.call({ tool: "mcp__omc__mission", objective: "Replace the importer", outcome: "No duplicates", evidence: "fixture.json", constraints: "Preserve stored data" } as any);
    const pane = await $.ui.mount({ plugin: "omc", surface: "terminal", component: "Pane", requestId: "mission",
      props: { title: "OMC", isFocused: true, bodyColumns: 60, placement: "inline", scroll: { offset: 0 }, view: {} } } as any);
    expect(await pane.find({ type: "Text", text: /Replace the importer/ })).toBeDefined();
    expect(await pane.find({ type: "Text", text: /build: working/ })).toBeDefined();
    await pane.unmount();
  });
});
