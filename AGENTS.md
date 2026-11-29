# AI and development agents — AStockDataTools

## Mandatory project-local workspace rule

Do **not** create auxiliary repositories, Git worktrees, backups, scratch directories,
script downloads, caches, temporary checkouts, or per-PR review folders as siblings
directly under D:\ChatGPT. Every such artifact belongs to its actual owning project,
primarily D:\ChatGPT\AStockDataTools.

Use project-local paths:
- Additional linked Git worktrees: D:\ChatGPT\AStockDataTools\worktrees\<name>,
  or an already established project-local \work\ subdirectory.
- Private QMT recovery receipts and original DAT preimages:
  D:\ChatGPT\AStockDataTools\ParquetLiveSync\work\...
- Other scratch/cache/downloads/backups: project-local ignored \work\ or \.local\,
  never D:\ChatGPT\<project>-PRxxx, <project>-Backup or sibling folders.

Move an existing registered Git worktree only with git worktree move, never with
blind Move-Item; verify git worktree list and preserve all dirty or untracked user
files. Unknown root directories require inspection of Git ownership and file
provenance; never blindly delete, overwrite or relocate another project.

Existing project backups, QMT DAT data, original purchased Parquet/H5 and pinned
evidence are not cleanup targets. Repository and local housekeeping must not
invalidate SHA proofs. Only a validated project-owner-local utility may relocate
previously inventoried root-level auxiliary folders.

## QMT and market-data invariants

No automatic historical-download, price/value rewrites, or 240-to-241
production month migration from read-only probes. Guard approved downloads
with explicit cache mutation flags and original DAT SHA preimages. Never claim
that a synthetic test is a successful owner-machine integration test.
Keep experimental/purchased market data private; do not log raw bar values.
Do not use GitHub Actions, auto-merge Draft PRs, or modify the default branch
without an explicit user instruction.
