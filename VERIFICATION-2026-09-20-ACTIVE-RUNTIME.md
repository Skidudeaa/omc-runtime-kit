# Active DigitalOcean runtime: live completion and shutdown

Verified September 20, 2026 at 20:22 UTC (15:22 CDT). This is a new live trial of the currently installed runtime, not a restatement of earlier readiness checks. The user's concurrent project session was left running. No application implementation or acceptance files were changed.

## Result

One real Fable lead and one native Astra worker repaired a layered-settings fixture in an isolated OMC evaluation repository. The lead registered the fixed contract before launch, bound the actual worker worktree, reviewed its consultation, issued continue, checked acceptance, issued finish, observed completion, and shut down the team. The worker implemented the solution; the lead did not write it. There was no retry or manual gate bypass.

| Evidence | Verified result |
| --- | --- |
| Source at launch | `1d314d0c02e80a2041f9188497f707dbc6863f07` |
| Active runtime | `/root/.local/share/omc-runtime-kit/runtimes/20260920-144028-f7182239/candidate` |
| Team / work / native task | `work-id-eval-settings-attempt` / `eval-settings` / `1` |
| Worker | `worker-1`, `gpt-6-astra`, effective effort `medium` |
| Actual process safeguards | `--approve-for-me`, `sandbox_mode="workspace-write"`, `service_tier="default"` |
| Durable step | `completed`, revision **15**, attempt **1** |
| Native task | `completed`, version **3**, claim closed |
| Acceptance | Passed, exit 0, tested tree unchanged |
| Independent review | Reconstructed the saved checkpoint in a separate worktree; withheld checks passed |
| Lead runtime | 258.37 seconds |
| Shutdown | Native team `stopped`; worker PID 4150175, supervisor PID 4150144, pane %124, and the evaluation session gone |
| Cleanup gate | `preserve:false, steps:[]` — no unresolved binding |

Shutdown returned `worktrees_preserved` because the fixture deliberately prohibited committing the solution. That preserves the accepted uncommitted worktree and evidence; it does not mean workers are still running. The worker and supervisor were independently checked after exit. Do not delete the retained result merely to obtain an empty directory.

The active candidate manifest and its pinned files were unchanged across the trial. The original user's OMC session remained present. The original stranded dictation ledger also remained byte-identical, SHA256 `7175471f1fcd0cf1b4e2b118e14eda6241a8f8ec4933aab38986cd53b33e7e5a`.

## Version-veto concern

The fix is not merely a lock bump. The installed checker was run against a separate copy of the lock containing the original `0.154.0` labels. It returned exit **0**, `ok:true`, no failures, and these two notices:

```text
versions.codex_npm: locked='codex-cli 0.154.0', observed='codex-cli 0.155.1'; client update, compatibility checked separately
versions.codex_worker: locked='codex-cli 0.154.0', observed='codex-cli 0.155.1'; client update, compatibility checked separately
```

The production lock was unchanged. Managed file integrity, configuration, and actual CLI capabilities remain enforced. Software release labels are distinct from the native task version and durable step revision shown above.

## Interpreting status and retained checkouts

`candidate.json` contains `behavioral_acceptance: not_run` because the builder writes that field when it finishes the build. The evaluation collector does not update it. It remains build-time metadata, not a live index of completed trials. We did not hand-edit the manifest to manufacture a passing status; use the timestamped proof below for this exact runtime. Readiness checks alone still do not prove worker completion.

The older `omc-workspace-recovery` checkout is retained review history, not the installed source or active runtime. Both canonical OMC source checkouts are tracked through GitHub main. On DigitalOcean, the parent repository's local `.git/info/exclude` now contains `/omc/` and `/omc-workspace-recovery/`, preventing accidental staging as nested gitlinks. Both paths were verified untracked before the change and ignored afterward. No tracked project file or project `.gitignore` was edited. The original exclusion file is backed up under the OMC evidence directory.

## Evidence and limits

Original droplet evidence:

`/root/.local/share/omc-pair/evaluations/readiness-20260920-151643-2e91ae/settings-omc-pair/`

`lifecycle-proof.json` records the exact runtime, source, terminal states, cleanup result, and SHA256 hashes of the raw evidence. The directory also retains `candidate-at-launch.json`, `spec.json`, `steps.json`, `result.json`, `lead.jsonl`, `terminal-evidence.jsonl`, `post-acceptance-output.txt`, and the historical-version-lock probe. Local copies of the summarized proof and lock probe are under `.state/active-runtime-live-20260920/` in the Mac OMC source checkout. Raw transcripts are private evidence, not checked into Git.

This proves one first-attempt end-to-end cycle on today's DigitalOcean runtime. It does not prove a multi-day soak, arbitrary application tasks, live forced recovery, or a new Mac model-driven cycle. Mac installed readiness was rechecked successfully during this trial. The lead reported one overly broad process listing; no action was taken against another session. The external verifier inspected only the evaluation's records and identifiers. No application-project findings were investigated or implemented.
