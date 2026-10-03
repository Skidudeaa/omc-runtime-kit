import { describe, expect, mock, test } from "claude-code/testing";

function world(on: any, options: { active?: boolean; failSubmit?: boolean } = {}) {
  const clock = mock.clock(on);
  mock.env(on, options.active === false ? {} : {
    OMC_PAIR_ACTIVE: "1", OMC_MOD_PYTHON: "/python", OMC_MOD_BRIDGE: "/runtime/mod_bridge.py", OMC_CAGE_LEADER: "/project",
  });
  const calls: any[] = [];
  const prompts: string[] = [];
  const registered: string[] = [];
  const schemas: Record<string, any> = {};
  let mission: any = null;
  let notices: any[] = [];
  let hills: any[] = [];
  let failBridge = false;
  on("session.start", ($: any, e: any) => ({ cwd: e.cwd }));
  on("session.end", () => ({}));
  on("turn.complete", () => ({ text: "ok" }));
  on("tool.register", ($: any, e: any) => { registered.push(e.name); schemas[e.name] = e.inputSchema; return { value: { tool: `mcp__omc__${e.name}` } }; });
  on("command.register", ($: any, e: any) => ({ value: { command: e.name } }));
  on("prompt.compose", () => ({ sections: [{ id: "intro", scope: "shared", text: "Core instructions" }] }));
  on("prompt.submit", ($: any, e: any) => {
    if (options.failSubmit) return { drop: "test refusal", text: e.text };
    prompts.push(e.text); return { text: e.text };
  });
  on("process.run", ($: any, e: any) => {
    calls.push(e);
    if (failBridge) return { value: { exitCode: 1, stdout: '{"ok":false,"error":"bridge offline"}', stderr: "" } };
    const op = e.argv[2];
    const request = JSON.parse(e.init.stdin);
    let body: any = { ok: true, data: request };
    if (op === "mission") mission = request;
    if (op === "snapshot") body = { ok: true, mission, notices, hills, rows: [{ work_id: "build", phase: "working", pending: "-", worker: "alive", continuity: "initial", lease: "14m" }] };
    if (op === "ack") notices = notices.filter(n => !request.ids.includes(n.id));
    return { value: { exitCode: 0, stdout: JSON.stringify(body), stderr: "" } };
  });
  on("process.spawn", async function* ($: any, e: any) {
    calls.push({ argv: e.argv, init: { stdin: e.input } });
    yield { stream: "stdout", text: JSON.stringify({ ok: true, data: JSON.parse(e.input) }) };
    return { value: { code: 0, signal: null } };
  });
  on("ui.render", ($: any, e: any) => $.ui.resolve(e).Box({ children: [] }));
  return { clock, calls, prompts, registered, schemas, notice: () => { notices = [{ id: "abc", text: "work build: acceptance PASSED" }]; },
    hills: (snapshot: any[]) => { hills = snapshot; },
    offline: () => { failBridge = true; } };
}

describe("omc", () => {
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
    expect(w.registered).toEqual(["work", "mission", "hill"]);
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
    const w = world(on);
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
