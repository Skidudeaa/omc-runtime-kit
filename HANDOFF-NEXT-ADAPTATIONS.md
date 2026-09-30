# Next adaptations for OMC

Handoff written September 30, 2026. This is the proposed next work, not a claim that these adaptations already exist or an instruction to launch agents merely by reading this file.

## The direction I would carry forward

OMC should help strong coding models do work that an ordinary coding session struggles to complete. Its value should come from ambitious scope, complementary reasoning, access to original evidence and reliable delivery. Coordination has to earn the attention it consumes.

The user's three pillars are the governing design intent:

1. Raw facts and hard constraints come first. Replace a theory, architecture or test when reality defeats it.
2. Cut a pursuit when it no longer produces useful evidence or advances the outcome. Productive deep work may take time.
3. Make each implementation choice serve the overall result. Give workers enough scope to replace a bad mechanism.

Do not translate “push harder” into more mandatory paperwork, more review rounds, a fixed number of hypotheses, an automatic model tournament, or maximal effort on every command. Judge the result and the evidence that changed the approach.

## What is already true

The implementation changes are committed in `6c7cfdf`; the droplet activation record is `8eaa8f9`. The [deployment handoff](HANDOFF-2026-09-29-THREE-PILLARS.md) has exact runtime paths, transactions and validation limits. Both hosts are activated. A September 30 source comparison also recovered the existing registered-worker liveness fix (`a4a3d34`) on the droplet; after rebuilding, its active source manifest exactly matches the Mac runtime source. The deployment handoff records that follow-up and its tests.

- Implementation defaults to high; `deep-first` makes xhigh available without an exception ceremony. The user explicitly chose **Astra high for everyday implementation**.
- Builder and reviewer models are independently selectable. The user's chosen command is **Fable lead → Astra high implementation → Sol xhigh review**. Plain `omc` still follows the host's saved lead; it does not save that preferred combination. DigitalOcean's saved lead was Opus at the latest deployment check.
- Raw token notices never hold tools or dispatch. Default launch allowances can be continued by the lead; explicit owner ceilings still apply.
- Initial execution is autonomous. Jev/TypeSafe observations have no pause, approval, acknowledgement or completion authority.
- Coordinator prose is substantially shorter; detailed lifecycle instructions are in the step protocol.
- OpenAI workers use ChatGPT authentication; the Claude lead uses its Claude subscription. Direct API inference is guarded, with no subscription-to-API fallback. This is not complete credential/network isolation or proof of past billing.

Configuration checks, routing probes and automated tests passed. No controlled study has established a better coding success rate, more creativity, or lower subscription consumption from these settings.

## First adaptation: experiments as a real kind of work

This is the largest remaining structural opportunity. Today `workflow/pair_runtime.py` registers only implementation and review. Implementation needs a predeclared mechanical acceptance command and supports repository-only reversible effects. That is awkward for an assignment whose purpose is to discover which explanation or design is right.

Give the lead a supported way to ask: “Find out whether this mechanism is the cause, and return evidence that changes the next decision.” The worker should not have to invent a passing assertion before it knows what the experiment will reveal.

A first complete slice should support **one bounded, repository-only experiment**, using the existing journal, native ownership, recovery and checkpoint machinery. A proposed `kind=experiment` would record:

- The question, desired decision and relevant original evidence locations.
- The allowed files/resources and any user-imposed bounds.
- The observation or artifact that will end this particular experiment.
- The result, raw evidence references, uncertainty and what it rules in or out.

A supported hypothesis, a refuted hypothesis and an inconclusive measurement can each be useful outcomes. A command that never ran must be reported as not executed, with its actual obstruction. Neither a negative result nor an inconclusive result is automatically a reasoning failure or a reason to raise effort.

Keep completion of an experiment distinct from acceptance of production code. Validate that the recorded evidence belongs to the actual attempt and respects the declared scope; do not pretend an evidence-file hash establishes the truth of the scientific conclusion. An experiment may produce a prototype, but that prototype reaches the owner's branch only through the existing implementation and exact-commit delivery process.

Start with an actual reproducible repository question. The proof should show a native worker claiming it, producing evidence, completing a refuted or inconclusive result without a fake green assertion, and the lead using that result to choose the next implementation. Exercise interrupted-work recovery and rejection of missing evidence or out-of-scope effects. Existing implementation/review behavior must remain valid.

Do not include arbitrary external-service writes, paid API probes or hardware control in this first slice. Those need a defined effect boundary of their own; broadening them silently would make the result impossible to interpret or recover.

## Second adaptation: independent thought that survives delegation

The prompt now asks for independent initial diagnosis. Determine whether the actual task handoff still gives every worker the lead's preferred explanation before it inspects the facts.

For consequential uncertainty, let a second worker receive the objective, constraints and raw observations without the lead's proposed diagnosis. Its useful output is an alternative explanation or a discriminating experiment, not a ritual essay. Share the explanations after that initial independent work. Resolve conflicts with observed behavior; do not add consensus voting or require a debate on simple repairs.

Give final reviewers the exact change, intended behavior and evidence. Avoid seeding the review with the author's confidence or an instruction to validate a preferred solution. Findings should name a material consequence and a way to verify it. Check that a review can reject an eloquent but defeated design and can approve a substantial redesign that satisfies the outcome.

Keep Fable as the preferred lead and Opus as a deliberate alternative. The current worker pool remains Codex/Astra/Sol. Claude specialist workers are a separate possible design change, not an already enabled feature or an automatic fallback. First test whether independent contexts and better assignments solve the observed problem.

## Third adaptation: make the chosen setup easy to start

The user had to ask whether a multiline command was a Bash script and then correct implementation effort. That is concrete usability evidence.

A small named preset could make the preferred Fable/Astra-high/Sol-review combination easy to select and inspect. If implemented, show the resolved lead, builder, reviewer, effort and subscription route before work begins. Define override precedence clearly, preserve existing saved settings, and keep reattachment on the running session's original choices. Do not silently rotate models or reinterpret an old session under new defaults.

Validate the launcher resolution without inference, then verify the actual launched role/argv on an explicitly authorized task. The [README](README.md) currently supplies the explicit command; presets have not been implemented.

## Fourth adaptation: supervision that follows events

Investigate where lead attention goes during real tasks: unanswered questions, lost delivery, lease expiry, repeated polling or premature cleanup. Native claims currently expire after 15 minutes; heartbeat/checkpoint writes do not renew them. A productive long task should not fail because ownership maintenance was mistaken for progress reporting.

Use the existing durable events and claims to design any improvement. A sound renewal mechanism must authenticate the current owner and generation, stop renewing dead/replaced work, and preserve recoverability. A timer or silence alone is not evidence that reasoning has stalled. Do not add a second claim system, another always-on judge or a required “still working” narrative.

An older handoff also records OMC-owned state making worktrees appear dirty. Reproduce that on the current runtime before changing cleanup. Distinguish generated state from real user/worker changes, and preserve recoverable evidence. Do not remove retained worktrees just to make a storage counter look better.

## How to know these changes helped

Collect evidence from useful, user-authorized tasks. A separate benchmark campaign remains opt-in. Measure delivered behavior, material defects, wall time including orchestration, abandoned approaches and recovery burden. Include coordination and review in any cost account. Raw cached token totals do not measure remaining subscription allowance.

For a deliberate comparison, use equivalent tasks and acceptance, independent contexts and review that is not told which configuration is favored. Report actual sample size and failures. Keep the change that improves the result; discard machinery that merely generates more activity.

## Where the next implementer should begin

Read the current files, rather than applying a historical handoff as a patch:

| Area | Start here |
| --- | --- |
| Execution intent | [charter](workflow/OPERATING_CHARTER.md), [coordinator](workflow/coordinator.txt) |
| Registration, attempts and completion | [pair_runtime.py](workflow/pair_runtime.py), [step protocol](workflow/STEP_PROTOCOL.md) |
| Model and effort selection | [launcher.py](workflow/launcher.py), [worker_profiles.py](runtime/worker_profiles.py) |
| Direction and lifecycle observations | [throttle.py](workflow/throttle.py), [TypeSafe configuration](workflow/TYPESAFE.md) |
| Relevant behavioral checks | [step runtime tests](workflow/test_step_runtime.py), [execution mandate tests](workflow/test_execution_mandate.py), [launcher tests](workflow/test_launcher.py) |
| Building and activation | [operations](OPERATIONS.md), [build_candidate.py](workflow/build_candidate.py), [release_manager.py](runtime/release_manager.py) |

Start by reproducing the experiment mismatch on a real repository question, then implement the smallest complete lifecycle that resolves it. Preserve native ownership, subscription-only inference, meaningful delivery checks and the user's unrelated work. These are load-bearing boundaries; extra reporting ceremony is not.

Changes to runtime source require host-specific installation/build/activation and fresh checks on both Mac and DigitalOcean. The droplet source checkout contains preserved historical changes: do not reset it or apply an indiscriminate pull. Compare the intended files and transfer only the reviewed changes. Finish/checkpoint active OMC work before activation; do not bypass maintenance guards. Documentation-only edits need no runtime rebuild.

No PR workflow is required. Commit and push the reviewed changes directly as requested, and leave exact deployment state and remaining proof in the handoff.
