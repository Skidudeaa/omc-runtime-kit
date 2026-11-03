# OMC doctrine restoration — 2026-10-23

The user's Three Pillars were not reliably reaching OMC execution. The charter had been softened, direct build admissions supplied their own policy without the charter, continuation hooks paraphrased it, and both hosts still had installed coordinator instructions favoring the old hill workflow. Updating Markdown alone also left the native worker charter embedded in compiled JavaScript unchanged.

## Delivered behavior

`workflow/OPERATING_CHARTER.md` now preserves the user's opening instruction and all three rules verbatim. It explicitly requires confronting the dominant system limitation, replacing weak architecture when evidence demands it, carrying the change through the complete user outcome, cutting work that cannot affect that outcome, and allowing sustained consequential implementation. It does not introduce mandatory design/review ceremonies or activate OMC outside the user's authorized session.

The canonical charter is read by `workflow/doctrine.py` and prepended at runner admission before prompt hashing. It reaches direct build start, push and challenge attempts, hill implementations and read-only referees. The mod bridge transports the same text to actual prompt composition and queued continuation, including reload and offline continuation of a previously loaded view. Role boundaries remain intact.

The rebuilt native runtime embeds the same charter in coordinator, skill and worker overlays. Candidate manifests now record hashes of the charter and runtime patch used for compilation; refresh requires those inputs to match and directs a full build when they differ or lack provenance. This prevents a source-only refresh from silently retaining an older compiled doctrine.

Both installed `~/.claude/CLAUDE.md` kit-owned sections now contain the canonical charter and current coordinator instructions. Text outside those sections was preserved exactly. Existing source differences between the hosts, unrelated dirty work, security settings and user sessions were preserved.

## Installed runtimes

| Host | Active candidate |
| --- | --- |
| Mac | `/Users/thomasamosson/.local/share/omc-runtime-kit/runtimes/20261023-033757-08d24c66/candidate` |
| DigitalOcean | `/root/.local/share/omc-runtime-kit/runtimes/20261023-033806-62b2c063/candidate` |

Canonical charter SHA-256: `b00ec4f647474cd19b2e7024dac84785282090b9dbfd84f7819d727322e05bcf`.

Activation used the existing guarded candidate publication function under the storage lock. Retention was not run: historical references from the earlier runtime-loss incident remain preserved. The explicit `--legacy` path was not changed. Source changes have not been committed or pushed to Git.

## Evidence

- Full native runtime builds: Mac **412 tests passed**; Linux **411 passed, 1 skipped**.
- Focused Python suites: Linux **80 passed**; Mac initial launcher/build/runner/Argon suite **82 passed**, followed by **25 passed** for final doctrine/build/mod/Argon integration. These suites overlap; their counts are not an aggregate total.
- Mac plugin suite: **13 passed**; plugin validation passed. Linux's Python integration invokes the actual updated JavaScript hooks; its older unrelated plugin test source was preserved.
- Offline frozen-candidate audit: all **85 Mac / 84 Linux** pinned files and **52 Mac / 51 Linux** source hashes verified. Actual imports of compiled native executor and reviewer overlays delivered the exact charter once; read-only reviewer constraints remained intact. Real candidate runner admission preserved the composed prompt and hash for Codex and Claude referee on both hosts and Argon on Mac. Provider dispatch was mocked and process launching forbidden.
- Installed `omc --check` passed on both hosts. Installed `omc --status` reported `candidate_verified: true`, `activation_ready: true`, and `blockers: []` on both. DigitalOcean checks ran from `/root/jan25`, the original failing working directory.

Evidence directories are `~/.local/share/omc-pair/doctrine-20261023` on both hosts. They include build/test logs, offline audit, publication receipt and prior installed instruction backup. DigitalOcean additionally retains the scoped source patch and source-before archive. The remote workstream records the user's correction and closeout.

These checks establish installation and exact instruction delivery. No provider inference was used to assess model judgment; behavioral acceptance remains `not_run`. New supervised OMC sessions select these runtimes.
