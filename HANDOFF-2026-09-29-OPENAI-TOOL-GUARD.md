# OpenAI API tool bypass — September 29, 2026

## Findings

Both hosts' active worker profiles already pin ChatGPT authentication; both `omc --check` invocations passed before this repair. The initial deployment-gap hypothesis was wrong. Environment and login checks alone missed direct application API probes executed by the lead.

On DigitalOcean, a Claude transcript with hundreds of references to the active supervised runtime recorded writing and executing `openai_probe.py` at 2026-09-29 05:40–05:41 UTC (12:40–12:41 AM Chicago). The script called `client.chat.completions.create` with `gpt-5.6-luna`; the result contained a model/reply and no error. This proves a direct inference path outside managed Codex. A different Claude session executed a curl probe against `/v1/chat/completions` at 23:37 UTC (6:37 PM Chicago); that result reported `insufficient_quota`. These observations do not attribute all historical charges or establish an amount billed.

The live supervised lead had no OpenAI API key in its environment, but its `trawl` MCP child did. The user MCP bootstrap sources `$HOME/.secrets` after launch environment scrubbing. Inspection showed trawl uses TypeSafe, not OpenAI; its OpenAI credential was unnecessary exposure, not evidence of an OpenAI charge. Several ordinary Claude/Codex processes and application services also retain OpenAI credentials; those independent processes were preserved.

No model request or billing API request was made during this investigation. Raw prompts, clinical content and credential values were not copied into this handoff.

## Repair

- New supervised leads use `--strict-mcp-config` with an empty MCP configuration. Native OMC commands and subscription-backed built-in tools remain available; inherited MCP bootstrap commands cannot restore credentials.
- The integrity-pinned Cage rejects recognizable OpenAI endpoints and SDK inference calls in Bash or executed Python/JavaScript/shell scripts. Source inspection and editing remain available. Direct Codex child launches are refused so inference passes through managed team admission.
- The evaluator scrubs both providers' API credentials and pins Claude.ai login. Night now removes OpenAI and Anthropic credentials/provider overrides, pins Claude.ai login and adds the same tool guard.
- These are launch and tool-admission controls, not a network or credential sandbox. Dynamic/indirect programs and privileged credential retrieval remain outside a zero-charge guarantee. API keys were not revoked, unrelated application settings were not changed, and running sessions were not terminated.

## Proof

- Mac workflow: 243 tests, 5 skipped; kit: 53 tests, 1 skipped. Night offline falsifiers: all passed.
- DigitalOcean workflow: 242 tests, all passed.
- Both native candidate builds: TypeScript check and 362 tests in 16 files passed.
- Six new guard tests cover mixed inspection/curl commands, inline Python, actual script execution, direct Codex bypass, Codex payloads and preserved offline inspection.
- The historical Python probe file had already been removed. Replaying its transcript source into a temporary fixture and evaluating the original command shape produced a denial without executing it.
- Source checksum verification and `git diff --check` passed on both hosts. Remote pre-existing changes were retained; the pre-repair remote diff is `/tmp/omc-before-subscription-tool-guard.patch`.

## Deployment

Mac ACTIVE, with post-activation `omc --check` passing:

`/Users/thomasamosson/.local/share/omc-runtime-kit/runtimes/20260929-195639-9b605f1e/candidate.json`

The deployed guard denied a direct HTTP fixture, and the frozen launcher and manifest were checked for strict MCP configuration and guard integrity.

DigitalOcean STAGED, verified against current source:

`/root/.local/share/omc-runtime-kit/runtimes/20260929-195752-b36c4c55/candidate.json`

The supported installer refused activation because `omc-pair-1c05899680-20260929-105702-6f1166` in `/root/somaNotes` remains live (panes `%442`, `%443`; owner processes 2869149, 2869153 and 2869159). That session continues using its old frozen runtime. No maintenance gate was bypassed.

After the active work is checkpointed and safely stopped, run on DigitalOcean:

```sh
cd /root/jan25/omc
python3 workflow/build_candidate.py --activate-staged /root/.local/share/omc-runtime-kit/runtimes/20260929-195752-b36c4c55/candidate.json
omc --check
```

Restart the session through `omc` after activation; attaching the existing lead does not update its hooks or MCP servers. A decision to interrupt/checkpoint the active work is still needed. For absolute prevention of API charges, OMC must also lose filesystem/process access to billable keys or the applicable keys must be revoked; that broader change has not been authorized or performed.

Build/activation logs: `/tmp/omc-subscription-tool-{build,activation}.log` on each host. Workflow logs: Mac `/tmp/omc-subscription-workflow-tests.log`; DigitalOcean `/tmp/omc-subscription-tool-workflow-tests.log`.
