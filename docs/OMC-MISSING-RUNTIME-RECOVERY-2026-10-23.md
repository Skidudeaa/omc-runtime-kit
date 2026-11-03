# DigitalOcean missing-runtime recovery — October 23, 2026

The installed `omc` command on `ubuntu-bigtime` now opens the Claude prompt with
the OMC controls from `/root/jan25`. This is verified interactive startup; no
task or model work was submitted during the probe.

## Failure and evidence

The active selector still named
`/root/.local/share/omc-runtime-kit/runtimes/20261012-114936-186d9589/candidate`,
but the entire `runtimes` directory was absent. The managed archive and
transaction directories were also absent. Saved session records still refer to
those missing runtimes. All 50 operational source hashes in the active selector
matched `/root/jan25/omc`, so the preserved source could reproduce the selected
release without importing newer Mac changes.

An October 22 repair recreated missing shared helper files, but did not rebuild
the supervised runtime. Its directory timestamps identify that repair, not the
original deletion. Diskwarden's daily ledger records about 8.94 GB disappearing
from `/root/.local/share` between October 21 04:40 UTC and October 22 04:40 UTC;
that aggregate change does not identify a deleting process. Its inspected run
reports contain no runtime-store removal, and its policy watches that path
without applying scratch expiry. Targeted history and backup searches did not
identify the deleting command or a recoverable copy of the missing runtime.

## Repair and validation

- Preserved the old selector and workstream documents under
  `/root/.local/share/omc-pair/repair-20261023-missing-runtime/`.
- Rebuilt the unchanged remote source with
  `python3 workflow/build_candidate.py --stage-only`.
- Compilation and local plugin validation passed. The native suite passed
  **411 tests**, with **1 skipped**, across 18 test files.
- Activated candidate `20261023-031751-1001b7bc` through the existing
  `activate_candidate()` function under the storage lock, retaining its
  maintenance lock, integrity checks, idle-runtime gate, and prior-selector
  backup. No security or model settings were changed.
- `omc --check` passed. It resolved the configured Claude lead as `opus`,
  builders/reviewers as `gpt-6-astra`, and implementation effort as `high`.
- `omc --status` reported verified and ready, with no project blockers.
- Bare `omc` in a real SSH PTY reached Claude Code 2.1.308, displaying Opus 5.5
  with high effort on Claude Max and the OMC controls. No task text was sent.
  The test session exited normally through Ctrl-D. Nine unrelated tmux sessions
  remained, and no supervised test session was left running.

The ordinary builder CLI runs optional retention after activation. In this
damaged installation, retention would reject the missing previous/runtime
references after activation had already succeeded. This repair therefore called
the guarded activation function directly and did not run retention. Historical
records were preserved; deleted historical runtime dependencies remain missing.
No code changes, commits, pushes, or Mac runtime deployment were made.

## Recovery copy

`/root/backups/omc-runtime-20261023/runtime.tar.gz` preserves the rebuilt runtime,
its frozen source, and shared managed helpers outside the runtime directory.
The adjacent `candidate.json`, `receipt.json`, and `README.txt` describe recovery.
Archive contents were compared against **7,405 regular files** and their symlinks.

Archive SHA256:
`68eb8b6c097b3fd5e8b08b781058588e2780fccef4e29497ef15314ec8e99785`

The archive is 17,564,517 bytes. External plugin `node_modules` and user
configuration are not copied. This is a recovery artifact, not proof that an
unknown external deletion mechanism has been prevented.

Runtime logs, before/after checks, selected manifests and interactive screen
evidence are in
`/root/.local/share/omc-pair/repair-20261023-missing-runtime/`.
