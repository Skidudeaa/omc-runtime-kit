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

DigitalOcean active, source-verified candidate (activated September 30, 2026):

`/root/.local/share/omc-runtime-kit/runtimes/20260929-223015-7769e804/candidate.json`

The September 29 activation was held by the live somaNotes session. On September 30 the user requested installation; fresh maintenance inspection returned no blockers. Shared profiles were installed through transaction `/root/.local/share/omc-runtime-kit/transactions/4a97f5a416ff481f93d055c7fc0fdeb7`, then the staged candidate above was activated. No session needed interruption. The existing dirty source checkout was preserved.

Both installed CLI checks passed: ordinary `omc --check` resolved the saved Opus lead, Astra builder/reviewer and high implementation effort; the explicit Fable/Sol-builder/Astra-reviewer/deep-first check resolved xhigh. Subscription authentication and managed model/profile checks passed. These were configuration/catalog checks without model inference. Activation logs include `/tmp/omc-pillars-activation-install.log`; the earlier blocked-deployment statements in model-option and API-guard handoffs are historical.

Commands completed on the droplet:

```sh
cd /root/jan25/omc
python3 kit.py install --project /root/jan25/omc
python3 workflow/build_candidate.py --activate-staged /root/.local/share/omc-runtime-kit/runtimes/20260929-223015-7769e804/candidate.json
omc --model 'claude-fable-5-1[1m]' --worker-model sol --review-model astra --worker-policy deep-first --check
```

If source, binary or baseline drift is reported, resolve that exact discrepancy and rebuild; do not override the maintenance or integrity checks. Earlier runtime/model-option handoffs point to superseded candidates.

Logs on each host are `/tmp/omc-pillars-{workflow-tests,kit-tests,build}.log` and `/tmp/omc-pillars-routing-proof.jsonl`; final Mac workflow rerun is `/tmp/omc-pillars-workflow-tests-final.log`. Mac installation and active configuration logs are `/tmp/omc-pillars-{install,check}.log`.
