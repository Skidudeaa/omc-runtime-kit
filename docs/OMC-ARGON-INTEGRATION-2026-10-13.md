# Argon direct-build integration — 2026-10-13

Implemented on the Mac in the current OMC source checkout. Antigravity CLI 1.3.4
was installed from Google's official installer, which verified its release SHA512.
The installer added ~/.local/bin to the standard shell profiles.

## Operator interface

- `omc --worker-model argon [task]` selects Argon for a fresh direct-build session.
- Build start, push and challenge accept `model: "argon"` or an exact Argon slug
  listed by `agy models`; `provider: "antigravity"` is optional when model is explicit.
- Omission on push/challenge retains the job provider/model/effort. Legacy jobs
  without provider stay Codex. Explicit provider changes reset inherited model
  and effort defaults; explicit conflicts are rejected.
- Astra remains the ordinary default. Managed teams, reviewer roles and hill
  scoring retain their existing providers.

## Execution boundary

Argon uses the existing isolated source worktree and durable subprocess owner,
wall-clock/token allowance, cancellation, source capture and integration path.
Its NDJSON input and output are handled separately from Codex. Successful exit
alone is insufficient: completion needs a SUCCESS event and valid structured
implementation result. A reported model substitution fails the attempt. Replayed
steps are deduplicated, and step usage and cumulative final usage are overlapping
views. Incomplete accounting retains the unreported allowance reservation.

Rival and previous-source patches are included in the prompt as source data.
This avoids granting Google's tools access to OMC receipt directories. The
integration path refuses .gemini configuration and GEMINI.md instruction changes,
as it already does for Claude/Codex settings and AGENTS.md.

Admission checks the installed CLI's account catalog without inference, rejects a
configured custom modelProvider or enabled useG1Credits, and removes Google API
keys, endpoint overrides and ADC environment variables from managed children.
Existing user settings are not rewritten. Native permissions remain enabled;
terminal sandboxing is requested. These are launch controls, not a billing audit
or a demonstrated OS containment guarantee.

## Verification and remaining live check

95 focused Python tests passed across Antigravity (10), build worker (4), runner
(14), launcher (49), build observation (11), and bridge (7). Native mod validation
and 12 mod harness tests passed. The Antigravity fixture tests launch real local
subprocesses, exercise source edits, durable results and cancellation of child
processes; they do not contact Google.

The installed `omc --help` exposes Argon. Initial admission correctly refused
the signed-out client. A subsequent user-authorized Google OAuth sign-in succeeded
through the existing browser account. Its live `agy models` catalog lists Gemini
3.8 Flash, Claude Opus/Sonnet 5.5 and GPT-OSS, but no Argon. The global settings
file is absent, using the documented disabled-credit and default account-provider
settings. First-run Terms of Service consent remains pending user confirmation;
interaction-data sharing was preselected by Google and has not been accepted.
No Argon inference or paid API request was made.

The refreshed immutable runtime is selected for future Mac sessions through
`--refresh-from-active --publish-next`; the existing active session retains its
old absolute candidate paths. Publication records preserved sessions and leaves
shared binaries/profiles unchanged. Source changes remain uncommitted. The
DigitalOcean installation was not changed or verified in this task.

Remaining: obtain user confirmation for the first-run Terms of Service, with
interaction-data sharing disabled, and establish Argon access on the intended
Google account. Keep AI Credit Overages at Never. Once `agy models` lists Argon,
run one bounded synthetic build and inspect its actual edit, model, permission
behavior and completion receipt. Argon entitlement, real inference and product
acceptance remain unverified.
