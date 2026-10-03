# OMC as an exceptional feature session

The user clarified that invoking `omc` means a serious feature or architectural leap, with active collaboration and competition between the selected models. The prior charter allowed that behavior, but the active native runtime appended generic executor and reviewer prompts that pushed in the opposite direction.

The executor prompt excluded architecture and root-cause responsibility, preferred the smallest viable change and prescribed full-suite verification for complex work. The reviewer prompt prioritized SOLID, code-smell enumeration and mandatory diagnostics. Both arrived after the ambition charter. An independent inspection confirmed these conflicts and challenged an overbroad description of early review authority; the corrected wording makes proposed routes hypotheses, not approved future implementations.

## Behavior changed

- The charter, Claude setup instructions, frozen coordinator and mod's recomposed prompt identify `omc` as an exceptional ambitious session. The lead contributes its own diagnosis and obtains independent challenge early for substantial features and consequential architectural choices.
- Credible competing routes should produce bounded prototypes in separate owned paths or decisive reproductions against the same outcome. Evidence determines whether to choose a route or combine its strongest parts. Obvious local subtasks need no artificial contest.
- The native runtime passes its selected worker role into bootstrap. Explicit supervised Codex executor and reviewer roles receive OMC-specific role context instead of the generic SWE prompts. Builders own architecture, diagnosis and implementation within scope; reviewers judge consequential failures and missed capability from evidence. Other role contexts and legacy role prompts retain their prior behavior.
- Supervised worker lifecycle instructions consistently direct claims and completion through durable step operations. Clear in-scope command/input faults no longer require consultation after an arbitrary single diagnostic attempt.
- Verification favors the feature demonstration, relevant existing checks and material failure modes. New tests, full suites, coverage goals and generic engineering checklists require a concrete contribution to the delivery decision. Protected evidence and truthful outcome claims remain binding.
- Early challenge can use an exact read-only review of the current baseline. The verdict covers that baseline; alternative routes in its summary remain proposals. Delivery requires review of the actual implemented commit.

## Validation and deployment

The focused native regression renders executor and reviewer overlays with the conflicting generic prompts, verifies the OMC responsibility and lifecycle instructions replace them, and checks that ordinary/legacy role contexts remain intact. The existing mod reload test also checks that early challenge and focused verification survive prompt recomposition. All 7 native mod tests passed on both hosts. Candidate compilation and the required existing native runtime suite passed: Mac 412 passed; Linux 411 passed and 1 platform skip, across 18 files.

The installed candidates are active:

- Mac: `/Users/thomasamosson/.local/share/omc-runtime-kit/runtimes/20261002-204713-cd3ac2e1/candidate`. Installation transaction: `cac10fc87e58411290a11e5325f93cbd`.
- DigitalOcean: `/root/.local/share/omc-runtime-kit/runtimes/20261002-204738-eafb6675/candidate`. Installation transaction: `68e24f0cfa2640aa933c75b4df6bea81`. Previous remote source files are backed up at `/root/.local/share/omc-runtime-kit/deployments/ambitious-mode-20261002-204735`.

`omc --check` passed on both hosts with the preserved Opus lead and Astra builder/reviewer selections. `omc --status` reported verified candidates, activation ready and no launch blockers in the inspected scopes. Rendered executor/reviewer overlays from each active compiled runtime confirm that generic role prompts and direct native lifecycle commands are absent, OMC responsibility and step instructions are present, and the lead/setup instructions include early independent challenge, competing prototypes and focused verification. Those rendered artifacts and result JSON are under each host's `~/.local/share/omc-runtime-kit/evals/ambitious-policy-20261002/`.

Build logs are `/tmp/omc-ambitious-candidate-{mac,do}.log`; installation and activation logs use the same `omc-ambitious-` prefix. The droplet's first install attempt hit the candidate builder's storage lock; it made no source or runtime changes. Retrying after the completed build passed. New sessions use the revised candidate; existing sessions retain their frozen instructions.

These changes establish runtime instructions and remove observed contradictions. They do not by themselves prove a better ambitious project result or that every model will follow them. The earlier droplet fixture proves registration and worker lifecycle; it does not measure this new collaboration policy.
