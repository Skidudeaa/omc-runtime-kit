# Model switching: both-host activation — September 22, 2026

## Current state

The model-selection repair is active on the Mac and DigitalOcean. Both canonical
checkouts were at source commit `f51e129addccfdb232810af2e447fb74cd302461`
when the installed candidates were built. The earlier
[lead-selection handoff](HANDOFF-2026-09-22-LEAD-MODEL-SELECTION.md) records the
original lock failure and the staged rollout; its droplet status is historical.

| Host | Active candidate | Saved Claude lead | Installed check |
| --- | --- | --- | --- |
| Mac | `/Users/thomasamosson/.local/share/omc-runtime-kit/runtimes/20260922-155049-fbb57a7e/candidate` | `opus[1m]`, retained at the user's request | `omc --check` exits 0 |
| DigitalOcean | `/root/.local/share/omc-runtime-kit/runtimes/20260922-155102-d6786cc6/candidate` | `claude-fable-5-1[1m]` | `omc --check` exits 0 |

Fable remains the installed baseline for fresh settings. A saved choice is
preserved by installation. For one **new** supervised session, select the lead
without editing settings or the runtime lock:

```sh
omc --model 'claude-opus-5-5[1m]' --check
omc --model 'claude-opus-5-5[1m]' "your task"
omc --model 'claude-fable-5-1[1m]' "your task"
```

Plain `omc` currently uses Opus on the Mac and Fable on the droplet. A running
session retains its model; reattach without a new `--model` selection. The
`ANTHROPIC_MODEL=... omc` one-launch form also works. Astra worker routing and
the managed provider checks are unchanged.

## Evidence

The final active-manifest and source-integrity proofs are at
`~/.local/share/omc-runtime-kit/deployment-evidence/lead-model-selection-20260922/deployment-proof-final.json`
on each host. Each reports `activated=true`, `candidate_integrity=true`,
`current_source=true`, and zero runtime blockers. Installed `omc --check`
passed with the saved lead and with the alternate lead on both hosts. A real
tool-free Claude request returned `OMC_MODEL_OK` under Opus 5.5 on the Mac and
on the droplet. The droplet's Claude Code was updated from 2.1.277 to 2.1.280
after its old client refused explicit Opus 5.5; the saved stable update channel
and minimum-version setting were preserved.

Final source verification: 99 shared Python tests passed on each host (one Mac
and two Linux platform skips), 162 workflow tests passed on each host (five Mac
skips), and each native candidate build passed 362 tests in 16 suites plus its
TypeScript build. The launcher test exercised a real tmux launch with an inert
agent; it verified the explicit `--model` reached the generated Claude command.
These checks do not constitute a full, long-running multi-worker completion
and shutdown soak for this model-switch change.

The Mac's first attempted rollout exposed an ambient
`CLAUDE_CODE_USE_BEDROCK=1` conflict. Source commit `f51e129` made precedence
specific to `ANTHROPIC_MODEL`, so an explicit lead choice wins while managed
provider routing still wins over ambient provider flags. The refused installer
transaction restored prior installation bytes; its logs remain in the same
evidence directory.

## Completed teams and remaining lifecycle issue

The user confirmed the droplet's OMC sessions were finished. Eight registered
teams there still reported `phase=completed` and `leader_next_action=shutdown`
while workers remained live. Each was stopped through native `omc team shutdown`
in its exact leader baseline; dirty worktrees were preserved where shutdown
reported `worktrees_preserved`. After verifying no OMC workers remained, the two
finished OMC lead tmux sessions were closed. Session records and the exact team
status, shutdown output, and pane lists remain under
`/root/.local/share/omc-runtime-kit/deployment-evidence/lead-model-selection-20260922/team-shutdown/`.
No unrelated processes or tmux sessions were touched by that cleanup.

This was an evidence-preserving cleanup, **not a permanent lifecycle repair**.
Completed teams can still retain live workers if the lead does not issue
shutdown. Before changing that behavior, inspect the preserved team records and
the lead-exit/terminal-step transition, then design a bounded native shutdown
that preserves dirty worktrees and never kills an active or uncertain team.
The reported global Codex-process drop from 91 to 19 was another agent's
measurement; it is not a count attributable entirely to these eight teams.
