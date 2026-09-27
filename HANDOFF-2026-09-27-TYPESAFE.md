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

These checks do not establish live Jev judgment quality or improved OMC outcomes.

## Runtime state and continuation

Local candidate is staged, not activated:
`~/.local/share/omc-runtime-kit/runtimes/20260926-233543-6d6e992a/candidate.json`.
Build log: `/tmp/omc-typesafe-stage-final-20260927.log`.

No TypeSafe key was available in the task environment; no live TypeSafe request
was made. No project has been opted in by this change. Existing running sessions
retain their frozen runtime. DigitalOcean was not changed.

Next: configure an explicitly selected project and a private key source as described
in TYPESAFE.md, deploy through the existing idle-runtime activation mechanism, then
start a new session in shadow mode. Use captured cases to assess useful corrections,
false alarms on productive exploration, and advice that wrongly challenges a
correct lead. Promote to optional notices only when those observations justify it.
Never promote this feature into an execution gate.
