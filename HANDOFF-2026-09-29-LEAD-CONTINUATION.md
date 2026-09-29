# Lead-managed OMC continuation — 2026-09-29

## User decision

“Yes—lead manages continuation; ask me only about explicit limits or scope changes.” This replaces default lifetime stops, preserving fanout, explicit user budgets and independent review.

## Implemented

- Initial allowance remains 3 teams / 4 worker process starts. `omc budget decide --evidence TEXT --next-action TEXT` permits another 2 teams and 2 starts relative to consumed counts, while preserving all history. Repeated decisions without consumption do not accumulate capacity.
- Workers cannot issue lead decisions. Fanout remains 2 workers/team and startup retries remain 3 attempts/team.
- `omc budget limit --session NAME --teams N --worker-launches N --reason TEXT` records explicit user ceilings from outside OMC. Lead continuation cannot override them; owner `extend` may raise them.
- Legacy owner extensions retain their documented absolute-ceiling meaning. No existing session ledgers were changed. Raw tokens remain advisory; million-token lead reviews and independent code review/integration remain unchanged.
- Updated coordinator, charter, CLI help and README.

## Verification

- Mac workflow suite: 237 tests, 5 skipped; budget suite: 20 passed; launcher suite: 43 passed.
- Droplet scoped budget/launcher suites: 20 + 42 passed (pre-existing source differences retained).
- Both immutable candidate builds: typecheck and 362 native runtime tests in 16 files passed.
- `kit.py verify`: 97 files verified on each host. `git diff --check` clean.
- No model workers launched for this validation; no API inference probes.

## Deployment boundary

Source changes applied on both hosts. NOT ACTIVE. No running session was terminated, no frozen candidate was overwritten, and no existing budget was reset or extended.

Mac staged manifest:
`/Users/thomasamosson/.local/share/omc-runtime-kit/runtimes/20260929-011240-6fa559da/candidate.json`

Droplet staged manifest:
`/root/.local/share/omc-runtime-kit/runtimes/20260929-011307-3248c672/candidate.json`

Activation was attempted through the supported installer. Mac refuses live OMC panes/processes in four sessions plus `work-id-review-mac-ui-popover/worker-1` startup. Droplet has two active OMC sessions. Reinspect at deployment; these are snapshots, not permission to kill work.

After active OMC work is checkpointed and safely finished, run on Mac:

```sh
cd /Users/thomasamosson/jan25/omc
python3 workflow/build_candidate.py --activate-staged /Users/thomasamosson/.local/share/omc-runtime-kit/runtimes/20260929-011240-6fa559da/candidate.json
omc --check
```

On droplet:

```sh
cd /root/jan25/omc
python3 workflow/build_candidate.py --activate-staged /root/.local/share/omc-runtime-kit/runtimes/20260929-011307-3248c672/candidate.json
omc --check
```

Do not bypass the maintenance gate or force-clean starting workers. The source identity is pinned; later source edits require a fresh candidate. New sessions after activation use the new policy; old sessions remain pinned until restarted. Actual user ceilings remain binding.

Build and activation logs on each host: `/tmp/omc-lead-continuation-{build,activation}.log`.
Mac workflow test log: `/tmp/omc-lead-continuation-tests.log`.
Droplet pre-change dirty diff backup: `/tmp/omc-before-lead-continuation.patch`; scoped transfer patch: `/tmp/omc-lead-continuation.patch`. Existing unrelated droplet changes were preserved; no remote commit or reset.

## Other project evidence

The pasted spine handoff was already superseded: remote `/root/jan25` master contained `d14abb946`, and its journal recorded an owner-authorized merge. This task did not modify that project, restart feb8, touch the ZIP or send messages to its agents. Its production/UI verification remains that project's work.
