# OMC installation layout and retention

`~/jan25/omc` is the canonical source checkout. The first managed installation records its resolved path in `~/.local/share/omc-runtime-kit/layout.json`; future installs/builds from another checkout are rejected. Historical source copies are evidence, never alternate install roots.

## Managed storage

`~/.local/share/omc-runtime-kit/` contains:

- `runtimes/<timestamp>-<nonce>/`: new frozen supervised releases. One candidate plus a small baseline of the files actually used for verification. A matching, verified active release is reused; `build_candidate.py --rebuild` deliberately rebuilds.
- `active.json`: explicit active/previous runtime paths and the two latest successful installation transactions. `inventory.json` records every retained dependency with its reason.
- `releases/`: immutable shared Python helpers; retain those referenced by installed commands, recovery roots, and retained transaction backups.
- `transactions/`: changed installation payload, exact rollback backups, plan, receipt and audit. Unchanged vendor files are verified while streaming the vendor archive, without creating expanded copies.
- `workers/`: immutable Mac worker binaries. These are not garbage-collected by this policy.
- `archive/`: compressed historical trees, per-tree manifests and `index.json` with original paths, SHA256, sizes, and timestamps. Archive content is verified against every original regular file, permission mode, directory and symlink target before originals are removed. No automatic expiry of historical evidence.

The compatibility directory `~/.local/share/omc-pair/` retains the small active candidate selector and session/observer/throttle state. Existing frozen runtimes referenced by recovery records remain at their exact historical `staged-*` paths. They are registered dependencies of the managed area, not additional build destinations. Moving them or rewriting their embedded absolute paths would undermine recovery. Unreferenced legacy stages are archived. Evaluation trees with native team/durable journal state also remain in place; age or a stopped process is not proof of completion. All other discovered evaluation/repair/old-source trees are archived unless a retained runtime or rollback references them.

## Policy and commands

Successful shared installation and candidate activation automatically run retention. The policy retains the active and immediately previous supervised release, every runtime referenced by a session or recoverable evaluation, the two latest successful installation transactions, unresolved transactions, and their transitive managed dependencies. Prepared transactions and new unactivated builds receive seven days of grace. Legacy build trees are eligible if no recovery root references them; their full contents remain restorable from the archive.

```
python3 kit.py retention                 # inspect paths and reasons
python3 kit.py retention --apply         # verified archival under maintenance guard
python3 kit.py restore-archive --archive-id <id>
```

Restore verifies the archive and reconstructs exactly the recorded original path, including modes and symlink targets. It refuses overwrites and does not activate anything. Restore any historical dependencies listed in the archived manifests before attempting an old rollback. Immediate rollback dependencies remain expanded; older history is evidence, not a promise that arbitrary historical binaries match today's source or vendor installation.

A dedicated storage lock serializes builds, install preparation, rollback, retention and restore. Retention also holds the existing launch/activation maintenance lock and checks processes, tmux and unresolved worker ownership. Legacy session records without a candidate reference retain every runtime conservatively; malformed metadata blocks collection. A failed archive, changed original, or failed index write leaves the original intact. Interrupted runs may leave a verified archive beside its original; a repeat reconciles that without overwriting evidence.

Expanded runtime/transaction storage is bounded by rollback and recovery references. Compressed historical evidence grows in one indexed archive; it is not silently deleted to meet a disk quota. A session stops pinning its runtime only when matching native archives show stopped teams, all native tasks are terminal, no live native team remains, and the durable SQLite ledger is entirely terminal without pending transitions. That positive proof and the original session record are saved in `archive/retired-sessions.json` before collection. Original session files remain untouched. Unknown/no-work sessions remain protected; age or process disappearance never retires them.

## Build-job worktrees

`~/.local/share/omc-build/jobs/<id>/tree` is a Git worktree a worker fills with ignored build output; these were never collected and filled the Mac's disk (2026-11-24). A finished job now gives its worktree up after three idle days. Job history, receipts, evidence and the `codex/omc-build-<id>` branch stay.

```
omc build retire --input '{"dry_run": true}'              # list eligible jobs, change nothing
omc build retire                                          # sweep; report in omc-build/retire-last.json
omc build retire --input '{"id": "<id>", "older_than_seconds": 0}'
omc build restore --input '{"id": "<id>"}'                # worktree back on its branch, same source
```

- Every `build start` launches a detached sweep. `python3 tools/install_retirement.py` also schedules `omc build retire` through the installed launcher every six hours. On the Mac the LaunchAgent runs at login and at intervals while logged in. The droplet uses a persistent systemd timer. Both honor the same locks, three-day grace period and evidence checks. The most recent sweep replaces `retire-last.json`. Inspect it for holds and errors.
- Direct builds check free space at admission and every five seconds while running. Below the greater of 2 GiB or 5% of the build volume, OMC refuses new work there or stops the current writer with `disk_space_limit`. The worktree stays available for recovery. This is a sampled limit. A burst can cross the reserve between checks.
- A changed branch, unexpected worktree location or unresolved evidence holds the job. Markdown headings and query parameters stay on the saved link. OMC captures literal template static assets and CSS dependencies, and records unrendered template variables as source references. These bundles preserve evidence without guaranteeing a runnable server application.
- Retired only when every launched attempt records `done` and `writers_stopped`, the job and runner locks are free, and nothing under the job changed for `RETIRE_AFTER_SECONDS`. Never-launched jobs without a launch error are held.
- Before removal the Git-visible source (edits and untracked, non-ignored files) is captured to `refs/omc-build/<id>/snapshots/retire-*` and `evidence/retire-*/source.patch`, recorded in `retired.json`. Cited files are captured with their declared local assets before removal. Missing or unverifiable citations hold that job. Other ignored files and runtime state are dropped.
- Untracked files a project forgot to ignore are captured into the owner's object store, so ignore build caches in the project.
- `push`, `diff`, `integrate`, `observe` and rival capture refuse a retired job and name `restore`. Status reports `delivery: retired`.

## Documented external installation targets

These are integration targets, not competing source checkouts:

- `~/.local/bin/{omc,omc-pair,omc-legacy,codex,omc-check}`: launchers/wrappers; Mac also uses `~/.local/omc-worker-bin/ps`.
- `~/.claude/settings.json`, `~/.claude/CLAUDE.md`: merged hooks and coordinator policy. Unrelated settings are retained.
- `~/.codex/AGENTS.md`, `~/.codex/omc-*.config.toml`: activation boundary and worker profiles.
- `~/.config/claude-omc/{config.jsonc,runtime-lock.json}` plus maintenance coordination files.
- npm's `oh-my-claude-sisyphus` installation and Claude's registered OMC plugin cache: vendor-owned compatibility targets required by their package/plugin systems. The kit patches indexed files there; it does not relocate their registries or authentication.
- `~/.local/share/omc-pair/`: compatibility selector, recorded sessions and private observer/throttle state as described above.

User credentials, global Claude/Codex conversation history, unrelated repositories/worktrees, and unrelated tmux sessions are outside the retention scope.
