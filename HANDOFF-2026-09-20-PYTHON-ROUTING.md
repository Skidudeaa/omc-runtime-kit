# OMC handoff — Python routing and cross-host verification

Later validation at 15:22 CDT: the active DigitalOcean runtime completed a fresh first-attempt Fable/Astra cycle, passed independent checkpoint review, and stopped its worker processes. See [the live proof](VERIFICATION-2026-09-20-ACTIVE-RUNTIME.md). This supersedes the earlier statement below that no afternoon live trial had been run; the Mac live-trial and long-session limits remain.

Verified September 20, 2026, after the afternoon repair. Both installed runtimes pass readiness checks, project admission, and actual worker-wrapper execution. Keep using `omc` from the project directory; `omc-pair` remains an alias. `omc --check` checks readiness without launching workers, and `omc --status` reports session blockers.

## What is published and active

The production fixes are committed through `ebd0d78`. The code-soak regression guard is `21530932b9f81a797f5c12dcf800e0ed7aaf9f63`, pushed to GitHub main and fast-forwarded onto DigitalOcean main. This handoff is a subsequent documentation-only commit. The active runtimes match current production source; test and handoff edits do not require runtime rebuilds.

| Host | Canonical source | Active runtime |
| --- | --- | --- |
| MacBook Pro | `/Users/thomasamosson/jan25/omc` | `/Users/thomasamosson/.local/share/omc-runtime-kit/runtimes/20260920-144026-de7179e4/candidate` |
| DigitalOcean (`ssh digitalocean`) | `/root/jan25/omc` | `/root/.local/share/omc-runtime-kit/runtimes/20260920-144028-f7182239/candidate` |

On each host, public commands are in `~/.local/bin/`; the selected runtime manifest is `~/.local/share/omc-pair/candidate.json`. Managed helpers, worker binaries, releases, transactions, and indexed archives live under `~/.local/share/omc-runtime-kit/`. Host-specific settings remain in `~/.claude/` and `~/.codex/`.

The Mac's generated launchers use `/opt/homebrew/opt/python@3.14/bin/python3.14`, which currently runs Python 3.14.7. Its process helper retains its separate psutil-capable Python 3.11 framework interpreter. The droplet uses `/usr/bin/python3.12` for shared launchers, independent of the defGen2 project venv selected by its shell.

## Repairs and user-visible behavior

- Homebrew had removed the Python 3.14.4_1 directory embedded in the Mac's launchers. Interpreter selection now preserves stable provider aliases instead of resolving them into disposable Cellar directories, and checks required capabilities before installation.
- Installation probes the underlying OMC CLI directly, so a broken public launcher does not prevent a repair install.
- Installations invoked from a project venv prefer its capable base interpreter. Removing that project venv therefore does not strand shared OMC commands.
- The previously staged worktree-trust fix is now active. A registered linked worktree can inherit trust from its verified main checkout. Explicit distrust still wins; an independent clone needs its own trust decision.
- The audited acceptance-amendment operation is active and preserves failed-attempt history. It does not invent missing historical checkpoint evidence or reset retry budgets.
- Both hosts retain `Bash(gh repo create:*)` and `Bash(git push:*)` allow rules, without identical ask/deny conflicts.

## Verification and its limits

Fresh publication checks passed on both hosts:

- All 93 shared tests ran successfully: one platform skip on Mac, two on Linux.
- Installed `omc --check`, detailed shared-runtime checks, source checksums, and frozen candidate/source identity checks passed. Detailed checks had no failures or notices.
- Fresh Mac login Zsh and droplet interactive Bash both resolved `omc` and passed `omc --check`.
- The actual installed worker wrapper executed Codex `--version`: Mac `0.155.0-alpha.9.2`, DigitalOcean `0.155.1`.
- Frozen preflight passed for Mac dialectic, capture-catalyst, theater6, and Noctober24_UNBLOCKED; droplet DwoodAmo, somaNotes, defGen2, and dwoodamo-b1. Linux observation reported ready.
- A separate isolated trust configuration containing only the main checkout admitted the registered review worktree on each host. User trust settings were not broadened.
- No OMC activation blockers remained in the checked snapshots. Unrelated terminal sessions were preserved.

During production deployment, each final runtime build passed all 222 native tests. The workflow suite passed 104 tests before the last base-interpreter adjustment, and all 34 launcher tests were repeated afterward on both hosts.

The code-soak guard exercises `kit.context()` through the generated worker wrapper, removes the invoking project venv, and executes the wrapper. A controlled regression restoring the old interpreter preference survived all 92 prior shared tests but failed this new guard with a missing-interpreter error. The real implementation passed on Mac and Linux. Only the test and its checksum were changed by the soak.

These are installed readiness, executable-boundary, admission, and regression results. No new model-driven completion/shutdown trial or long-session soak was run for the afternoon Python repair. The earlier live completion evidence remains historical; sandbox mailbox notification warnings were not certified fixed by this work. A fresh independent Fracture Review of the final state remains pending after the code-soak change.

## Preserved work and evidence

Historical unresolved steps remain untouched: `dictation-machine` was bound at revision 2/attempt 1; dwoodamo-b1 had `reddit-evidence-excerpt` bound and `room-transcript-search` failed. Read their current records before attempting recovery. Never fabricate a missing baseline HEAD, clear the ledger, or create a replacement work ID to bypass them.

The original dictation ledger at `/root/.cache/dictation-surface-20260919/baseline/.omc/state/pair-ledger/steps.sqlite3` remains byte-identical, SHA256 `7175471f1fcd0cf1b4e2b118e14eda6241a8f8ec4933aab38986cd53b33e7e5a`. Existing droplet `.codex/` and `JOURNAL.md` are unrelated untracked files and were preserved.

Private raw evidence is under `.state/python-routing-20260920/` and `.state/handoff-20260920/` in the canonical source directory on each host. The Mac retains the controlled-regression logs. The former contains installation/build logs, the detailed repair report, frozen preflight output, and the droplet's pre-maintenance lead capture. Do not publish configuration backups or raw session captures.

Historical context: [earlier sync repair and live trial](HANDOFF-2026-09-20-MAC-DIGITALOCEAN-SYNC-REPAIR.md). Use the active paths above rather than its superseded activation paths.
