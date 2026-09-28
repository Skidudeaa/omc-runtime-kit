# Jev evidence in OMC

Jev selects evidence that can change the next useful action. It evaluates current
assumptions, proposed experiments and completion claims against original ledger
records, including records from other work items and completed teams in the same
session. It never pauses, approves, completes or grants authority to work.

## Inputs and judgments

The reader opens the session's registered SQLite journals read-only. For each
eligible bound task it retains the objective, assignment, optional worker
`next_action`, latest lead direction, acceptance definition and completion claim.
It selects up to eight recent records from the current claim and retrieves up to
six related original records from at most 512 relevant events per journal.
Retrieval uses local word overlap; Jev judges each candidate's relevance and
relationship: supports, contradicts, unblocks, already tested, context or unrelated.
It can only rank evidence that retrieval found. Source journal, work ID, revision,
time and complete selected content remain attached to every retrieved record.

The batch also judges explicit contradiction, repetition without learning,
productive experimentation, objective relevance, a proposed experiment already
performed, and a completion claim exceeding demonstrated verification. The last
two include an evidence-selection question. Independent questions share one HTTP
request to https://api.typesafe.ai/v1/systemone; no SDK is required.

Only registered evidence is read. No private reasoning, arbitrary repository files,
whole conversation logs or claim tokens are sent. Check output must be complete,
inside its journal evidence directory, hash-matching UTF-8 and at most 8,000 bytes.
The packet is capped at 24,000 bytes. Oversized records are omitted whole; the
context explicitly states that omitted history and unavailable outputs are unknown.
Native-completed tasks and expired claims are excluded; a running command does not
hide already available evidence. Command duration is never evidence of wasted work.

## Delivery

- `advise`: save local context and deliver new useful evidence to the lead mailbox
  as `workflow_observation`. Ordinary step responses also attach current cached
  `evidence_context`, without any provider wait. The caller may use or ignore it.
- `shadow`: save evaluations privately, with no mailbox or step-response exposure.
- `off`, unlisted projects, invalid configuration or missing keys: no inference.

The observer follows changes in durable evidence with a two-second polling and
request interval. It runs independently of the ordinary 30-second supervision loop.
Requests are deduplicated across restart. Revision-only changes do not invalidate
v2 context, but changes to ownership, phase, evidence, contracts or decisions do.
All original answers and token usage remain in the private audit for replay.

New cited warnings can arrive promptly. Repeated evidence/relationship notices are
suppressed across restart; ordinary related-evidence notices are spaced at least
30 seconds apart. Other results remain available in cached step context. Selection
thresholds are experimental: contradiction/repetition 0.9 with cited-choice
confidence 0.8; repeated-action/unsupported-claim 0.85 with cited-choice confidence
0.7; related evidence relevance 0.65. Repetition advice requires productive
experiment probability at most 0.1. These values are filters, not measured accuracy.
A relevance score alone never tells a worker to stop or changes lifecycle state.

## Configuration

`~/.config/omc/typesafe-direction.json` explicitly selects projects on each host:

```json
{
  "mode": "advise",
  "projects": ["/Users/thomasamosson/jan25/omc"],
  "model": "jev-latest",
  "api_key_file": "~/.config/omc/typesafe.key",
  "token_budget_per_hour": 2000000
}
```

Keep the key file private, mode 0600. `TYPESAFE_API_KEY` is also supported when
`api_key_file` is omitted. Only selected reports and check evidence from these
projects and their session-registered journals are eligible for external inference.

The allowance is input plus output tokens per observer over a rolling hour,
retained across restart. Admission reserves an estimate based on request bytes and
question count; actual reported usage replaces it on completion. It is a soft token
allowance, not a dollar ceiling or provider quota. A single request may overshoot its
estimate. There is no lifetime call cutoff. Exhaustion only delays observations
until allowance returns; worker execution continues. One request is in flight.
Provider failures back off up to 60 seconds; identical failed packets are not retried.
A hung request disables that observer rather than accumulating inference threads.

## Deployment and existing sessions

Build and verify through `workflow/build_candidate.py --stage-only`. New runtimes
include observation in the throttle. Runtime activation still requires the existing
maintenance checks; never modify frozen worker or lifecycle code in a live session.

`typesafe_service.py` can run from a verified frozen candidate alongside existing
sessions. It checks the host's explicit project configuration and launcher session
metadata, then attaches a `jev` observer window using that session's existing
native mailbox runtime. It never replaces workers, supervises lifecycle, or kills
sessions. A per-session lock prevents overlap with integrated observation. The
observer exits when the lead is gone. The service can be run under launchd/systemd
and attaches future opted-in sessions too. `--once` performs one attachment pass.
Older running runtimes receive mailbox evidence; automatic `evidence_context` in
step responses and persistence of worker `next_action` require the new runtime.

## Evidence and evaluation

Audit: `~/.local/share/omc-pair/throttle/SESSION.typesafe.jsonl`, or
`SESSION.jev.typesafe.jsonl` for companion observers. Exact requests, responses,
usage, stale results, proposed signals and notice attempts are retained privately.
Actual mailbox success is recorded separately as `sent` in the monitor's log.
Cached context lives in each journal's `typesafe-context/` directory and is advisory.

Replay saved responses without inference:

```sh
python3 workflow/typesafe_direction.py AUDIT_FILE
```

Tests must establish original-record provenance, retrieval across work items,
current-claim isolation, fresh context delivery, token accounting, concurrency and
continued execution on provider failure. Synthetic live examples establish transport
and example behavior, not general quality. Evaluate real use by useful evidence
surfaced, changed decisions, avoided duplicate work, false interruptions and missed
relationships, alongside tokens and latency. An emitted notice alone proves none
of those outcomes.
