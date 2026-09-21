# Direction supervision — September 21

## Purpose

The user chose Fable and Astra for their exceptional capability and wanted OMC to retain their ambition while interrupting work that loses contact with the objective. A long, difficult experiment can be useful. Sophisticated activity, repeated reports or local polish can also hide a diversion. This change gives the lead concrete evidence to examine without making time, complexity or a failed-attempt count a new stop rule.

The old throttle watched unanswered requests, quiet workers and lease deadlines. A worker repeatedly posting the same evidence stayed recently updated and never drew a direction notice. The new regression fails against commit `840492e` for that exact reason and passes after this change.

## Implementation

Implementation commit: `ffb7731`.

- A registered contract may carry `objective`, describing the user's outcome beyond the worker assignment; old callers default to brief. Scope, acceptance and authorization boundaries remain unchanged.
- The existing throttle reads the last 12 relevant progress, decision and acceptance-result events after the last lead assessment for the current binding and native claim generation. The ledger has an index supporting those reads.
- It surfaces three identical worker evidence reports, three identical lead continue/revise instructions, or two failed checks with identical source fingerprints, exit results and output hashes. A changed tree, output or report is new recorded evidence. These thresholds request attention; they do not cap attempts or prove the work is irrelevant.
- A `throttle_checkin` with `trigger=direction_review` goes to Fable with objective, assignment, cited revisions, recent evidence and journal path. The monitor does not open check output files; their paths are included for inspection. Existing evidence text is included in bounded excerpts. Payloads are bounded. Existing mailbox delivery and rate limiting are reused.
- The lead can record its assessment through the existing `step progress` command, supplying evidence and next_action against the current revision. This creates an `assess` event and advances the review window. Worker state, activity, claim, attempt, request, decision and failed proof are preserved. This is not permission for a new worker action. A change or pause still uses the existing safe-boundary consult/decide/ack path.
- Announced live commands, terminal steps and earlier claim generations are not labeled drift. Existing command deadlines and lease handling continue separately. Useful long experiments can continue.
- The same charter reaches the installed global lead, frozen coordinator, skill overlays and workers. It explicitly preserves sustained deep work, allows workers to challenge the lead's direction with evidence, and tells the lead to scrutinize its own investigations and repeated instructions. Assignments should be large enough to build a serious alternative; no per-edit reporting ritual was added.

## Tests and limits

Ten new regression cases use real SQLite history, Git fixtures and actual acceptance subprocesses, with simulated native worker identities. They cover repeated reports, novel observations despite elapsed time, repeated lead directions, identical real failed checks, changed-tree suppression, assessment isolation, worker impersonation/stale revisions, reclaim isolation, live-command/terminal exclusions and a bounded window. An assessment cannot make failed proof green or acknowledge a pending worker decision.

The baseline failure is retained at `~/.local/share/omc-runtime-kit/deployment-evidence/direction-supervision-20260921/before-fix-reproduction.log` on the Mac. Other host test/build/deployment logs use that same directory name under each user's home, outside retention-managed evaluation units.

This is evidence-assisted supervision, not a semantic drift classifier. Paraphrased repetition and an irrelevant pursuit with fresh-looking reports can escape it. It does not read private reasoning. A lead assessment is retained judgment, not proof of good judgment. No live model session has yet established reduced rabbit-hole time. The fixed mechanically checkable assignment requirement remains; exploratory work before acceptance is a separate unresolved design issue.

## Use and next work

Start a new `omc` session after activation; no new user command is required. Leads supply objective at registration and use existing progress evidence to record observations. Full JSON examples are in [STEP_PROTOCOL.md](workflow/STEP_PROTOCOL.md#direction-supervision-without-another-completion-gate). Frozen sessions retain their current release and instructions.

On the next real assignment, inspect whether a notice cites useful facts and whether the lead's response changes direction appropriately or deliberately continues a useful experiment. Retain false alarms and missed diversions alongside successes. Adjust this mechanism from those observations; do not add more thresholds or mandatory forms merely because semantic certainty is unavailable. Keep evaluating the lead as well as the workers, including while improving OMC itself.

## Activation and verification

**Active on both Mac and DigitalOcean.** Implementation `ffb77319640a9960c6bde214ab9db824a3acdf05` is published on main and present in both canonical sources. The existing repair worktree was reused; no product ledger, worker patch or unrelated dirty file was edited.

| Host | Active runtime | Checks |
| --- | --- | --- |
| Mac | `/Users/thomasamosson/.local/share/omc-runtime-kit/runtimes/20260921-050138-36cbcc68/candidate` | 160-test workflow suite (5 platform skips), then all 10 direction tests after adding the final assessment-boundary case; 94 shared tests (1 skip); TypeScript and 362 native tests across 16 suites |
| DigitalOcean | `/root/.local/share/omc-runtime-kit/runtimes/20260921-050240-a7163d5b/candidate` | Full 161-test workflow suite; 94 shared tests (2 platform skips); TypeScript and 362 native tests across 16 suites |

Installation, activation and installed `omc --check` succeeded on each host. `deployment-proof.json` verifies candidate hashes, matching source identity, active release receipt, identical charter in the installed global lead/coordinator/skill overlays/generated worker prompt, and an empty maintenance-blocker list. A smoke call to the frozen supervisor raises a notice for repeated evidence and clears it when the evidence changes. Test/build/activation logs are hashed in the proof.

The Mac installer initially refused two short-lived runtime-owner PIDs, 50179 and 50831. Both were gone by the subsequent inspection. An isolated installer run with process observation succeeded, followed by normal activation. No process was killed and no guard was bypassed. Refusal logs are retained as install-first-attempt.log and install-retry-refusal.log; the underlying process identities were not captured and the cause remains unverified. If this recurs, capture the actual owner while it is present before changing admission logic.

Canonical sources remain `/Users/thomasamosson/jan25/omc` and `/root/jan25/omc`; installed launcher remains `~/.local/bin/omc`. Start a new session normally. Mac `redline/` and droplet `.codex/` / `JOURNAL.md` remain untouched.
