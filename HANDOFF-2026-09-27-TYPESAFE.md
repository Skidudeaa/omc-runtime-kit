# TypeSafe workflow observations — September 27

## Implemented

The optional TypeSafe observer is integrated with `workflow/throttle.py`. It looks
for explicitly contradicted assumptions (including the lead's) and paraphrased
repetition without new learning. It preserves complete selected evidence records,
uses one background request for eight typed questions, and sends only optional
`workflow_observation` messages to the lead.

The user's Three Pillars govern this feature. It adds no pause, permission,
acknowledgement, assessment or completion requirement. Its uncertainty, outages,
input limits and request allowance cannot stop implementation. A productive
experiment suppresses repetition advice. Relevance scores never veto anything.
Claims, native task state, step revisions and evidence packets invalidate stale
results. Exact repeated requests are deduplicated across monitor restarts.

Configuration, request limits, privacy boundary, replay command and evaluation
guidance are in [workflow/TYPESAFE.md](workflow/TYPESAFE.md).

## Verification

- Full workflow suite: 208 tests, 5 platform skips, passed.
- Final focused suite after adding native-completion invalidation: 43 tests passed.
- Final staged runtime: TypeScript and all 362 native tests across 16 files passed.
- Bundle verification and final candidate's pinned-file/source hash checks passed.
- HTTP transport exercised against a local fixture, including all eight questions
  in one request. Provider failure, hung inference, malformed answers, stale
  revisions/claims, shadow mode, cooldown, persisted deduplication and ledger
  isolation exercised with synthetic answers.

These checks alone do not establish live Jev judgment quality or improved OMC outcomes.

## Live provider verification — September 27

The user supplied a TypeSafe key. It is stored outside the repository at
`~/.config/omc/typesafe.key` with mode 0600. The host configuration enables shadow
mode for `/Users/thomasamosson/jan25/omc` only. No credential is included here.

Six live requests returned valid answers from `jev-1.13.0`, using 10,197 input and
1,630 output tokens in total. Individual provider calls took roughly 0.27–0.33 seconds
on these small synthetic cases. Clear contradiction and repetition cases produced
the corresponding proposed signals; productive sampling and insufficient context
stayed quiet. A less explicit contradiction stayed below the notice threshold.
These examples are smoke checks, not a calibration dataset.

An end-to-end shadow fixture used the frozen candidate's actual throttle input
collector, a real fixture SQLite ledger, background observer and live TypeSafe
transport. All eight answers returned; the ledger remained unchanged and no notice
was sent. This did not launch paid OMC workers or inspect an active project's data.
Private evidence is under `~/.local/share/omc-pair/evaluations/typesafe-live-20260927/`,
including `shadow-fixture-proof.json` and the replayable `shadow-fixture.jsonl`.

## Runtime state and continuation

Local candidate is staged, not activated:
`~/.local/share/omc-runtime-kit/runtimes/20260926-233543-6d6e992a/candidate.json`.
Build log: `/tmp/omc-typesafe-stage-final-20260927.log`.

Activation was attempted and refused by the existing maintenance protection because
the Dictum and Noctober24_UNBLOCKED OMC sessions were running. Their sessions and
workers were left intact. The active candidate remained
`20260925-062616-750c65fa`. DigitalOcean was not changed.

Next: when the existing sessions end, activate the staged candidate through
`python3 workflow/build_candidate.py --activate-staged` with the manifest above,
then verify `omc --check` and start a new session in shadow mode. Use captured cases to assess useful corrections,
false alarms on productive exploration, and advice that wrongly challenges a
correct lead. Promote to optional notices only when those observations justify it.
Never promote this feature into an execution gate.
