# Claude lead selection repair — September 22, 2026

## Status

Implementation commits: `2d20930` and `73a085a`, pushed to `main`.

**Mac: installed, active, and checked.** Saved selection remains `opus[1m]`; a real tool-free Claude request resolved to `claude-opus-5-5[1m]` and returned `OMC_MODEL_OK`. Claude Code is 2.1.280. `omc --check` exits 0 and reports `Claude lead: opus[1m]`.

**DigitalOcean: tested and staged, NOT activated.** The canonical checkout and active release remain at the prior release while two OMC sessions and workers are running. The updated source is in `/root/jan25/omc-verification-flow` and on GitHub. Nothing stopped those sessions, changed their model, or modified their project state.

An additional live provider probe found that the droplet's Claude Code 2.1.277 resolves `opus[1m]` to `claude-opus-5[1m]`. Asking for `claude-opus-5-5[1m]` returned:

```text
API Error: 400 Claude Code 2.1.277 does not support this model; version 2.1.280 or newer is required. Run 'claude update', or update the Claude desktop app, then try again.
```

Its Claude client must be updated during the pending maintenance window before using Opus 5.5. That is a real provider compatibility failure, separate from the repaired OMC selection veto. No client update has been applied on the droplet.

## Incident and repair

The user had exhausted Fable credits and deliberately selected Opus. Mac startup failed with:

```text
omc-pair: Shared runtime check failed:
Lead model differs from claude-fable-5-1[1m]
config.lead_model: locked='claude-fable-5-1[1m]', observed='opus[1m]'
```

Four sources of the unwanted Fable restriction were connected: the checker rejected any selected lead other than Fable; the launcher independently hardcoded Fable; the installer overwrote the saved Claude model; and the lead instructions required Fable. All are corrected. Installer lock generation also now resolves the preserved user/project/environment selection before preparing the exact installation candidate.

- The checker resolves the configured Claude model, reports preference changes as notices, and does not rewrite the lock during checks.
- The launcher passes that resolved model explicitly to Claude and records it in the session ownership record.
- Installations preserve an existing saved model; fresh settings still default to Fable.
- Lead and worker instructions refer to the selected Claude lead. Opus has the same lead responsibilities and authority.
- Astra models, worker profiles, isolation, authentication, provider routing and managed runtime integrity retain their existing checks. Model preference is not a worker-model exception.

No new lead-selection configuration file is required. For one new session:

```sh
ANTHROPIC_MODEL='claude-opus-5-5[1m]' omc
# Later, select Fable without reinstalling OMC:
ANTHROPIC_MODEL='claude-fable-5-1[1m]' omc
```

Or use the saved Claude model as usual and run `omc`. Reattachment preserves the existing session. These launch settings do not switch a running session. A configuration check does not establish model availability or remaining credits.

## Evidence and limits

Each host stores evidence under `~/.local/share/omc-runtime-kit/deployment-evidence/lead-model-selection-20260922/`.

- Mac `before-check.json` preserves the original failure.
- The regression fails against the original checker specifically because the Opus switch is rejected. The fixed checker allows it while still rejecting worker-model drift.
- Final shared suite: 98 tests on each host (Mac 1 platform skip, Linux 2).
- Workflow suite: 161 tests on each host (Mac 5 platform skips, Linux none).
- Each final build: 362 native tests, 16 suites, plus TypeScript compilation.
- The real tmux launcher test checks the saved lead model and generated `--model opus[1m]` command. It uses an inert agent.
- Mac installed checks pass with both saved Opus and a temporary Fable override; the lock hash stays unchanged across both checks.
- Mac live Opus request succeeds. Linux live Opus 5 request succeeds; explicit Opus 5.5 fails with the client minimum above. These are tool-free provider smoke tests, not a new multi-worker completion/recovery soak.
- `deployment-proof.json` verifies built files and source identity and records active/staged status and maintenance blockers.

The first Mac install refused its proposed lock because installer planning still used the Fable pin; the transaction restored prior installation bytes. `install.log` retains that failure. The corrected install passed (`install-final.log`), transaction `ea9ef332a09b4c3e9ab6a312b4c0eb88`.

The first Linux smoke omitted the normal root permission mode and was rejected before a provider call. The final smoke used OMC's existing `lead_permissions()` (`acceptEdits` under root); no runtime permission change was needed. Both records remain in the evidence directory.

## Runtime paths

Mac active:
`/Users/thomasamosson/.local/share/omc-runtime-kit/runtimes/20260922-131820-5c1b4843/candidate`

Linux staged, matching implementation `73a085a`:
`/root/.local/share/omc-runtime-kit/runtimes/20260922-131753-f16fedfd/candidate`

Staged manifest:
`/root/.local/share/omc-runtime-kit/runtimes/20260922-131753-f16fedfd/candidate.json`

## Finish the droplet rollout

The user has been asked whether its sessions are still working or ready for orderly shutdown. No answer had arrived when this handoff was written. Do not infer completion from inactivity or erase startup/recovery records to make maintenance pass.

1. Reinspect live sessions, workers and recovery owners. Let active work finish or use authorized, evidence-preserving lifecycle shutdown. Preserve all worker diffs and ledgers.
2. Once idle, update Claude Code with `claude update`; confirm version 2.1.280 or newer and repeat the explicit Opus 5.5 tool-free probe.
3. Fast-forward the canonical checkout to the reviewed source, then install and activate:

```sh
cd /root/jan25/omc
git fetch origin
git merge --ff-only origin/main
python3 kit.py install --project /root/jan25/omc
python3 workflow/build_candidate.py --activate-staged /root/.local/share/omc-runtime-kit/runtimes/20260922-131753-f16fedfd/candidate.json
omc --check
ANTHROPIC_MODEL='claude-opus-5-5[1m]' omc --check
```

If newer runtime source has landed, the staged-source identity check will refuse; build from that reviewed source instead. Do not alter a manifest to hide a mismatch. Document the eventual activation and provider probe. The droplet's current saved model is still Fable; use the environment selection above for a temporary Opus session.
