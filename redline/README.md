# Night — overnight Claude Code runs with hard limits

Queue work in the evening, read a report in the morning. Every item gets a fresh Claude Code session
that is metered and killed at its limits, and it never touches your working copy.

## Two modes

| | `night add "…"` — **investigate** (default) | `night add --fix "…"` — **fix** |
|---|---|---|
| Does | Hunts hidden bugs in the scope you name: missing error handling, unpaired cleanup, code that contradicts its docstring | Makes `./scripts/tripwire.sh` pass |
| Where | Throwaway copy of your last **commit** (uncommitted edits are ignored) | Its own branch `night/<id>` from HEAD |
| Can change code? | No. Read-only; findings go into a Casefile (evidence log) | Yes, on its branch only. Never merged |
| Morning result | Verdict: `clear-bounded` (scope checked, nothing found) or `abstained` (suspect found + **the one test that would confirm it**) | `GREEN` (committed on the branch) or `RED` (worktree kept for you to inspect) |
| Needs | residual-lab (installed) | Repo armed with `install-tripwire.sh` + a committed test in `tests/adversarial/` |

## Limits (why it can run unattended)

- **Per session**: $ cap, context size, tool-call count, wall clock (20 min default), and *stall*: 25 tool calls
  without a new finding (investigate) or a code change (fix) ends it. The whole process tree is killed.
- **Per night**: $ cap (default $10), plus a 24h guard at 2x; 3 empty runs in a row stop the night.
- Claude Code bills your **claude.ai subscription** (Night strips `ANTHROPIC_API_KEY`). The $ figures are
  then usage-equivalent, and the caps bound quota use rather than an invoice.
- Refuses any repo path containing `prod`. Fix sessions are guarded by Cage (no editing tests, the gate,
  or Night's own budget files).

## Use

```bash
night                     # status + what to do next
night add "notes pipeline: what happens when each external call fails"
night add --fix --repo ~/arena "make the tripwire pass"
night queue               # review;  night edit / night clear
night go                  # start now (tmux session "night"; safe to disconnect)
night status · night stop # progress / stop now (the run is still charged and reported)
night report              # morning: cost, outcome, verdict per item, branches to review
night evidence            # full investigation reports
night schedule 23:30      # optional nightly run; an empty queue does nothing · night unschedule
night config              # repo, model (sonnet), $/night, $/item, minutes/item
```

Write good scopes: name one subsystem and one failure question ("admissions import: partial writes when
the HL7 parse fails"), not "find bugs".

## The loop that works

1. `investigate` overnight.
2. The report names the test that would confirm the suspect.
3. **You** write that test into `tests/adversarial/` and commit it with `TRIPWIRE_OVERRIDE=1`.
4. `night add --fix` overnight.
5. Judge `git diff` on the `night/…` branch, not the transcript.

Why you write the test: an agent that writes both the test and the fix writes a test its fix passes.

## Where things live

`~/.governor/` holds settings (`night.conf`), queue, spend ledger, reports (`runs/<date>/`) and meter log
(`events.jsonl`). `~/.governor-work/` holds lab runs and fix worktrees. Code runs from this directory.
After a Claude Code update, `night go` refuses until you re-run `night probe`, a ~3¢ live check that
the limiter still fires.

Deeper design: `REDLINE.md`. Tests (no API spend): `night test`.
