# Frozen runtime source, stable Python pins, omc-pair alias — September 22, 2026

## Current state

Active on the Mac and DigitalOcean at source commit `cb8c201`. Both installs use
release `1.1.0-766c9da6d7857a0d`; `omc --check` and `omc-pair --check` pass.

| Host | Active candidate | Saved lead | Launcher Python | Mac ps helper |
| --- | --- | --- | --- | --- |
| Mac | `~/.local/share/omc-runtime-kit/runtimes/20260922-173607-da6252b2/candidate` | `opus[1m]` (temporary, user's choice) | `/opt/homebrew/opt/python@3.14/bin/python3.14` | Framework 3.11 |
| DigitalOcean | `/root/.local/share/omc-runtime-kit/runtimes/20260922-173815-8ef7e7ca/candidate` | `claude-fable-5-1[1m]` | `/usr/bin/python3.12` | n/a |

## What changed

| Commit | Change |
| --- | --- |
| `2c3c0c7` | `omc-pair` is a legacy alias: `~/.local/bin/omc-pair` is a two-line shim that execs `omc`; the Linux shell function calls `omc`; errors print `omc:`. Internal names (state dir, `omc-pair-*` tmux sessions, `bin/omc-pair-runtime`, the `omc-pair` worker profile) are unchanged. The entry policy inspects only words the shell executes, so `git -C ~/jan25/omc ...` is no longer denied and `bash -lc 'omc team ...'` is detected. |
| `d8b0916` | `python_runtime.entrypoints()` rejects version-manager shims (`*/shims/*`, including via symlink). |
| `2a43a34` | `build_candidate.py` freezes the source-identity files into `<candidate>/kit`; `~/.local/bin/omc` runs that frozen `launcher.py`. `kit.py` and the candidate runtime wrapper keep the interpreter the installed launcher (and Mac ps helper) already use; `kit.py install --python PATH` switches it deliberately. |
| `cb8c201` | `kit.py` removes `$PYENV_ROOT/versions/*/bin` from PATH before checks. |

## Operating consequences

- Editing, committing or pulling `~/jan25/omc` no longer affects a running
  installation or refuses new sessions. Changes go live only through, on each host:
  `python3 kit.py install --project "$PWD"` then `python3 workflow/build_candidate.py`.
  The previous behavior refused every new `omc` session whenever the checkout differed
  from the active candidate.
- A candidate built before `2a43a34` has no `kit/`; the entry then runs the checkout
  launcher, as before. This path is used during a first rollout or a rollback.
- Bare `python3 kit.py install` from a pyenv shell now keeps the existing pins. Three
  earlier Mac installs were refused and rolled back because of pyenv (shim pinned as ps
  helper; `versions/3.12.0/bin` on PATH exposing a pip-installed `codex`).
- Changing the saved model with `/model` is a notice, not a failure. One session:
  `omc --model 'claude-fable-5-1[1m]' "task"`.

## Evidence

- Tests on both hosts: 106 shared (1 Mac / 2 Linux platform skips), 166 workflow (5 Mac skips).
  Native candidate builds and their vitest suites passed on both hosts.
- `sh -x ~/.local/bin/omc --help` shows `exec <python> <candidate>/kit/workflow/launcher.py`
  on both hosts. With `workflow/coordinator.txt` deliberately modified, `omc --check`
  exited 0 on both hosts (reverted afterwards).
- `omc --status` reported `ready` with a verified candidate in Noctober24_UNBLOCKED,
  hospital-course-timeline, theater6, mailMind (Mac) and sextant, somaNotes, defGen2,
  DwoodAmo, jan25 (droplet).
- Logs: `~/.local/share/omc-runtime-kit/deployment-evidence/{omc-pair-alias,python-shim-reject,frozen-source}-20260922/`
  on each host.

## Leftover-worktree cleanup (same day)

135 OMC-created worktrees (27 Mac, 108 droplet), 4 standalone `.omc/baselines/*`
clones, 16 dead team-state directories and an orphan uvicorn/vite pair in
`/root/omc-baselines/dwoodamo-b1` were removed. Uncommitted work and unmerged clone
branches were first snapshotted into each project repository under
`refs/omc-preserved/20260922/*` and blob-verified; `omc-team/*` branches were kept.
State archives and `manifest.jsonl`:
`~/.local/share/omc-runtime-kit/deployment-evidence/worktree-cleanup-20260922/`.
Restore one with `git worktree add <dir> refs/omc-preserved/20260922/<slug>`.
Non-OMC worktrees, evaluations, proof repositories and session records were not touched.

## Limits

- No live supervised session with workers has run since these changes. The launcher
  refuses inside agent sessions; the first real `omc "task"` from a terminal is the
  acceptance test. Automatic completed-team shutdown also remains unproven live.
- `omc --check` no longer reports unbuilt checkout changes; after pulling kit changes,
  install and rebuild on each host or omc keeps running the previous frozen build.
- Entry-policy detection covers command position, common wrappers, interpreter
  scripts, `find -exec` and `sh -c`; not `env -S`, backticks, `eval`, or shell aliases.
- Removed later the same day: `~/.pyenv/versions/3.12.0/bin/codex` (entry script of the
  unrelated PyPI comic-server package `codex` 1.8.11), its pyenv shim, and the package
  itself (`pip uninstall codex` in pyenv 3.12.0; its dependencies were left installed).
