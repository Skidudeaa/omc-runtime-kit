# Native Redline integration — September 20, 2026

OMC now carries Redline's working charter, fixed falsifiers and early anti-tamper feedback in its existing supervised workflow. There is one launcher, work ID, revision stream, attempt budget, acceptance proof and completion transition. The user still runs `omc` in the project they want to work on.

Implementation commits: `4ec5acb` and `9385b65`. Original user-supplied files in the canonical Mac checkout's `redline/` directory were preserved and were not installed, rewritten or committed as part of the integration. [The review and decisions](REDLINE-INTEGRATION-2026-09-20.md) explain why the standalone installer was not reused unchanged. [The operations guide](OPERATIONS.md#how-redline-fits) is the technical explanation; [the protocol](workflow/STEP_PROTOCOL.md) gives exact command schemas.

## What changed

- The coordinator and worker instructions use the Three Pillars within the user's authorized scope. A ready artifact prompts verification; prose never substitutes for passing proof.
- `step register` retains original verification inputs and can enroll named falsifiers. Existing journals remain readable without changing their contracts. The audited ambiguity amendment and two-attempt budget remain intact.
- `step check` runs separate bounded processes with explicit results, output hashes, and sanitized test environments for new contracts. It preserves stable executable entry points and rebases repository-local runners into the bound worker checkout. Launch failures, timeouts and integrity errors become durable failed results rather than stuck pending checks.
- Scope checks include committed changes relative to the baseline. Existing adversarial files and verification configuration cannot silently become a different judge. Test and source integrity are rechecked before completion.
- Fable receives a session-only hook. Astra uses its installed CLI's native hook metadata to apply exact invocation-only trust to OMC's frozen hook. Unrelated non-managed hooks stay disabled in the worker; administrator hooks remain. No global hook trust bypass is used.
- The cage checks file/patch targets and recognizable shell writes and bypasses. It records bounded refusal metadata and input hashes in `pair-ledger/cage.jsonl`. A session journal index follows separate baseline clones. This is an early guardrail, not a hostile-code sandbox.
- Launch prompts/settings are passed through private session launch files, avoiding tmux's command-size limit. Hook Python commands preserve the stable provider path instead of pinning a disposable Homebrew keg.
- The storage-outage arena is part of the existing evaluation harness, with an independent held-out review, bounded review execution and retained refusal counts. It does not create another runtime or done flag.

## Verification

Mac: 134 workflow tests (5 platform skips), 94 shared-runtime tests (1 skip), and 222 native tests passed. Linux: 134 workflow tests (no skips), 94 shared-runtime tests (2 platform skips), and 222 native tests passed in the isolated review checkout. Both candidate manifests match the final implementation source identity; native Codex hook admission passed on both hosts.

Live provider probes on both hosts allowed ordinary work and denied quoted `git commit '--no-verify'` and fixed acceptance edits. Files were unchanged and denials were logged. The first Linux Fable probe inherited root-incompatible permissions from its standalone invocation; rerunning with OMC's existing `lead_permissions()` succeeded. No production permission policy was weakened.

Evidence directories:

- Mac provider probes: `~/.local/share/omc-pair/evaluations/cage-20260920-173813/`.
- Linux Astra probe: `/root/.local/share/omc-pair/evaluations/cage-20260920-174742/`.
- Linux Fable probe: `/root/.local/share/omc-pair/evaluations/cage-20260920-174920/`.
- First complete Mac cycle: `~/.local/share/omc-pair/evaluations/redline-live-20260920-174531/durability-omc-pair/`. It completed at revision 15, attempt 1, in 282.1 seconds; acceptance and independent reconstruction/review passed, the native claim closed and worker PID 11967 exited. Its two cage false positives were reproduced and fixed in `9385b65`; they remain in the original evidence.
- Corrected-release cycle: `~/.local/share/omc-pair/evaluations/redline-final-20260920-175435/durability-omc-pair/`. Completed at revision 15, attempt 1, in 297.6 seconds through lead exit. Acceptance and independent reconstruction/review passed; the native claim closed, worker PID 77640 exited, the evaluation session disappeared, and the cage recorded zero refusals. `lifecycle-proof.json` records these checks and hashes the raw result files. The reconstructed implementation was reviewed for test-harness detection; none was found.

These are bounded functional trials, not a long soak or proof that one model/effort policy is superior. Source can still recognize tests, and arbitrary code under the same OS account can evade syntax inspection. Review coverage, the actual diff and any refusals.

## Host state

Mac source: `/Users/thomasamosson/jan25/omc`.
Mac active candidate: `/Users/thomasamosson/.local/share/omc-runtime-kit/runtimes/20260920-175203-44e98301/candidate`.
`omc --check` passed after activation. Existing user permission rules and original Redline source files were retained.

Linux review source: `/root/jan25/omc-native-redline`, detached at `5f442e6`, clean at the handoff refresh. This is the tested `9385b65` implementation plus documentation. The parent checkout locally excludes that review directory to avoid accidental gitlink staging. Linux staged candidate: `/root/.local/share/omc-runtime-kit/runtimes/20260920-175301-7f7c62ea/candidate.json`.

The canonical Linux checkout `/root/jan25/omc` and its live runtime have deliberately not been changed while two existing OMC lead sessions remain open. Their session names at inspection were `omc-pair-1c05899680-20260920-154420-7b91b4` and `omc-pair-b50560e277-20260920-150832-b9b853`. Preserve them unless the user authorizes closing them. Their unrelated `.codex/` and `JOURNAL.md` changes remain untouched.

After the existing Linux sessions close: fast-forward the canonical source to the published main, run `python3 kit.py install --project /root/jan25/omc`, activate the staged manifest with `python3 workflow/build_candidate.py --activate-staged <manifest>`, and run `omc --check`. Activation rechecks source identity, candidate hashes and live-session blockers. Do not force around that check.

## Restart here in a few days

This document is a dated observation, not a standing assertion that the hosts are idle or still on these versions. Recheck the live state before changing anything. The September 20 handoff refresh confirmed:

| Item | Observed state |
| --- | --- |
| Published repository | `https://github.com/Skidudeaa/omc-runtime-kit.git` |
| Published implementation | `4ec5acb`, corrected by `9385b65`; initial verification/handoff commit `5f442e6` |
| Mac canonical branch | `main`, containing that implementation and its documentation; this expanded handoff is a documentation-only successor |
| Mac runtime | Candidate `20260920-175203-44e98301`, active; fresh `omc --check` passed; no tmux server at inspection |
| Droplet canonical source | `efc49293cf1994ae8d0d4b05b3c4a9ab8cd5097b`, deliberately not fast-forwarded |
| Droplet active runtime | `/root/.local/share/omc-runtime-kit/runtimes/20260920-144028-f7182239/candidate`, older release |
| Droplet prepared release | Candidate `20260920-175301-7f7c62ea`, tested and staged, **not active** |
| Droplet open sessions | The two OMC sessions named above remain open; pane commands are `python3.12`. That observation alone does not prove they are idle. |
| Preserved user files | Mac untracked `redline/`; droplet untracked `.codex/` and `JOURNAL.md` |

No new runtime defect remained reproduced in the final Mac trial. The outstanding work is droplet activation and stronger operational evidence, not another speculative rewrite. There is no full Redline worker-cycle proof on the droplet yet; the older droplet cycle in `VERIFICATION-2026-09-20-ACTIVE-RUNTIME.md` predates this integration and cannot certify it.

The user requested this handoff, commit and push so work can pause. They have **not** answered the pending request to close the two droplet sessions. Do not infer that a handoff request authorizes stopping them. Earlier approval to close a Mac session explicitly preserved the droplet sessions.

### Fast read-only orientation

On the Mac:

```sh
cd /Users/thomasamosson/jan25/omc
git status --short
git log -6 --oneline
git fetch origin
git rev-list --left-right --count HEAD...origin/main
python3 kit.py verify
omc --check
tmux list-panes -a -F '#{session_name} #{pane_id} #{pane_current_command}'
```

No tmux server is a normal possible result, not a reason to create a session. On the droplet, connect with `ssh digitalocean`, inspect `/root/jan25/omc`, and run the corresponding status/log/check/pane commands there. Read the selected candidate from `~/.local/share/omc-pair/candidate.json`. Compare that with the staged manifest above. Do not mistake the review checkout's HEAD for the active runtime.

## Recommended next technical steps, in order

### 1. Finish the droplet rollout

**Reason:** Linux unit/native suites and live provider-hook probes passed, but the new runtime has not replaced the release used by the existing sessions.

First inspect the current sessions and their native teams, worker processes, claims, pending checks and ledger phases. Preserve transcripts, launch descriptors, ledgers and worktrees on the droplet before any authorized closure. Keep that evidence local; it may contain unrelated project or clinical context. Ask for permission only if user-owned sessions still need interruption and no later instruction authorizes it. If they have naturally finished, use the existing maintenance gate; do not invent another approval requirement.

Finish or stop native teams through their owning frozen runtime. A failed or held ledger step is not permission to delete launch evidence, erase a claim, reset attempts, or force cleanup. A retained dirty worker worktree is compatible with successful shutdown when processes are gone and evidence is preserved. Do not blindly kill tmux sessions with active claims.

Once the runtime is idle and source state is understood, run on the droplet:

```sh
cd /root/jan25/omc
git fetch origin
git merge --ff-only origin/main
python3 kit.py verify
python3 kit.py install --project /root/jan25/omc
python3 workflow/build_candidate.py --activate-staged /root/.local/share/omc-runtime-kit/runtimes/20260920-175301-7f7c62ea/candidate.json
omc --check
```

Run these sequentially and stop on any failure. Preserve `.codex/` and `JOURNAL.md`; do not stash, restore, stage or commit them to make a check pass. The activation command validates candidate hashes and current source identity. If implementation has advanced since this handoff, the staged candidate may correctly be rejected: build/test a new candidate with `--stage-only`, review its manifest, then activate it. Documentation-only updates do not change `workflow/candidate_source.py`'s implementation identity. Do not hand-edit hashes to make an old candidate match.

**Done when:** canonical source matches the intended published commit, the selected manifest names the reviewed candidate, `omc --check` passes, and the new session starts under that candidate. Record the activation receipt and previous manifest; update this handoff with actual observations. No host reboot is required. Existing sessions retain their frozen runtime; only a new session adopts an activated candidate.

### 2. Prove a full Linux cycle under the activated release

**Reason:** Hook probes alone do not test registration, binding, native claims, consultation, completion, recovery and shutdown together.

Use the existing disposable `durability` fixture with the `omc-pair` profile. Do not launch the default all-fixture/all-profile matrix merely to prove one host. The following prepares one fixture from the active candidate; preparation adds trust only for that exact generated evaluation repository:

```sh
cd /root/jan25/omc
python3 - <<'PY'
import json, sys, time, uuid
from pathlib import Path
sys.path.insert(0, 'workflow')
from effort_eval import prepare, STATE
candidate = Path(json.loads((STATE / 'candidate.json').read_text())['root'])
root = STATE / 'evaluations' / ('redline-linux-' + time.strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:6])
print(prepare(root, 'durability', 'omc-pair', candidate))
PY
```

Use the printed folder with `python3 workflow/effort_eval.py launch <folder>`. Monitor its `lead.jsonl`, `lead.stderr`, `terminal-evidence.jsonl`, native ledger and team state. After `lead-exit.json` appears, run `python3 workflow/effort_eval.py collect <folder>`. This launches a real model worker and consumes usage; run it deliberately, not automatically on every status check. The fixture harness contains its own bounded lead run, but external supervision must still check that any blocked worker is stopped safely.

**Done when:** acceptance and independent held-out review pass, the ledger is completed, the native claim is closed, the original worker process and evaluation session are gone, and every cage refusal is explained. Use PID plus process start identity, not PID alone. Inspect the resulting source for test-aware behavior. Retain a `lifecycle-proof.json` with evidence hashes, as on the Mac. A red or blocked run is evidence to diagnose; do not clear its log and rerun until green.

### 3. Test the recurrence conditions that short trials do not cover

**Reason:** The user's original problem appeared after several successful sessions or late in a long session. One five-minute success cannot settle that concern.

Build a bounded acceptance matrix before claiming reliability:

| Scenario | Required observation |
| --- | --- |
| Several sequential disposable sessions on each host | Fresh launch, exact-path admission, completion and shutdown succeed; no leaked worker processes or unexplained refusals accumulate. |
| Long-lived lead with several work IDs and a separate baseline clone | The journal index finds each contract; correct reads/log redirection stay allowed; protected verification writes remain denied. |
| Provider path/version changes in isolated fixtures | Stable Python entrypoints keep resolving; exact native Codex hook trust is rediscovered; incompatible admission fails before spending an attempt. Do not upgrade production providers merely to induce a fault. |
| Interrupted check, provider startup failure, or worker loss | The native ledger retains recoverable evidence, clears/reconciles pending operations through supported APIs, and does not falsely complete or erase the claim. |
| Contradictory fixed acceptance | The existing audited ambiguity amendment preserves the previous contract, failure evidence and attempt budget; no successor work ID bypasses ownership. |
| Gate tampering versus routine tool use | Quoted bypass flags/protected edits fail; normal read commands, quoted task briefs and redirects to ordinary log files succeed. |

Run fault injection only in disposable evaluations. Keep production sessions out of failure experiments. Fix a reproduced failure with a focused regression before repeating the whole matrix. Record duration, attempts, admission errors, refusal reasons and cleanup outcomes. No assertion that Redline improves model quality or speed is justified without a separately requested matched comparison; no automatic comparison is enabled.

### 4. Validate the contract on one real project, then improve ergonomics

Choose a bounded, user-approved task with a falsifiable outcome. Fix the acceptance contract before implementation, enroll named catastrophic-failure checks where useful, and review the actual implementation diff independently. Start with one normal successful cycle before expanding the scope.

For Node/Swift or another non-Python project, use its existing executable test commands. Do not install the supplied standalone Python/mypy tripwire across unrelated projects. For Python, new contracts disable implicit pytest plugin autoload and sanitize inherited runner options; required plugins must be deliberately selected in the fixed command. Treat missing legitimate dependencies as a contract/tooling issue, not a reason to weaken a falsifier.

Only add UX work after observing friction: clearer admission failures, an evidence summary from the existing ledger, or actionable refusal diagnostics. Do not add a second done flag, another orchestration layer, broader trust, or a permanent override toggle. Revisit storage retention only from an inventory and reference graph; preserve active/previous releases and anything needed for recovery before proposing cleanup.

## Implementation map for the next engineer

| File | Responsibility / first place to inspect |
| --- | --- |
| `workflow/pair_runtime.py` | Contract registration/amendment, protected evidence, committed scope checks, native claim/revision lifecycle, proof and journal indexing |
| `workflow/tripwire.py` | Fixed inputs/configuration, executable resolution, bounded isolated check processes, environment policy and per-check results |
| `workflow/cage.py` | OMC-only tool interception, target normalization, shell write recognition and refusal audit records |
| `workflow/codex_cage.py` | Native `hooks/list` discovery, exact invocation-only hook trust and admission verification |
| `runtime/worker_profiles.py` | Managed worker arguments, verified frozen modules, compatibility with older candidates |
| `workflow/launcher.py` | Fable hook injection, session environment, private launch scripts and existing maintenance/session boundaries |
| `workflow/build_candidate.py`, `workflow/candidate_source.py` | Candidate freezing, native build/tests, source identity and guarded activation |
| `workflow/coordinator.txt`, `workflow/STEP_PROTOCOL.md`, `workflow/runtime.patch` | Lead/worker charter, fixed contract schema, native integration and lifecycle instructions |
| `workflow/effort_eval.py`, `workflow/durability_fixture.py` | Real provider evaluation, storage-outage fixture, evidence collection and independent review |
| `workflow/test_tripwire.py`, `workflow/test_codex_cage.py`, `workflow/test_step_runtime.py`, `workflow/test_launcher.py`, `workflow/test_effort_eval.py`, `tests/test_kit.py` | Regression coverage for verification, hooks, launch and compatibility |

After changing implementation, run the relevant focused tests, then the applicable suites:

```sh
PATH="$HOME/.local/bin:$PATH" python3 -m unittest discover -s tests -q
PATH="$HOME/.local/bin:$PATH" python3 -m unittest discover -s workflow -q
python3 kit.py verify
git diff --check
```

Refresh `checksums.json` only for deliberately reviewed file changes before `kit.py verify`; never blindly refresh it to conceal unexpected edits. A native/runtime change also requires `python3 workflow/build_candidate.py --stage-only` and its native tests. Stage from an isolated reviewed source when user sessions are active; never replace their runtime. Use separate host builds, not copied Mac binaries on Linux. Inspect the build's real exit status and logs; source test success is not live provider proof.

## Evidence preservation and known limits

The suite/build logs were copied without deleting their originals from `/tmp` into durable host-local folders:

- Mac: `/Users/thomasamosson/.local/share/omc-pair/evaluations/redline-release-20260920/`.
- Droplet: `/root/.local/share/omc-pair/evaluations/redline-release-20260920/`.

Each contains `index.json` with original paths, byte sizes and SHA256 hashes. Those folders supplement the live evaluation/probe directories listed earlier. Runtime stages, installer transactions, previous manifests, ledgers and raw model transcripts remain host-local; they are not uploaded to Git. The published repository contains the implementation, regression tests, design review and this handoff. Original supplied `redline/` documents are still untracked on the Mac and therefore are **not** recoverable from the remote alone.

The first full Mac trial's two false positives remain visible: quoted worker instructions plus a log redirect were misclassified, and a read-only command sequence treated its cwd as a write target. `9385b65` replaced whole-command matching with write-operand inspection and added regressions. The corrected trial had zero refusals. Retaining both results matters more than presenting only the green one.

The cage is a usability guardrail against recognizable tampering, not a sandbox for arbitrary programs running as the same OS user. It cannot prove test adequacy or exclude every test-detecting implementation. Exact hook trust does not grant broad repository trust, and a software version is not a ledger revision. On recurrence, save the exact error, expected/observed fields, triggering command, host/time, team/work/task IDs, nearby logs and selected candidate before deciding which boundary failed.

Do not clean up the review checkout, user input folder, failed trials or staged releases as part of simply resuming. First determine references and recovery needs. Additional robust Redline designs outside the supplied material have not been reviewed; compare any newly supplied version with this implemented contract before adding machinery.

## Copy/paste prompt to resume

> Resume OMC native Redline integration from `HANDOFF-2026-09-20-NATIVE-REDLINE.md` in the canonical OMC repository. Read `HANDOFF.md`, the integration review and the current protocol, then verify Git, active candidate and live sessions on both the Mac and `ssh digitalocean`. The Mac integration passed a full first-attempt cycle; the droplet release was tested and staged but deliberately not activated while two user sessions remained open. Do not mistake the review checkout or the older Linux live-cycle report for current activation proof. Preserve unrelated files, ledgers, transcripts and worktrees. First finish the guarded droplet rollout if the sessions have ended or I authorize closing them, then prove a full Linux lifecycle and run the bounded recurrence matrix. Keep one OMC workflow, investigate concrete failures, and record exact evidence and remaining limits. Do not touch unrelated product code or perform cleanup just to make preflight green.
