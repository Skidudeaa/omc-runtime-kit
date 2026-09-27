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

## DigitalOcean verification — September 27

Canonical source and the TypeSafe skill are also installed at `/root/jan25/omc`.
The droplet's private key and shadow configuration live under `/root/.config/omc/`,
with the same mode 0600 credential boundary. The opted-in project is `/root/jan25/omc`.
All 208 workflow tests passed on Linux. Its staged runtime passed TypeScript and
362 native tests across 16 files.

A live request originating on the droplet exercised the frozen throttle collector,
fixture SQLite ledger and background observer. `jev-1.13.0` returned all eight answers
in 0.216 seconds (1,863 input tokens, 272 output tokens). The ledger was unchanged;
no notices were sent. Evidence is under
`/root/.local/share/omc-pair/evaluations/typesafe-live-20260927/`.
This is a synthetic end-to-end smoke test, not real-session calibration.

## Codex app relocation repair — September 27

The reported local wrapper mismatch was reproduced exactly. The only wrapper change
was the interactive executable moving from `Resources/codex` to
`Resources/codex-cli/bin/codex`. The worker executable, helper and arguments were
unchanged. The two other reported differences (npm Codex version and selected Claude
lead) were already advisory notices.

Source commit `912abc2` makes interactive dispatch discover executable app locations
at launch, covering the flat and nested layouts of the ChatGPT/Codex app bundles.
The worker branch runs first and keeps its SHA256-pinned executable. App moves and
updates therefore need no wrapper rewrite or integrity exception. The installed Mac
wrapper was migrated with an exact byte comparison proving its worker branch was
unchanged. Its new hash was accepted through `omc-check --accept-lock` after reviewing
the exact candidate; normal checks still never rewrite the lock. The old wrapper is
retained in `~/.local/share/omc-runtime-kit/interactive-path-repair-20260927/`.

All 109 installer/runtime tests passed on both hosts (one Mac skip, two Linux skips).
The new regression moves the app, replaces its executable, removes it entirely and
checks argument preservation, unchanged wrapper bytes and an unaffected worker.
Local `codex --version` returned `0.158.0-alpha.2.1`; `omc --check` passed on both hosts.

## Runtime state and continuation

Final candidates include TypeSafe and the installer repair:

- Mac: `~/.local/share/omc-runtime-kit/runtimes/20260927-000116-c0039d4f/candidate.json`.
- DigitalOcean: `~/.local/share/omc-runtime-kit/runtimes/20260927-000140-6bf9e7f6/candidate.json`.

Build logs on the Mac are `/tmp/omc-typesafe-stable-client-local-stage-20260927.log`
and `/tmp/omc-typesafe-stable-client-do-stage-20260927.log`.

TypeSafe activation remains pending behind existing OMC sessions. The Mac's Dictum
session and the droplet's `/root/jan25` session were left intact. The local active
candidate remained `20260925-062616-750c65fa`. The interactive launcher repair is
already active and does not depend on TypeSafe activation.

When each host is idle, activate its final manifest through
`python3 workflow/build_candidate.py --activate-staged` (use `/usr/bin/python3` on
DigitalOcean), then verify `omc --check` and start a new session in shadow mode.
The two project configurations opt in only the OMC source checkout; they do not
enable external inference across unrelated projects. No deferred activation job
has been installed.

Use captured cases to assess useful corrections, false alarms on productive
exploration, and advice that wrongly challenges a correct lead. Promote to optional
notices only when those observations justify it. Never promote this feature into
an execution gate.
