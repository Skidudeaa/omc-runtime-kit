# Consolidation — 2026-09-18

Source root: `~/jan25/omc`. Shared runtime stays at the root; former pair sources are under `workflow/`. `omc` defaults to supervised work; `omc --legacy` is the explicit fallback.

The runtime repository's `.git`, branch, remote, index and dirty changes were preserved. Its linked development worktree was repaired after moving the main checkout. Pair history is retained in `refs/history/omc-pair/heads/main` (inspect with `git log refs/history/omc-pair/heads/main`). Its working files, including uncommitted changes, were copied into `workflow/`; they were initially left unstaged. Publication commits the consolidated tree and joins the original pair history with a history-only merge, preserving the consolidated file layout. The existing origin remote remains `Skidudeaa/omc-runtime-kit`; its name does not affect the local `omc` command.

Complete pre-migration archives, Git bundles, binary diffs, index diffs, the original pair checkout, shell configuration, and the prior candidate manifest are preserved privately at:

`/Users/thomasamosson/.local/share/omc-migrations/20260918-221119`

Historical evidence documents retain their original paths and dates. Runtime caches and evaluation evidence were not relocated. The frozen candidate is byte-identical; only its verified source-archive reference moved to this checkout.

The installed command wrappers are release-managed. New terminals use the new `omc` function; an already-open zsh can run `source ~/.zshrc` or invoke `~/.local/bin/omc` directly. The old `--baseline` spelling remains supported for explicit compatibility, but is not the default in new shells.

To reverse the filesystem consolidation, first finish all OMC sessions, preserve any subsequent changes, restore the saved shell/command/candidate files, restore the source archives at their original paths, and run `git worktree repair` from the restored runtime checkout. Do not overwrite post-migration work with the archives. Shared runtime rollback uses the transaction recorded in HANDOFF.md.
