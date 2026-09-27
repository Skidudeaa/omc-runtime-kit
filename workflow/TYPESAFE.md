# TypeSafe observations in the OMC workflow

TypeSafe can compare recent evidence with the current objective and approach. Its
only output to the running workflow is an optional observation for the lead.
The lead and workers keep their existing execution authority.

## The Three Pillars are the design contract

- **Raw grounding, disposable theories:** send complete selected ledger records and
  complete small, hash-verified check outputs. Separate reported claims from observed
  output. Missing context is unknown. Cite the actual records when suggesting a
  contradiction. The lead's instruction is as open to correction as the worker's design.
- **Tollbooth kill-switch:** no approval, acknowledgement, assessment, retry, hold,
  completion condition, or new worker reporting ritual. Discard advice that does not
  improve the next useful action. A TypeSafe failure disables or skips observation;
  it never suspends implementation or the existing liveness monitor.
- **Macro-driven execution:** look for contradicted assumptions and repeated findings
  without new learning. Preserve deliberate sampling, useful failures, difficult
  experiments, and large architectural departures. Relevance is recorded for evaluation;
  a low score never independently generates a notice or limits a worker.

## What runs

The existing throttle collects a read-only snapshot after its normal supervision
work. A daemon makes one TypeSafe HTTP request containing eight independent questions:
two Noul judgments, two evidence-selection Choices for each judgment, a Noul for
productive exploration, and a Score for relevance to the objective. This uses the
[HTTP API](https://docs.typesafe.ai/api), without adding a runtime SDK dependency.

The observer reads at most eight complete recent records for the current claim. It
only reads check output inside the owned ledger evidence directory, verifies its
recorded SHA256, and includes a file only when the whole UTF-8 output is at most
8,000 bytes. Other outputs are marked unavailable. Packets over 24,000 bytes are
skipped instead of abbreviated. Private reasoning and arbitrary repository files
are not read. Selecting this bounded history is not a claim to know earlier events.

Confident potential contradictions and paraphrased repetition can produce notices
with the exact selected evidence. A repetition notice additionally requires three
reports and a strong negative judgment on productive exploration. Uncertain answers
stay quiet. The initial 0.9 Noul / 0.8 evidence-selection confidence thresholds are
experimental notice filters, **not calibrated probabilities of being right**.
Preserve the full distributions; do not turn them into permission to act.

There is one request in flight, no retry loop, at least two minutes between requests,
and at most 40 requests per monitor session, retained across monitor restarts. There
is no call when the same packet has already been attempted. Exhausting this allowance
only silences the observer. A request exceeding 15 seconds is discarded; a still
running request disables the observer instead of spawning more threads. Worker work
and normal supervision never wait for inference. Optional mailbox delivery has a
two-second timeout and is never retried automatically.

Late results are discarded if the revision, claim, input records, eligibility or
team has changed. Announced live commands and terminal steps are excluded. Notices
go only to the lead, at most once per ten minutes per work item, with no repeated
delivery of the same packet. Their kind is `workflow_observation`, deliberately
separate from required `throttle_checkin` handling.

## Enable for a selected project

Default: off. A key alone enables nothing. Configure the host's
`~/.config/omc/typesafe-direction.json` and include only projects whose selected
reports and check output may be sent to TypeSafe:

```json
{
  "mode": "shadow",
  "projects": ["/Users/thomasamosson/jan25/omc"],
  "model": "jev-latest",
  "api_key_file": "~/.config/omc/typesafe.key"
}
```

Keep the key file private (mode 0600). Alternatively omit `api_key_file` and supply
`TYPESAFE_API_KEY` to the throttle process environment. Existing tmux servers may not
inherit newly exported shell variables; the explicit key file works across that
boundary. No key is written into launch commands, audit records or error messages.

- `shadow`: calls TypeSafe and records observations locally; sends no notices.
- `advise`: also sends eligible optional observations to the lead.
- `off`, missing key, invalid configuration or an unlisted project: no calls.

The runtime freezes this module along with the existing throttle. Rebuild/deploy
through the normal candidate mechanism, then start a new OMC session. Editing the
source or config does not retrofit a running session.

## Evidence and evaluation

The private `*.typesafe.jsonl` file beside the session's throttle log retains exact
request packets, questions, model, responses, usage, discarded results and attempted
notices. It contains project evidence and should be handled like the original
ledger. It never changes the step journal or acceptance proof.

Replay saved responses without a provider call:

```sh
python3 workflow/typesafe_direction.py AUDIT_FILE
```

Replay evaluates the current notice policy against saved model answers; it does not
retest changed questions. Start in shadow mode and manually label useful catches,
false alarms on productive exploration, missed contradictions and incorrect advice
that challenged a correct lead. Measure calls, tokens and end-to-end observation
latency before choosing thresholds or enabling notices. Assess the cost of distracting
the lead as well as missed opportunities to change a bad approach.

Synthetic tests establish input/output handling, lifecycle isolation, silence on
uncertainty, stale-result rejection and failure behavior. They do not establish live
Jev accuracy, calibration, latency, cost or improved delivery outcomes.
