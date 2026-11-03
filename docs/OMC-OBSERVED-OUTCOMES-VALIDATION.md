# Observed outcomes: implementation and rollout evidence

Recorded October 12, 2026 UTC.

The narrowed implementation adds `build observe` to the existing direct-build path. A bounded project recipe retains source snapshots, command output, its structured finding, declared artifacts and runtime identity limits. Observations accompany the next push and source integration. Lead-authored work can be observed without a worker job. Focused checks and scoped product interactions are permitted when they resolve consequential uncertainty.

## Selected runtimes

| Host | Candidate | Publication |
| --- | --- | --- |
| Mac | `20261011-235121-072d9af5` | Selected for new sessions |
| DigitalOcean | `20261011-235122-1829edf8` | Selected for new sessions |

Both hosts passed `omc --check`. Their 49 frozen runtime source-file hashes match. The activation receipts retained the existing live session on each host; those sessions continue using their prior candidates.

Remote source transfer checked each file against the prior frozen baseline before replacing it. Backups are retained under `/root/.local/share/omc-pair/source-backups/observed-outcomes-20261011-234624`. Unrelated remote files were preserved.

## Validation

- Mac: 75 Python tests passed across launcher, observation, continuation, bridge and execution-mandate checks.
- Native plugin: validation passed and 11 tests passed, including streaming observation transport and identity limits in the existing pane.
- DigitalOcean: 12 observation/continuation tests passed on Linux.
- Installed CLI on both hosts: a real recipe reported a failing search result, then reported support after the source was corrected. The receipts captured different source trees and preserved the plain project without initializing Git.

The observation tests include exit zero without a result, mismatched runtime, source mutation with unchanged size/timestamp, preservation of staged and unstaged edits, timeout cleanup, SIGTERM, SIGKILL recovery, artifact escape, budget consumption, and a failure-to-push-to-correction-to-integration path. Model execution is mocked in the continuation test; the observation commands are real subprocesses.

Linux testing also exposed and fixed an existing plain-folder discovery defect. Empty ancestor `.git` directories are ignored consistently with Git, discovery respects the filesystem boundary, and a direct project marker still requires repair rather than replacement.

Installed CLI evidence:

- [Mac validation and receipt references](/Users/thomasamosson/.local/share/omc-pair/observation-checks/installed-cli-20261011-235229-f1fb37/validation.json)
- DigitalOcean: `/root/.local/share/omc-pair/observation-checks/installed-cli-20261011-235231-70a874/validation.json`

These results establish implementation, packaging, process recovery and controlled recipe execution. They do not establish that an autonomous lead chooses the right observation or stopping point on ordinary work, or that the additions improve net task value. No comparison campaign or model trial was run.
