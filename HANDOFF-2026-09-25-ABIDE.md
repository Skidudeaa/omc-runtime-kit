# Abide rule checks for Astra workers and reviewers — September 25, 2026

## Current state

Active on the Mac and DigitalOcean at source commit `e53184a`. `omc --check` passes on both.
Only the `omc` repository is opted in.

| Host | Active candidate | Abide node | Opted-in project |
| --- | --- | --- | --- |
| Mac | `~/.local/share/omc-runtime-kit/runtimes/20260925-062616-750c65fa/candidate` | `/opt/homebrew/bin/node` (v25) | `/Users/thomasamosson/jan25/omc` |
| DigitalOcean | `/root/.local/share/omc-runtime-kit/runtimes/20260925-070014-20a6b2e5/candidate` | `/root/.local/share/abide/node-v22.23.3-linux-x64/bin/node` | `/root/jan25/omc` |

[Abide](https://github.com/coldteadotai/abide) turns instruction-file rules into
`~/.abide/global.json` and asks TypeSafe's Jev model one question per rule about a diff.
A probability of 0.8 or more is `act`, 0.5–0.8 is `flag`, and anything below is `clear`.
Checks take about 150–400 ms and cost about $0.0001 each.

## What changed

| Commit | Change |
| --- | --- |
| `0d9d5fc` | `codex_cage.abide_install/abide_groups`: for projects listed in `~/.config/claude-omc/abide.json`, Abide's `UserPromptSubmit` (turn-start), `PostToolUse` (`apply_patch`) and `Stop` hooks join the cage in the per-invocation exact-trust set. Unrelated hooks stay disabled. An opted-in project with a missing node/hook refuses worker launch. `.abide/` is gitignored. |
| `e53184a` | Review registration in an opted-in repository requires `review_base` (full SHA, ancestor of `reviewed_commit`). `pair_runtime.abide_review_report` runs `abide check --diff` on `review_base..reviewed_commit` and writes act/flag verdicts, each with its rule text and source, to `contract.abide_report` (`<snapshot>/abide-check.json`). If Abide cannot produce a result, the file carries `error`. `coordinator.txt` and `STEP_PROTOCOL.md` tell the lead to name that path in the reviewer brief as leads, not findings. |

## Decisions and why

- **Not on the Fable lead.** Abide's turn diff compares the whole working tree against the turn start. A worker commit fast-forwarded during a lead turn would be blamed on the lead, which cannot edit source.
- **SessionStart omitted for workers.** When instruction hashes change, it asks the agent to compile the rubric, which would take over a worker's step.
- **Advisory, never a gate.** A probabilistic check in `step check`/`complete` would make completion flaky. Hooks ask the worker to repair; the reviewer gets leads.
- **Built from source at `5e8de72`, not npm 0.0.5.** 0.0.5 predates the upstream fast-forward fix.
- **One rubric for both hosts, compiled on the Mac.** The droplet's `~/.claude/CLAUDE.md` is the older generic OMC text and has no `## CODE` rules. Do not run `abide compile` on the droplet until that file is synced.
- **`.abide/` ignored.** Abide writes `events.jsonl` into each worktree. Without the ignore rule, worker trees would be dirty and fail the clean-source gate.

## Locations (per host)

- Abide build: `~/.local/share/abide/5e8de721b47c5f703fedd7aa0046df2d65c5a9f7/packages/cli/dist/{abide-hook.js,bin.js}`
- Opt-in: `~/.config/claude-omc/abide.json` = `{"node", "hook", "projects": [main checkout paths]}`
- Rubric: `~/.abide/global.json`. It has 87 rules: 25 model rules (16 edit, 9 turn), 2 lint, 5 deferred, 55 unenforceable. It is not versioned or frozen, so an edit takes effect immediately.
- Key: `~/.abide/.env` (`TYPESAFE_AI_API_KEY`, mode 0600). Per-turn state: `~/.abide/sessions/`. Event log: `<worktree>/.abide/events.jsonl`.

## Evidence

- Codex hooks run outside the workspace-write sandbox: a probe hook reached `api.typesafe.ai:443` and wrote `~/.abide` with the real HOME.
- End to end on the Mac: gpt-6-astra, through the frozen candidate's admission, was told to write `try/except Exception: pass`. `PostToolUse Blocked` fired with `no-swallowed-errors` 0.99 and `no-stealth-placeholders` 0.81. Astra rewrote the file to raise errors, and the recheck was clean.
- Live `abide_review_report` on `ef227ef..0d9d5fc`: $0.0007, two `comments-explain-why` flags.
- Tests: 178 workflow and 108 kit tests on the Mac, and the candidate builds (362 each) on both hosts. Abide: 119/119 on the Mac. On the droplet 118/119: `credentials.test.ts` "never truncates…" relies on `chmod 0200`, which root bypasses; it covers only `abide login`.
- Not yet exercised: a full supervised team cycle (bind, claim, step complete) with Abide hooks, and a real reviewer consuming `abide_report`. The droplet has had admission and a Jev bench, but no Astra end-to-end run.

## Open items

1. Rotate the TypeSafe key. It was pasted into a chat transcript and is now on both hosts. Run `abide login` on the Mac, then copy `~/.abide/.env` to `/root/.abide/.env` as a file.
2. Sync the Mac `~/.claude/CLAUDE.md` to the droplet. This needs user approval because it changes every droplet Claude session.
3. Run a supervised OMC task on `omc` with a review step, and check that the reviewer's verdict uses the Abide leads.
4. `comments-explain-why` has flagged every Python change so far, including code whose comments explain why. Tune it (`abide tune`) or switch it off once real worker data confirms the noise. Scope the 4 clinical-note rules to note files; in `omc` they only spend calls.
5. After any rubric edit on the Mac, copy `global.json` to the droplet.

## Commands

```sh
# enable another project on a host: add its main checkout path to "projects"
$EDITOR ~/.config/claude-omc/abide.json
# manual check of an exact commit (never bare `abide check`: it includes untracked files)
git diff BASE COMMIT > /tmp/c.patch
node ~/.local/share/abide/5e8de72*/packages/cli/dist/bin.js check --diff /tmp/c.patch --task "..." --json
# what fired, and what never fires
node ~/.local/share/abide/5e8de72*/packages/cli/dist/bin.js report
# disable for workers without a rebuild: remove the project from "projects"
```
