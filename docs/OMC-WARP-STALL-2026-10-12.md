# Warp stall following Mac OMC startup — October 12, 2026

The owner reported one terminal session becoming stuck immediately after a new
Mac OMC launch, then the rest of Warp becoming unresponsive for about a minute
before recovering. The new session started at 15:17:38 America/Chicago in
`Noctober24_UNBLOCKED`, using candidate `20261012-114934-61e895ba`.

## Strongest observed finding

A later CPU spike allowed a second three-second process sample. Warp's main
thread spent 1,517 of 1,524 samples in
`CodeReviewView::handle_local_code_editor_events`, predominantly
`file_state_index_for_location`, path joining/normalization and allocation.
That is a directly observed bottleneck in Warp's code-review view on its shared
UI thread. Warp was using approximately one CPU core at the spike. This can
explain why unrelated terminal panes become unresponsive together.

The initial one-minute stall itself was not sampled. The observed code-review
bottleneck is a strong lead for that incident, not proof of the original trigger
or proof that OMC's launcher caused the code-review work.

The owner subsequently clarified that Warp's code-review view consistently
loads with an error and they routinely exit it. The earlier suggestion to close
the view therefore does not resolve the problem and should not be repeated.
The stack names an internal component; it does not establish that the pane was
visibly open. A failed or closed review retaining editor/layout work is a
plausible hypothesis, but its lifecycle has not been traced.

Warp also logged repeated remote indexing `Build tree error` failures for
`/root/somaNotes` through 15:26. Those are separate observations: no causal link
to the local code-review loop or the new Noctober24 OMC launch was established.
The globally enabled Claude Warp plugin emits agent lifecycle notifications;
the inspected hooks did not establish a review-opening trigger. It was not
disabled on that evidence.

Computer-use access to Warp was explicitly blocked by the tool, so no alternate
UI-control mechanism was used to inspect or alter its panes or settings.

## Other checks

- Local tmux pane queries completed in 6–9 milliseconds. The new Claude lead,
  its associated pane and the older project session remained alive.
- The session uses the earlier repaired launcher with independently opened
  terminal input. No tmux restart, session replacement or process signal was
  issued during this investigation.
- DigitalOcean diskwarden was normal with no recorded frozen processes and
  about 34.8 GiB available. Its earlier freeze is not evidence for this local
  Warp incident.
- A first Warp sample after recovery showed its main thread primarily waiting
  in the normal event loop. That sample did not capture a persistent deadlock.
- Warp was version `0.2026.10.07.08.29.00`; the samples reported a 5.3–5.6 GiB
  process footprint and a 7 GiB peak. These observations do not establish a leak.
- The Mac writable APFS volume was 99% used with roughly 16.6 GiB available.
  System memory pressure did not show exhausted memory at the observation time.
  Low disk headroom is a separate constraint, not an established cause of the
  code-review bottleneck.

## Bounded cache recovery

Native npm cache cleaning returned approximately 1.65 GiB, bringing Mac
availability to approximately 18.3 GiB. It exited with `EACCES` on pre-existing
root-owned cache metadata after reclaiming cache contents. No broad ownership
change was applied. The uv prune timed out and reclaimed no attributable space.
Worktrees, sessions and installed tool environments were preserved.

## Evidence

- `/tmp/omc-warp-sample-20261012.txt`: first, post-recovery sample.
- `/tmp/omc-warp-sample-busy-20261012.txt`: main-thread code-review bottleneck.
- `/tmp/omc-warp-recovery-20261012/diagnostic.json`: runtime identity, live pane
  query and space snapshot.
- `/tmp/omc-warp-recovery-20261012/cache-actions.json`: exact native cache commands,
  outcomes and measured space change.

No runtime code or Warp settings were changed. The failed-review lifecycle and
the original freeze's trigger remain unresolved; this record does not claim a
completed fix for Warp's stall.
