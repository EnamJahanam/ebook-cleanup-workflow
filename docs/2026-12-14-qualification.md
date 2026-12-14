# PDF Cleanup reliability qualification

14 December 2026 · Candidate `2da4cc4199ef116e1efd448fcfdba423ae653ed5` · Review baseline `f62af71`

## Release decision

**The OpenCode 2.5.1 discovery blocker is resolved.** The [13 review findings](superpowers/plans/2026-12-14-pdf-cleanup-review-fixes.md) have fixes and regression tests. Installer commit `2482fba` verified the exact skill location and both subagents on Windows. The portable skill is unchanged. No release was published or installed in the user's profile.

The new schema records every verification attempt. A later failed check prevents new moves while an intact, proven archive remains available for explicit restoration. Older schema 1 runs support status, historical reporting and proven restoration. Use separate run data and a new approval to clean more books. See the [operator guide](../skill/SKILL.md).

## Verification

Each row covers the full checkout, then qualification of a separately packaged skill from an external directory. Qualification checks pinned dependencies, CLI entry points and a synthetic retain-mode cleanup before collecting the bundled tests. Commands completed with exit 0. These were local rehearsals with generated files.

| System | Interpreter | Checkout passed | Portable passed | Skipped per suite |
| --- | --- | ---: | ---: | ---: |
| Windows | 3.10.19 | 332 | 264 | 2 |
| Windows | 3.14.4 | 332 | 264 | 2 |
| Linux container | 3.10.22 | 329 | 261 | 5 |
| Linux container | 3.14.11 | 329 | 261 | 5 |

Windows denied symlink creation in two tests. Both ran on Linux. Linux omits the four Windows stream checks and the Windows junction case, all exercised on Windows. Earlier Windows 3.10 qualification in a reused environment failed due to incomplete setuptools and wheel metadata. The results above use fresh environments. The matrix used [the pinned constraints](../skill/constraints.txt), including PyMuPDF 1.28.2, lxml 6.2.1, pytest 9.2.0 and pikepdf 10.13.0.post1 on 3.10 or 10.18.4 on 3.14.

- The 20 review regressions failed on the baseline and passed on Windows after implementation. Additional regression tests cover the leftover restore staging link, an output replaced by a directory and a second HTML report before the first audit.
- A Windows subprocess rehearsal stopped writers immediately before recording publication, verification completion, archive intent, archive completion, restore intent and restore completion. Each injected exit was 77. Repeated resume and explicit restore completed with exit 0. An uncommitted restore was explicitly requested again. A schema 1 completed archive restored successfully. An interrupted schema 1 archive stopped for manual reconciliation with exit 1. The older tool refused schema 2 apply with exit 2.
- In the interrupted archive sample, the inventory, archive and restored original shared SHA-256 `f17af2cb6a1ce82f9143f35269b70f167f5803a8378ea8d92b9aec41233d070c`. The tagged output had SHA-256 `dd6deadf9efb37e849e585a4ec04c9979b25e35f783a35f6d6adfaf9632b86e0`.
- The mixed-format CLI tests exercise both archive modes, PDF and EPUB tagging, damaged and duplicate review copies, and Kindle copy-only behavior. Live provider and Calibre checks were outside this follow-up run.
- The local ZIP contains 58 allowlisted files checked byte for byte against the Windows 3.14 candidate. ZIP SHA-256 is `1d5c02bde715f0d1f4d6db314029ddd9f4fcc2046c456454a58031480b60d755`.

## Installation and rollback

### OpenCode 2.5.1 follow-up on Windows

The V1 command `--pure debug skill` failed on V2.5.1. A one-shot `api --standalone skill.list` returned an empty list. In a single process, both agents appeared before the skill. The [OpenCode startup helper](https://github.com/anomalyco/opencode/blob/v2.5.1/packages/cli/src/services/plugin-startup.ts) describes how the catalog loads after activation.

The [checker](../tools/check_discovery.py) starts one private process and waits for the exact resolved `SKILL.md` and the `pdf-auditor` and `pdf-documenter` subagents. The copied installer performs this check while it can still roll back.

- Live checks passed for a project path with spaces and a Unicode character, an isolated global installation and a junction named `pdf-cleanup` pointing to the checkout's `skill/`. Pointing the configuration at `skill/` directly registered the ID `skill`.
- A fresh install and an upgrade from `f62af71` each passed qualification with 264 tests passed and two skipped. Both reported `active` and passed a second discovery check. After the upgrade, all 58 installed files and both agents matched the candidate by SHA-256. Both prior histories were present in the migration record.
- With a different global copy visible in the test project, the checker rejected the wrong location. Rollback restored all 51 previous skill and history files and both agent files with matching SHA-256 hashes.
- Python 3.14.4 passed 345 checkout tests with two Windows skips. Python 3.10.19 passed the 81 installer and packaging tests. The 13 new offline discovery tests include V1 command compatibility. Live V1 results are from the earlier rehearsal.

### Original rollback trials

The original updater rejected the empty catalog.

The copied trial preserved two histories and the previous files after live discovery failure. Its compared tree digest before and after rollback was `781d651492178c5b122df9250e934125be71b7adfb1286fd6520b93a306456c0`. A linked configuration rehearsal with injected failure restored configuration and agent files with digest `521dd8ea98ed93f51e28240bb9eee3bc6d78303ddbefd47bae1043022a148d37`.

Keep the previous Python environment and installation available. Preserve run evidence if reverting the installation. Do not change a run's schema number or use a previous release to mutate a newer run.
