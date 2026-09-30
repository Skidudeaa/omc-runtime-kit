# Selectable Sol workers and alternate Opus lead

Fable remains the fresh-install lead default; saved Claude selections are preserved. Astra remains the worker default. New supervised sessions can select GPT-6.1 Sol workers, and the existing lead selection supports Opus 5.5. This does not add Claude workers, automatic model rotation, or inference benchmarks.

```sh
omc --model 'claude-fable-5-1[1m]' --worker-model sol "task text"
omc --model 'claude-opus-5-5[1m]' --worker-model sol "task text"
omc --worker-model astra "task text"
omc --worker-model sol --check
```

Model and worker effort options combine in either order. Choices apply to a new session and do not edit personal model settings. Reattach without selection options.

## Routing and authentication

- The launcher uses native `OMC_TEAM_ROLE_OVERRIDES` and Codex default model variables for all non-orchestrator roles. Native team descriptors and actual worker argv select the same model. The session ownership record includes `worker_model`.
- The worker wrapper accepts only `gpt-6-astra` and `gpt-6.1-sol`, rejects conflicting flags, and preserves the existing reasoning profile, workspace sandbox, automatic approval review, default service tier and disabled Fast mode.
- Sol admission inspects the exact managed client's account model catalog before a new lead and again before each Sol worker. Missing models fail without substitution. Discovery sends only initialize, initialized and model/list; it creates no thread and requests no inference.
- Both worker models require ChatGPT login, the built-in OpenAI provider and stripped API credentials. Fable/Opus use the separate Claude Max account through Claude.ai login. ChatGPT subscription usage cannot cover Claude models.
- The previous direct-API tool guard and empty strict lead MCP configuration remain in the rebuilt candidates. See [the billing-path handoff](HANDOFF-2026-09-29-OPENAI-TOOL-GUARD.md) for findings and credential-isolation limits. This change is not a provider billing audit.

## Verification

- Mac: 114 kit tests passed (1 skipped); 245 workflow tests passed (5 skipped).
- Droplet: 55 focused kit tests and 244 workflow tests passed.
- Both native runtime builds passed TypeScript and 362 tests in 16 files.
- An inert RPC server verified pagination, credential stripping, missing-model refusal and absence of inference methods. The tmux fixture verified Sol routing, the ownership record, combined Opus/Sol selection and refusal to change a running session on reattach.
- The installed Mac native config loader resolved all 14 worker roles to Sol with the orchestrator route preserved.
- Installed Mac checks passed for both Fable/Sol and Opus 5.5/Sol. These are configuration, login, isolation and catalog checks; no live model response or remaining subscription allowance was tested.

## Deployment

Mac active manifest:

`/Users/thomasamosson/.local/share/omc-runtime-kit/runtimes/20260929-215244-384989f5/candidate.json`

Mac worker is the immutable official npm Codex 0.159.2 standalone bundle. The newer desktop executable requires its signed app bundle, so it was not repackaged or re-signed. Worker SHA256 is `16593cc2f422d5f398a8e40f550ebbaf1245392528957be342c295920a300704`; code-mode host SHA256 is `ed79fbc9e1683feb29d73fb421f3e16932d178a459f63741754014c6c7ea6107`.

Droplet staged manifest:

`/root/.local/share/omc-runtime-kit/runtimes/20260929-215339-31e42005/candidate.json`

The droplet client updated from 0.155.1 to 0.159.2 during this work; its account catalog now lists both Sol and Astra. This session did not update that global client. Runtime activation was attempted and refused because somaNotes session `omc-pair-1c05899680-20260929-105702-6f1166` remained live (panes `%442`, `%443`; owner PIDs 2869149, 2869153, 2869159). Nothing was stopped. The prior active candidate remains in use, so the new direct-API guard and model options are not yet active there.

After an authorized checkpoint and closure of the active session, run on the droplet:

```sh
cd /root/jan25/omc
python3 workflow/build_candidate.py --activate-staged /root/.local/share/omc-runtime-kit/runtimes/20260929-215339-31e42005/candidate.json
omc --model 'claude-fable-5-1[1m]' --worker-model sol --check
```

Preserve the droplet's unrelated dirty source files; this change was transferred as a checked, scoped patch. Diagnostic logs are `/tmp/omc-sol-{kit-tests,workflow-tests,build,activation}.log` on the relevant host and `/tmp/omc-sol-install.log` on Mac. The restart-permission question from the billing-path investigation remains unanswered.
