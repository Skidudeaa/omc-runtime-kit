# OMC

One installation for supervised Fable–Astra collaboration on Apple Silicon macOS and Ubuntu x86_64. The former runtime-kit and pair repositories are now together in `~/jan25/omc`.

## How Redline fits

You still run `omc`. Its lead and workers share the [Three Pillars execution charter](workflow/OPERATING_CHARTER.md): take the largest useful swing, invent a better route, replace internal designs freely within the assignment, and let raw evidence overturn both architecture and tests. The limits are part of the same workflow: the lead freezes the acceptance tests before the worker implements; `step check` runs that tripwire; `step complete` requires passing evidence for the exact unchanged tree. A persuasive explanation never turns a failed check green.

For distinct failure modes, the lead can register named falsifiers alongside the ordinary acceptance command. OMC preserves their original files and records each command, result, output hash and duration. Existing adversarial tests and verification configuration are protected. The Fable and Astra tool hooks reject recognizable gate tampering immediately and record refusals in the same journal's `cage.jsonl`. These hooks belong to the managed OMC session; worker admission does not rewrite your personal hook definitions or stored hook trust. There is no separate Redline installer, daily override switch or second completion flag to remember.

The machine still cannot judge whether a test captures your actual intent or detect every test-aware implementation. Review the diff and any cage refusals before integration. A contradictory fixed test uses OMC's existing audited amendment and remaining attempt budget. See the [contract and command examples](workflow/STEP_PROTOCOL.md), [integration review](REDLINE-INTEGRATION-2026-09-20.md), and [full restart handoff with recommended technical next steps](HANDOFF-2026-09-20-NATIVE-REDLINE.md#restart-here-in-a-few-days). Existing sessions keep their frozen runtime; new behavior takes effect only after the tested release is activated and a new session starts.

Independent review uses a read-only `kind=review` step and preserves the exact structured verdict. Verification records the intended owner checkout and branch before approval, so integration advances that branch rather than a detached baseline. See the [September 21 repair and activation status](HANDOFF-2026-09-21-VERIFICATION-INTEGRATION.md) and [review/delivery protocol](workflow/STEP_PROTOCOL.md#independent-review-is-a-read-only-step).

For sensitive-data work, OMC's lead and worker instructions now put redaction **before serialization** in the first acceptance design. Tests must reach the case they claim to cover and catch the prior defect or a targeted mutant. Review records track exact commits, concrete findings and cost; even a test-only follow-up needs review of its new commit. These are [planning and review requirements](workflow/STEP_PROTOCOL.md#privacy-boundaries-and-test-validity), not an automatic redactor or an extra gate. They take effect with the next activated runtime and new session on each host.

Fable can run multiple independent Astra teams concurrently. A held or failed team keeps its recovery evidence while unrelated teams continue; you do not need to discard a worker's dirty worktree to free a slot. Each team keeps its own claims and mailbox, and overlapping work still waits. See [concurrent teams](workflow/STEP_PROTOCOL.md#concurrent-independent-teams) and the [repair and rollout handoff](HANDOFF-2026-09-21-CONCURRENT-TEAMS.md). The release is active on both Mac and DigitalOcean as of September 21; start a new `omc` session normally.

For new work, dispatch authorizes execution: a worker starts after its first claim without a mandatory orientation approval. Material contradictions still come back to Fable. New contracts have no automatic two-attempt cutoff; a requested budget is explicit and retained. Existing contracts keep their original limits. A bad pinned acceptance check can now be corrected after implementation through an independent review of an acceptance-only commit, keeping the original patch, test and failure history. There is no need to throw away a team or rebuild a ledger. See [execution authority and budgets](workflow/STEP_PROTOCOL.md#execution-authority-and-budgets) and the [active Mac/DigitalOcean release handoff](HANDOFF-2026-09-21-EXECUTION-MANDATE.md).

OMC also checks for loss of direction while agents remain busy. Repeated worker reports, unchanged failed checks and repeated lead instructions produce a notice with the objective and recent evidence. Fable reviews its own direction as well as the worker's. Useful deep experiments can continue; the notice does not pause a worker, consume an attempt or add another completion gate. This compares recorded repetition and cannot judge every semantic rabbit hole. See [direction supervision](workflow/STEP_PROTOCOL.md#direction-supervision-without-another-completion-gate) and the [both-host activation handoff](HANDOFF-2026-09-21-DIRECTION-SUPERVISION.md).

## Everyday use

Open a terminal in the project you want to work on and run `omc`. You don't need to work from the OMC source folder. On DigitalOcean, first connect with `ssh digitalocean`, then enter your project directory.

```sh
omc                        # start or reattach to supervised work
omc "fix the parser"       # start with a task
omc --model 'claude-opus-5-5[1m]' "fix the parser" # choose another Claude lead for this new session
omc --worker-model sol "fix the parser" # choose 6.1 Sol workers; Astra remains the default
omc --model 'claude-opus-5-5[1m]' --worker-model sol "fix the parser"
omc --worker-model sol --review-model astra "fix the parser" # different builder and reviewer
omc --worker-policy deep-first "redesign the parser" # xhigh implementation
omc --check                # verify installed runtime without calling models
omc --worker-model sol --check # also inspect Sol availability in the pinned client catalog
omc --status               # inspect project readiness
omc team shutdown TEAM     # stop through the supervised recovery gate
omc step status --input '{}'  # inspect the durable recovery ledger
omc --legacy               # explicitly use the older unsupervised fallback
```

Fable is the installed default for fresh settings. The Claude lead follows your saved selection; installs preserve that choice. To select Fable or Opus for just one new session, use `omc --model 'claude-fable-5-1[1m]'` or `omc --model 'claude-opus-5-5[1m]'`. Astra remains the default Codex worker. `omc --worker-model sol` selects GPT-6.1 Sol for workers in a new session; `astra` and the full model IDs also work. `--review-model astra|sol` independently selects critic, code-reviewer and security-reviewer roles; omit it to use the builder model for review too. Launch review teams with an explicit review role. Lead, worker, review and effort options can be combined in any order. These choices do not edit saved settings or the runtime lock. Reattach with no selection options to keep the existing session.

Sol selection uses OMC's native role overrides: team state and actual worker argv agree on the model. The same worker profile, reasoning effort, workspace sandbox, default service tier and ChatGPT authentication apply to both models. The wrapper accepts only Astra and 6.1 Sol and refuses conflicting model flags and safety overrides. Sol admission checks the exact managed client's account catalog before starting a new lead and again before starting a worker. A missing model fails without selecting a fallback or API authentication. `omc --worker-model sol --check` inspects this catalog without creating a model thread or making an inference request. It does not establish remaining credits or prove a live model response. The Mac worker bundle is pinned to Codex 0.159.2, which lists Sol; older droplet clients may require an update before Sol is available.

`omc-pair` is a legacy alias that execs `omc`; use `omc`. Reasoning effort is separate from supervision: the lead uses high, supervised implementation defaults to high (`omc-routine`), `--worker-policy deep-first` selects xhigh (`omc-deep`), and independent review uses xhigh (`omc-review`). High and xhigh implementation require no exception reason. Every worker uses the default service tier with Fast mode disabled. `--worker-policy medium-first` remains an opt-in experiment; the first matched trial was inconclusive. See [the Three Pillars audit and recommended workflow](OMC-CONFIGURATION-RECOMMENDATIONS.md).

If Claude is signed out, both `omc` and `omc-check` report it directly: run `claude auth login` in that terminal, then retry `omc`. An existing login in a different `CLAUDE_CONFIG_DIR` does not establish authentication for the current shell. Authentication failures do not change the runtime lock.

### Subscription billing controls

New supervised leads pin `forceLoginMethod=claudeai`. Managed workers inspect their login before every launch, refuse API-key or missing authentication, and pin `forced_login_method=chatgpt` and the built-in OpenAI provider. Launchers remove OpenAI and Anthropic API credentials and provider overrides from their child environments, including credentials retained by tmux. Workers reject redefinitions of the built-in provider and override personal/project shell settings so they cannot inject API credentials into tool shells. Parent shells and independent SDK applications retain their credentials. `omc-check` exercises the wrapper with inert API keys and verifies that neither reaches the child.

New OMC leads also use an empty strict MCP configuration: inherited MCP bootstrap commands can source secret files after environment scrubbing. Native OMC commands and built-in subscription tools remain available. The Cage rejects recognizable direct OpenAI HTTP/SDK calls in Bash and executed Python/JavaScript/shell scripts, including application API probes; inspecting or editing API application source remains available. Direct Codex child launches are refused so inference must pass through the managed team wrapper. Night strips OpenAI credentials as well as Anthropic credentials, pins Claude.ai login and uses the same tool-call guard. These checks cover the observed bypasses; they are not a network sandbox.

These controls prevent accidental credential inheritance and managed-worker API authentication. They do **not** isolate files, secret stores, shell startup scripts, arbitrary child programs, or an existing session. A root process can still recover keys from disk or other processes. Complete credential isolation requires a separate unprivileged account or sandbox that cannot access billable keys; intentional API applications must run outside that boundary. Subscription overage/usage credits are separate account settings and must also be disabled if the requirement is no extra spending. Past charges require provider billing records; CLI login status is not a billing audit.

Ordinary Claude Code and Codex sessions do not automatically enter OMC. Existing dirty files and security settings must be preserved.

## What updates and shutdown mean for you

- Compatible Codex updates no longer trigger the version-lock freeze during continuation or shutdown. You don't need to repair the lock every day.
- Interactive Codex resolves the current app CLI when launched, including the nested `codex-cli/bin/codex` layout. Moving, updating or removing that app does not change OMC's pinned worker path or require rewriting its wrapper. Managed worker integrity checks remain in place.
- New sessions still check compatibility and runtime integrity. A genuinely incompatible update can prevent a new launch, with a diagnostic explaining why.
- Installations reuse matching runtimes and archive unused copies automatically.
- Shutdown can preserve unfinished or uncommitted work. A preservation message does not necessarily mean workers are still running; check the reported shutdown reason before treating it as a frozen session.
- The lead should shut down a completed Astra team promptly. The session monitor now finds teams in linked baseline worktrees and retires a team after every native task and bound step is complete. Native shutdown preserves dirty worker worktrees for review; failed or uncertain teams require deliberate recovery.

Recovery commands (`omc team ...` and `omc step ...`) continue through the saved supervised runtime. See [the runtime policy](RUNTIME.md) for the technical details.

## Where your files live

| Purpose | Mac | DigitalOcean |
|---|---|---|
| Canonical OMC source | `/Users/thomasamosson/jan25/omc` | `/root/jan25/omc` |
| Installed runtimes, backups, archives | `/Users/thomasamosson/.local/share/omc-runtime-kit` | `/root/.local/share/omc-runtime-kit` |
| Session records and compatibility state | `/Users/thomasamosson/.local/share/omc-pair` | `/root/.local/share/omc-pair` |
| Command launchers | `/Users/thomasamosson/.local/bin/` | `/root/.local/bin/` |

If a worker says the repository is untrusted, the lead cannot order it past that check. For new isolated work, use a **Git worktree of your trusted checkout**; OMC verifies the link and uses that repository's trust without editing Codex settings. A separate clone needs its own Codex trust review, even under a trusted parent. Reuse existing baselines when continuing a session. The lead runs `step preflight` before launching, and binding checks the actual worker directory too.

If the lead wrote a contradictory acceptance test and the worker catches it before implementation, `step amend-contract` provides an audited correction and the normal remaining attempt. It preserves the failed trial and old test hashes. See [the exact recovery procedure](workflow/STEP_PROTOCOL.md#correcting-a-contradictory-acceptance-test). Old incidents missing required evidence still need review; this does not rewrite their history.

Inside the managed runtime directory, `active.json` identifies the active and previous releases; `archive/index.json` lists archived copies. You normally use `omc` rather than opening or choosing one of those runtime folders yourself.

Small integration files remain under each host's `.claude/`, `.codex/`, and `.config/claude-omc/` directories in its home folder. Those files connect the tools to OMC; they aren't competing source checkouts.

Project-specific worker state, worktrees, and recovery journals live under that project's `.omc/` directory. Older paths referenced by recovery records remain deliberately preserved. Don't manually delete them just because they look old; the retention policy checks their references before archiving them.

The GitHub source is [Skidudeaa/omc-runtime-kit](https://github.com/Skidudeaa/omc-runtime-kit). When OMC's runtime source or protocol changes, update the source and run the installer/build on each host, with supervised sessions stopped. Each host keeps its own credentials, paths, and built runtime. Ordinary compatible Codex updates don't require daily lock repairs or OMC rebuilds. Python launchers preserve a capability-checked provider path (such as `/opt/homebrew/bin/python3`) instead of a disposable Homebrew Cellar version. Installations started inside a project virtual environment prefer its capable base interpreter, so shared OMC launchers do not depend on that project venv. The Mac process helper separately requires an interpreter with `psutil`; updating the general Python must not silently replace that dependency. README-only edits don't require rebuilding the runtime.

See [storage layout and retention](STORAGE.md) for the full map and archive inspection/restore commands.

## Running alongside Claude Code

Standalone Claude Code and Codex sessions can run in the same repository as OMC. The launch gate checks OMC-owned sessions, workers, and unresolved startup state. It does not treat every agent in the checkout as an OMC owner. Re-running `omc` reattaches to that project's existing OMC session.

## Spending controls

`omc --budget` reports raw worker traffic, cached input, model responses, and remaining team/worker launches. Raw traffic includes cached input and guardian responses; it does not measure the account's weighted weekly allowance. Token totals are **advisory**. The historical 5M session and 20M host thresholds appear in `advisory_reasons`, but never stop work or prevent a new project from launching. `token_policy` reports `advisory-v2`; `hard_limit_reached` remains false and `stop_reasons` remains empty for raw traffic.

The lead manages continuation within the user's objective. Sessions begin with an allowance of 3 teams and 4 worker process starts. Before exhausting that allowance, the lead inspects artifacts and remaining work, then records:

```sh
omc budget decide --evidence "Review found a reproducible defect" \
  --next-action "Fix the defect and obtain independent re-review"
```

Each decision permits up to 2 more teams and 2 more worker starts beyond the counts already consumed. Repeating a decision without launching work does not accumulate capacity. These default allowances require no owner approval. Each additional million session raw tokens produces an advisory `lead_review_due` notice for the next meaningful decision; it never pauses tools or blocks dispatch. The compatibility field `lead_review_required` remains false. Worker fanout remains at most 2 per team, with at most 3 startup attempts per team; repeated startup failures need diagnosis. Independent review and integration requirements are unchanged.

Ask the user only about an explicit limit or a scope change. Record an explicit user ceiling from an owner terminal outside OMC:

```sh
omc budget limit --session omc-pair-EXACT-SESSION \
  --teams 4 --worker-launches 5 --reason "User capped this objective"
```

These are absolute ceilings, enforced even after a lead decision. Omitted dimensions keep their existing policy. `omc budget extend` raises owner-set ceilings with the same flags and requires owner authorization. Legacy owner extensions retain their original absolute-ceiling meaning; this update does not silently discard previous user limits. Raw-token flags on `extend` adjust advisory thresholds only.

Status reports `dispatch_policy: lead-managed`, `continuation_required`, `explicit_dispatch_limits`, and `dispatch_stop_reasons`. Exhausted dispatch capacity prevents new starts; it does not stop an already running worker. Decisions and limit changes retain all usage, launches and review history. Never reset counters, strip managed environment variables, or replace a session to evade a user limit.

The scanner deduplicates response IDs, handles local-date log folders, and counts host traffic by response timestamp. Status is read-only. The monitor sends one review notice per unchanged hold, retains deduplication across restarts, and avoids completed, idle, or blocked workers. Token totals never generate a stop notice under the advisory policy.

Existing sessions retain their frozen runtime until deployment and restart. Old cached hard stops are ignored by the advisory runtime. Activation still requires the shared runtime maintenance check; changing source alone does not unblock sessions running older code.

## Source layout

- `kit.py`, `runtime/`, `config/`, `vendor/`: shared runtime, installation and reversible activation.
- `workflow/`: supervised launcher, durable attempt/acceptance protocol, supervisor and evaluations.
- `tests/`: shared runtime tests; workflow tests are alongside its source.
- [Workflow details](workflow/README.md), [live evaluation](workflow/LIVE_EVALUATION.md), [runtime details](RUNTIME.md), [migration record](MIGRATION.md), [cross-platform validation](PORTABILITY.md).
- [Managed storage and retention](STORAGE.md), [September 20 repair verification](VERIFICATION-2026-09-20.md).

## Maintenance

```sh
cd ~/jan25/omc
PATH="$HOME/.local/bin:$PATH" python3 kit.py verify
PATH="$HOME/.local/bin:$PATH" python3 -m unittest discover -s tests -q
PATH="$HOME/.local/bin:$PATH" python3 -m unittest discover -s workflow -q
PATH="$HOME/.local/bin:$PATH" python3 kit.py install --project "$PWD"
PATH="$HOME/.local/bin:$PATH" python3 workflow/build_candidate.py
```

On macOS, `python3 runtime/shell_routing.py --install` installs backed-up, marked routing blocks in `.zshenv` and `.zprofile`. This makes IDE command shells and login shells resolve the same managed `omc` and `codex` wrappers, while preserving the worker process-inspection helper. The supervised launcher also repairs its inherited PATH when invoked directly. On Linux, the same installer adds backed-up `.bashrc` functions for `omc` and `omc-check` (`omc-pair` calls `omc`) that remove `ANTHROPIC_API_KEY` only from those commands, preserving it for SDKs. Reload with `source ~/.bashrc`. The supervised lead also removes that key inside tmux so server environment inheritance cannot restore it. Direct `command omc-check` remains a strict raw-environment diagnostic; other provider overrides and settings-based credentials still fail validation.

Each candidate carries a frozen copy of the kit source in `kit/`, and `~/.local/bin/omc` runs that copy, so edits, commits or pulls in this checkout never change a running installation; they go live only through `kit.py install` and `workflow/build_candidate.py`. Installs keep the Python the installed launcher already runs (`kit.py install --python PATH` switches it). Keep the Mac and droplet on the same reviewed source; build and install separately on each host so credentials, paths, and platform pins remain local. `--stage-only` builds without activation; `python3 workflow/build_candidate.py --activate-staged` followed by the manifest path printed by the build verifies and activates that build after checking live sessions and unresolved startup evidence. The stage retains the previous candidate manifest for rollback. New-session creation and both installers share a stable maintenance lock, so installation cannot slip between a launch check and process creation.

Recovery commands (`omc team ...` and `omc step ...`) use the frozen supervised runtime. They verify its own file hashes without requiring the working source or separately installed legacy plugin to match; a software update must not strand cleanup. `omc --legacy ...` is the explicit legacy route.

Install activates the shared runtime and both command names transactionally. Rebuild the candidate only when its source/protocol changes and no supervised session is active. Runtime caches, pinned binaries, rollback transactions and old evaluation evidence retain their existing private paths under `~/.local/share/`; those are installation data, not additional source checkouts.

See [HANDOFF.md](HANDOFF.md) for the active transaction and proof limits. No new superiority claim follows from making supervised work the default.
