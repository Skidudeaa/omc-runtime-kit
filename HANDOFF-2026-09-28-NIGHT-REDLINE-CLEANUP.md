# Handoff 2026-09-28 — Night/Governor in Redline, residual-lab fixes, worktree cleanup, OMC worktree leak

Snapshot as of 2026-09-28 ~13:40 CT. Recheck live state before acting.

## 1. State at handoff

| What | Where | State |
|---|---|---|
| Redline + Night + Governor | `redline/` in this repo (commit `e5ea54f`) | Committed, pushed. Offline suite `redline/test_governor.py` ALL PASS (39 checks), pyright 0 errors |
| Night on the droplet | `/root/redline` (rsync copy, **not** a git checkout), `/usr/local/bin/night` → it | Installed, `night probe` passed on claude 2.1.280, REPO=/root/somaNotes, queue empty, not scheduled |
| residual-investigator | Mac `~/.agents/skills/residual-investigator` (symlinked from `~/.claude/skills`), droplet same path | **Patched in place**: residual-lab 1.1.1, bullseye 1.0.2, 38 tests pass on both hosts. Not a git repo. Release bundle `~/Downloads/amo-code-skills-macos-2026.09.01` + its `SHA256SUMS` still say 1.1.0/1.0.1 |
| OMC launcher liveness fix | `a4a3d34` (workflow/launcher.py, runtime/release_manager.py) | Committed, pushed; **not deployed** (frozen candidate: needs `kit.py install` + `workflow/build_candidate.py` per host) |
| Droplet omc checkout `/root/jan25/omc` | `main` at `6fb57e7` | Behind origin; not pulled |

Commits this session: `a4a3d34`, `672966a` (ignore `.agents/`, `skills-lock.json`), `e5ea54f` (Redline), plus this handoff.

## 2. Night / Governor (Redline's resource limit + scheduler)

Read `redline/README.md` (user guide) and `redline/REDLINE.md` §1, §5, §6. Key facts established by measurement, not assumption:

- Investigate mode = `residual-lab prepare` → governed session (`--restricted`, `dontAsk`, Casefile-only Bash) → `complete-run` → `close`. Fix mode = per-run worktree on `night/<id>` under Cage (`--setting-sources project`) + Governor; outcome = `scripts/tripwire.sh` exit code.
- `--bare` skips all hooks (disables Governor); `--no-session-persistence` leaves no transcript. Both banned. `night go` refuses until `night probe` passes for the installed claude version.
- **$ caps:** CLI `--max-budget-usd` is primary. Measured (Haiku, $0.03 cap, n=3/arm): CLI overshoot $0.0036 mean vs Governor $0.0079 (Governor meters one model call behind). Governor $ check is a 1.25x backstop; its value is ctx / stall / tool-call / parallel-call limits.
- `CLAUDE_CODE_DISABLE_CLAUDE_MDS=1` keeps global/OMC CLAUDE.md out; verified no OMC text in transcripts. Baseline context: investigate 5.0k, fix 8.0k tokens.
- `ANTHROPIC_API_KEY` is stripped from sessions (`session_base_env`) — droplet interactive shells export it and Claude Code would bill the API instead of the subscription.
- Live results: investigate on a seeded repo → `completed` / `abstained`, named the planted `sign_note` missing-rollback defect + the discriminating probe ($0.16–0.18). Fix on the Arena → GREEN in 57s, $0.058, 0 Cage blocks, correct spill fix.
- Agent workspaces live in `<state>-work` (default `~/.governor-work`), never under `GOV_STATE_DIR` (Cage rule 4 blocks every path there).

### Open Redline items (ordered)
1. **First real night on somaNotes.** Suggested scope (Bullseye top-ranked): `somaNotes.py startup_event: what happens when each DB/filesystem call in startup fails`. Confirm `DATA_CLASSIFICATION` in `/root/.governor/night.conf` (currently `PRIVATE_CODE_NO_PHI`, an unverified operator declaration).
2. **Fix-mode containment.** Fix sessions have unrestricted Bash as root on the same host as `/root/somaNotes-prod`. Run Night as a non-root user with no read access to prod checkouts/`.env`, or add Claude Code sandboxing for fix mode. Cage rule 4 is regex-class (documented in REDLINE.md §6).
3. **Fix-mode stall = "worktree changed", not "improved"** — an agent can churn to stay alive. Candidate: yield = tripwire stage progress.
4. **Droplet redline is an rsync copy.** Either `git -C /root/jan25/omc pull` and point `/usr/local/bin/night` at `/root/jan25/omc/redline`, or keep rsync; the former is cleaner.
5. Coverage for Bullseye: a committed `coverage.json` in somaNotes sharpens ranking (currently "coverage=NONE").

## 3. residual-investigator fixes (installed copies; bundle not rebuilt)

- residual-lab 1.1.0 wrote the wrapper allow rule as `Bash(//abs/path *)`: `//` is Read/Edit absolute-path syntax; Bash rules match the literal command prefix → every `casefile-agent` call denied under `dontAsk` (its own nightly launcher was broken). 1.1.1: literal-path + bare `casefile-agent` rules, wrapper on PATH, wrapper tolerates the case dir before/after the command, prompt states exact call shape. Its test asserting the `//` form was corrected.
- bullseye 1.0.1 parsed with `type_comments=True`; a prose comment starting `# type:` (somaNotes `api/endpoints/generation_stream.py:4238`) aborted the whole lab. 1.0.2 drops the flag; regression test added.
- `night_run.py` re-applies its workarounds only when the lab's `tool_version` < 1.1.1.
- **To do:** rebuild the skills bundle from the installed copy and regenerate `SHA256SUMS`, or a fresh install reintroduces both bugs.

## 4. Worktree cleanup performed

Recovery convention: `refs/omc-preserved/20260928/*` in each repo + `~/.local/share/omc-runtime-kit/deployment-evidence/worktree-cleanup-20260928/` on each host (manifests, tarballs, scripts).

- **omc repo, Mac:** 6 worktrees + 9 merged branches removed. Kept `codex/worker-plugin-gate` (1 unmerged commit f4cb99f).
- **omc repo, droplet:** 5 clean merged worktrees removed.
- **somaNotes, droplet:** 76 worktrees (`.cache/{omc-pair,tc-plan,tc-polish,watershed}-*`, `scratch/`, incl. 12 nested team workers) + 40 `omc/*`/`omc-team/*` branches removed. 60 had uncommitted work → snapshot commits (HEAD + tracked + untracked) verified non-empty, pinned under `refs/omc-preserved/20260928/somaNotes/{wt,branch}/*` (116 refs). 50 `.omc` tarballs. Script: `.../somaNotes/../soma_cleanup.py`. Disk 29G → 37G free. 14 worktrees kept (Codex app, Claude Code, `.worktrees`, ne-team, dictation-surface, release caches); 60 branches remain.
- Recover one: `git -C /root/somaNotes worktree add <dir> refs/omc-preserved/20260928/somaNotes/wt/<slug>`.

## 5. The OMC worktree leak (next main task)

**Symptom:** ~70 run worktrees accumulated in somaNotes in the 6 days after the 2026-09-22 cleanup (108 removed then). Each supervised run leaves owner, review-*, play*, fix*, lead-fix worktrees plus nested `.omc/team/<team>/worktrees/worker-N` and an `omc/*` or `omc-team/*` branch.

**Evidence (from the cleanup manifest, not inference):** of 60 "dirty" leftovers, 43 had exactly one changed path and every one was OMC's own `.omc/state/pair-ledger/steps.sqlite3-{wal,shm}`; others were `.omc/state/sessions/<id>/*.json`, `.omc/state/agent-replay-*.jsonl`, and 11 the native worktree `AGENTS.md` overlay (`workflow/pair_runtime.py:284-290`). somaNotes does not ignore `.omc/`.

**Root cause (hypothesis to confirm first):** the shutdown path deliberately preserves dirty worktrees (HANDOFF-2026-09-22-MODEL-SWITCH-ACTIVATION.md, "dirty worktrees were preserved"), and OMC's own runtime state makes every worktree it creates dirty — so nothing is ever reaped. Separately, pair-workflow baseline/review worktrees may have no reaper at all; locate their creator before designing.

**Where to look:** `workflow/pair_runtime.py` (overlay/scaffolding), `workflow/workspace_preflight.py`, the session monitor that auto-calls native `omc team shutdown` (see 2026-09-22 model-switch handoff), `workflow/runtime.patch` (native runtime changes), `workflow/build_candidate.py` (what ships). Worktree creation is **not** in this repo's Python (`grep 'worktree add'` finds only redline) — it is in the native OMC runtime / plugin; find it via `workflow/runtime.patch` and the installed plugin under `~/.claude/plugins/cache/omc/oh-my-claudecode/`.

**Fix design (proposed):**
1. OMC-created worktrees get `.omc/` (and the AGENTS.md overlay) excluded via the worktree's `info/exclude` at creation, so OMC state never counts as user work.
2. Dirtiness check for reaping ignores OMC-owned paths explicitly.
3. On team shutdown / run completion, after verification receipt + review + integrate (or explicit abandonment), reap run worktrees: snapshot any residual non-OMC changes into `refs/omc-preserved/<date>/...` + tarball `.omc/`, then `git worktree remove`, then delete merged/abandoned run branches (pin first).
4. A periodic reaper (session monitor) for orphans: no live process with cwd inside, no registered live worker, older than N hours.

**Falsifiers to write first (Redline style):** a run's worktree whose only change is `.omc/state/**` is reaped at shutdown; a worktree with a real uncommitted source change is preserved (snapshot ref exists) and removed only after the snapshot; a live worker's worktree is never removed; nested team-worker worktrees are removed before parents; no reap before integration receipt.

## 6. Restart prompt

> Continue from `HANDOFF-2026-09-28-NIGHT-REDLINE-CLEANUP.md` in ~/jan25/omc. First task: the OMC worktree leak (§5). Confirm the root cause by locating where OMC creates run worktrees and where team shutdown decides to preserve them, reproduce with a throwaway run, write the falsifiers in §5, then implement the fix and deploy via kit.py install + build_candidate on both hosts. Then Redline §2 items 1–2.
