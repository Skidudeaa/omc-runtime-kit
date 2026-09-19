# OMC

One installation for supervised Fable–Astra collaboration on Apple Silicon macOS and Ubuntu x86_64. The former runtime-kit and pair repositories are now together in `~/jan25/omc`.

From the project you want to work on:

```sh
omc                        # start or reattach to supervised work
omc "fix the parser"       # start with a task
omc --worker-policy high-first "fix the parser"
omc --check                # verify installed runtime without calling models
omc --status               # inspect project readiness
omc --legacy               # explicitly use the older unsupervised fallback
```

`omc-pair` remains a compatibility alias. Reasoning effort is separate from supervision: the lead uses high, supervised workers default to medium, high is available when justified, and independent review can use xhigh. Every worker uses the default service tier with Fast mode disabled. Medium-first remains experimental; the first matched trial was inconclusive.

Ordinary Claude Code and Codex sessions do not automatically enter OMC. Existing dirty files and security settings must be preserved.

## Source layout

- `kit.py`, `runtime/`, `config/`, `vendor/`: shared runtime, installation and reversible activation.
- `workflow/`: supervised launcher, durable attempt/acceptance protocol, supervisor and evaluations.
- `tests/`: shared runtime tests; workflow tests are alongside its source.
- [Workflow details](workflow/README.md), [live evaluation](workflow/LIVE_EVALUATION.md), [runtime details](RUNTIME.md), [migration record](MIGRATION.md), [cross-platform validation](PORTABILITY.md).

## Maintenance

```sh
cd ~/jan25/omc
PATH="$HOME/.local/bin:$PATH" python3 kit.py verify
PATH="$HOME/.local/bin:$PATH" python3 -m unittest discover -s tests -q
PATH="$HOME/.local/bin:$PATH" python3 -m unittest discover -s workflow -q
PATH="$HOME/.local/bin:$PATH" python3 kit.py install --project "$PWD"
PATH="$HOME/.local/bin:$PATH" python3 workflow/build_candidate.py
```

On macOS, `python3 runtime/shell_routing.py --install` installs backed-up, marked routing blocks in `.zshenv` and `.zprofile`. This makes IDE command shells and login shells resolve the same managed `omc` and `codex` wrappers, while preserving the worker process-inspection helper. The supervised launcher also repairs its inherited PATH when invoked directly. On Linux, the same installer adds backed-up `.bashrc` functions for `omc`, `omc-pair`, and `omc-check` that remove `ANTHROPIC_API_KEY` only from those commands, preserving it for SDKs. Reload with `source ~/.bashrc`. The supervised lead also removes that key inside tmux so server environment inheritance cannot restore it. Direct `command omc-check` remains a strict raw-environment diagnostic; other provider overrides and settings-based credentials still fail validation.

Install activates the shared runtime and both command names transactionally. Rebuild the candidate only when its source/protocol changes and no supervised session is active. Runtime caches, pinned binaries, rollback transactions and old evaluation evidence retain their existing private paths under `~/.local/share/`; those are installation data, not additional source checkouts.

See [HANDOFF.md](HANDOFF.md) for the active transaction and proof limits. No new superiority claim follows from making supervised work the default.
