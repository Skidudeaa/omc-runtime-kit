# DigitalOcean disk recovery — October 12, 2026

Root available space recovered from 17.08 GB (15.90 GiB, 8.21%) to approximately
39.0 GB (36.3 GiB, 18.76%). Diskwarden returned to normal mode, recorded
`thawed 105 processes`, and has no remaining recorded frozen processes. Four
current build lanes produced growing event logs across two observations. Some
older workers exited after thaw; recovery does not imply every old job succeeded.

Another chat was cleaning completed worktrees concurrently. The owner confirmed
this, so this recovery stopped its bulk job relocation and left worktree pruning
to that chat. The total root-space improvement is shared work, not a claim that
cache relocation alone reclaimed it.

## Growth found

At initial inspection, `/root/.local/share/omc-build` occupied roughly 16 GiB
across 76 jobs. Typical jobs retained entire 160–550 MiB Git worktrees after
completion. The runtime storage manager covered runtimes, transactions and
evaluation evidence, but did not cover these build-job worktrees.

Diskwarden's daily ledger measured `/root/.local/share` at 17.86 GB on October 10,
19.71 GB on October 11, and 25.55 GB on October 12: 5.84 GB growth in the last
day. Runtime-kit storage was another approximately 5.4 GiB, but build jobs were
the largest identified contributor. After the combined recovery,
`/root/.local/share` measured 11.51 GB.

## Recovery performed here

- Native npm content-cache cleaning returned 1.19 GiB. The uv cache prune timed
  out on its existing lock and reclaimed no attributable space.
- Cold Hugging Face caches `BAAI/bge-reranker-large` and
  `abhinand/MedEmbed-large-v0.1`, plus the Playwright browser cache, moved to
  `/root/scratch/agent-caches`. The three moves returned 5.21 GiB to root.
  Original cache paths remain symlinks to the verified copies.
- Process references, including memory mappings and stopped processes, were
  checked before relocation and again after copying. Each move verified file
  bytes, relative names, modes and symlink targets, flushed the destination
  filesystem, then atomically exchanged the source directory for its alias.
  The actively mapped `BAAI/bge-large-en-v1.5` model stayed in place.
- Terminal build jobs were also relocated to the separate volume while retaining
  their logical paths and receipts. Most trees had already been pruned by the
  other chat, so reported relocation sizes cannot be treated as root bytes
  reclaimed here. The relocation process was stopped once concurrent cleanup
  was confirmed. No unfinished relocation staging directories remained.
- Diskwarden's installed and source policies exclude `omc-build` and
  `agent-caches` from the seven-day scratch expiry rule and track them as watch
  data. Freeze/thaw thresholds, protected services and credential settings were
  preserved.

Evidence and pre-change backups are on DigitalOcean at
`/var/lib/diskwarden/recovery-20261012-113624/`. This includes initial guard and
space snapshots, package-cache actions, cache-copy hashes, source/policy backups,
the fixture result and the final snapshot. `/root/scratch` is an existing,
separately mounted 100 GiB volume and had about 39 GiB available after recovery.

## Preventing the same root-disk growth

`workflow/build_storage.py` now allocates new build jobs on a host-configured
volume while retaining `~/.local/share/omc-build/jobs/<id>` as their public path.
The DigitalOcean configuration is
`/root/.config/claude-omc/build-storage.json`:

```json
{
  "volume": "/root/scratch",
  "directory": "/root/scratch/omc-build/jobs"
}
```

The allocator requires a separate mounted device, a destination contained on
that device, and at least the larger of 2 GiB or 5% available space. It refuses
allocation if those conditions fail; it does not fall back to root. A host with
no configuration, including this Mac, retains its existing allocation behavior.

The explicit `build_storage.py collect` operation can relocate legacy jobs only
when all launched attempts prove their writers stopped, both job and runner
locks are available, and no process references the job. It preserves job history
and dirty/untracked bytes. Jobs whose worktrees have already been retired are
left to the retention owner. No second cleanup timer was installed alongside the
other chat's pruning.

Existing lead sessions remain on their frozen runtime and can still allocate
legacy jobs on root. Start the next session normally to obtain the new allocator;
do not replace an active session merely to apply this change. Diskwarden remains
the root-disk guard during that transition. Separate-volume placement prevents
this workload from filling root; it does not make retained worktrees free or
provide unlimited volume capacity.

## Validation and publication

- DigitalOcean: seven storage tests and two build-continuation tests passed,
  including preservation of dirty Git files, untracked files and symlinks through
  a real atomic relocation.
- Mac: six storage tests passed, the Linux-only relocation test was skipped,
  and two build-continuation tests passed.
- A no-model fixture used the actual configured DigitalOcean volume, created a
  build, continued it to attempt two, captured the expected diff, and preserved
  the owner folder. Fixture data was removed after the result was recorded.
- All 50 operational source files matched between Mac and DigitalOcean before
  publication. Installed `omc --check` and `omc --status` passed on both hosts;
  DigitalOcean status continued to identify its live project session.
- New-session candidates: Mac `20261012-114934-61e895ba`; DigitalOcean
  `20261012-114936-186d9589`. Publication preserved existing sessions and reused
  unchanged legacy bundles. No model worker was launched for recovery or testing.

This proves filesystem placement, source preservation, continuation and runtime
packaging. A new production model build using the allocator and a long-running
storage soak were not exercised.
