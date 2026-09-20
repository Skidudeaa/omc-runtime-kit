# Dual-host OMC reliability verification — 2026-09-20

The recurring software-version veto repair is active on the Mac and DigitalOcean. Compatible Codex label updates produce notices instead of blocking continued prompts or shutdown. Capability checks and managed runtime integrity remain enforced; the Mac worker and companion executable stay hash-pinned outside the updating app. Recovery preserves unresolved bindings and their launch evidence. Installation/build retention preserves active, previous, and recovery-referenced releases and archives other copies with a verified index.

## Fresh live evidence

| Host | Native team | Work/task | Result |
|---|---|---|---|
| Mac | `work-id-eval-events-supervised` | `eval-events`, task `1`, `worker-1` | First attempt completed at 05:50:34 UTC, revision 15; independent checkpoint review passed; PIDs 41018/40997 and pane %1 gone |
| DigitalOcean | `work-id-eval-events-attempt-1` | `eval-events`, task `1`, `worker-1` | First attempt completed at 05:49:59 UTC, revision 15; independent checkpoint review passed; PIDs 3287604/3287574 and pane %101 gone |

Both used native `gpt-6-astra` workers with verified medium effort through the `omc-pair` profile. Native task records are completed. Fable lead runtimes were 264 seconds on Mac and 288 seconds on DigitalOcean. After exit, public `omc --check`, `omc step status`, and `omc step cleanup-check` all returned success. Neither completed team has an unresolved cleanup gate (`preserve:false, steps:[]`). The droplet's four pre-existing Blink sessions are unchanged.

Both shutdowns deliberately retained the uncommitted worker worktree (`preserved: worktrees_preserved`, nonzero exit). The worker processes and panes were confirmed gone independently. Do not equate this artifact-preservation result with an active worker or erase the result to obtain exit zero.

Mailbox notification still reports `mailbox_membership_unresolvable` from the sandbox. The message itself persisted. The lead polled durable state, issued continue/finish decisions, and the worker acknowledged and completed them. This run proves progress despite that transport warning; it does not prove that tmux access from the sandbox works.

## Paths

Mac live fixture and original logs:
`/Users/thomasamosson/.local/share/omc-pair/evaluations/lifecycle-20260920-255e0045/events-omc-pair/`

DigitalOcean live fixture and original logs:
`/root/.local/share/omc-pair/evaluations/lifecycle-20260920-a4b540e4/events-omc-pair/`

Each fixture contains `lead.jsonl`, `lead.stderr`, `terminal-evidence.jsonl`, `steps.json`, `result.json`, `lifecycle-proof.json` with hashes of the raw evidence, and `independent-review/`. The native SQLite ledger and retained worktree are inside `repo/.omc/`. DigitalOcean copies are also under the Mac source's `.state/lifecycle-repair-20260920/digitalocean/`. Lead launch diagnostics were written to `/tmp/omc-eval-events-launch.log` (Mac) and `/tmp/eval-events-launch.log` (droplet), a harness confinement deviation; these are not relied upon instead of durable records.

Current Mac runtime: `/Users/thomasamosson/.local/share/omc-runtime-kit/runtimes/20260920-004435-c8d8dff0/candidate`.
Current droplet runtime: `/root/.local/share/omc-runtime-kit/runtimes/20260920-004436-e83e49ed/candidate`.

Original version incident/repair evidence remains at `/Users/thomasamosson/.codex/visualizations/2026/09/20/01a0bd2a-bf56-7651-bcb4-5bb918f00cca/omc-failure-evidence/`. The actual installed checker accepted historical Codex locks on both hosts without changing them, rejected a bad wrapper hash, and allowed continue/handoff/shutdown prompts.

## Additional repair and validation

Fixed `workflow/effort_eval.py` so the lead environment is captured after Linux observer startup, including its live session descriptor. The harness also removes a conflicting API key only from the child environment. Regression: `workflow/test_effort_eval.py`.

- Workflow suites: 88 discovered on each host; Mac 5 platform skips, Linux all passed.
- Native runtime builds: TypeScript and 222 tests passed per host, including shutdown evidence preservation and startup-failed recovery guards.
- Bundle verification at the live-run checkpoint: 62 files, matching digest `8a815dc42dcad0753e516f3ebd77107ef0b3cda02e03b030c6137bb582eae520`.
- Shared source identities match. Repair publication uses `origin/main`; both canonical checkouts are synchronized to the same repair commit. Unrelated droplet `.codex/` and `JOURNAL.md` files are excluded.
- Original stranded `dictation-machine` database was not modified: SHA256 `7175471f1fcd0cf1b4e2b118e14eda6241a8f8ec4933aab38986cd53b33e7e5a` before and after.
- Retention during these builds archived 32 unreferenced Mac trees (2 evidence, 14 helpers, 16 transactions) and one superseded droplet runtime. Archives remain indexed and recoverable; no historical Mac runtime was removed.

Scope: one live full cycle per host, with deterministic version-drift and recovery regressions. No multi-day soak or new live forced-recovery cycle was performed. These results do not certify arbitrary future incompatible Codex releases; new admission still checks actual capabilities.
