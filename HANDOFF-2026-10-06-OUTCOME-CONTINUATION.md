# Outcome-guided continuation trial

The user approved trying concrete outcome examples and evidence-backed gap
selection in the existing build/completion/push loop. This does not change the
no-tests policy or launch a comparison campaign.

Build `outcomes` is an optional list of situation/result examples. It is stored
in job state, worker prompts, attempt receipts and source snapshot receipts.
Push and challenge inherit it when omitted; an explicit list replaces it and
`[]` clears it. Jobs created before this field still work without examples.
The latest push brief is retained in status and snapshots; challenges receive
that context with instructions to recheck it against the captured source.

Worker summaries and lead continuation instructions now distinguish implemented
outcomes, concrete missing behavior and unverified behavior, citing source or
existing observations. The largest evidenced in-scope gap supplies the next
target and brief. Unverified behavior alone is not a defect requiring another
rewrite. Examples are not exhaustive acceptance contracts. No new ledger,
reviewer, score or prerequisite phase was added.

## Local publication

Selected for new Mac sessions with the existing immutable packaging path:

`/opt/homebrew/opt/python@3.14/bin/python3.14 workflow/build_candidate.py --refresh-from-active --publish-next`

Candidate:
`/Users/thomasamosson/.local/share/omc-runtime-kit/runtimes/20261006-213910-bb1de837/candidate`

The publisher verified manifest/source integrity and recorded selection for new
sessions. Readback confirmed the active manifest and matching worker, bridge and
mod source bytes. Existing sessions retain their frozen runtime. Source changes
remain uncommitted in the owner checkout.

## DigitalOcean publication

The user subsequently requested deployment to `ssh digitalocean`. The droplet's
selected runtime already matched the pre-trial Mac HEAD, but eleven checkout
files were older or missing. All ten existing differing files matched known
repository blobs. Those exact files were backed up, checked for concurrent
changes, and synchronized; unrelated dirty files and settings were preserved.

Backup:
`/root/.local/share/omc-deploy-backups/outcome-continuation-20261006-214322-l5bildg4`

Selected for new droplet sessions with:
`/usr/bin/python3.12 workflow/build_candidate.py --refresh-from-active --publish-next`

Candidate:
`/root/.local/share/omc-runtime-kit/runtimes/20261006-214327-d09a5026/candidate`

Readback confirmed that all 48 runtime source files in both the droplet checkout
and frozen candidate match the Mac source, with zero published-file hash
mismatches. The selection receipt records no shared-runtime changes and zero
active sessions requiring preservation. No model task or behavioral tests ran.
The previous selected candidate is retained by the publisher for rollback.

## Evidence limits and next use

Python syntax parsing, JavaScript syntax checking and diff whitespace inspection
passed. No tests, dev server or model job was run. There is no live evidence yet
that this improves quality or that the lead follows the new habit reliably.

Use a fresh OMC session for the next actual project task; reattaching an older
session keeps its previous instructions. Observe whether a missing connection
is identified with source evidence and becomes a useful continuation, and
whether the lead stops without inventing work when no concrete gap remains.
Source-based judgments must remain distinct from exercised product behavior.
