# Three Pillars configuration and workflow

See [the audit and recommendations](OMC-CONFIGURATION-RECOMMENDATIONS.md) for findings, recommended model combinations, commands, primary sources and the next structural limitation.

## Changes

- Supervised implementation defaults to high. `--worker-policy deep-first` uses the new `omc-deep/xhigh` profile; medium-first remains explicit. High and xhigh initial assignments need no exception reason. Reasoning failures can escalate to xhigh while retaining claims, attempts and recovery history.
- `--review-model astra|sol` selects critic/code-reviewer/security-reviewer independently of the builder. Without it, review follows the builder. Both remain subscription-authenticated Codex; Fable/Opus remain Claude leads.
- Raw token totals produce advisory `lead_review_due`, never tool or dispatch holds. Explicit owner dispatch ceilings and native ownership still apply. `lead_review_required` is retained as false for compatibility. `advisory-v2` invalidates old cached token policy.
- Coordinator reduced from 3,226 to 903 words; global OMC instructions from 1,367 to 443. Relevant lifecycle details remain in STEP_PROTOCOL. Removed an exact-wording test that required the previous prompt prose; lifecycle, lease, correlation and integration behavior tests remain.
- Charter emphasizes original evidence, observable outcomes, independent diagnosis, architectural alternatives when useful and experiments that discriminate between explanations.

## Verification

Mac: 249 workflow tests (5 skipped), 114 kit tests (1 skipped), TypeScript build and 362 native tests passed. DigitalOcean: 248 workflow tests, 55 focused kit tests, TypeScript build and 362 native tests passed.

Both hosts' native configuration loader, routing snapshot, task assignment and worker argv functions resolved all 14 Codex roles correctly for both Sol-builder/Astra-reviewer and Astra-builder/Sol-reviewer combinations. These probes created no worker or model thread.

Installed Mac `omc --model 'claude-fable-5-1[1m]' --worker-model sol --review-model astra --worker-policy deep-first --check` passed, including subscription authentication, pinned client model catalog and profile checks. The active candidate matches current source. No inference benchmark or coding comparison was launched. These checks establish configuration behavior, not improved coding performance or a billing audit.

## Deployment

Mac active candidate:

`/Users/thomasamosson/.local/share/omc-runtime-kit/runtimes/20260929-222842-52292555/candidate.json`

Mac shared profile installation transaction:

`/Users/thomasamosson/.local/share/omc-runtime-kit/transactions/16cf010cac754c1d9460ab0f30d2f1c6`

DigitalOcean active, source-verified candidate (latest activation September 30, 2026):

`/root/.local/share/omc-runtime-kit/runtimes/20260930-001735-c4c5e4c4/candidate.json`

The September 29 activation was held by the live somaNotes session. On September 30 the user requested installation; fresh maintenance inspection returned no blockers. Shared profiles were installed through transaction `/root/.local/share/omc-runtime-kit/transactions/4a97f5a416ff481f93d055c7fc0fdeb7`, then the originally staged September 29 candidate was activated. No session needed interruption. The existing dirty source checkout was preserved.

Both initial installed CLI checks passed: ordinary `omc --check` resolved the saved Opus lead, Astra builder/reviewer and high implementation effort; the explicit Fable/Sol-builder/Astra-reviewer/deep-first check resolved xhigh. Subscription authentication and managed model/profile checks passed. These were configuration/catalog checks without model inference. Activation logs include `/tmp/omc-pillars-activation-install.log`; the earlier blocked-deployment statements in model-option and API-guard handoffs are historical.

Commands completed on the droplet:

```sh
cd /root/jan25/omc
python3 kit.py install --project /root/jan25/omc
python3 workflow/build_candidate.py --activate-staged /root/.local/share/omc-runtime-kit/runtimes/20260929-223015-7769e804/candidate.json
omc --model 'claude-fable-5-1[1m]' --worker-model sol --review-model astra --worker-policy deep-first --check
```

If source, binary or baseline drift is reported, resolve that exact discrepancy and rebuild; do not override the maintenance or integrity checks. Earlier runtime/model-option handoffs point to superseded candidates.

Logs on each host are `/tmp/omc-pillars-{workflow-tests,kit-tests,build}.log` and `/tmp/omc-pillars-routing-proof.jsonl`; final Mac workflow rerun is `/tmp/omc-pillars-workflow-tests-final.log`. Mac installation and active configuration logs are `/tmp/omc-pillars-{install,check}.log`.

## September 30 documentation and host parity check

The [human README](README.md), [operations reference](OPERATIONS.md) and [next-adaptations handoff](HANDOFF-NEXT-ADAPTATIONS.md) are current on both hosts. Shared guide hashes and local links were checked on both. The preferred command was checked through each installed launcher: Fable lead, Astra high implementation, Sol xhigh review. Saved default leads remain host-specific (Fable on Mac; Opus on DigitalOcean at this check).

Source comparison found the droplet missing the existing `a4a3d34` registered-worker liveness fix in `workflow/launcher.py` and `runtime/release_manager.py`, plus its regression test. Applied that exact existing patch after checking it against the dirty checkout. This keeps an owned worker visible after it changes projects or loses its pane. The droplet's 46 launcher tests, 24 release-manager tests, TypeScript build and 362 native tests passed.

Installed the aligned droplet runtime through transaction `/root/.local/share/omc-runtime-kit/transactions/8a1ec529fc044e8b98f701fb7f24856e`, rebuilt and activated the current candidate listed above, then passed the preferred-combination check. Its active source manifest exactly matches the Mac's runtime source identity. Mac's existing active candidate also still matches that source. No active OMC work was interrupted and no model inference was launched. Earlier activation commands above describe the initial September 30 deployment; the candidate listed in the current deployment section is authoritative.

Additional droplet logs: `/tmp/omc-readme-{launcher-tests,release-tests,install,build,check}.log`. Documentation changes do not themselves require rebuilding the runtime; the droplet rebuild was for the recovered liveness fix.
