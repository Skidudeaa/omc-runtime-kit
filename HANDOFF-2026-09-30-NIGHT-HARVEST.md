# Night harvest handoff

Written 2026-09-30; updated 2026-10-01 after the first live night. Code: `b85dcea` (harvest) and `e8a0180` (keep-awake and notification) on `main`, not pushed. Scope: Redline/Night only; OMC is untouched.

## What exists

`night harvest` rebuilds what the owner was building, and why, from the raw records. It writes a ledger that
serves two purposes: it is Night's queue source, and it is a context file the owner can hand to any agent team.

```
night harvest --repo PATH [--since 3d] [--model opus] [--usd 5] [--collect-only]
night harvest edit      # mark items "## [x]"
night harvest adopt     # [x] items → queue.jsonl as investigate items, with the owner's verified quote appended
night harvest show
```

Files (all in `redline/`):
- `harvest.py` does collect → render → synthesize → validate → ledger, plus adopt.
- `test_harvest.py` holds 40 offline checks. A fake `claude` stands in, so there is no spend.
- `night` gains the `harvest` subcommands; `night test` now runs both suites.
- `README.md` has a new Harvest section.

Output goes to `~/.governor/harvest/<stamp>/{bundle.json,bundle.txt,claude-result.json,ledger.json,ledger.md}`.
`latest` is a symlink to the newest run. The synthesis spend is appended to `~/.governor/spend.jsonl` with `mode: harvest`, so it counts toward Night's rolling 24h guard.

## Invariants (keep these)

- **Intent comes only from human-typed prompts.**
  - Claude Code: records with `"origin":{"kind":"human"}`.
  - Codex: `item_completed` items of type `UserMessage`, excluding text that starts with `<`.
  - Subagent hand-backs, task notifications and OMC worker prompts (cwd contains `/.omc/`) are records, not intent.
- **Every quote is checked by machine.** A quote must be a substring of the cited owner prompt after normalization (whitespace and case; outer quotes and ellipses stripped). Cited commits, files and sessions must exist in the bundle. A failure marks the part UNVERIFIED and is never dropped.
- **Nothing silently drops out.** Records that no item claims (commits, pending paths, sessions) are listed in the ledger.
- **Synthesis is a pure reading task:** `claude --restricted -p --tools "" --strict-mcp-config --json-schema … --max-budget-usd`. Inherited `ANTHROPIC_*` variables are stripped (subscription billing) and `CLAUDE_CODE_DISABLE_CLAUDE_MDS=1` is set. The result comes from `structured_output` in the JSON result.
- **Oversized records fail hard.** Field caps shrink (agent claims first, then prompts). If the render still exceeds 600k characters, the run exits and tells you to narrow `--since`. Nothing is truncated silently.
- **Adopt never creates fix items.** Fix mode still needs a confirming test that the owner commits (Redline's rule: an agent that writes its own test writes one its fix passes).

## Facts from the real data (each one broke an earlier version)

- **Codex Desktop imports copies of Claude Code sessions** in batches, stamped with the import minute.
  - Detection: no `token_count` record with `output_tokens > 0`.
  - Their prompts are deduplicated against live sessions (108 dropped on Noctober24). What survives is labeled as imported, and its times are unreliable.
- **Codex record timestamps are write times.** Work time comes from the item's own `completed_at_ms`/`started_at_ms`. Items with neither are counted as undated and skipped.
- **Codex IDs are UUIDv7,** so sessions created together share a prefix. Short IDs come from the end of the ID, widened on collision.
- **Path forms differ.** Transcripts store cwd and file paths as typed (`/var`, `/tmp`); the repo resolves to `/private/...`. `Roots.rel` checks both forms.
- **Old untracked clutter swamps pending work.** On Noctober24, 114 of 117 pending paths were old untracked files. Untracked paths with an mtime before the window are now counted, not listed.
- **Messages typed while the agent is busy appear twice** in Claude transcripts. Only the user record is read.

## Live result

Noctober24_UNBLOCKED over 3 days (`~/.governor/harvest/20260930-015855/`):
- Input: 101 commits, 32 sessions, 246 owner prompts.
- Output: 20 items, 0 UNVERIFIED, $1.58 on Opus.

That ledger predates the untracked-clutter fix. It was superseded by `~/.governor/harvest/20260930-202501/`:
27 items, 4 with UNVERIFIED parts, unclaimed reduced to 6 commits, 5 pending paths and 7 sessions, $1.59.

## First live night (2026-09-30, Mac)

Setup:
- `~/.governor/night.conf` now sets `REPO=/Users/thomasamosson/jan25/Noctober24_UNBLOCKED`, `MODEL=sonnet`, $10/night, $1.50/item, 1200s.
- `night probe` passed on claude 2.1.285.

Run:
- Queued 7 adopted items, chosen as bug-shaped questions only (H07, H20, H12, H02, H13, H01, H16). Visual tuning, backend-only and idea items were skipped.
- Report: `~/.governor/runs/2026-09-30/report.md`. Casefiles: `~/.governor-work/lab/Noctober24_UNBLOCKED-8e0ed3f6/`.
- 7/7 completed, $1.61 total. Each item took 34–62s and $0.14–0.36.

Findings:
- **H20 abstained.** `processedSongsCache` (in NetworkManager, not where the ledger said) sets `totalCostLimit`, but both `setObject` sites omit `cost:`, so only `countLimit` (20/10) bounds it. The owner already deferred this in TODO.md:39. Whether the full-size Data is released after downsampling needs a runtime measurement. The lab proposed a simulator test: 25 synthetic 4000px multipart bodies, resident memory via `task_info`, run with and without cost. This is the candidate for the owner's first `--fix` loop, after the owner writes that test.
- **H07 clear-bounded, with a non-bug note.** The 202 retry loop is not cancelled on song change. It polls for up to 240s and fills the cache for an artist already skipped. The view drops stale results, so nothing visible goes wrong.
- **Five more clear-bounded:** H12, H02, H13, H01, H16.

Observations that change the next build:
- **Investigations are static and shallow.** 35–60s each, no build or run. "clear-bounded" means the specific question was checked, not that the feature works.
- **Adopt picks the wrong quote.** It takes the first verified quote, which is often the symptom report rather than the intent behind the change. H07 carried "no artists photos are being displayed" and H20 carried "dispatch your hungriest… thugs". Fix by having synthesis mark which quote states the intent (e.g. `primary: true`), or by choosing the quote that best matches the night scope.
- **Scope file paths can be wrong.** H20 named OptimizedSongTransitionManager, but the cache is in NetworkManager. Validation checks the `files` list but not paths named inside `night_scope`.

Added in `e8a0180`:
- `night go` wraps the run in `caffeinate -i -s` on macOS. Before this, a scheduled run silently didn't happen while the Mac slept.
- `night_run.notify_done` posts a macOS banner at the end: items done, items to review, spend.
  - The text goes to `osascript` as argv, because JSON-quoting broke on `·`.
  - Tests set `NIGHT_NOTIFY=0`.
- There is no phone notification yet. The owner may want ntfy or SMS, since an ICU week means away from the Mac.

## Open items, in priority order

1. **Intent-conformance audit.** Adopted items feed residual-investigator, whose doctrine hunts hidden Python defects (error handling, docstring contradictions). It does not judge "does this SwiftUI feature do what the owner asked". The next build is a mode, or a doctrine variant, that takes the verbatim intent plus the confirming test as the oracle and returns a verdict: implemented / partial / missing / contradicts, with evidence. Decide whether this belongs in residual-investigator or in Night's own prompt.
2. **Primary intent quote, and checking paths inside the scope** (see "Observations"). This is cheap, and it improves every adopted item.
3. **Morning report ranking.** Rank Night's results by the ledger's value notes, not by queue order. Records carry `harvest: <stamp>/<Hnn>`, so the report can join back to the ledger.
4. **Droplet.** It runs Night from `/root/redline` and hasn't pulled `b85dcea`/`e8a0180`. Harvest reads local transcripts only, so droplet sessions need a run on the droplet. Push first, and only with owner approval.
5. **Redaction before clinical repos.** Redaction is regex-only (MRN/SSN/DOB/phone/email/long digit runs) and does not catch names. Review it before pointing harvest at somaNotes.
6. **Phone notification** (ntfy/SMS) when a night ends.
7. **Scanning cost.** Each transcript is rescanned once per `--repo`. That's fine for one repo; with several, combine the roots into a single pass.

## Restart prompt

> Read ~/jan25/omc/HANDOFF-2026-09-30-NIGHT-HARVEST.md and redline/harvest.py. Run `night test`. Then build
> open item 1: an intent-conformance audit that uses the ledger's verbatim owner quote and confirming test as
> the oracle. Start by reading residual-investigator's SKILL.md to decide whether it extends that doctrine or
> becomes a Night mode. Verify on a real item from ~/.governor/harvest/latest/ledger.json. Noctober24 H07 is
> a good candidate: the intent is concrete, the code is landed, and last night's static pass is a baseline to beat.
