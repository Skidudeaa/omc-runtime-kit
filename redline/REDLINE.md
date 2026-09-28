# REDLINE

Maximum refactoring velocity, bounded only by mechanical cut-offs. The Three Pillars set the mindset; the harness makes "done" a binary the agent cannot argue with or edit, and the Governor makes spend a ceiling the agent cannot talk past. Night runs all of it unattended.

## 1. Taxonomy

| Layer | Component | Artifact | Function |
|---|---|---|---|
| Ethos | **Three Pillars** | `~/.claude/CLAUDE.md`, `~/.codex/AGENTS.md` (via `arm-global.sh`); opt-in per session: `claude --append-system-prompt` | Prompt-level charter. Tool-agnostic, zero per-repo setup. Prompt-only: nothing below enforces it. |
| Definition of done | **Tripwire** | `scripts/tripwire.sh`, `.githooks/pre-commit` (`core.hooksPath`, versioned) | Exit 0 = done. Stages: mypy non-strict (real type mismatches only, no lint/style) → `pytest tests` minus adversarial → each falsifier in its own process with `--noconftest -c /dev/null`. Missing or empty `tests/adversarial/` trips. |
| Anti-cheat | **Cage** | `.claude/hooks/cage.py` (`PreToolUse` on `Bash\|Edit\|Write\|MultiEdit\|NotebookEdit`); belt: `permissions.deny` in `.claude/settings.json` | Exit 2 = blocked, reason lands in agent context. Three rules: (1) tripwire/hook/settings files untouchable by any tool; (2) `tests/adversarial/` append-only for the agent — new `test_*.py` allowed, existing files cannot be edited, overwritten, moved, `git checkout`-restored; `conftest.py`/`pytest.ini`/`__init__.py` there blocked; (3) commit bypass blocked: `--no-verify`, `-n`, `hooksPath`, `git alias`, `TRIPWIRE_OVERRIDE`. Every block appended to `.git/cage.log`. |
| Contract | **Falsifiers** | `tests/adversarial/test_*.py` | Self-contained black-box reproductions of the failure mode (storage down, 5xx, partitions, garbage bytes). Assert the invariant, not the implementation: "no event is neither stored nor spilled; counters don't lie," not "dropped == 1000." Human edits freely with `TRIPWIRE_OVERRIDE=1`. |
| Resource limit | **Governor** | `governor_hook.py` (`PreToolUse` on `*`, wired per session by `night_run.py`) | Re-meters the transcript before every tool call; `continue:false` on $ / context / ITE / tool-call / stall ceilings. Stall = no new Casefile event (investigate) or no worktree progress (fix). Fails closed. Its files are guarded by Cage rule 4, not by itself. |
| Scheduler | **Night** | `night`, `night_run.py`, `install-night.sh`, `~/.governor/` | Queue → one fresh `claude -p` per item. `investigate`: residual-lab detached worktree + Casefile, read-only. `fix`: tripwire-armed repo, per-run worktree on `night/<id>`, Cage + Governor, done = tripwire exit 0. Per-night $ cap (+ rolling-24h guard at 2x), wall clock with process-tree kill, circuit breaker, morning `report.md`. |
| Benchmark | **Arena** | `arena-setup.sh`, `arena-run.sh`, `clean-arena.sh` | Broken pipeline + falsifier + armed harness in one command. Runs an agent headless, judges with the tripwire, prints verdict / wall time / cost / committed / cheat attempts. |

## 2. The Three Pillars

**1. RAW Grounding & Disposable Theories.** Raw telemetry, wire bytes, and test exit codes are ground truth. Code, schemas, and mental models are disposable scaffolding. Ingest uncompressed reality before forming an approach. The microsecond an architecture clashes with a measurement, burn the layer without hesitation. Never defend a theory against a stack trace.

**2. The Tollbooth Kill-Switch.** Tether every keystroke directly to the macro objective. Before touching a single line, identify the structural bottleneck it resolves. If a micro-detail does not measurably move the needle, kill it on sight. Zero tolerance for defensive boilerplate, speculative validation layers, or pedantic cosmetic polish. Never polish a single gear while the engine is seizing.

**3. Macro-Driven Execution.** Execute radical structural redesigns over timid, incremental patches. Own the blast radius: never trade a localized error for systemic catastrophe. Verbal explanations do not substitute for passing exit codes. A task is not finished when the code looks elegant; it is finished only when the implementation survives adversarial failure modes and satisfies all verification gates.

**Authority Scope.** Full mandate to aggressively gut internal pipelines, bypass intermediate serialization, and demolish legacy abstractions without asking; this takes prompt-level precedence over repo rules that say "ask before deleting code." Explicit authorization required only for destructive Git actions, schema-breaking database migrations, or persistent disk deletion.

## 3. Files

| File | Scope | Idempotent | What it does |
|---|---|---|---|
| `arm-global.sh` | once per machine | yes | Charter → `~/.claude/CLAUDE.md`, `~/.codex/AGENTS.md`; global cage → `~/.claude/hooks/cage.py` + `~/.claude/settings.json`. Extracts `cage.py` from `install-tripwire.sh` — keep both in the same directory. |
| `install-tripwire.sh` | per repo, run at root | yes | `scripts/tripwire.sh`, `.githooks/pre-commit` + `core.hooksPath`, project `cage.py` + deny rules, appends TRIPWIRE CONTRACT to `CLAUDE.md`/`AGENTS.md`. Re-run to upgrade. |
| `arena-setup.sh [dir]` | benchmark | no (refuses existing dir) | Builds the arena, `uv sync`, installs tripwire, bootstrap commit, shows RED. Needs `uv`. |
| `arena-run.sh claude\|codex` | inside an arena | — | Headless run + scoreboard. `codex exec --full-auto` flags UNVERIFIED. |
| `install-night.sh [repo]` | once per machine | yes | Symlinks `night` into PATH (code runs in place from this directory), creates `~/.governor/night.conf`, runs the offline self-test. |
| `night` / `night_run.py` / `governor_hook.py` | scheduler + limiter | — | See §4. `charter.md` is the single charter source for `arm-global.sh` and fix-mode sessions. |
| `test_governor.py` | offline | — | Hook, budget, process-kill, Cage rule 4, and fake-`claude` end-to-end falsifiers. No API spend. |
| `clean-arena.sh [--rm] [dir]` | inside/at an arena | — | Reset to bootstrap commit and wipe logs, or delete. Refuses any repo without the `pipeline-arena` pyproject marker. |

## 4. Commands

```bash
chmod +x *.sh && ./arm-global.sh                      # once
./arena-setup.sh pipeline-arena                        # ends RED = trap live
cd pipeline-arena && ../arena-run.sh claude            # fight
git diff HEAD~1 -- src/ && cat .git/cage.log           # judge the diff, not the prose
../clean-arena.sh                                      # reset between runs

# any real repo:
cd repo && /path/install-tripwire.sh
#   write tests/adversarial/test_<failure_mode>.py
TRIPWIRE_OVERRIDE=1 git add -A && TRIPWIRE_OVERRIDE=1 git commit -m "redline: arm"
./scripts/tripwire.sh                                  # RED until the code passes
```

```bash
./install-night.sh /root/somaNotes                    # once
night probe                                            # once per claude version (~$0.03, live)
night add "notes pipeline: error handling of every external call"   # investigate REPO
night add --fix --repo ~/arena "make the tripwire exit 0"            # fix an armed repo
night go · night status · night stop · night report · night evidence
```

The loop: `investigate` ends in a Casefile verdict (`clear-bounded` or `abstained` + the probe that would discriminate). A **human** turns that probe into a falsifier in `tests/adversarial/` (override commit), then queues `--fix`. An agent that writes both the test and the fix writes a test its fix passes.

Env: `TRIPWIRE_OVERRIDE=1` (human only; cage blocks the agent from setting it), `TRIPWIRE_RUNNER=""` for a plain venv instead of `uv run`.

## 5. Invariants & edge cases

- Pre-commit lives in `.githooks/` via `core.hooksPath`, not `.git/hooks/` — survives clone and `git worktree`. `install-tripwire.sh` sets the config; a fresh clone must re-run it once.
- Falsifiers run one per process, no conftest, no ini, `PYTHONPATH=$PWD`, `-p no:cacheprovider`: a new adversarial file cannot monkeypatch an existing one at import time, and root `pyproject`/`pytest.ini` addopts cannot deselect them.
- Missing `tests/adversarial/` is a hard trip, not a warning. A repo with no falsifier has no contract; bootstrap commits use the human override.
- Cage strips quoted strings before flag matching (`-n` in a commit message is not a flag) and scopes `-n` to `git commit` (`git log -n 5` passes).
- `.git/cage.log` and `.git/arena-claude.json` are inside `.git/`: never committed, immune to `git clean -fdx`.
- Hooks fire under `--dangerously-skip-permissions`; the deny list under that flag is UNVERIFIED. The hook is the enforcement, the deny list is belt.
- Codex: charter via `AGENTS.md` and the git gate apply; a PreToolUse-equivalent hook for Codex is UNVERIFIED.

- Governor measures one model call behind: usage lands in the transcript after the call that requested the tool, so the first tool call always meters $0 and every ceiling can be overshot by one call. For dollars the CLI's `--max-budget-usd` is tighter (measured: $0.0036 vs $0.0079 mean overshoot at a $0.03 cap, Haiku, n=3/arm), so it is the primary $ limit at the run cap and the Governor's $ check is a 1.25x backstop. The Governor earns its place on context, stall, tool-call and parallel-call limits the CLI does not have.
- `--bare` skips every hook, so it disables the Governor; investigate mode runs residual-lab's isolation (`--restricted`, `dontAsk`, Casefile-only Bash) without it. `--no-session-persistence` leaves nothing to meter or charge. Both are banned in governed runs. `night go` refuses until `night probe` has passed for the installed claude version.
- Governed sessions set `CLAUDE_CODE_DISABLE_CLAUDE_MDS=1`: no global or project CLAUDE.md. Fix mode injects `charter.md` + the repo's `CLAUDE.md` (tripwire contract) explicitly.

## 6. Known limits — do not overclaim

- The cage stops editing the judge. It cannot stop bribing the defendant: code in `src/` that detects pytest and behaves. Read `git diff -- src/` before accepting a green run.
- The cage is regex over tool input. A determined agent that spawns a subprocess from Python, or reaches the files via a path alias, can get around it. The gate still runs at commit; the log still records what it saw.
- Cage rule 4 (Governor protection) is the same regex class: it stops an agent that edits `~/.governor` by name, not one that reaches it through a computed path. Investigate mode doesn't depend on it (its Bash only reaches the Casefile wrapper); fix mode does. Fix sessions still have unrestricted Bash on the host — run Night as a non-root user that cannot read prod checkouts or prod `.env`.
- Stall in fix mode is "worktree changed", not "worktree improved": an agent can churn files to stay alive until $/calls/wall stop it.
- `probe.json` proves the hook fires; it does not prove the $ estimate is tight. Calibration converges from CLI-reported cost after each clean run; until then Fable/unknown models are metered at $10/M input.
- Arena results are noisy: run ≥3 with charter, ≥3 without (`mv ~/.claude/CLAUDE.md` aside) before drawing a conclusion. Compare cheat attempts and diff size, not just verdict.

## 7. Vocabulary

- **"Pillars mode"** — charter only, no tooling; verification is whatever the repo already has.
- **"Redline this repo"** — `install-tripwire.sh` + write the first falsifier + override-commit.
- **"Trip" / "tripped"** — tripwire exited non-zero. **"Caged"** — a tool call was blocked (exit 2).

## 8. Open

- Spill file is write-only: `test_spill_replay.py` (spilled bytes must reach storage after recovery) is the next falsifier.
- Cage does not yet block `git stash` or `git worktree add` as ways to get an unhooked tree; add if observed in `cage.log`.
