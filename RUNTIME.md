# Amo OMC Runtime Kit — v1.1.0
Source repository for Amo's project-independent Fable-lead / Astra-worker setup, with a versioned recovery package for Apple Silicon macOS and the Ubuntu x86_64 DigitalOcean stack.

## Captured baseline
- OMC CLI/plugin 5.4.0. Mac worker Codex 0.155.0-alpha.9.2, tmux 3.6; Linux tmux 3.4. Mutable npm Codex versions are captured as installation evidence, not permanent compatibility requirements.
- On installation, the kit gives Mac OMC workers a separate SHA256-pinned executable and matching code-mode host under `~/.local/share/omc-runtime-kit/workers/`. App updates cannot replace it; interactive Codex still uses the app bundle. Restore reuses the reviewed copy, or captures the app binaries only when every hash matches its saved pin. Worker upgrades require explicit version/hash review and activation.
- The interactive branch searches executable CLI locations in the ChatGPT/Codex app bundles at invocation, including both flat and `codex-cli/bin` layouts. App relocation does not regenerate the worker wrapper or its hash. Even an absent interactive client leaves the pinned worker branch usable. Wrapper edits still require exact integrity review; the supported app layouts are part of the source, not a hash exception.
- The Claude Code client is not version-locked (`omc-check --json` reports `claude_client`). Codex version changes produce advisory `notices` with expected and observed values; a successful compatibility check exits 0. Authentication, routing, effective worker capabilities, sandbox safeguards, managed OMC version pins, paths, and hashes remain strict. Changed immutable Mac worker bytes still fail. Normal checks never rewrite the lock; explicit lock acceptance still requires an exact reviewed candidate.
- Full runtime checks run at new-session admission and through explicit `omc-check`/`omc --check`. They never run from `UserPromptSubmit`, `Stop`, or `SessionEnd`. An updater cannot freeze an established conversation or block its handoff/cleanup through a prompt-time version veto. Installation removes the obsolete prompt hook while retaining unrelated hooks and the OMC entry-consent policy.
- Installation observes the current npm client (and Linux worker client), then verifies actual CLI capabilities and safeguards before activation. Routine client updates require neither downgrades nor source-pin edits. Missing capabilities still reject a new launch with their specific diagnostic; they do not revoke an existing conversation.
- Fable 5.1 and legacy workers remain high. The default supervised workflow selects `omc-pair/medium`; `omc-routine/high` supplies exceptions and the control arm. `omc-check` exercises all four profiles through the installed wrapper; `omc-review/xhigh` remains independent review only.
- Prefer two concurrent Astra workers for independent assignments, one for overlapping work; exceed two only when explicitly requested. This is coordinator policy: OMC 5.4.0 does not enforce `team.ops.maxAgents`. Saved instructions take effect after installation in a new session.
- Patched runtime binaries and source, global routing, session setup and entry-consent hooks, coordinator instructions, worker presets, wrapper, process-identity helper, and integrity checker.
- Direct CLI preferences and unrelated user settings are preserved when restoring.
- OMC and omc-pair workers disable plugin loading, automatic skill catalogs, bundled skills, skill search, skill MCP installation, and startup upgrade prompts. Leads supply any task-specific skill path in the brief; repository instructions and team inboxes still apply.
- When the supervised B journal exists, workers receive write access only to that leader's canonical `state/pair-ledger` directory in addition to their native team directory. Symlinked journal roots are rejected. The journal survives team cleanup.
- `omc-check` inspects the effective Codex prompt and MCP inventory, requiring no automatic skill catalog and no enabled MCP servers. It makes no model request; already-running workers retain their original context until replaced through their team's lifecycle.
- Credentials, authentication files, transcripts, memories, active teams, project code, node_modules, and unrelated settings are excluded.

## Commands
Supervised sessions expose `omc --budget` for raw Codex worker traffic and remaining launches. A lead review hold is cleared with `omc budget decide --evidence TEXT --next-action TEXT` after examining the work. Defaults are 3 teams, 4 provider launch attempts, 2 distinct workers and 3 launch attempts per team, and 5 million raw worker tokens per session, plus 20 million raw worker tokens across supervised sessions on one host in a rolling seven days. Recovery and scale up consume launch attempts. These counts are not the account's weighted weekly allowance. At a hard limit, worker tools pause at the next hook boundary while native status, checkpoint, and release commands remain available. The preserved legacy mode is outside this supervised budget.

Use Python 3.11 or newer from the target repository. Adjust `kit` if you move this saved release:
```sh
kit="$HOME/omc/kit.py"   # droplet (layout.json canonical_source); Mac: $HOME/jan25/omc/kit.py
python3 "$kit" verify
python3 "$kit" doctor --project "$PWD"
python3 "$kit" plan --project "$PWD"
python3 "$kit" install --project "$PWD"
```
`verify` checks the saved package. `doctor` checks the existing runtime. `plan` creates private restore files and backups without changing the installation.
`install` restores only when no OMC-owned session, worker or unresolved startup remains; unrelated standalone Claude sessions do not block shared maintenance. It never closes sessions. `rollback --transaction` takes the transaction directory printed by install and has the same guard.
Global configuration changes are merged; unrelated hooks, settings, and instructions remain. Restore plans/backups may contain existing private settings and stay outside this repository and its release archive.

## Restore boundary
This v1 kit restores an **existing compatible, version-locked OMC stack**. It is not a clean-machine provisioner.
Provider clients, a Node/npm installation, Python 3.11+, an existing runtime lock, and separate Claude/ChatGPT logins are required. Mac additionally requires ChatGPT.app and psutil for its process helper. Linux uses npm Codex directly and native process inspection; the existing reviewed root-compatible OMC launcher is required for first activation. Activation preserves it as `~/.local/bin/omc-legacy` and installs the supervised command; repeat activation verifies the preserved launcher. No clients or credentials are downloaded or purchased.
The kit replaces references to experimental fix folders with an immutable helper cache when explicitly installed. Packaging alone does not change the active runtime.
Workers on both platforms use the full terminal UI without inheriting raw-output preferences. Packaged startup detection ignores historical Codex loading banners; synchronous Git probes ignore unused stdin so the worker sandbox can resolve repository state.

## Evidence and remaining issues
The baseline completed a native OMC task in a worker worktree and passed its post-run integrity check. `evidence/baseline.json` records the proof boundary.
Worker catalog isolation passes no-model prompt/MCP probes. On Ubuntu, a native Astra worker claimed a task, verified and committed its output, and completed the native task record; the commit was independently reviewed and integrated into its disposable leader checkout. Fable connectivity and 41 tests passed. Full two-worker Mac certification remains pending. Worker-to-leader wake notifications still report `mailbox_membership_unresolvable`; poll durable task status when a wake is missed.
The historical native fallback shutdown removed a test worker pane but reported `worker_pane_liveness_unknown`. The supervised candidate now rechecks independently after the provider-exit/pane-kill race, and preserves unknown outcomes; the fix and current portable validation are documented in [PORTABILITY.md](PORTABILITY.md). Linux activation rollback and reactivation passed on the actual host.

## Maintenance
Treat tagged releases as immutable. Change the kit, validate in an isolated fixture, create a new version/tag, then install while sessions are closed.
`vendor/omc-source-5.4.0.tar.gz` preserves source and dependency-lock/build files for maintenance; runtime archives preserve the exact deployed code. Upstream OMC license: `vendor/OMC-LICENSE`.
Private source: https://github.com/Skidudeaa/omc-runtime-kit (`main` tracks `origin/main`); published tags: `v1.0.0`, `v1.0.1`. The consolidated source is published on main; v1.1.0 is not tagged.
DigitalOcean installation: `/root/omc`; run `omc-check` then `omc` from your target Git repository. Existing provider logins are reused on that host; no Mac credentials or active session state are transferred.
The prior droplet baseline already had CLI bundle hash drift and a stale Claude version pin. Backups retain it exactly, but restoring a healthy prior runtime is not certified; do not assume an automatic rollback to that baseline will pass its old checker.

## Ordinary sessions and OMC entry
The managed instructions are scoped to OMC, not every Claude/Codex conversation. Ordinary sessions keep their native tools and editing policy. Claude's tool hook rejects execution skills and normal OMC launch commands unless the actual tmux session is managed, the user explicitly invokes an OMC slash command or starts a prompt with “use/run/start/launch OMC”, or the user supplies `OMC_USER_REQUESTED=1` when starting the session. Consent is scoped to the Claude session and working directory. Reading a skill, generic delegation, mentions of OMC and agent-authored plans do not grant consent. Read-only inspection and shutdown stay available.

Codex receives the same activation policy in a managed block in `~/.codex/AGENTS.md`; its ordinary sessions do not have the Claude PreToolUse hook. This is a cooperation boundary, not a security sandbox against arbitrary subprocess calls. Automatic comparison runs are disabled. A future opt-in experiment should use disposable repositories, a bounded budget and retained evidence rather than silently changing the user's active workflow. Never clean or restore unrelated user files or security settings just to satisfy OMC preflight.

OMC worker service tier is pinned to `default` and `features.fast_mode=false` for every profile, including pair and independent review. Launch overrides are rejected; the checker verifies the effective Fast mode feature is disabled. Reasoning effort is a separate setting.
