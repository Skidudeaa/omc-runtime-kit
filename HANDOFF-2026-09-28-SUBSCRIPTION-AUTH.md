# OMC subscription authentication controls

## Why this changed

The owner reported unexpectedly high API charges. Saved Claude Max and ChatGPT logins establish authentication state, not the source of historical charges. The OMC benchmark archive contains scripts that call OpenAI and Anthropic directly with API keys. Those result records have not been reconciled against provider billing.

## Implemented

- New supervised Claude leads set `forceLoginMethod=claudeai`; existing admission still requires a Max login and rejects Anthropic API/provider overrides.
- Every managed Codex worker inspects its login before execution and refuses API-key or missing authentication. The worker pins `forced_login_method=chatgpt` and `model_provider=openai`, and rejects redefinitions of the built-in provider.
- Lead launch commands remove known OpenAI/Anthropic API credentials and cloud-provider overrides after tmux inheritance. Worker launches remove them again. Generated worker shell settings override inherited configuration with empty credential values and disabled cloud-provider flags.
- `omc-check` supplies inert API keys to its wrapper probe and verifies that neither reaches the child.
- Coordinator instructions prohibit recovering keys or using direct model APIs as a fallback. Intentional billable application tests require explicit user authorization.
- Parent environments and personal Codex configuration remain available to independent applications. The personal Mac Codex configuration contains enabled Bedrock shell settings, so OMC must override those settings rather than merely remove inherited environment variables.

## Proof

- Mac: 53 kit tests run, one Linux-only skip; 42 launcher tests passed.
- DigitalOcean: 53 kit tests and 41 launcher tests passed. Its earlier source baseline lacks one unrelated Mac launcher test.
- Both candidate builds: 16 files / 362 tests passed.
- An isolated temporary auth home containing a dummy API-key login was rejected by the pinned Mac Codex preflight before model execution. The fixture auth file remained intact. The native forced-login setting also rejected it. No personal auth file was used for that negative test.
- Runtime checks use local diagnostics and inert executables; no paid model requests were made by this verification.

## Deployment

Mac shared runtime installed and candidate activated:
`~/.local/share/omc-runtime-kit/runtimes/20260928-202900-d58357d8/candidate`.

DigitalOcean shared runtime installed and candidate activated:
`/root/.local/share/omc-runtime-kit/runtimes/20260928-203025-37f7afe8/candidate`.
Both hosts passed `omc --check` after activation. The installed Mac worker also
passed a `--version` launch with inert OpenAI and Anthropic keys in its parent
environment. This validates launch handling without making a model request.

The droplet had unrelated uncommitted work. A scoped patch was applied without restoring, stashing or committing those changes. Its pre-change tracked diff is preserved privately at `/tmp/omc-before-subscription.patch`. Source baselines still differ; this is not a claim that both whole checkouts are identical.

## Remaining boundary: this is not a zero-charge guarantee

These controls cover managed worker authentication and new supervised lead launches. They do not isolate filesystem secrets, keychains, shell startup scripts, arbitrary subprocesses, legacy/standalone lead launches, or previously running sessions. Root can recover credentials from other processes. The optional TypeSafe observer is a separate configured API integration, outside the OpenAI/Anthropic authentication controls.

Strict isolation needs an OMC account or VM with no sudo/root access, no mounted credential directories or secret-bearing project files, and only its own Claude/ChatGPT subscription login. Grant it selected source workspaces; run authorized API applications outside that boundary. On the droplet this means moving execution out of `/root`. On the Mac, a separate OS account or VM provides a stronger boundary than launch environment filtering under the existing user. Repository access and login setup must be settled before switching operational work to that identity.

Paid subscription overage/usage credits are provider account settings; they were not changed or verified here. Past charges still need the provider, date range, model/project/key breakdown and billing reporting window. Do not label this deployment an audit of those charges or claim a fixed bill from login status alone.
