# OMC configuration and workflow: Three Pillars audit

Audited September 29, 2026 against local main at fd7750e, then revised in this change. This is an engineering judgment from the actual runtime and current primary documentation, not a comparative coding benchmark.

## Verdict

OMC's charter is faithful to the three pillars. The implementation had drifted toward managing agents more than enabling them. The main contradiction was not insufficiently aggressive wording; it was withholding effort, interrupting useful work and loading too much procedure into context. More exhortation would have made that worse.

| Pillar | Actual strength | Drift found | Change made |
| --- | --- | --- | --- |
| Raw grounding, disposable theories | Preserved source evidence, counterexamples, immutable original acceptance and a correction route | Lead prescriptions can anchor every worker; mechanically green checks can dominate the outcome | Require an observable outcome and relevant original evidence; encourage independent initial diagnosis and discriminating experiments |
| Tollbooth kill-switch | Autonomous first claims; optional advisory observers; no default two-attempt cap | A million raw tokens triggered a required review that blocked tools and dispatch; repeated lifecycle instructions occupied context | Raw token notices cannot block tools or launches; procedures stay in the reference; keep productive deep work running |
| Macro-driven execution | Outcome-sized scope, independent ownership and exact delivery proof | Medium-first trial became default; high needed an exception; xhigh implementation was prohibited | High default, xhigh implementation supported, no exception justification for either, separate builder/reviewer model selection |

The coordinator shrank from 3,226 to 903 words (72%); global OMC instructions from 1,367 to 443 (68%). The shared charter remains about 630 words. These are source word counts, not tokenizer counts or a claim about total session context. Detailed lifecycle instructions remain available in STEP_PROTOCOL.md.

## Recommended model configuration

| Situation | Lead | Builder | Reviewer | Effort |
| --- | --- | --- | --- | --- |
| Your chosen everyday setup (September 30) | Fable 5.1 | Astra | 6.1 Sol | high builder, xhigh review |
| Cross-model implementation/review | Fable 5.1 | 6.1 Sol | Astra | high builder, xhigh review |
| Difficult redesign or elusive failure | Fable 5.1 | Astra | Sol for a different model perspective, or Astra if it best understands the domain | xhigh builder and review |
| A deliberate change of lead | Opus 5.5 | Astra or Sol | Independent Codex reviewer | same effort choices |

Keep Fable as your usual lead because that is your stated preference. Rotate Opus deliberately on selected tasks or when the lead is defending a defeated theory; do not introduce random live switching or silently replace a model when its subscription is unavailable. These assignments are starting hypotheses, not evidence that one pairing always wins. Different models may share the same blind spot. Independent context, access to raw evidence and a serious test are at least as important as different names.

For the hardest work, start with sufficient depth rather than forcing a cheap first failure. The standard default is high; use deep-first/xhigh when the task warrants sustained reasoning. Do not use maximal effort indiscriminately for reading logs, moving files or routine checks. Time spent thinking is useful only when it improves the result. Keep medium-first available for a deliberate efficiency comparison, not as the capability default.

```sh
# Your chosen setup: Fable lead, Astra high implementation, Sol xhigh review
omc --model 'claude-fable-5-1[1m]' --worker-model astra --worker-policy high-first --review-model sol "<outcome>"

# Sol builds; Astra independently reviews
omc --model 'claude-fable-5-1[1m]' --worker-model sol --review-model astra "<outcome>"

# Difficult redesign, with a different reviewer model
omc --model 'claude-fable-5-1[1m]' --worker-policy deep-first --review-model sol "<outcome>"

# Deliberately change the lead
omc --model 'claude-opus-5-5[1m]' --worker-model sol --review-model astra "<outcome>"

# Verify availability and configuration without inference
omc --worker-model sol --review-model astra --worker-policy deep-first --check
```

These options apply to new sessions and do not rewrite saved lead settings. Review selection routes critic, code-reviewer and security-reviewer; implementation remains on the builder selection. Omit --review-model to keep both on the same model. Existing sessions retain their original frozen runtime.

OpenAI work uses managed Codex with ChatGPT authentication; Fable/Opus use the Claude subscription. A ChatGPT subscription does not supply Claude usage. Do not spend API credits to work around either subscription limit. The guards remove inherited API credentials and reject recognizable direct-inference paths, but they are not complete credential/network isolation and do not establish zero historical billing.

## Workflow that gives the models room

1. **Give an outcome and a real constraint boundary.** Describe what should become possible, the observed failure or baseline, relevant evidence locations, non-negotiable compatibility and external-effect limits, and how success will be observed. Avoid prescribing a file-by-file implementation. The assignment should be large enough to remove a bad mechanism.
2. **Get independent thought before distributing the favorite theory.** For a consequential uncertainty, let a builder or diagnostician inspect the same raw facts before showing it the lead's proposed explanation. Two independent starts can reveal an assumption everyone would otherwise inherit. Skip this extra assignment for an obvious repair.
3. **Test the disagreement.** Ask which observation would make each explanation wrong. Run the cheapest decisive reproduction, profile, prototype or end-to-end slice. A convincing story and a majority vote do not defeat contrary behavior.
4. **Grant uninterrupted execution.** Autonomous claim is the default. Keep separate ownership for parallel work. The lead resolves real contradictions and watches for repetition without new evidence; it does not approve each edit. A long difficult experiment can be productive. A polished detour can be wasteful after minutes.
5. **Review what matters and ship.** Independently inspect the final commit for failures that affect the outcome. A review finding should identify consequence and evidence. Do not demand another round for style preference or routine cleanup. Preserve real acceptance, user constraints and the established exact-commit delivery gate; report what still needs a device, service or user to validate.

Useful task brief:

> Outcome: [observable improvement]. Baseline: [raw failure, measurement and source locations]. Constraints: [actual boundaries]. You may replace the internal design within this scope. Investigate whether eliminating the current mechanism beats repairing it. Choose and execute the strongest route; consult only when evidence or authority changes the direction. Finish with [working artifact and meaningful demonstration]. Report the assumption you discarded, the decisive evidence, and remaining limits.

No mandatory list of ten hypotheses, design document, debate or benchmark precedes every task. Those are tools for a material uncertainty, not a tax on implementation.

## Highest-value next structural work

Continue from the [next-adaptations handoff](HANDOFF-NEXT-ADAPTATIONS.md), which separates proposed work from currently implemented behavior.

The remaining constraint is that the supervised gate natively accepts repository-only implementation with pre-registered mechanical acceptance, plus read-only review. Open-ended diagnosis, design exploration, external-service experiments and hardware acceptance fit poorly. Broader architectural ambition will benefit more from a first-class experiment assignment than from more prompt adjectives: record the question, raw evidence, observable result and explicit effect boundary without pretending every investigation ends in a passing prewritten assertion. Keep final implementation and delivery proof separate. This audit does not add that new lifecycle kind.

The lead still delegates all substantive implementation and coordinates native claims. That can be valuable on a hard multi-part task and expensive on a small fix. For small work, use an ordinary coding session; OMC activation remains explicit. For OMC itself, prefer event-driven supervision and durable recovery over further polling/reporting requirements. Lease renewal and external effects need their own deliberate design, not a blanket bypass of ownership.

## Evaluate improvements against real work

Use the next representative user-authorized tasks to collect outcomes; do not manufacture benchmark work automatically. For a deliberate comparison, use equivalent task classes and acceptance, independent contexts and a reviewer who is not told which arm is favored. Track accepted behavior, material defects, wall time including coordination, startup/recovery failures and actual subscription limits. Do not treat raw cached token totals as account allowance. Count abandoned approaches and orchestration overhead too. Retain an ambitious redesign only when its observed result earns the complexity.

This change validates routing, reasoning profiles, lifecycle behavior and nonblocking budget notices. It does not prove higher creativity, better SWE results, lower subscription consumption or zero API billing. Those require task outcomes and provider records.

## Primary-source basis

OpenAI's September 2026 Astra guidance warns that accumulated constraints and instruction files can overconstrain capable models, increase context and trigger unnecessary testing. It recommends clear completion criteria and explicit authority for the intended workflow. That supports reducing prompt ceremony while preserving meaningful outcome checks. [OpenAI: Rethinking skills and prompts for GPT-6 Astra](https://developers.openai.com/blog/rethinking-skills-and-prompts-for-gpt-6-astra)

Anthropic's March 2026 harness study removed scaffolding one component at a time and found value in planning and independent evaluation at the model's capability boundary. It studied an older model; it is a design lead, not proof of the best current Fable/Opus configuration. [Anthropic: Harness design for long-running application development](https://www.anthropic.com/engineering/harness-design-long-running-apps)

OpenAI positions Astra for its hardest coding work and 6.1 Sol for strong coding efficiency. These descriptions motivate testing task-based routing; API pricing does not establish subscription quota economics. [Astra model documentation](https://developers.openai.com/api/docs/models/gpt-6-astra), [6.1 Sol model documentation](https://developers.openai.com/api/docs/models/gpt-6.1-sol)
