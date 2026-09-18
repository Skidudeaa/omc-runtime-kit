# Handoff — worker isolation and project concurrency, 2026-09-18

## State
- v1.0.2 source is prepared; no v1.0.2 tag or installed-release claim.
- Worker-only profiles disable plugin loading, automatic skill instructions, bundled skills, skill search, and skill MCP installation. Desktop preferences are unchanged.
- The revised checker probes Codex's effective prompt and MCP inventory instead of trusting argv alone.
- `runtime_blockers(..., team_roots=...)` supports scoped launcher checks; omitted scope retains global maintenance exclusion.
- The companion `omc-pair` launcher uses this checkout directly. Its project-concurrency changes are active for new invocations.
- Worker wrapper/profile/checker activation remains pending. Existing workers still have their original context.

## Verified
- 38 kit tests; 29 companion tests, including two sessions on a private tmux server with inert agents and mixed A/B admission.
- Staged no-model probes: zero automatic skill catalogs and zero enabled MCP servers; repository instructions retained.
- 19 worker-profile regression tests; ordinary Codex argument/PATH passthrough preserved.
- `python3 kit.py verify` passes. A complete model-driven task under the revised profile is not yet verified.

## Next activation
The private six-file transaction and backups are outside Git at `~/.local/share/omc-fixes/worker-isolation-20260918`.
It replaces the worker wrapper, checker, three profiles, and reviewed runtime lock; installed OMC binaries and the B candidate are unchanged.
After active OMC sessions and unresolved starts have finished, inspect before activating:
```sh
stage="$HOME/.local/share/omc-fixes/worker-isolation-20260918"
python3 runtime/release_manager.py check --release-dir "$stage"
python3 runtime/release_manager.py activate --release-dir "$stage" --plan-digest 09e76a5ac016e24cf53721508821f266a009eaf974ea079c9b557b35b5081127
omc-check
omc-pair --check
```
Do not stop other teams, bypass the maintenance gate, or re-accept unrelated lock drift. Review fresh worker startup and a full task before tagging v1.0.2. Rollback uses the same transaction and digest with `rollback` in place of `activate`.
The broad kit install also restores coordinator/settings content; use the targeted transaction for this startup fix. Codex version pins and unresolved supervision/notification observations remain as documented in the companion handoff.
