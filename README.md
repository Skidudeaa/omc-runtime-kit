# Amo OMC Runtime Kit — v1.0.2
Source repository for Amo's project-independent Fable-lead / Astra-worker setup, with a versioned recovery package for Apple Silicon macOS.

## Captured baseline
- OMC CLI/plugin 5.4.0, npm Codex 0.155.0, worker Codex 0.155.0-alpha.9, tmux 3.6.
- The Claude Code client is not version-locked: it auto-updates, so its version is never written to the lock or compared (`omc-check --json` still reports it as `claude_client`). Authentication, routing, safeguards, all other version pins, and integrity checks still apply; normal checks do not rewrite the lock.
- Fable 5.1 and ordinary Astra workers default to high; named higher-effort overrides remain explicit.
- Prefer two concurrent Astra workers for independent assignments, one for overlapping work; exceed two only when explicitly requested. This is coordinator policy: OMC 5.4.0 does not enforce `team.ops.maxAgents`. Saved instructions take effect after installation in a new session.
- Patched runtime binaries and source, global routing, two OMC shell/runtime hooks, coordinator instructions, worker presets, wrapper, process-identity helper, and integrity checker.
- Direct CLI preferences and unrelated user settings are preserved when restoring.
- OMC and omc-pair workers disable plugin loading, automatic skill catalogs, bundled skills, skill search, and skill MCP installation. Leads supply any task-specific skill path in the brief; repository instructions and team inboxes still apply.
- `omc-check` inspects the effective Codex prompt and MCP inventory, requiring no automatic skill catalog and no enabled MCP servers. It makes no model request; already-running workers retain their original context until replaced through their team's lifecycle.
- Credentials, authentication files, transcripts, memories, active teams, project code, node_modules, and unrelated settings are excluded.

## Commands
Use Python 3.11 or newer from the target repository. Adjust `kit` if you move this saved release:
```sh
kit="$HOME/jan25/omc-runtime-kit/kit.py"
python3 "$kit" verify
python3 "$kit" doctor --project "$PWD"
python3 "$kit" plan --project "$PWD"
python3 "$kit" install --project "$PWD"
```
`verify` checks the saved package. `doctor` checks the existing runtime. `plan` creates private restore files and backups without changing the installation.
`install` restores only when no OMC/Claude session or unresolved startup remains; it never closes sessions. `rollback --transaction` takes the transaction directory printed by install and has the same guard.
Global configuration changes are merged; unrelated hooks, settings, and instructions remain. Restore plans/backups may contain existing private settings and stay outside this repository and its release archive.

## Restore boundary
This v1 kit restores an **existing compatible, version-locked OMC stack**. It is not a clean-machine provisioner.
Provider apps, a Node/npm installation, Python with psutil for the worker process helper, an existing runtime lock, and separate Claude/ChatGPT logins are required. No clients or credentials are downloaded or purchased.
The kit replaces references to experimental fix folders with an immutable helper cache when explicitly installed. Packaging alone does not change the active runtime.

## Evidence and remaining issues
The baseline completed a native OMC task in a worker worktree and passed its post-run integrity check. `evidence/baseline.json` records the proof boundary.
Worker catalog isolation passes no-model prompt/MCP probes on the pinned desktop CLI. A full task under the revised profile remains unverified. Worker-to-leader wake notifications have reported `mailbox_membership_unresolvable`; durable task claims and completion worked.

## Maintenance
Treat tagged releases as immutable. Change the kit, validate in an isolated fixture, create a new version/tag, then install while sessions are closed.
`vendor/omc-source-5.4.0.tar.gz` preserves source and dependency-lock/build files for maintenance; runtime archives preserve the exact deployed code. Upstream OMC license: `vendor/OMC-LICENSE`.
Private source: https://github.com/Skidudeaa/omc-runtime-kit (`main` tracks `origin/main`); published tags: `v1.0.0`, `v1.0.1`. The v1.0.2 changes are pending release.
Next deployment target: Ubuntu on DigitalOcean, after the Mac setup is stable. This release remains macOS-only; droplet deployment has not started.
Before exporting: verify a real two-worker Mac run, add Linux client discovery/provisioning without ChatGPT.app or Homebrew assumptions, and prove isolated Linux launch, task completion, review/integration, and rollback. Preserve high effort and the two-worker policy; authenticate separately on the droplet and transfer no Mac credentials or active session state.
