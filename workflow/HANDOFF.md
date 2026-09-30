# Consolidated source — 2026-09-18

Current policy: [Three Pillars audit and configuration](../OMC-CONFIGURATION-RECOMMENDATIONS.md). High implementation is now the default; xhigh implementation and separate reviewer model selection are supported. The medium-default statements below are historical.

Latest repair: [user-selected Claude leads and linked-team cleanup](../HANDOFF-2026-09-22-MODEL-SWITCH-ACTIVATION.md). **Mac and DigitalOcean active.** The session monitor now sees linked baseline teams and shuts down fully completed ones through the native gate. Earlier activation statements below are historical.

Latest: [direction supervision and both-host activation](../HANDOFF-2026-09-21-DIRECTION-SUPERVISION.md). Older notes below are historical.

Current behavior and activation: [execution authority and acceptance recovery](../HANDOFF-2026-09-21-EXECUTION-MANDATE.md). The older two-strike/mandatory-orientation notes below are historical; existing ledgers retain their original limits, while new registrations use the current STEP_PROTOCOL.

This component now lives under `~/jan25/omc/workflow`. `omc` launches it by default; `omc --legacy` is the old fallback. The active installation transaction and migration record are in `../HANDOFF.md` and `../MIGRATION.md`. Historical paths and transactions below are retained as evidence.

# Active overhaul — 2026-09-18
- Shared kit transaction `f06bba953aa6457292661f60628c9383` is active. Mac Codex and its code-mode host are separately copied and SHA256-pinned; desktop app updates cannot replace either. The checker probes the companion executable as well as actual wrapper/prompt/MCP settings.
- All Astra OMC profiles now pin `service_tier="default"` and `features.fast_mode=false`; the checker probes effective Codex features and launch overrides cannot enable Fast mode. Reasoning efforts are unchanged.
- A remains high; B selects `omc-pair/medium`. `omc-pair --worker-policy high-first [task]` selects `omc-routine/high` for control runs. Initial high requires a logged exception; independent review remains outside the implementation loop.
- Candidate `~/.local/share/omc-pair/staged-20260918-214224/candidate` is built and published. It restores the kit's reviewed source archive before compilation, avoiding regressions from stale installed plugin source. Coordinator, protocol, gate, supervisor and source archive are hashed.
- `pair_runtime.py` adds a SQLite journal outside native team cleanup. It gates enrollment, native claims, correlated decisions/acknowledgements, fixed independent acceptance, unchanged source/check hashes, and the two-attempt budget across replacement teams. Ambiguous native mutations require readback reconciliation; they are never blindly replayed.
- B startup publishes truthful waiting-for-binding worker status first. The lead launches asynchronously and binds during startup. B inboxes use the durable step protocol instead of contradictory native terminal-transition instructions. Implementation trials explicitly select the executor role.
- Native completion now forwards a plain-text nested-delegation skip reason required by broad native tasks. The real native claim/completion regression uses an auto-delegation task.
- Supervisor states distinguish awaiting lead, awaiting acknowledgement, explicit hold, uncertain transitions, expiring claims and unknown progress. A reported live child command is observable; model thinking is not inferred from silence.
- 52 Python workflow tests, 113 candidate runtime tests and 53 kit tests pass. `omc-check` and `omc-pair --check` pass. See LIVE_EVALUATION.md for actual live results; runtime checks alone establish no effort-policy savings.
- Live matched pilot: medium and high each completed in one attempt and passed withheld review. Medium used 13.5% fewer total tokens but took 14.6% longer (252.7 versus 220.6 seconds). One fixture is inconclusive; B remains experimental. Raw evidence is in `~/.local/share/omc-pair/evaluations/pilot-20260918-214319/pilot-summary.json`.
- Limits: clean baseline and repository-only reversible work with fixed mechanical checks; no external-effect workflow, malicious-agent isolation or enforced per-tool editing boundary. Native recovery/adoption and real long-delay throttle responses remain uncertified. Native leases remain authoritative.
- Rebuild: `PATH="$HOME/.local/bin:$PATH" python3 build_candidate.py` with no B session active. Kit activation/rollback requires no OMC-owned work; unrelated standalone Claude is excluded. Kit rollback details are in its HANDOFF.md.
- The sections below are historical; older pending activation, candidate paths and test counts are superseded.

# Handoff — OMC supervision work, 2026-09-17/18

Written for a fresh session with no prior context. Everything below is verifiable from git
history, the files named, or the commands given. Where something is unproven, it says so.

## 1. What this is about

Current launcher policy (2026-09-18): independent projects may run A/B concurrently. Locks cover Git common-directory and native OMC team-state identity; linked worktrees sharing either remain mutually exclusive. Reattachment is project-specific. Global maintenance exclusion remains in force for shared runtime upgrades. The original sequential comparison below describes the initial experiment, not the current launcher limit.

Current verification: **29 pair tests and 38 kit tests pass**, including two project sessions on a private tmux server with inert agents, project-specific reattachment, duplicate rejection, and mixed A/B admission. Live read-only checks find Theater6 blocked by its existing team and an unrelated project unblocked. This is launcher evidence, not a completed concurrent model-driven workload.

The worker-skills fix is tested and staged, **not activated**. The observed worker catalog was 375 skills; staged no-model probes now show zero automatic catalogs and zero enabled MCP servers. See `../omc-runtime-kit/HANDOFF.md` for the exact private transaction, activation gate, and rollback. Installed entry points load this launcher and the kit inspection module from their checkouts; the B candidate binaries and supervision protocol were unchanged.

Amo runs Claude Code (Fable 5.1) as an orchestrator over Codex (gpt-6-astra) workers via
**oh-my-claudecode (OMC) 5.4.0**, launched with `omc`. The complaint that started this:
Astra would run autonomously for 5–30 minutes while Fable "sat with his thumb up his ass" —
no back-and-forth, no arbitration, decisions made without the lead.

The night's work produced **B = `omc-pair`**: a supervised-collaboration variant, run as a
sequential (not concurrent) comparison against **A = `omc`** (unchanged).

## 2. Where things live

| Thing | Path | Git |
|---|---|---|
| omc-pair project (this) | `~/jan25/omc-pair` | own repo, `main` |
| OMC runtime kit (Mac recovery kit, A's baseline) | `~/jan25/omc-runtime-kit` | own repo, `main`; tag v1.0.1 + commit `90480e5` (Claude client unlocked, untagged) |
| B runtime (patched plugin copy, built) | `~/.local/share/omc-pair/staged-20260918/candidate` | **not in git**; rebuild with `build_candidate.py` |
| B integrity manifest | `~/.local/share/omc-pair/candidate.json` | not in git; `omc-pair --check` verifies |
| B throttle logs | `~/.local/share/omc-pair/throttle/<session>.jsonl` | not in git |
| Post-run team evidence (B only) | `<project>/.omc/state/team-archive/<team>-<ts>/` | not in git |
| Entry points | `~/.local/bin/omc-pair`; `~/.zshrc` defines `omc()` → `omc-pair --baseline` | zshrc backup at `~/.local/share/omc-pair/zshrc-before-*` |
| A runtime lock | `~/.config/claude-omc/runtime-lock.json` | backups `runtime-lock.before-codex-0.155-*.json`; no longer contains `versions.claude` |

## 3. Chronology (what happened, in order)

1. **`omc` "[exited]" investigation.** Not a crash: bare `omc` = `omc launch` into tmux; the pane
   ended because the OMC runtime-lock hook blocked prompts after Claude Code auto-updated
   (2.1.274→2.1.275). Lock re-accepted. Also fixed: Codex `config.toml` MCP "mismatch" (false
   positive from OMC's line-based TOML parser — rewrote 6 sections to OMC's canonical single-line
   form), and `omc-native-session` hook misclassified as non-OMC (annotated its comment).
2. **Sextant removed** (user: project in hibernation). `npm unlink -g sextant`; hooks/permissions/
   MCP entries scrubbed from 57 files across repos, `~/.claude/settings.json`, `~/.claude.json`,
   OMC registry, Codex config. Backup tar: `~/.claude/backups/sextant-removal-20260918T001316Z.tar`.
   10 git-tracked project `.claude/settings.json` files were emptied to `{}` and are now dirty in
   those repos (Steward, FF26, wayGrade, solarWatch, physioTheater, Noctober24, BLACnativeARglasses,
   Dictum/dictum-multispeaker-dialogue, Steward/server, physioTheater/paper-texture-lab).
3. **Disk was 100% full** (112 MiB free). Freed ~19 GB: `uv cache clean`, `brew cleanup`. Still ~98%.
   Larger untouched candidates: `~/.cache/codex-runtimes` 3.2 GB, `~/Library/Caches/interpreter-updater` 1.9 GB.
4. **Codex auto-updated** (0.154→0.155, worker alpha.6.2→alpha.9). Lock gate blocked; reviewed and
   accepted via `omc-check --propose-lock` / `--accept-lock`. Kit `doctor` now reports
   `codex_worker` version mismatch — **expected**; kit v1.0.1 pins the old Codex. Needs a v1.0.2
   once the new Codex is trusted.
5. **Worker startup defect diagnosed**: MCP `t` fails and "skills context budget exceeded". Root
   cause: Codex loads 311 plugin skills despite per-plugin disables. Fix = `features.plugins=false`
   in the worker helper/presets. **Assigned to a separate process (plan "Stop inherited plugin
   loading in OMC workers"). Not done. Affects both A and B workers.** Do not edit
   `~/.local/share/omc-fixes/startup-profile-20260917/runtime-tools/worker_profiles.py` or
   `~/.codex/omc-*.config.toml` without confirming that process is not mid-edit.
6. **B designed and built** (plan "Fable–Astra supervised collaboration", approved). See §4.
7. **First live B run** (team `inc37-queue-determinism-read-u`, 26 min, 35 messages). Protocol
   worked: every consult/step_ready got a correlated decision in 12–50 s; every decision acked
   before resumption; real arbitration observed both ways (Astra corrected Fable's expected proof;
   Fable redirected Astra off an already-refuted hypothesis). **Runaway risk was in Fable**: on an
   open-ended "diagnose" task it spent ~29 min in private reproduction while worker-1 sat blocked
   with a 15-min lease ticking. Post-run evidence was lost because cleanup deleted the team dir.
8. **Thread-throttling amendment** (user's model: decide the stop before starting, external trigger
   enforces it). Two-strike cap, done-artifact per brief, runtime throttle, cleanup evidence archive.
   See §4.
9. **Made omc-pair its own project**, committed both repos.
10. **Post-session review found two defects in the amendment, both fixed (`b3f8d06`):**
    - The evidence archive was hooked on `team-ops.teamCleanup`, but the runtime's shutdown
      path calls `monitor.cleanupTeamState` — so the inc38 team was deleted with **no archive**.
      Now hooked on both paths via `team-evidence-archive.ts`; verified end-to-end through the
      built B runtime, not just a unit test. Lesson: the vitest passed on a function the runtime
      never called.
    - The throttle keyed liveness on the tmux session, which its own window kept alive after
      the lead exited — it never stopped and **blocked A**. Now exits on lead-pane death and
      kills the empty session.
    - Also cleared upstream test-fixture pollution (`legacy-v1-team` etc.) from `~/.omc/state/team`.
    Net: **no B run has produced surviving evidence yet, and the throttle has never fired.**
    Both inc37 and inc38 records are gone. The next `omc-pair` run is the first real observation.
11. **Claude Code client version removed from the lock** (kit commit `90480e5`). Kit v1.0.1 had only
    downgraded client drift from FAIL to an INFO line, so every Claude auto-update still nagged and
    needed a manual lock bump. Now `omc-check` never writes or compares `versions.claude`; the
    observed client is reported as `claude_client` under `--json` only. Legacy locks that still
    carry the key pass normal checks; `--accept-lock` stays strict (regenerate stale candidates via
    `--propose-lock`). `kit.py context()` still requires a working `claude` but never pins it.
    Installed `~/.local/bin/omc-check` and the live lock were updated in place. Kit tests 34/34.

## 4. What B actually changes (and what it doesn't)

**Unchanged from A:** models (Fable 5.1 lead, gpt-6-astra workers), effort (high), permission mode
(`dontAsk`), worker sandbox (`workspace-write`, `--approve-for-me`, bypass stripped), worktrees,
task claiming/lease semantics, independent review + integration gate, runtime lock.

**Changed (B only, via `runtime.patch` + `coordinator.txt`):**
- Worker overlay (Codex only): consult at material obstacles; correlated `decision`→`decision_ack`
  before resuming; `blocked/awaiting_leader_decision` while waiting; lease-expiry release/reclaim
  rules; **two-strike cap** with `blocked_record`; **named done-artifact** or refuse the brief;
  **`throttle_checkin` is mandatory to answer**. Non-Codex workers untouched.
- Lead prompt: active supervision (read unread mailbox, not just counts, every 15–30 s); correlated
  JSON decisions; **two-strike cap on Fable's own verification**; done-artifact in every brief;
  **`throttle_checkin` is a hard interrupt** — decision or explicit hold, never more investigation.
- Runtime: `teamCleanup` archives config/events/mailboxes/tasks/worker status before deletion.
- `omc-cli-rendering`: with `OMC_PAIR_ACTIVE=1`, worker commands use the absolute B runtime path.
- `throttle.py`: tmux window inside each B session; pings leader when a request is unanswered
  ~10 min or a blocked worker's lease is within 3 min; pings a *working* worker silent ~25 min.
  Rate-limited per request. Never kills, never edits lifecycle, never resends. Exits with the session.

**Launcher guards:** `omc-pair` refuses to start if A or leftover OMC workers own the same repository
or native team-state directory; reattaches only to that project's B session. Independent projects
may launch concurrently. It refuses Claude flags (no resume/permission overrides), verifies candidate
hashes and baseline drift, and retains global shared-runtime maintenance checks. Absolute-path
invocations bypass the shell guard — this is a convenience interlock, not OS enforcement.

**User's standing instruction: "don't let it get watered down."** Cap and timer thresholds change
only on evidence that a rule produced a *wrong* outcome, not a slow one, and the change goes in git.

## 5. Earlier verification state (before the concurrency/startup refinements above)

- omc-pair Python: **19/19** (launcher 10, throttle 9)
- kit Python (`pytest tests`): **34 passed, 20 subtests** (after `90480e5`)
- B candidate vitest, targeted: **57/57**; full `src/team`: **2005 passed, 8 skipped, 0 failed** (real HOME;
  running with `OMC_STATE_DIR` or a fake HOME fails ~50 *upstream* tests that assume defaults — not ours)
- Archive end-to-end via built runtime `team api cleanup`: **passed**
- tsc + eslint on changed TS: clean
- `omc-check` (A): PASS, no INFO line (Claude client no longer locked; see §3.11)
- `omc-pair --check`: candidate verified
- `kit.py verify`: ok; `kit.py doctor`: codex_worker mismatch (expected, see §3.4)

**Not verified:** whether Fable *obeys* a `throttle_checkin` under real hyper-focus. The live
session that ran tonight started before the amendment, so its Fable prompt is the old one; the
throttle was attached retroactively. The next `omc-pair` launch is the first real test.

## 6. Open issues, in priority order

1. **Activate the staged worker-isolation fix** after live teams finish; exact transaction and
   proof boundaries are in the kit handoff. Current workers can still show `failed: t` and skill-budget
   warnings. Source changes and passing probes do not alter an already-loaded worker prompt.
2. **Observe Fable under throttle** — run a fresh `omc-pair` on a task with a deliberately
   open-ended diagnosis and watch `~/.local/share/omc-pair/throttle/<session>.jsonl` plus the
   archived mailbox. Success = a `decision`/`hold` correlated to the pending request within a few
   minutes of the ping. Failure = Fable keeps investigating → design runtime enforcement, do not
   soften the prompt.
3. **Kit v1.0.2** — source now captures Codex 0.155 pins and worker isolation; activation and a fresh
   full-task validation remain before tagging. Separately reconcile the `omc-native-session` comment and the
   two-worker coordinator text that is in the kit but never installed to `~/.claude/CLAUDE.md`
   (live CLAUDE.md lacks the `<!-- amo-omc-kit:begin/end -->` markers; a `kit.py install` today
   would append a duplicate block). Do this only after a clean two-worker A run on 0.155.
4. **Dirty `{}` settings files** in ten repos from the sextant removal — commit or `git rm` per repo.
5. **Disk** still ~98%.
6. **Deferred by user:** VelaTerm integration (backburner); GUI/dashboard for supervision (after
   B is proven); DigitalOcean droplet (kit is macOS-only, Linux provisioning not started).
7. **Codex versions still exactly pinned — decision deferred by user ("not yet").** After §3.11
   the Claude client can't trip the gate, but `versions.codex_npm` and `versions.codex_worker`
   still do. `ChatGPT.app` auto-updates the worker binary (alpha.6.2→alpha.9 happened this
   session) and npm Codex moves too; each time requires the propose/diff/accept ritual in §7.
   This is the most likely next "it's broken again". Proposed middle ground, not implemented:
   keep the live wrapper/safeguard checks strict (`--approve-for-me`, sandbox flags, profile
   safeguards are already probed against the real binary), make only the two Codex version
   strings informational like `claude_client`. Argument against: the version gate is what forces
   a look when Codex changes behaviour under the wrapper. Revisit when the user says so.

## 6a. Using A/`omc-check` from other projects

The lock is global (`~/.config/claude-omc/runtime-lock.json`); `omc-check` is project-independent
except that it merges `<project>/.claude/settings.json` and `.claude/settings.local.json`. A project
that overrides `model`, sets `ANTHROPIC_API_KEY`/`ANTHROPIC_AUTH_TOKEN`/`ANTHROPIC_BASE_URL`, or
enables Bedrock/Vertex/Foundry will FAIL the gate there — correctly. The `{}` files from the
sextant removal (§3.2) are harmless.

What can still block, and whether it's intended:
- Claude Code auto-update → **no longer blocks** (§3.11).
- Codex npm/worker auto-update → **blocks, by design** (§6.7). Re-accept via §7.
- OMC upgrade, runtime file hash drift, wrapper/profile edits → blocks, by design; that is the lock.
- Running from a shell where `~/.local/bin/codex` is not first in PATH → blocks ("Launch PATH
  selects a Codex binary that bypasses the worker wrapper"). Use the normal interactive shell.
- Worker `MCP startup incomplete (failed: t)` / skills budget warning → staged isolation fix awaits activation (§6.1).

## 7. How to operate

```sh
omc-pair --status      # blockers + candidate/activation state, no launch
omc-pair               # start B or reattach to this project's B session
omc-pair "task text"   # start B with a task; refused if this project already has a session
omc                    # A; independent projects may run concurrently
omc-check              # A runtime lock gate; Claude Code updates never trip it. On Codex/OMC/tmux drift:
omc-check --propose-lock --omc-version 5.4.0 > /tmp/lock.json && diff -u ~/.config/claude-omc/runtime-lock.json /tmp/lock.json && omc-check --accept-lock /tmp/lock.json --omc-version 5.4.0
python3 ~/jan25/omc-pair/build_candidate.py   # rebuild B runtime (refuses while B live)
```

Review a finished B run: `ls <project>/.omc/state/team-archive/`, then read `mailbox/*.json`
(bodies are JSON: kind/task_id/step_id/reply_to/decision) and `events.jsonl`.

Ending a stuck run: `omc team shutdown <team>` from the project dir first; kill tmux sessions only
after; the guards will tell you what is still alive. Never kill the other process's sessions
without checking `omc-pair --status` and the pane contents.

## 8. Judgment calls made, for the record

- Kept `dontAsk` as the lead's permission mode; did not use `--madmax`/bypass for the lead.
- Did not run `omc setup` to add CLAUDE.md markers (user: leave CLAUDE.md as is).
- Did not touch the other process's startup-fix files; B inherits the defect deliberately.
- Rejected a hard wall-clock kill in favor of a forced re-decision (announced long builds survive).
- Two-strike cap is hard for workers, near-hard for Fable (only the user is above Fable).
- B runtime kept out of git (5k-file plugin copy); reproducibility via `runtime.patch` + hashes.
