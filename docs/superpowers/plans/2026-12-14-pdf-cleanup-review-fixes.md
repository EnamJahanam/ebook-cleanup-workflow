# PDF Cleanup review fixes implementation plan

> **For agentic workers** — Use superpowers:executing-plans for step-by-step implementation. Track each step with its checkbox.

**Goal** — Resolve the 13 findings reproduced on `f62af71` and demonstrate that rechecking, restoring, reporting and updating preserve the user's files and decisions.

**Architecture** — Keep the portable Python skill, the existing commands and human approval. Give every verification attempt an immutable record. Use that record and the ordered event history to reconcile files and produce both reports from the same snapshot.

**Tech stack** — Python 3.10–3.14, pathlib, JSON, SHA-256, PyMuPDF, pikepdf, lxml, Windows stream enumeration, pytest and GitHub Actions.

---

## Execution record

Completed against candidate `2da4cc4`. See the [qualification results and limitations](../../2026-12-14-qualification.md). The original task checklists below describe the planned sequence. Related changes were grouped by shared interfaces, with integration and regression checks across the complete branch.

- [x] Gate A — F01, F06, F07. Report ownership, destination preflight, timestamps and Windows stream protection.
- [x] Gate B — F04, F02, F03, F05. Committed verification attempts, reconciliation, recovery and current audit reporting.
- [x] Gate C — F08, F09, F10, F11. Identifier context, additive tags, structured creators and frozen visual evidence.
- [x] Gate D — F12, F13. Agent conflict checks, frozen package inventory, qualification and rollback tests.
- [x] Final checkout and portable suites on Windows and Linux, Python 3.10 and 3.14.
- [x] Confirm the exact skill path on OpenCode 2.5.1 before promotion. Installer `2482fba` verified project, global and linked installations and restored the prior files when discovery returned a different path.

## Decision and scope

Work in the feature checkout at `f62af71f4fd7081438455cade68071bac7f3c805` on `codex/pdf-cleanup-reliability`. The older main checkout lacks the run model. Follow the [existing run contract](../../../skill/references/conventions.md) and [operator playbook](../../../skill/SKILL.md) except where these fixes revise them. Use synthetic books and isolated install directories throughout. No real cleanup, activation of a user installation, push or release is part of this plan.

**Release recommendation** — Keep trials supervised and in retain mode until gates A and B pass. Ship the complete update only after gates C and D and the final matrix pass. A rejected action must preserve prior evidence and existing files. An interruption after a valid move must remain recoverable.

| Gate | Findings in execution order | Review probes | Required result |
| --- | --- | --- | --- |
| A · Protect files | 1 critical, 6 and 7 high | 5, 11, 14 | Reports cannot overwrite books. A known archive obstacle blocks the whole batch. Archives preserve supported file data. |
| B · Recovery and evidence | 4, 2, 3 and 5 high | 6, 1, 9, 3, 4, 2 | Verification can be repeated without losing restore authority. Repeated resume is safe. Both reports identify stale evidence. |
| C · Proposal quality | 8, 9, 10 and 11 medium | 10, 7, 12, 8 | The approved proposal reflects the correct edition, retained tags, creator structure and exact visual evidence. |
| D · Installation | 12 and 13 medium | 13, 15 | Preserve custom agents and refuse incomplete releases before activation. |

Gate B depends on A. C can proceed after the run contract below is agreed. D follows the final file layout so its required-file list includes every new module and test. Each gate ends with a working checkout and a separately testable package.

## Before implementation

- [ ] Check the branch, commit and local changes. Preserve unrelated changes. Use a fresh environment outside the repository. Run from the feature root in PowerShell.

```powershell
git status --short --branch
git rev-parse HEAD
$envDir = Join-Path ([IO.Path]::GetTempPath()) ("pdf-review-" + [guid]::NewGuid())
python -m venv $envDir
$py = Join-Path $envDir 'Scripts/python.exe'
if (!(Test-Path $py)) { $py = Join-Path $envDir 'bin/python' }
& $py -m pip install -r skill/requirements.txt
& $py -m pip check
& $py -B -m pytest -q -p no:cacheprovider
```

- [ ] Expect clean dependencies and a passing baseline. The review measured 184 checkout tests and 180 portable tests on Windows. Use named regressions as the release requirement, since totals will grow.
- [ ] Create `skill/tests/test_review_regressions.py` from the common fixture in Appendix A. Append the matching test block from Appendix B at the start of each task. If an earlier task already protects a case, confirm it passes and keep the regression. F13 belongs in the existing `tools/test_release.py` with its existing imports. This keeps updater-only dependencies outside the package.
- [ ] Use the commands under each task first to reproduce the failure, then rerun after the fix. Run the entire checkout suite and inspect `git diff --check` before each commit. Stage only the listed changes and relevant tests. Use the task title as the commit subject. Keep each gate independently reversible.

**Baseline evidence** — The 20 parameterized cases in Appendix B were run from a temporary harness on Windows with Python 3.14.4 against the unmodified feature checkout. All 20 failed on the expected behaviors in 12.73 seconds. The harness used the repository scripts, tests and tools as import paths. It exercised the CLI parsers through their Python entry points. The implementation must also exercise the subprocess commands in the final matrix.

## File ownership and compatibility

Implementation blocks show the key checks and interfaces for each change. The regression fixtures and cases are runnable Python. Paths in tasks use `S/` for `skill/scripts/` and `T/` for `skill/tests/`. New modules below belong in the portable skill.

| Unit | Responsibility |
| --- | --- |
| `S/preflight.py`, `S/report.py`, `S/make_audit_html.py` | Shared destination policy and one validated reporting snapshot. |
| New `S/archive_metadata.py`, existing `S/publish.py` | File attributes and stream checks for archive and restore, separate from the cleaned-copy writer. |
| New `S/verification_history.py`, existing `S/verification_run.py`, `S/run_state.py` | Record immutable attempts, validate rows and read event sequence numbers. |
| New `S/reconcile.py`, existing `S/recover.py`, `S/archive_done.py`, `S/audit_done.py` | Reconcile live files with recorded operations without circular imports. |
| `S/scan_ids.py`, `S/build_manifest.py`, `S/metadata.py`, `S/verify.py`, `S/preview.py`, `S/render_pages.py` | Candidate evidence, per-format changes, readback and approval. |
| `S/install_agents.py`, `tools/package_skill.py`, `tools/update_skill.py` | Agent conflict checks, release inventory and independent qualification. |

**Run compatibility** — New runs use schema 2. Read schema 1 with its original payload normalization and digest. Never silently reapprove an older plan under revised tag, creator or visual evidence rules. Permit read-only status, historical reports and non-destructive restoration of an existing, proven archive after matching its archived event, approved source hash, live archive bytes and vacant target. A missing or contradictory historical event requires manual reconciliation. If an approved legacy run has an unfinished archive intent, surface the exact source, private retirement and archive paths and their digests. Leave each existing copy untouched. Require a fresh preview and approval in a separate run before new cleanup or archival under changed semantics. Preserve historical JSON files. Test both schemas before increasing the default version.

## Gate A · Protect files

### F01 · Reject unsafe report destinations in every mode

**Files** — `S/preflight.py`, `S/report.py`, `S/make_audit_html.py`, `T/test_report.py`, `T/test_make_audit_html.py`

- [ ] Add regression F01 from Appendix B to `skill/tests/test_review_regressions.py`. Run `& $py -B -m pytest -q skill/tests/test_review_regressions.py -k f01`.
- [ ] Confirm the baseline failure. Both standalone writers replace the PDF and exit successfully.
- [ ] Move destination checks ahead of the run-directory branch in `report_inputs`. Pass the required suffix from each command. Validate the raw path, resolved target, all supplied inputs and known roots. Reject symlinks, junctions, hard-link aliases to inputs and any non-regular target. Require `.md` or `.html` respectively. Reject paths under known library roots even when only the inventory or report identifies the run.
- [ ] Require the real run’s `reports/` directory for run-bound output. Preserve the separate historical path when no roots are known. Permit an automatic refresh only of a report previously recorded for that run with a matching prior hash. For any other existing report require a specific `--replace-report` flag after operator review. Never let it override path or input protections. Publish new reports exclusively from an owned temporary file. Recheck identity before replacing an owned report.

**Implementation detail**

```python
from pathlib import Path
from preflight import require_record_path

def checked_report_path(path, suffix, inputs, roots):
    path = Path(path)
    target = require_record_path(path, *roots)
    if path.is_symlink() or target.suffix.lower() != suffix or path.suffix.lower() != suffix:
        raise ValueError("invalid report path or extension")
    for source in map(Path, inputs):
        if target == source.resolve() or (target.exists() and source.exists() and target.samefile(source)):
            raise ValueError("report would replace input evidence")
    return target
```

- [ ] Run both commands with valid standalone and bound paths, a copied manifest, a wrong suffix, an input alias and an unrelated pre-existing report. Compare every prior file hash on refusal. Add the refresh and replacement rules to `skill/SKILL.md`.
- [ ] Rerun `& $py -B -m pytest -q skill/tests/test_review_regressions.py -k f01` and `& $py -B -m pytest -q skill/tests/test_report.py skill/tests/test_make_audit_html.py`. Expect all selected tests to pass on the applicable platform.
- [ ] Run the full suite and diff check, then commit the scoped changes as `fix: Reject unsafe report destinations in every mode`.

### F06 · Validate archive destinations before the first move

**Files** — `S/preflight.py`, `S/preview.py`, `S/archive_done.py`, `S/recover.py`, `T/test_archive_done.py`

- [ ] Add regression F06 from Appendix B to `skill/tests/test_review_regressions.py`. Run `& $py -B -m pytest -q skill/tests/test_review_regressions.py -k f06`.
- [ ] Confirm the baseline failure. Preview and dry run accept the existing file Done/z. The real command moves A before failing on B.
- [ ] Factor the ancestor check out of `validate_batch`. Resolve each relative path through `library_path`, inspect all existing components, reject links and check collisions between planned files and directories. Use the same checks for output, archive and restore targets. Keep a matching earlier archive eligible for reconciliation only with the matching intent.
- [ ] Check every eligible destination while building the operation list, before `discard_staging`, directory creation or any write. Call the same helper in preview, dry run and execution. Repeat immediately before publication to detect late changes. Report the source and blocking component. Preserve no-clobber publication and record genuine mid-operation interruptions.

**Implementation detail**

```python
from preflight import library_path

def checked_target(root, relative, *, portable=False):
    target = library_path(root, relative, portable=portable)
    for parent in target.parents:
        if parent.exists() and not parent.is_dir():
            raise ValueError(f"{relative} blocked by {parent}")
    if target.exists() and not target.is_file():
        raise ValueError(f"destination is not a file: {target}")
    return target
```

- [ ] Inject the blocker once before preview and once after verification. Require an unchanged source tree and blocker, no new archive file, and no move intent. Remove the blocker in the fixture and confirm both subpaths archive successfully.
- [ ] Rerun `& $py -B -m pytest -q skill/tests/test_review_regressions.py -k f06` and `& $py -B -m pytest -q skill/tests/test_archive_done.py`. Expect all selected tests to pass on the applicable platform.
- [ ] Run the full suite and diff check, then commit the scoped changes as `fix: Validate archive destinations before the first move`.

### F07 · Preserve modification times and hold unsupported stream data

**Files** — `S/archive_metadata.py`, `S/publish.py`, `S/preview.py`, `S/archive_done.py`, `S/audit_done.py`, `S/recover.py`, `T/test_archive_done.py`

- [ ] Add regression F07 from Appendix B to `skill/tests/test_review_regressions.py`. Run `& $py -B -m pytest -q skill/tests/test_review_regressions.py -k f07`.
- [ ] Confirm the baseline failure. Archive accepts an NTFS annotation it cannot preserve. An ordinary file’s modification time changes.
- [ ] Adopt the conservative first-release policy. Leave Windows originals with named data streams in place. At preview explain how to choose `hold`, `copy_only` or retain mode. Block archive approval when enumeration fails or reports any stream besides `::$DATA`. Keep ordinary PDF cleanup available in retain mode.
- [ ] In `archive_metadata.py`, wrap Windows `FindFirstStreamW`, `FindNextStreamW` and `FindClose` with `ctypes.WinDLL` and explicit argument and return types. Handle the invalid handle sentinel at pointer width, distinguish normal end of enumeration from errors and always close a valid handle. Isolate Windows imports. Test an empty list, a named stream, an enumeration error and a stream added after preview.
- [ ] Capture `st_mtime_ns` and stream status at archive preflight. Recheck before retirement and on the private retired entry before unlinking, including interrupted retirement. If the last check fails, preserve the private original and surface its exact path. Record the timestamp in the archive intent and completion event. Set and verify it on the staged archive and restored copy, then compare the published files in audit. Keep metadata handling out of ordinary tagging.

**Implementation detail**

```python
import os

def preserve_mtime(staged, expected_ns):
    os.utime(staged, ns=(staged.stat().st_atime_ns, expected_ns))
    if staged.stat().st_mtime_ns != expected_ns:
        raise ValueError(f"destination cannot preserve modification time: {staged}")
```

- [ ] Test NTFS locally and on Windows CI. Verify that named streams survive at source with no eligible move. Test timestamps on Windows and Linux, including an unrepresentable value that blocks retirement. Document in `skill/references/conventions.md` that main-file bytes and modification time are covered. ACLs, creation time and arbitrary filesystem metadata are outside the guarantee.
- [ ] Rerun `& $py -B -m pytest -q skill/tests/test_review_regressions.py -k f07` and `& $py -B -m pytest -q skill/tests/test_archive_done.py`. Expect all selected tests to pass on the applicable platform.
- [ ] Run the full suite and diff check, then commit the scoped changes as `fix: Preserve modification times and hold unsupported stream data`.

## Gate B · Recovery and evidence

### F04 · Enforce the verification contract before audit or archive

**Files** — `S/verification_run.py`, `S/audit_done.py`, `S/archive_done.py`, `S/verify.py`, `T/test_audit_done.py`

- [ ] Add regression F04 from Appendix B to `skill/tests/test_review_regressions.py`. Run `& $py -B -m pytest -q skill/tests/test_review_regressions.py -k f04`.
- [ ] Confirm the baseline failure. A clean row marked copied is accepted from either an alternate JSON file or the canonical file.
- [ ] Extend `report_index` to validate action, outcome, boolean success, problems, plan, run ID, path, source hash, output proof and cardinality. Require a list of string diagnostics. Validate the field and observed-value maps. Reject a successful held row, empty failure diagnostics, any reported success with problems and any mismatch with publication evidence.
- [ ] Under the run lock require the recorded verification file for both command entry points. Compare the actual supplied rows with recorded data for imported calls. Reject contradictions before changing `audit.json` or moving files. Preserve diagnostic audit for valid failed or held rows and prevent archival of the whole failed batch.

**Implementation detail**

```python
SUCCESS = {"clean": "verified", "copy_only": "copied", "review": "review", "duplicate": "duplicate"}

def consistent(row):
    action, outcome = row["action"], row["outcome"]
    problems = row["problems"]
    if not isinstance(problems, list) or any(not isinstance(p, str) or not p.strip() for p in problems):
        return False
    if row["ok"] is True:
        return action in SUCCESS and outcome == SUCCESS[action] and not problems
    return row["ok"] is False and bool(problems) and outcome == ("held" if action == "hold" else "failed")
```

- [ ] Derive expected original locations from approved action, mode and recorded transitions. A successful clean in archive mode requires a recorded archive or proven restoration. A failed recheck of a completed archive still requires checking the archive. Test reordered rows, duplicates, missing entries, wrong output hashes and a legitimate failed row.
- [ ] Rerun `& $py -B -m pytest -q skill/tests/test_review_regressions.py -k f04` and `& $py -B -m pytest -q skill/tests/test_audit_done.py`. Expect all selected tests to pass on the applicable platform.
- [ ] Run the full suite and diff check, then commit the scoped changes as `fix: Enforce the verification contract before audit or archive`.

### F02 · Keep verification history usable across rechecks and interruptions

**Files** — `S/verification_history.py`, `S/run_state.py`, `S/verification_run.py`, `S/verify.py`, `S/archive_done.py`, `S/recover.py`, `S/audit_done.py`, `S/report.py`, `T/test_run_state.py`, `T/test_cli.py`

- [ ] Add regression F02 from Appendix B to `skill/tests/test_review_regressions.py`. Run `& $py -B -m pytest -q skill/tests/test_review_regressions.py -k f02`.
- [ ] Confirm the baseline failure. Restore fails after a new failed verification. Verification fails when the last archive completion is missing.
- [ ] Implement schema 2 and the compatibility rules above. Under `run_lock`, write each completed attempt once to `verifications/<attempt_id>.json` with a fresh UUID, UTC time, run ID, plan digest and all rows. Use staged exclusive publication. Append `verification_completed` with its ID and digest to the event history, then atomically refresh the existing `verify_report.json` array. The event is the commit point. Preserve older attempts, including failures.
- [ ] Resolve the latest committed attempt by event sequence. For the new schema use `Events.add("", "verification_completed", attempt_id=record["attempt_id"], verification_sha256=digest)` with the record digest and the empty source reserved for run-wide events. Validate the snapshot digest before use and compare the canonical array to its rows. Ignore an unpublished orphan snapshot. On a stale projection fail closed and offer explicit reconstruction from the last committed record under lock. Never convert an untrusted edited report into authority. Use exclusive creation for events and reject missing intermediate sequence numbers or reused IDs.
- [ ] Pin the successful attempt ID and digest to `archive_intent` and `archived` alongside the source identity. Require the current passing attempt for any new move. For a missing source with a valid intent and matching archive, verify against the archive even before the completion event exists. Completion still requires matching published output and the recorded proof. Retain any conflicting copies.
- [ ] Separate restore from current cleanup success. Validate the pinned proof, approved entry, archive event, live archive identity, metadata and vacant target. Permit an intact original to be restored even when the latest cleanup check fails. Keep that failure visible. Do not recreate a cleaned file as a side effect of restore.

**Implementation detail**

```python
from run_state import plan_digest
from uuid import uuid4
from datetime import datetime, timezone

def verification_record(config, digest, rows):
    record = {"attempt_id": uuid4().hex, "run_id": config["run_id"],
              "plan_sha256": digest, "rows": rows,
              "checked_at": datetime.now(timezone.utc).isoformat()}
    return record, plan_digest(record)
```

- [ ] Inject interruptions before and after the attempt event, canonical refresh, archive publication, retirement and completion event. Run status, verification, resume twice and restore twice. Include a missing or edited immutable attempt, which must fail closed, and a schema 1 archive with a known-good original.
- [ ] Rerun `& $py -B -m pytest -q skill/tests/test_review_regressions.py -k f02` and `& $py -B -m pytest -q skill/tests/test_run_state.py skill/tests/test_cli.py`. Expect all selected tests to pass on the applicable platform.
- [ ] Run the full suite and diff check, then commit the scoped changes as `fix: Keep verification history usable across rechecks and interruptions`.

### F03 · Make restoration durable across resume and direct archive

**Files** — `S/reconcile.py`, `S/recover.py`, `S/archive_done.py`, `S/audit_done.py`, `S/apply.py`, `S/run_state.py`, `T/test_run_state.py`, `T/test_cli.py`

- [ ] Add regression F03 from Appendix B to `skill/tests/test_review_regressions.py`. Run `& $py -B -m pytest -q skill/tests/test_review_regressions.py -k f03`.
- [ ] Confirm the baseline failure. Status incorrectly reports PENDING for a restored book with no archive and PUBLISHED for a missing retained original.
- [ ] Create a read-only reconciliation function shared by status, resume, archive and audit. Use operation order, expected hashes, recorded output ownership and observed paths. Separate original location from cleaned-output health. A read failure is a conflict. Classify a missing retained original as a conflict even when its output still matches.
- [ ] Treat completed restore as the expected state for both copies. If either copy disappears or changes, block any automatic move and name the conflicting path. A valid restore intent with both matching copies can complete only its bookkeeping. Two matching copies during an ordinary interrupted archive require manual review. Permit a new move of a restored original only in a newly approved run.

**Implementation detail**

```python
def original_state(*, retained, restored, intent, source, archive, expected):
    if not expected:
        return "held"
    if restored:
        return "restored" if source == archive == expected else "conflict"
    if retained:
        return "retained" if source == expected else "conflict"
    if intent and archive == expected:
        if source is None:
            return "archived"
        return "both_present" if source == expected else "conflict"
    return "pending" if source == expected and archive is None else "conflict"
```

- [ ] Run one batch reconciliation under the mutation lock before acting. Revalidate at each write and avoid nested acquisition by factoring locked helpers. Ensure status remains read-only and exits nonzero on conflicts. Check repeated resume, direct archive and a second process competing for the same lock. No conflicting source or archive may change.
- [ ] Rerun `& $py -B -m pytest -q skill/tests/test_review_regressions.py -k f03` and `& $py -B -m pytest -q skill/tests/test_run_state.py skill/tests/test_cli.py`. Expect all selected tests to pass on the applicable platform.
- [ ] Run the full suite and diff check, then commit the scoped changes as `fix: Make restoration durable across resume and direct archive`.

### F05 · Bind each audit to its verification attempt and event sequence

**Files** — `S/audit_done.py`, `S/report.py`, `S/make_audit_html.py`, `S/run_state.py`, `T/test_report.py`, `T/test_make_audit_html.py`

- [ ] Add regression F05 from Appendix B to `skill/tests/test_review_regressions.py`. Run `& $py -B -m pytest -q skill/tests/test_review_regressions.py -k f05`.
- [ ] Confirm the baseline failure. New diagnostics display zero verified outputs and a passing audit together.
- [ ] Persist `attempt_id`, `verification_sha256`, `event_sequence` and UTC `audited_at` with run and plan in `audit.json`. Capture the sequence after reconciliation while holding the run lock. Keep the time of the last passing audit available. Every verification gets a distinct attempt even for byte-identical results.
- [ ] Load manifest, current verification, event history and audit once under the same lock in `report_inputs`. Return the validated audit state to both renderers. Remove their independent second reads. Treat a different run or plan as invalid. Show `Re-audit required` and the previous timestamp for stale evidence. Label legacy or absent evidence explicitly. Do not present the old success headline.

**Implementation detail**

```python
def audit_current(audit, attempt_id, digest, sequence):
    return (audit.get("attempt_id") == attempt_id
            and audit.get("verification_sha256") == digest
            and audit.get("event_sequence") == sequence)
```

- [ ] Exercise re-verification with unchanged bytes, a failed check, partial movement, restoration, missing audit and successful re-audit. Verify Markdown and HTML agree on current counts, timestamps and next command. State the as-of time so an external change without a new event cannot be mistaken for a live file check.
- [ ] Rerun `& $py -B -m pytest -q skill/tests/test_review_regressions.py -k f05` and `& $py -B -m pytest -q skill/tests/test_report.py skill/tests/test_make_audit_html.py`. Expect all selected tests to pass on the applicable platform.
- [ ] Run the full suite and diff check, then commit the scoped changes as `fix: Bind each audit to its verification attempt and event sequence`.

## Gate C · Proposal quality

### F08 · Keep incidental identifiers out of proposed metadata

**Files** — `S/scan_ids.py`, `S/build_manifest.py`, `S/lookup_isbn.py`, `S/preflight.py`, `S/preview.py`, `T/test_scan_ids.py`, `T/test_build_manifest.py`, `T/test_lookup_isbn.py`

- [ ] Add regression F08 from Appendix B to `skill/tests/test_review_regressions.py`. Run `& $py -B -m pytest -q skill/tests/test_review_regressions.py -k f08`.
- [ ] Confirm the baseline failure. A recommendation supplies the proposed ISBN without evidence that it belongs to this edition.
- [ ] Record the bounded surrounding lines, page, label and source digest for each finding, including split numbers. Keep context local. Distinguish imprint evidence, bibliographies, adverts, recommendations, unknown context and conflicts. Treat phrase matching only as a warning. Preserve all candidates in evidence without assigning a writable ISBN on the strength of a checksum alone.
- [ ] Promote a single document candidate only with positive edition evidence or explicit curation. A corroborating provider must match the returned identifier, observed title, creator and supplied edition. Require a recorded reason for an ambiguous manual choice. Preserve unresolved contradictions for review. A discarded citation alone cannot classify a scan as a book.

**Implementation detail**

```python
def finding_context(lines, line):
    index = line - 1
    if not 0 <= index < len(lines):
        raise ValueError("identifier line outside extracted text")
    return " ".join(s.strip()[:240] for s in lines[max(0, index-1):index+2])
```

- [ ] Revise the bare-label expectation in `T/test_build_manifest.py` to require corroboration. Test one positive imprint, a recommendation, bibliography, an ISBN-10 equivalent, a conflicting edition and an offline manual selection. Keep explicit manually curated identifiers in existing manifests readable. Show candidate and accepted values separately in preview.
- [ ] Rerun `& $py -B -m pytest -q skill/tests/test_review_regressions.py -k f08` and `& $py -B -m pytest -q skill/tests/test_scan_ids.py skill/tests/test_build_manifest.py skill/tests/test_lookup_isbn.py`. Expect all selected tests to pass on the applicable platform.
- [ ] Run the full suite and diff check, then commit the scoped changes as `fix: Keep incidental identifiers out of proposed metadata`.

### F09 · Merge generated magazine tags without erasing existing markers

**Files** — `S/build_manifest.py`, `S/metadata.py`, `S/verify.py`, `S/preflight.py`, `S/preview.py`, `S/report.py`, `T/test_metadata_pdf.py`, `T/test_verify.py`

- [ ] Add regression F09 from Appendix B to `skill/tests/test_review_regressions.py`. Run `& $py -B -m pytest -q skill/tests/test_review_regressions.py -k f09`.
- [ ] Confirm the baseline failure. The generated T3 proposal replaces science, personal and the existing ISSN with T3.
- [ ] Have the builder set `keyword_mode=merge` for generated magazine tags. Support an explicit `replace` choice in edited schema 2 proposals. Show each store’s old tags, proposed tags and exact removals before approval. Reject unknown modes. Keep the legacy low-level writer contract when no mode is supplied outside a managed run.
- [ ] Read Info and XMP independently. Append unique proposed tags while preserving each store’s prior wording and order. Apply `keywords_with_issn` to each result and retain existing ISSNs unless explicitly removed in a displayed replacement. Never infer permission to remove a marker just from a nonempty keywords field.

**Implementation detail**

```python
def merged_tags(existing, additions):
    values, seen = [], set()
    for token in (existing + ";" + additions).split(";"):
        token = token.strip()
        if token and token.casefold() not in seen:
            values.append(token)
            seen.add(token.casefold())
    return "; ".join(values)
```

- [ ] Verify membership and ISSN multiplicity against the two original stores independently of the writer. Report preserved, added and explicitly removed markers. Test disjoint XMP and Info keywords, a repeated run, case variants and explicit replacement. Inspect raw PDF metadata in addition to the shared reader.
- [ ] Rerun `& $py -B -m pytest -q skill/tests/test_review_regressions.py -k f09` and `& $py -B -m pytest -q skill/tests/test_metadata_pdf.py skill/tests/test_verify.py`. Expect all selected tests to pass on the applicable platform.
- [ ] Run the full suite and diff check, then commit the scoped changes as `fix: Merge generated magazine tags without erasing existing markers`.

### F10 · Preserve structured EPUB creators through approval and readback

**Files** — `S/build_manifest.py`, `S/preflight.py`, `S/metadata.py`, `S/verify.py`, `S/dedupe.py`, `S/preview.py`, `S/report.py`, `T/test_metadata_epub.py`, `T/test_build_manifest.py`, `T/test_verify.py`

- [ ] Add regression F10 from Appendix B to `skill/tests/test_review_regressions.py`. Run `& $py -B -m pytest -q skill/tests/test_review_regressions.py -k f10`.
- [ ] Confirm the baseline failure. A corporate name containing an ampersand is split into two confirmed creators.
- [ ] Carry the ordered EPUB author list from inventory into `authors`. Retain `author` as a legacy display string joined with semicolons. Use arrays for writing, verification and duplicate comparisons. Generate filename display strings separately. Show one author per line in preview and preserve the existing author IDs and role refinements during edits.
- [ ] Validate a supplied list of nonempty names. Reject inconsistent simultaneous edits to `author` and `authors` with guidance to synchronize the fields. For string-only legacy proposals preserve existing creator boundaries when the display value matches the source, otherwise use the documented legacy parsing rules and flag ambiguity before approval.

**Implementation detail**

```python
def checked_authors(row):
    authors = row["authors"]
    if not isinstance(authors, list) or any(not isinstance(a, str) or not a.strip() for a in authors):
        raise ValueError("authors must contain nonempty names")
    if "author" in row and row["author"] != "; ".join(authors):
        raise ValueError("author display differs from the authors list")
    return list(authors)
```

- [ ] Have `_update_epub_creators` consume the ordered names directly. Compare independently read creator elements to approved structured names. Test one company, two people, raw EPUB 2 creator roles and EPUB 3 refinements, including a translator and unchanged creator IDs.
- [ ] Rerun `& $py -B -m pytest -q skill/tests/test_review_regressions.py -k f10` and `& $py -B -m pytest -q skill/tests/test_metadata_epub.py skill/tests/test_build_manifest.py skill/tests/test_verify.py`. Expect all selected tests to pass on the applicable platform.
- [ ] Run the full suite and diff check, then commit the scoped changes as `fix: Preserve structured EPUB creators through approval and readback`.

### F11 · Bind rendered page evidence to preview and approval

**Files** — `S/render_pages.py`, `S/preview.py`, `S/run_state.py`, `S/apply.py`, `T/test_render_pages.py`, `T/test_cli.py`

- [ ] Add regression F11 from Appendix B to `skill/tests/test_review_regressions.py`. Run `& $py -B -m pytest -q skill/tests/test_review_regressions.py -k f11`.
- [ ] Confirm the baseline failure. Replacing an image still allows approval with the old digest.
- [ ] Use one validated image list for the JSON payload and HTML links. Check source path and hash, page number, render settings, relative path, unique page identity and actual PNG digest. Resolve under the per-source directory with `library_path`. A missing or mismatched referenced image must produce a conflict and no link.
- [ ] Include the ordered image descriptors in the schema 2 approval digest. Rebuild and hash them before approval and first publication. Reject removed or added records, changed render settings and modified images even when the source PDF still matches. Require rendered evidence only for rows that actually cite or display it.

**Implementation detail**

```python
from common import sha256_file
from preflight import library_path

def checked_image(folder, page):
    path = library_path(folder, page["file"])
    if path.suffix.lower() != ".png" or not path.is_file() or sha256_file(path) != page["sha256"]:
        raise ValueError(f"rendered evidence changed: {path}")
    return {key: page[key] for key in ("page", "file", "sha256")}
```

- [ ] After approval validate the frozen descriptors in `approved.json` when reconstructing the plan. Do not make later audit, status or restore depend on a disposable image cache. Test missing files, edited image and sidecar together, regenerated DPI, duplicate source basenames, no images and restoration after preview cache removal.
- [ ] Rerun `& $py -B -m pytest -q skill/tests/test_review_regressions.py -k f11` and `& $py -B -m pytest -q skill/tests/test_render_pages.py skill/tests/test_cli.py`. Expect all selected tests to pass on the applicable platform.
- [ ] Run the full suite and diff check, then commit the scoped changes as `fix: Bind rendered page evidence to preview and approval`.

## Gate D · Installation

### F12 · Protect customized agents in standalone and linked upgrades

**Files** — `S/install_agents.py`, `tools/update_skill.py`, `T/test_install_agents.py`, `UPDATE-PROMPT.md`

- [ ] Add regression F12 from Appendix B to `skill/tests/test_review_regressions.py`. Run `& $py -B -m pytest -q skill/tests/test_review_regressions.py -k f12`.
- [ ] Confirm the baseline failure. Standalone V2 activation overwrites an edited agent and reports success.
- [ ] Set `protect_existing=True` by default. Add `--previous-source` for a pristine prior agents directory in the linked workflow. Classify both destinations before staging. Permit fresh installation, identical content and replacement of known pristine prior bytes. Report modified files individually and stop the whole pair. Keep V1 skip behavior.
- [ ] Use the same comparison in dry run and mutation. Show `CONFLICT` and return a nonzero CLI result for an unresolved modification. Recheck hashes under the agent lock immediately before replacement and retain rollback on late drift. Resolve customizations through a user-reviewed merge or backup, with no implicit force option.

**Implementation detail**

```python
def agent_action(incoming, active, previous):
    if active.is_symlink() or (active.exists() and not active.is_file()):
        return "CONFLICT"
    if not active.exists():
        return "INSTALL"
    if active.read_bytes() == incoming.read_bytes():
        return "UNCHANGED"
    if previous and previous.is_file() and previous.read_bytes() == active.read_bytes():
        return "UPDATE"
    return "CONFLICT"
```

- [ ] Update the dry-run test and give the existing rollback tests separate pristine previous fixtures so they still reach the injected failure. Exercise standalone and copied upgrades, a conflict on the second agent, unchanged agents and discovery failure. Update `UPDATE-PROMPT.md` with the previous-source flag.
- [ ] Rerun `& $py -B -m pytest -q skill/tests/test_review_regressions.py -k f12` and `& $py -B -m pytest -q skill/tests/test_install_agents.py`. Expect all selected tests to pass on the applicable platform.
- [ ] Run the full suite and diff check, then commit the scoped changes as `fix: Protect customized agents in standalone and linked upgrades`.

### F13 · Reject incomplete packages independently of their bundled tests

**Files** — `tools/package_skill.py`, `tools/update_skill.py`, `tools/test_release.py`, `.github/workflows/tests.yml`, `README.md`, `SETUP-PROMPT.md`, `UPDATE-PROMPT.md`

- [ ] Add regression F13 from Appendix B to `tools/test_release.py`. Run `& $py -B -m pytest -q tools/test_release.py -k f13`.
- [ ] Confirm the baseline failure. Packaging succeeds with apply.py or the CLI regression suite removed.
- [ ] Commit an explicit, reviewed `REQUIRED_FILES` tuple containing the existing fixed resources plus every canonical runtime module and regression module, including the new modules above. Generate the initial list from the complete trusted checkout using the command below, then freeze it in `tools/package_skill.py`. Compare it in CI to the canonical file set. Never infer required membership from the candidate. Preserve `require_complete=False` solely for historical-version inspection.
- [ ] Validate both the candidate and the staged release before executing its tests. Add updater-owned subprocess checks using the candidate interpreter and an external working directory. Strip inherited `PYTHONPATH`, use `-B`, set timeouts and require successful CLI imports. Include an independent synthetic one-book retain-mode cycle and inspect the resulting audit, source and cleaned hashes. Never activate a release after a missing command, failed smoke check or empty test collection.

**Implementation detail**

```python
import os
import subprocess
import sys

def check_entrypoints(candidate, working):
    env = {k: v for k, v in os.environ.items() if k.upper() != "PYTHONPATH"}
    for name in ("inventory", "dedupe", "scan_ids", "lookup_isbn", "build_manifest",
                 "render_pages", "preview", "apply", "verify", "archive_done",
                 "audit_done", "recover", "report", "make_audit_html", "install_agents"):
        command = [sys.executable, "-B", str(candidate / "scripts" / (name + ".py")), "--help"]
        subprocess.run(command, cwd=working, env=env, check=True, capture_output=True, timeout=30)
```

```powershell
git ls-files -- skill/scripts/*.py skill/tests/*.py | ForEach-Object { $_ -replace '^skill/', '' } | Sort-Object
```

- [ ] Extend the parameterized missing-file test across the frozen inventory. Use a candidate with a present but broken import and one with a passing trivial test suite. Assert no discovery, activation, history replacement or agent changes. Keep the two-version rollback fixture and update the existing required-file fixtures to include the new list. Test the real qualification function separately from mocked discovery.
- [ ] Rerun `& $py -B -m pytest -q tools/test_release.py -k f13` and `& $py -B -m pytest -q tools/test_release.py`. Expect all selected tests to pass on the applicable platform.
- [ ] Run the full suite and diff check, then commit the scoped changes as `fix: Reject incomplete packages independently of their bundled tests`.

## Final qualification and rollback

- [ ] Update `skill/SKILL.md`, `skill/references/conventions.md`, `workflow/DESIGN.md`, `skill/agents/pdf-auditor.md` and `skill/agents/pdf-documenter.md`. Document schema 1 recovery, schema 2 records, held streams, visual evidence, author edits, report replacement and the exact stale-audit message. Include the status command in diagnostics using the absolute installed script and run paths, following `python "$scriptDir/recover.py" status --run-dir $runDir`.
- [ ] Run the following on Windows and Linux with Python 3.10 and 3.14 in separate fresh environments. Stop on any nonzero exit. The NTFS-specific check must run on a Windows filesystem with stream support. Also run the subprocess matrix in `.github/workflows/tests.yml` with spaces, Unicode paths and redirected output.

```powershell
& $py -m pip check
& $py -B -m pytest --collect-only -q
& $py -B -m pytest -q -p no:cacheprovider
& $py -B -m pytest -q skill/tests/test_cli.py skill/tests/test_review_regressions.py tools/test_release.py
$package = Join-Path $envDir 'Portable skill Δ'
& $py -B tools/package_skill.py --output $package
Push-Location -LiteralPath $envDir
try {
    & $py -B -m pytest -q -p no:cacheprovider "$package/pdf-cleanup/tests"
} finally {
    Pop-Location
}
git diff --check
git status --short
```

- [ ] Repeat the six-file PDF, EPUB, review, duplicate, MOBI and AZW3 run from `T/test_cli.py` in both modes. With Calibre absent expect two verified clean, two byte copies, one duplicate and one review. Exactly two originals move in archive mode and zero in retain mode. Confirm the complete output set, hashes and observed metadata with independent readers.
- [ ] Interrupt publication, verification, retirement and restoration in subprocesses at the boundaries named in gate B. Exercise status, verification and two resumes in different orders. Compare all user files, event sequences and resulting reports. New verification attempts may add evidence. Repeating recovery must never move a restored file or rewrite a completed output.
- [ ] Rehearse a schema 1 run from the baseline with a completed archive and another with an interrupted move. Confirm safe status, explicit recovery instructions and byte-preserving restore where proof exists. Ensure older tools refuse a schema 2 run without writing. Document any manual recovery cases.
- [ ] Rehearse copied and linked updates with two prior run histories, one customized agent, an incomplete candidate and injected discovery failure. Confirm the previous skill, Python environment, configuration, managed agents and histories are still usable. Record which OpenCode versions were live or simulated. Run an actual V2 check before claiming live V2 support.
- [ ] Save OS, Python and dependency versions, test totals, skipped checks, CLI exit statuses, before/after hashes and remaining limitations in the release notes. Require all 20 new cases to pass on Windows and all applicable cases on Linux, with no unexplained changes to files. A failed gate blocks promotion. Keep the last working installation and environment available. Preserve all new run evidence even if rolling back the installation. Do not ask an older tool to modify a newer run.

## Appendix A · Shared regression fixture

Create `skill/tests/test_review_regressions.py` with this fixture. Existing `skill/tests/conftest.py` supplies the scripts import path. All file mutation is limited to pytest's temporary paths.

```python
import contextlib
import io
import json
import os
from pathlib import Path

import pytest
import pymupdf

import apply, archive_done, audit_done, build_manifest, inventory, make_audit_html
import preview, recover, render_pages, report, verify

def call(module, *args, expect=0):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        code = module.main([str(v) for v in args])
    value = buf.getvalue().strip()
    if expect is not None and code != expect:
        raise RuntimeError((module.__name__, code, value))
    return code, value


def read(file):
    return json.loads(file.read_text(encoding="utf-8"))


def pdf(path, title="Title", body="Original", tags=""):
    with pymupdf.open() as doc:
        doc.new_page().insert_text((30, 40), body)
        doc.set_metadata({"title": title, "author": "Some Author", "keywords": tags})
        doc.save(path)


class Run:
    def __init__(self, root, name, mode="archive", file="a.pdf", title="Title", tags="", body="Original"):
        self.base = root / name
        src, output, done, self.run = [self.base / i for i in ("Input", "Output", "Done", "Run")]
        src.mkdir(parents=True)
        self.src, self.done = src / file, done / file
        pdf(self.src, title, body, tags)
        self.orig = self.src.read_bytes()
        self.man = self.run / "manifest.json"
        self.inv = self.run / "inventory.json"
        self.rep = self.run / "verify_report.json"
        self.audit = self.run / "audit.json"
        call(inventory, src, "--run-dir", self.run, "--output-root", output, "--done", done, "--archive-mode", mode)
        call(build_manifest, self.inv, "-o", self.man)
        self.row = read(self.man)[0]
        self.dst = output / self.row["dst"]

    def approve(self):
        call(preview, "--run-dir", self.run)
        call(preview, "--run-dir", self.run, "--approve", read(self.run / "preview.json")["digest"])

    def publish(self):
        self.approve()
        call(apply, self.man)
        call(verify, self.man)

    def archive(self):
        self.publish()
        call(archive_done, self.man, self.rep)
        call(audit_done, self.man, self.rep)
        assert self.done.read_bytes() == self.orig and not self.src.exists()

    def recover(self, action, *args):
        return call(recover, action, "--run-dir", self.run, *args, expect=None)
```

## Appendix B · Regression cases

Append F01 through F12 to the shared test module as their tasks start. Append F13 to `tools/test_release.py`. The identifiers follow the review numbering.

### F01 tests

```python
@pytest.mark.parametrize("html", [False, True])
def test_f01_standalone(tmp_path, html):
    r = Run(tmp_path, "reports", "retain")
    r.publish()
    call(audit_done, r.man, r.rep)
    history = r.base / "historical.json"
    history.write_bytes(r.man.read_bytes())
    module = make_audit_html if html else report
    args = [history, r.inv, r.rep] + ([r.audit] if html else [])
    target = r.dst if html else r.src
    before = target.read_bytes()
    code, _ = call(module, *args, "-o", target, expect=None)
    assert target.read_bytes() == before
    assert code != 0
```

### F02 tests

```python
def test_f02_restore_after_recheck(tmp_path):
    r = Run(tmp_path, "restore")
    r.archive()
    r.dst.rename(r.base / "aside.pdf")
    call(verify, r.man, expect=1)
    for flags in [(), ("--execute",), ("--execute",)]:
        assert r.recover("restore", "--src", r.src.name, *flags)[0] == 0
        assert r.src.exists() == bool(flags)
    assert r.src.read_bytes() == r.done.read_bytes() == r.orig
    assert not r.dst.exists()


def test_f02_interrupted(tmp_path):
    r = Run(tmp_path, "intent")
    r.archive()
    last = sorted((r.run / "events").glob("*.json"))[-1]
    assert read(last)["operation"] == "archived"
    last.rename(r.base / "withheld.json")
    call(verify, r.man)
    for _ in range(2):
        assert r.recover("resume")[0] == 0
    assert not r.src.exists() and r.done.read_bytes() == r.orig
    assert r.recover("restore", "--src", r.src.name, "--execute")[0] == 0
```

### F03 tests

```python
def test_f03_restored(tmp_path):
    r = Run(tmp_path, "restored")
    r.archive()
    assert r.recover("restore", "--src", r.src.name, "--execute")[0] == 0
    r.done.rename(r.base / "other.pdf")
    for op in ("status", "resume", "resume"):
        assert r.recover(op)[0] != 0
        assert r.src.read_bytes() == r.orig and not r.done.exists()
    assert call(archive_done, r.man, r.rep, expect=None)[0] != 0
    assert r.src.read_bytes() == r.orig


def test_f03_retained(tmp_path):
    r = Run(tmp_path, "retained", "retain")
    r.publish()
    r.src.rename(r.base / "elsewhere.pdf")
    assert r.recover("status")[0] != 0
```

### F04 tests

```python
@pytest.mark.parametrize("canonical", [False, True])
def test_f04_contradiction(tmp_path, canonical):
    r = Run(tmp_path, "audit")
    r.publish()
    rows = read(r.rep)
    rows[0]["outcome"] = "copied"
    path = r.rep if canonical else r.run / "other.json"
    path.write_text(json.dumps(rows), encoding="utf-8")
    assert call(audit_done, r.man, path, expect=None)[0] != 0
    assert not r.audit.exists()
    assert call(archive_done, r.man, path, expect=None)[0] != 0
    assert r.src.read_bytes() == r.orig
```

### F05 tests

```python
def test_f05_stale(tmp_path):
    r = Run(tmp_path, "stale")
    r.archive()
    r.dst.rename(r.base / "aside.pdf")
    call(verify, r.man, expect=1)
    for mod, suffix, extra in [(report, "md", []), (make_audit_html, "html", [r.audit])]:
        dst = r.run / "reports" / ("check." + suffix)
        call(mod, r.man, r.inv, r.rep, *extra, "-o", dst)
        text = dst.read_text(encoding="utf-8")
        assert "Re-audit required" in text and "Audit passed" not in text
        assert "0/1 outputs verified" in text
```

### F06 tests

```python
@pytest.mark.parametrize("late", [False, True])
def test_f06_archive_parent(tmp_path, late):
    src, out, done, run = [tmp_path / s for s in ("src", "out", "done", "run")]
    (src / "z").mkdir(parents=True)
    done.mkdir()
    pdf(src / "a.pdf", "One")
    pdf(src / "z/b.pdf", "Two")
    before = {p: p.read_bytes() for p in src.rglob("*.pdf")}
    man, rep = run / "manifest.json", run / "verify_report.json"
    call(inventory, src, "--run-dir", run, "--output-root", out, "--done", done)
    call(build_manifest, run / "inventory.json", "-o", man)
    if late:
        call(preview, "--run-dir", run)
        call(preview, "--run-dir", run, "--approve", read(run / "preview.json")["digest"])
        call(apply, man)
        call(verify, man)
    (done / "z").write_bytes(b"existing file")
    if late:
        codes = [call(archive_done, man, rep, *flags, expect=None)[0]
                 for flags in [("--dry-run",), ()]]
        assert all(codes)
    else:
        assert call(preview, "--run-dir", run, expect=None)[0] != 0
    assert before == {p: p.read_bytes() for p in src.rglob("*.pdf")}
    assert not (done / "a.pdf").exists()
```

### F07 tests

```python
@pytest.mark.skipif(os.name != "nt", reason="Windows named streams")
def test_f07_stream(tmp_path):
    r = Run(tmp_path, "stream")
    stream = Path(str(r.src) + ":review-note")
    stream.write_bytes(b"annotation")
    assert call(preview, "--run-dir", r.run, expect=None)[0] != 0
    assert stream.read_bytes() == b"annotation"
    assert r.src.read_bytes() == r.orig


def test_f07_mtime(tmp_path):
    r = Run(tmp_path, "mtime")
    os.utime(r.src, (1000000000, 1000000000))
    stamp = r.src.stat().st_mtime_ns
    r.archive()
    assert r.done.stat().st_mtime_ns == stamp
    assert r.recover("restore", "--execute", "--src", r.src.name)[0] == 0
    assert r.src.stat().st_mtime_ns == stamp
```

### F08 tests

```python
def test_f08_recommendation(tmp_path):
    text = "Books you may also like: ISBN 9780486248981"
    r = Run(tmp_path, "isbn", body=text)
    assert r.row["isbn"] == ""
    assert any(e.get("value") == "9780486248981" and "also like" in e.get("context", "")
               for e in r.row["evidence"])
```

### F09 tests

```python
def test_f09_tags(tmp_path):
    r = Run(tmp_path, "issue", file="T3 - October 2016 UK.pdf",
            title="T3", tags="science; ISSN 0317-8471; personal")
    r.publish()
    with pymupdf.open(r.dst) as doc:
        tags = [s.strip() for s in doc.metadata["keywords"].split(";")]
    assert {"science", "personal", "T3"} <= set(tags)
    assert tags.count("ISSN 0317-8471") == 1
```

### F10 tests

```python
def test_f10_epub_creator(tmp_path):
    import zipfile
    from lxml import etree
    from test_metadata_epub import OPF, make_epub

    src, out, run = [tmp_path / s for s in ("src", "out", "run")]
    src.mkdir()
    make_epub(src, OPF.replace("Old Author", "Research &amp; Development Council"))
    man = run / "manifest.json"
    call(inventory, src, "--run-dir", run, "--output-root", out, "--archive-mode", "retain")
    call(build_manifest, run / "inventory.json", "-o", man)
    call(preview, "--run-dir", run)
    call(preview, "--run-dir", run, "--approve", read(run / "preview.json")["digest"])
    call(apply, man)
    call(verify, man)
    with zipfile.ZipFile(out / read(man)[0]["dst"]) as book:
        opf = etree.fromstring(book.read("OPS/main.opf"))
    assert opf.xpath("//*[local-name()='creator']/text()") == ["Research & Development Council"]
```

### F11 tests

```python
def test_f11_preview_image(tmp_path):
    r = Run(tmp_path, "picture", "retain")
    pages = r.run / "pages"
    call(render_pages, r.src, "--source-path", r.src.name, "--pages", "1", "-o", pages)
    call(preview, "--run-dir", r.run)
    digest = read(r.run / "preview.json")["digest"]
    next(pages.rglob("*.png")).write_bytes(b"wrong picture")
    assert call(preview, "--run-dir", r.run, "--approve", digest, expect=None)[0] != 0
    assert not (r.run / "approved.json").exists()
```

### F12 tests

```python
def test_f12_custom_agent(tmp_path):
    from install_agents import install_agents
    from test_install_agents import make_agents

    bundled = make_agents(tmp_path)
    target = tmp_path / "installed"
    target.mkdir()
    custom = target / "pdf-auditor.md"
    custom.write_bytes(b"mine")
    with pytest.raises(OSError, match="local changes"):
        install_agents(bundled, target, "2.4.5")
    assert custom.read_bytes() == b"mine"
    assert not (target / "pdf-documenter.md").exists()
```

### F13 tests

```python
@pytest.mark.parametrize("missing", ["scripts/apply.py", "tests/test_cli.py"])
def test_f13_incomplete(tmp_path, missing):
    candidate = package_skill(tmp_path / "first")
    (candidate / missing).unlink()
    with pytest.raises(OSError, match=Path(missing).name):
        package_skill(tmp_path / "second", candidate)
    assert not (tmp_path / "second/pdf-cleanup").exists()
```
