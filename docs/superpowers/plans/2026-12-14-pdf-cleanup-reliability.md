# PDF Cleanup Reliability and Library Management Implementation Plan

> **For agentic workers** — Use the superpowers:executing-plans skill to implement this plan task by task. Track work with the checkboxes. Keep each change independently testable.

**Goal** — Give every inventoried ebook one explainable outcome, protect every original and make interrupted cleanups recoverable.

**Architecture** — Keep the portable skill, its existing Python commands and the human-curated JSON manifest. Share path checks, per-run evidence and format readers across commands. The human approves a preview, the scripts verify actual files, and an independent audit reconciles every path and hash.

**Tech stack** — Python 3.10+ as advertised, pathlib, hashlib, JSON, zipfile, PyMuPDF, pikepdf, lxml, optional Calibre, pytest, OpenCode and GitHub Actions.

---

## Delivery decisions

Baseline **5d972ea** on 14 December 2026. The packaged suite passed 81 tests in the review. A second copy of those tests caused 17 root collection errors. A mixed-format control run succeeded, yet two distinct books could pass every gate with only one cleaned file. Use the failure cases below as the release criteria.

| Milestone | User-visible outcome | Depends on | Exit test |
| --- | --- | --- | --- |
| A · Contain file loss, tasks 1–4 | Dry runs detect collisions before writing. Failed retries preserve prior files. | Current code | No original or previous output changes on any rejected batch. |
| B · Trust the cleaned copy, tasks 5–8 | Review items stay intact. PDF, EPUB and Kindle results say exactly what was checked. | A | Wrong content, missing fields and failed tools cannot produce a verified cleanup. |
| C · Recover and account for every file, tasks 9–12 | Approved previews, safe archive, resume, restore and consistent reports. | A and B | Restart every interrupted stage. Reconcile every original and output by hash. |
| D · Improve decisions and ship, tasks 13–16 | Better multilingual matching, bounded previews and an update that preserves history. | C for release. Identification work can start after A. | Packaged workflow passes on Windows and Linux, including a two-run upgrade rehearsal. |

**First deliverable** — Land the containment fixes with a temporary guard against stale archive reports. Use disposable libraries for development. Enable the automatic archive path in the release only after the archive and recovery tests in C pass. Keep a release candidate usable in copy-only mode if a format integration is still unqualified.

**Proposed defaults** — Preserve human approval and the existing archive-after-verification policy for successfully cleaned files. Display the archive choice in the preview. Keep review items, unresolved duplicates and Kindle copies with skipped metadata at source. Support the requested leave-in-place mode across the entire run. Keep restore explicit and preview it first.

## Finding coverage

| Review finding | Tasks | Regression to retain |
| --- | --- | --- |
| 1 · Output parent overwrites source | 2, 4 | A maps to B inside the source, both input hashes survive. |
| 2 · Alias collision | 2, 10 | Slash, case and Unicode aliases never satisfy two rows. |
| 3 · Failed retry loses output | 4, 11 | Interrupt copy, tag and publish, preserve prior bytes. |
| 4 · Stale verification authorizes archive | 1, 9–11 | Swap edition, destination, report or root between steps. |
| 5 · Review items get tagged | 5 | Damaged and ambiguous books pass through byte-for-byte. |
| 6 · Weak PDF verification | 6 | Wrong pages, identifiers in prose, missing ISSN and conflicting XMP fail. |
| 7 · False Kindle success | 8, 12 | Empty output, failed command and unavailable tool produce distinct outcomes. |
| 8 · Wrong EPUB package | 7 | Declared package wins, chapters survive, creator references resolve. |
| 9 · Early duplicate moves | 5, 9–10 | Inventory stays valid through approval. Both archive modes audit cleanly. |
| 10 · Windows log failure | 3, 11 | Redirected output with 东京.pdf cannot hide a completed operation. |
| 11 · History lost in updates | 3, 16 | Two run directories and existing agent files survive failed upgrade. |
| Before/after accuracy and keyword loss | 6, 12 | Preserved author and tags stay present. Counts use readback. |
| Invalid input, hashing and memory | 2–4, 7, 15 | Invalid root, locked file, malformed row and large book fixtures. |
| Identifier and naming accuracy | 13–14 | Adjacent ISBNs, edition suffixes, cross-script titles and conflicting evidence. |
| Preview collisions and scaling | 15 | Same basenames keep distinct previews. Early stop limits work. |
| Duplicate trees and dependency drift | 1, 16 | One collection, installable artifact, dependency and upgrade checks. |

## File ownership and compatibility

Paths below start at the repository root. In the tasks, **scripts/** and **tests/** always mean **skill/scripts/** and **skill/tests/**. Each new module has a single job.

| Files | Responsibility |
| --- | --- |
| `scripts/common.py`, `scripts/inventory.py`, new `scripts/preflight.py` | Streaming file identity, traversal, normalization and validation. |
| New `skill/scripts/run_state.py`, `preview.py` | Run directory, approval snapshot, event history and read-only preview. |
| `skill/scripts/apply.py`, new `publish.py` | Staging, verified publication and no-overwrite behavior. |
| `skill/scripts/metadata.py`, `verify.py`, new `epub_package.py` | Existing public writer functions, shared readback and EPUB package resolution. |
| `skill/scripts/archive_done.py`, `audit_done.py`, new `recover.py` | Archive eligibility, evidence reconciliation, resume and restore. |
| `skill/scripts/report.py`, `make_audit_html.py` | One observed result model rendered in Markdown and HTML. |
| `skill/scripts/build_manifest.py`, `dedupe.py`, `scan_ids.py`, `lookup_isbn.py`, `render_pages.py` | Candidate generation, evidence, human decisions and previews. |
| `skill/SKILL.md`, `skill/references/conventions.md`, `skill/agents/*.md` | Canonical instructions, data contract and independent review. |
| `workflow/`, root prompts, `skill/scripts/install_agents.py`, new `tools/package_skill.py` and `.github/workflows/tests.yml` | Development notes, compatibility, packaging, update and CI. |

## Run contract

Store records in a user-selected data folder outside the installation, source, output and archive. Use one directory per run. A fresh run gets a new ID and a dedicated output folder. An existing output folder can be resumed only against its recorded run.

```text
runs/<run_id>/
  run.json             schema_version, run_id, tool versions, resolved roots, archive_mode
  inventory.json       inputs, hashes, initial metadata and read errors
  manifest.json        editable decisions, compatible with the existing array
  preview.json         proposed names, actions, evidence, conflicts and space estimate
  approved.json        frozen decisions and digest of the displayed plan
  events/              ordered, immutable JSON records for attempted and finished actions
  verify_report.json   one result per planned source, including failures and skips
  audit.json           expected versus observed files, hashes and exceptions
  pages/               previews under a unique per-source directory
  reports/             preview.html, cleanup-report.md, audit-trail.html
```

Keep current fields. Extend each manifest row with `action`, `reason`, `source_sha256` and `evidence`. A path identifies an entry within a run. Two byte-identical originals at different paths each receive a row. Hash the approved configuration, sorted inventory path/hash pairs and full normalized manifest together. Keep the digest outside the hashed payload.

| Action | Output behavior | Verification outcome | Original |
| --- | --- | --- | --- |
| `clean` | Rename and tag a copy | `verified` after content and field readback | Archive if enabled and batch passes |
| `review` | Exact copy under `_REVIEW/` with reason | `review` after hash equality | Retain |
| `duplicate` | Exact copy under `_DUPLICATES-for-review/` with keeper reference | `duplicate` after hash equality | Retain pending resolution |
| `copy_only` | Preserve bytes with the approved new name | `copied` with metadata skipped | Retain |
| `hold` | Record unreadable input or unresolved conflict without writing | `held` | Retain and block archival |

A failed operation has outcome `failed`. Use `ok` for the success of the specified action, and `outcome` for its meaning. Only a verified clean qualifies for archival. Report pending review even if every planned copy succeeded. Once the action model is integrated, the CLI returns 0 when all requested actions succeeded, 1 for failed or incomplete operations and 2 for invalid input or configuration. An explicitly empty inventory is a distinct no-work result. It cannot authorize writes.

Existing array manifests remain readable. Map legacy `type=review` to review, import other rows as proposals, preserve unknown fields, refresh source hashes and display the imported decisions before approval. Legacy name-only verification reports remain readable as history. Require fresh verification before an archive can use them. Preserve command names and flags. Keep `apply_manifest` and `verify_manifest` importable for the existing library callers. The runner passes run context by keyword. Standalone calls without a run can produce a supervised copy and diagnostic verification, with no archive authority. Resolve run information from a sibling `run.json` or explicit `--run-dir`. Keep standalone read-only commands useful. A missing write prerequisite should print the exact recovery command.

## Proposed operator workflow

The entry points below describe the target interface. Run the skill from an external working directory. Choose the source, output, archive and run paths once during inventory. The examples use a disposable fixture tree and illustrate the approval boundary.

```powershell
$skillScripts = 'C:\LibraryTools\pdf-cleanup\scripts'
$runDir = 'C:\LibraryData\runs\sample-001'
python "$skillScripts\inventory.py" 'C:\Sample\Incoming' --run-dir $runDir --output-root 'C:\Sample\Clean' --done 'C:\Sample\Done' --archive-mode archive -o "$runDir\inventory.json"
python "$skillScripts\dedupe.py" "$runDir\inventory.json" -o "$runDir\exact.json" --csv "$runDir\exact.csv"
python "$skillScripts\scan_ids.py" "$runDir\inventory.json" --source 'C:\Sample\Incoming' -o "$runDir\ids.json"
python "$skillScripts\build_manifest.py" "$runDir\inventory.json" -o "$runDir\manifest.json"
```

Curate the proposed rows, confirm the identity evidence, run the second duplicate pass and resolve suggested matches. Preview once more after any edit.

```powershell
python "$skillScripts\dedupe.py" "$runDir\inventory.json" --manifest "$runDir\manifest.json" -o "$runDir\near.json" --csv "$runDir\near.csv"
python "$skillScripts\preview.py" --run-dir $runDir
python "$skillScripts\apply.py" "$runDir\manifest.json" --run-dir $runDir --dry-run
```

The preview outputs a digest alongside the action counts, path conflicts and intended moves. After the human approves that exact proposal, pass the approved digest to `preview.py --run-dir $runDir --approve`. Reuse the saved paths for apply, verify, archive and audit. Stop on any failing command. Use `recover.py status --run-dir $runDir` before resuming. With `--archive-mode retain`, go directly from verification to audit. The existing explicit root flags must agree with the snapshot if supplied.

## Implementation sequence

Run commands from the repository root in an isolated environment. Use generated fixtures under pytest's `tmp_path`. For each task, add the stated regression first, run the listed command to observe the documented failure, implement the change, rerun the command and run `python -m pytest skill/tests -q`. Commit the listed scope only after both pass. Suggested commit titles appear with each task.

### 1. Establish one test suite and contain unsafe archival

**Files** — `workflow/scripts/`, `workflow/tests/`, `workflow/agents/`, `workflow/README.md`, `workflow/WORKFLOW.md`, `README.md`, `skill/SKILL.md`, `.gitignore`, `scripts/archive_done.py`, `tests/test_archive_done.py`.

- [ ] Capture the current results using the commands below. Expect 81 passes per tree and root collection errors. Compare every tracked Python and agent source pair before retiring duplicates. Preserve any differences for review.
- [ ] Make `skill/` the only implementation, test and agent tree. Retain design history in `workflow/docs/`. Replace the development playbook and conventions with links to the canonical skill. Update the runner instructions to use copy-only containment until task 10. Keep legacy command paths using small launchers that resolve the canonical script by filename and forward arguments and exit status. Run them from another working directory in tests.
- [ ] Untrack only generated bytecode and ignore `__pycache__/`, `*.py[cod]`, `.pytest_cache/`, `.coverage` and `.venv/`. Confirm the 66 tracked cache files from the baseline are gone.
- [ ] Put a temporary guard in the archive CLI before its call to the move routine. Refuse mutation with exit 1 and explain that the report requires fresh verification. Retain dry-run visibility and label legacy rows ineligible. Exercise the CLI guard below. Keep the existing low-level move tests running to protect file layout and overwrite behavior. Task 10 moves the evidence checks into the shared function for all callers and replaces the guard with verified execution.
- [ ] Run `python -m pytest skill/tests/test_archive_done.py -q` and `python -m pytest --collect-only -q` after consolidation. Confirm root collection succeeds once and the CLI rejects a name-only report without touching the source. Commit `test: consolidate the portable suite and guard legacy archives`.

```powershell
python -m pytest skill/tests -q
python -m pytest workflow/tests -q
python -m pytest --collect-only -q
git ls-files "*.pyc"
```

```python
def test_legacy_report_cannot_move_originals(tmp_path):
    from archive_done import main
    from common import save_json

    source = make_tree(tmp_path)
    before = {p: p.read_bytes() for p in source.rglob("*.pdf")}
    plan = tmp_path / "manifest.json"
    report = tmp_path / "verify.json"
    save_json(manifest(), plan)
    save_json(verify_rows(), report)
    code = main([str(plan), str(report), "--source", str(source),
                 "--done", str(tmp_path / "done")])
    assert code == 1
    assert all(p.read_bytes() == data for p, data in before.items())
```

### 2. Validate every path and every row before writing

**Files** — new `scripts/preflight.py`, `scripts/common.py`, `scripts/apply.py`, `scripts/verify.py`, `scripts/audit_done.py`, `tests/test_apply.py`, `tests/test_verify.py`, `tests/test_common.py`.

- [ ] Replace the partial-success expectation in `test_apply_rejects_duplicate_dst`. Add this alias regression and a two-source parent-root case. Run `python -m pytest skill/tests/test_apply.py skill/tests/test_common.py skill/tests/test_verify.py -q`. Today the first target is written and alias destinations can both return OK.

```python
def test_alias_batch_writes_nothing(tmp_path):
    from shutil import copyfile
    source = make_src(tmp_path)
    copyfile(source / "sub/a.pdf", source / "b.pdf")
    rows = [entry(), dict(entry(), src="b.pdf", dst=r"Books\New Name.pdf")]
    output = tmp_path / "clean"
    for dry in (True, False):
        log = apply_manifest(rows, source, output, None, dry_run=dry)
        assert any(line.startswith("FAIL") for line in log)
        assert not output.exists()
```

- [ ] Centralize a pure whole-batch check. Resolve roots, reject equal or nested source/output in either direction, reject overlaps with run data, and forbid an archive ancestor of the source. Support an existing nested archive only when explicitly declared and excluded throughout traversal. Use the same keys for preview, apply, verify, archive and audit.

```python
from pathlib import Path
import unicodedata

def overlaps(left: Path, right: Path) -> bool:
    left, right = left.resolve(), right.resolve()
    return left == right or left in right.parents or right in left.parents

def destination_key(path: Path) -> str:
    return unicodedata.normalize("NFC", path.resolve().as_posix()).casefold()
```

- [ ] Use `safe_join` after checking required nonempty relative strings, permitted actions, metadata types, ISBN/ISSN shape, matching extensions and the portable filename rules. Reject reserved device names, trailing spaces/dots, traversal, absolute paths, repeated sources, aliased destinations, file/directory prefix collisions and links that change the intended file. Keep case-sensitive source names distinct on case-sensitive storage. Conservatively flag portable output aliases.
- [ ] Check all rows before directory creation. List every invalid row with its index and reason. Recheck resolved parents and existing files immediately before publication. Enforce the same boundary on user-supplied log, cache, preview and report paths so they cannot replace books.
- [ ] Exercise swapped row order, missing `src`, null `dst`, extension changes and a prior output. Assert identical dry-run conflicts, no output on validation failure and unchanged original hashes. Commit `fix: reject unsafe manifest batches before writes`.

### 3. Capture inventory, run history and Unicode-safe diagnostics

**Files** — `scripts/common.py`, `scripts/inventory.py`, new `scripts/run_state.py`, `scripts/apply.py`, `scripts/archive_done.py`, `tests/test_inventory.py`, new `tests/test_run_state.py`.

- [ ] Add the test below and a locked-file test using `monkeypatch` on the hash helper. Run `python -m pytest skill/tests/test_inventory.py skill/tests/test_run_state.py -q`. The baseline returns an empty success for a missing root and raises on a failed hash.

```python
def test_missing_source_is_an_error(tmp_path):
    import pytest
    with pytest.raises(FileNotFoundError):
        inventory_dir(tmp_path / "absent")
```

- [ ] Check directory existence and access, surface enumeration errors and distinguish an empty folder. Wrap stat, open and hash per file. Keep metadata parse errors separate from byte-read failures. A readable damaged book can be copied for review. A file without a reliable hash is held. Exclude declared archive paths consistently and detect size or modification changes during hashing.
- [ ] Stream SHA-256 and legacy MD5 in one pass. Keep `md5_file` compatible while switching new identity comparisons to SHA-256.

```python
import hashlib

def file_hashes(path):
    hashes = {"sha256": hashlib.sha256(), "md5": hashlib.md5(usedforsecurity=False)}
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            for digest in hashes.values():
                digest.update(block)
    return {key: value.hexdigest() for key, value in hashes.items()}
```

- [ ] Give inventory `--run-dir`, `--output-root`, `--done` and `--archive-mode archive|retain` options. When run context is present, load source, output and done defaults from it in each subsequent CLI. Require explicit roots otherwise. Validate writable record destinations before creating the run directory. Create run metadata once with an exclusive run ID. Persist UTF-8 JSON via a unique sibling temporary file, flush, sync and publish. Reserve replacement for mutable records owned by that run. Use numbered immutable events for intents and results, with a single-writer lock released by the OS on process exit. Keep an event's source, destination, run ID, operation, hashes, timestamp and diagnostics.
- [ ] Persist each result before printing. Make redirects tolerate unencodable characters with `sys.stdout.reconfigure(errors="backslashreplace")` when supported and preserve UTF-8 log bytes. At this step, test apply and the guarded archive refusal. In task 10 repeat with an eligible move. Run apply and archive in subprocesses with `PYTHONIOENCODING=cp1252`, capture stdout and check `东京.pdf` in the log. Inject a log failure and ensure a failed intent prevents mutation and a lost completion record is recoverable. Commit `feat: persist run identity and reliable file events`.

### 4. Stage, check and publish copies without overwriting

**Files** — new `scripts/publish.py`, `scripts/apply.py`, `scripts/metadata.py`, `scripts/verify.py`, `tests/test_apply.py`, `tests/test_verify.py`.

- [ ] Add the test below, inject a short copy followed by `OSError`, and simulate a competing process creating the final path after preflight. Run `python -m pytest skill/tests/test_apply.py skill/tests/test_verify.py -q`. The current retry overwrites existing bytes.

```python
def test_previous_result_survives_retry(tmp_path):
    source = make_src(tmp_path)
    output = tmp_path / "clean"
    dst = output / entry()["dst"]
    dst.parent.mkdir(parents=True)
    dst.write_bytes(b"previous result")
    log = apply_manifest([entry()], source, output, None)
    assert any(line.startswith("FAIL") for line in log)
    assert dst.read_bytes() == b"previous result"
```

- [ ] Stage under a unique directory beside the destination with the real format suffix. Verify the initial copy against inventory, tag the staged file, close handles, reopen, run the format check and record the expected output hash. Give PDF scratch files unique names inside staging. Keep the stage on the same volume as the final target.
- [ ] Publish the finished file with an atomic no-replace operation. One local-filesystem implementation follows. On filesystems without this capability return a clear failure and preserve the input. Qualify a supported no-replace alternative before enabling it there. A normal overwrite-capable rename after an existence check has a race.

```python
import os

def publish_new(staged, target):
    with staged.open("rb+") as stream:
        os.fsync(stream.fileno())
    os.link(staged, target)
```

- [ ] Record publish intent first, verify the final digest, then record completion. Retire only the owned staging path. On interruption after publication, task 11 reconciles the intent and both hashes. Remove the unconditional destination unlink from `apply.py`.
- [ ] Adjust `test_verify_normalizes_isbn10` to set the ISBN before the initial write or use a fresh output. Check success, permission denial, disk full, broken metadata, competing publishers and unchanged prior outputs. Commit `fix: publish verified copies without clobbering existing files`.

### 5. Make review and duplicate decisions explicit

**Files** — `scripts/build_manifest.py`, `scripts/dedupe.py`, `scripts/apply.py`, `scripts/verify.py`, `skill/SKILL.md`, `skill/references/conventions.md`, `tests/test_apply.py`, `tests/test_build_manifest.py`.

- [ ] Add this damaged-file test and a readable review fixture with an existing author. Run `python -m pytest skill/tests/test_apply.py skill/tests/test_build_manifest.py -q`. Current apply attempts metadata writes for both.

```python
def test_review_is_a_byte_copy(tmp_path):
    source = make_src(tmp_path)
    path = source / "sub/a.pdf"
    path.write_bytes(b"damaged scan")
    row = dict(entry(), type="review", action="review",
               reason="parse failed", dst="_REVIEW/sub/a.pdf")
    output = tmp_path / "out"
    apply_manifest([row], source, output, None)
    assert (output / row["dst"]).read_bytes() == path.read_bytes()
```

- [ ] Implement the action table. Route review, duplicate and copy-only through hash comparison without a metadata writer. Give duplicates a `keeper_src` that references a separate approved row. Preserve relative subdirectories inside review folders to disambiguate equal names. Reject cycles and missing keepers.
- [ ] Change both duplicate phases to emit recommendations and reasons only. Edit the manifest after curation and show proposed copies in the approval preview. Recheck source membership after both duplicate passes. Use a four-file fixture with one keeper, one exact duplicate, an ambiguous PDF and a damaged EPUB. Expect four distinct outputs, one eligible for archive. Commit `fix: protect review items and defer duplicate actions to approval`.

### 6. Verify PDF metadata and page content

**Files** — `scripts/metadata.py`, `scripts/verify.py`, `tests/test_metadata_pdf.py`, `tests/test_verify.py`.

- [ ] Add these tests to the respective modules. Run `python -m pytest skill/tests/test_metadata_pdf.py skill/tests/test_verify.py -q`. Today the original tag disappears and a missing ISSN passes.

```python
def test_issn_preserves_existing_tags(tmp_path):
    path = make_pdf(tmp_path)
    write_pdf_meta(path, {"keywords": "architecture"})
    write_pdf_meta(path, {"keywords": "", "issn": ["0737-8939"]})
    tags = read_pdf_meta(path)["meta"]["keywords"]
    assert "architecture" in tags and tags.count("ISSN 0737-8939") == 1
```

```python
def test_requested_issn_must_be_present(tmp_path):
    source, output, row = setup_clean(tmp_path)
    row["issn"] = ["0737-8939"]
    result = verify_manifest([row], source, output)[0]
    assert not result["ok"]
    assert any("issn" in p.casefold() for p in result["problems"])
```

- [ ] Read Info and XMP independently. Compare title, ordered creators, subject, keywords and ISSNs in both stores, ISBN in Info `/ISBN` and the XMP identifier collection, publisher in XMP. Normalize strings, lists and identifier URNs. Preserve unrelated identifiers, creator, producer and dates. Record unsupported requested fields as such. Merge ISSNs into each store's existing keywords when no replacement is requested. Retain the literal ISSN marker exactly once.
- [ ] Replace raw byte searches with parsed field checks. Bind the final file to its recorded digest. For metadata-only rewrites compare page count, dimensions, rotation and a per-page rendering fingerprint under the same rendering settings, processing one page at a time. For oversized pages use bounded tiles. Detect changed text layers separately. Record the check actually completed. Failed or unavailable content checks route to review. Close both documents on every failure.
- [ ] Exercise another book with the same title/page count, swapped middle pages, image-only PDFs, an ISBN found only in subject text, missing XMP values, empty passwords versus locked files, non-ASCII creators and repeated tagging. A valid PDF retains all page fingerprints. Commit `fix: validate PDF content and both metadata stores`.

### 7. Follow the EPUB container and preserve reading content

**Files** — new `scripts/epub_package.py`, `scripts/metadata.py`, `scripts/verify.py`, `tests/test_metadata_epub.py`, `tests/test_verify.py`.

- [ ] Upgrade `make_epub` and the existing ampersand and multiple-creator tests to use a real container, primary OPF, manifest, spine and XHTML chapter. Keep the old minimal files as negative fixtures. Add a decoy OPF before the primary package. Run `python -m pytest skill/tests/test_metadata_epub.py skill/tests/test_verify.py -q`. The current parser chooses the decoy and accepts missing chapters.

```python
def test_epub_full_title_and_chapter(tmp_path):
    from verify import verify_manifest
    source, output = tmp_path / "src", tmp_path / "out"
    source.mkdir()
    output.mkdir()
    book = make_epub(source)
    target = output / book.name
    target.write_bytes(book.read_bytes())
    write_epub_meta(target, {"title": "Atlas: Europe"})
    row = {"src": book.name, "dst": book.name, "title": "Atlas: Asia"}
    assert not verify_manifest([row], source, output)[0]["ok"]
    row["title"] = "Atlas: Europe"
    assert verify_manifest([row], source, output)[0]["ok"]
    with zipfile.ZipFile(target) as archive:
        package = archive.read("OPS/main.opf")
    with zipfile.ZipFile(target, "w") as archive:
        archive.writestr("OPS/main.opf", package)
    assert not verify_manifest([row], source, output)[0]["ok"]
```

- [ ] Resolve `META-INF/container.xml` rootfile paths relative to archive root. Set the positive fixture's package to `OPS/main.opf`. Reject ambiguous renditions without an explicit selection, duplicate member names and invalid paths. Resolve manifest hrefs relative to the chosen package. Validate mimetype first and stored, ZIP integrity, required local resources, nonempty spine and all spine references.
- [ ] Edit the primary title and author elements in place. Preserve IDs, contributor roles, refinements, language, UUID and unrelated identifiers. Map EPUB 2 roles and EPUB 3 references separately. Keep non-author contributors. Route ambiguous creator remapping to review. Update modification metadata where required by format.
- [ ] Stream unedited members into a staged archive, preserving member metadata and archive comments. Compare the names and uncompressed hashes of every unedited member. Compare the package manifest and reading order independently. Check the complete normalized title, subtitle, requested fields and exact identifiers. Test missing source, orphaned role, changed image, missing chapter, bad CRC and a valid EPUB 3 with multiple creators. Commit `fix: preserve declared EPUB package and verify all reading resources`.

### 8. Make Kindle outcomes honest

**Files** — `scripts/metadata.py`, `scripts/apply.py`, `scripts/verify.py`, new `tests/test_kindle.py`, `tests/test_metadata_epub.py`.

- [ ] Add the empty-file case and simulate an absent executable, exit 5, timeout, a successful write with wrong readback and successful metadata readback. Run `python -m pytest skill/tests/test_kindle.py skill/tests/test_metadata_epub.py -q`. Empty output currently passes.

```python
def test_empty_kindle_never_verifies(tmp_path):
    from verify import verify_manifest
    source, output = tmp_path / "src", tmp_path / "out"
    source.mkdir()
    output.mkdir()
    (source / "a.azw3").write_bytes(b"input")
    (output / "a.azw3").write_bytes(b"")
    row = {"src": "a.azw3", "dst": "a.azw3", "action": "copy_only"}
    assert not verify_manifest([row], source, output)[0]["ok"]
```

- [ ] Resolve the explicit executable first, otherwise search PATH. Test missing tools deterministically by patching discovery. An invalid explicit path is a configuration error. Preview copy-only behavior when unavailable. If capability changes after approval, stop and regenerate the affected proposal.
- [ ] Add timeouts, capture diagnostics, record the tool exit status in the diagnostics and use a single terminal event per action. Check file type, nonzero size, SHA-256 equality for byte copies and a successful Calibre reopen and metadata export for tagged books. Compare normalized requested title, creators, publisher, ISBN, date, comments and tags. A missing tool cannot establish format readability. Label its result as a copy and retain the original.
- [ ] Exercise both MOBI and AZW3 with generated, readable samples on a Calibre-equipped runner. Keep simulated failures in the ordinary offline suite. Require actual readback evidence before claiming Kindle tagging support in a release. Commit `fix: distinguish verified Kindle metadata from byte copies and failures`.

### 9. Preview and bind human approval to the exact run

**Files** — new `scripts/preview.py`, `scripts/run_state.py`, `scripts/preflight.py`, `scripts/apply.py`, `skill/SKILL.md`, new `tests/test_preview.py`.

- [ ] Add the digest test below and a subprocess check that the preview leaves all library paths untouched. Run `python -m pytest skill/tests/test_preview.py -q`. The baseline lacks a frozen approval record.

```python
def test_decision_change_invalidates_approval():
    from run_state import plan_digest
    original = {"archive_mode": "archive", "entries": [{"dst": "Books/A.pdf"}]}
    assert plan_digest(original) == plan_digest(dict(reversed(list(original.items()))))
    assert plan_digest(original) != plan_digest(dict(original, archive_mode="retain"))
    assert plan_digest(original) != plan_digest(dict(original, entries=[{"dst": "B.pdf"}]))
```

- [ ] Generate deterministic JSON and a local HTML preview with escaped paths, before/after metadata, evidence, keeper choices, conflicts, estimated bytes by volume and the intended location of every original. Lead with exceptions and totals by action. Include staging and archiving headroom in the estimate. Recheck actual free space before large writes.
- [ ] Freeze the normalized plan only after the existing human approval step. Record the exact preview digest approved through `preview.py --approve <digest>`. Compute the digest over the run ID, schema version, resolved roots, mode, tool capabilities, input snapshot and decisions. An agent records the user's approval once. A hash detects drift and cannot itself prove consent.

```python
import hashlib
import json

def plan_digest(payload):
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False,
                         allow_nan=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
```

- [ ] Require a matching approved snapshot at the mutating CLI boundary. Keep dry run available before approval. Verify every source before applying and again during copying. Reject missing or new source entries, duplicate IDs and changed facts. Exercise edits to author, action, archive mode, tool availability and same-name file replacement. Commit `feat: preview decisions and freeze the approved cleanup plan`.

### 10. Verify identity at archive time and independently audit outcomes

**Files** — `scripts/verify.py`, `scripts/archive_done.py`, `scripts/audit_done.py`, `skill/SKILL.md`, `tests/test_archive_done.py`, `tests/test_audit_done.py`, `skill/agents/pdf-auditor.md`.

- [ ] Build the success fixture from a real apply and verify run. Retain the task 1 negative test. Add a changed-source test, missing output, changed manifest, duplicate report rows in both orders, changed archive target and an existing conflicting done file. Run `python -m pytest skill/tests/test_archive_done.py skill/tests/test_audit_done.py -q`. A legacy report must still fail, and a current valid report should permit eligible moves.
- [ ] Extend verification rows with `run_id`, `plan_sha256`, normalized `src` and `dst`, `source_sha256`, `output_sha256`, `action`, `outcome`, `ok`, `problems`, `observed_before`, `observed_after` and field statuses. Validate row types and cardinality before building indices. The verification report must match the persisted apply evidence.
- [ ] Replace the temporary CLI guard with a shared evidence check for both CLI and imported callers. Restore the verified archive instructions. Reload the approved roots, including output. Refuse stale, partial or mixed-run reports before moving any file. Rehash source and output for the entire batch, then recheck the affected pair immediately before each move. Fail the batch on any failed or held action. Move only eligible originals. Record intent and the destination digest before retiring the source.

```python
def eligible(row, archive_mode):
    return (archive_mode == "archive" and row["action"] == "clean"
            and row["outcome"] == "verified" and row["ok"] is True
            and not row["problems"])
```

- [ ] Preserve source subfolders. For cross-volume moves, copy to owned staging in the archive, sync, compare hashes, publish exclusively, reopen and hash. Retire only the original matching the recorded file identity. If competing changes prevent a stable move, keep both and flag reconciliation. A crash can leave two copies, never a missing pair.
- [ ] Replace membership-only audit with unique mapping and fresh hash checks. Verify retained originals, archived originals, missing and unexpected outputs, wrong content, unprocessed inputs and archive conflicts. Keep preexisting unrelated archive entries informational. Include explicit nested-archive exclusion and both archive modes. Adjust the old partial-success test to require zero moves on a failed batch. Test post-verify truncation and changed done contents. Sample up to five available archived files independently, including small batches. Commit `fix: archive only verified file identities and reconcile every outcome`.

### 11. Resume interrupted work and restore archived originals

**Files** — new `scripts/recover.py`, `scripts/run_state.py`, `scripts/publish.py`, `scripts/archive_done.py`, new `tests/test_recover.py`.

- [ ] Write the decision tests below. Run `python -m pytest skill/tests/test_recover.py -q`. The baseline has no restart reconciliation. The helper takes a recorded hash and the two current digests, with `None` for a missing path. Read failures are explicit errors.

```python
def test_reconcile_archive_intent():
    from recover import archive_state
    assert archive_state("A", "A", None) == "pending"
    assert archive_state("A", None, "A") == "archived"
    assert archive_state("A", "A", "A") == "both_present"
    assert archive_state("A", "B", "A") == "conflict"
    assert archive_state("A", None, None) == "conflict"
```

- [ ] Expose `recover.py status`, `resume` and `restore` with `--run-dir`. Status is read-only. Require matching event intent, run, plan and verified output before recognizing a completed move. Recheck the plan against all expected locations, allowing already archived originals. Resume only pending work and reuse an existing publication only with matching digest and ownership evidence.

```python
def archive_state(expected, source, archived):
    if not expected:
        return "conflict"
    if archived == expected and source == expected:
        return "both_present"
    if archived == expected and source is None:
        return "archived"
    if source == expected and archived is None:
        return "pending"
    return "conflict"
```

- [ ] Leave both copies intact for `both_present` and report the decision required. Support restore as a preview by default and an explicit `restore --execute` to copy a verified archived original to its vacant former path. Retain archive and output. A matching restored file with recorded proof is idempotent. Refuse changed or occupied targets. Append a restoration event and audit it as a separate outcome.
- [ ] Interrupt immediately before and after publish, archive creation, source retirement and completion logging. Restart each case twice. Assert stable counts, no repeated writes to finished files, preserved newer sources and at least one intact original throughout. Test simultaneous resume attempts. Commit `feat: recover interrupted cleanups and restore originals safely`.

### 12. Generate both reports from observed evidence

**Files** — `scripts/report.py`, `scripts/make_audit_html.py`, `skill/agents/pdf-documenter.md`, `tests/test_report.py`, `tests/test_make_audit_html.py`.

- [ ] Add a report case for a requested but skipped ISBN, a preserved PDF author, an existing EPUB creator, a missing row and a mismatched run. Run `python -m pytest skill/tests/test_report.py skill/tests/test_make_audit_html.py -q`. Today both summaries count planned ISBNs.

```python
def test_copy_does_not_count_as_tagged():
    from report import summarize
    row = {"src": "book.azw3", "outcome": "copied", "ok": True,
           "observed_before": {}, "observed_after": {},
           "field_status": {"isbn": "skipped"}}
    counts = summarize([row])
    assert counts["copied"] == 1
    assert counts["isbn_added"] == 0
```

- [ ] Define `report.summarize(rows)` and a shared diff function for both renderers. First join the full manifest to validated verification, archive and audit results by run and source. Missing evidence is incomplete. Old reports with only `ok` show historical status and unknown field values. Show the actual denominator, including failed and held files.

```python
from collections import Counter

def summarize(rows):
    totals = Counter()
    for row in rows:
        totals[row["outcome"]] += 1
        if (row["ok"] is True and row["outcome"] == "verified"
                and row["field_status"].get("isbn") == "confirmed"
                and not row["observed_before"].get("isbn")
                and row["observed_after"].get("isbn")):
            totals["isbn_added"] += 1
    return totals
```

- [ ] Map creator/author, identifier/ISBN, publisher, dates, subject, keywords and ISSN consistently. Define field statuses `confirmed`, `preserved`, `skipped`, `unsupported`, `unknown` and `failed`. Separate added, changed and preserved values. Put failed and unresolved entries first with reason, evidence, file locations and the next valid operation. Escape HTML and Markdown table characters. Expose review and recovery totals in both reports.
- [ ] Compare both reports to an independent disk readback. Test empty and partial results, duplicate destinations, a failed audit and Unicode titles with pipes and ampersands. Diagnostic reports are useful after failure, but the batch cannot claim completion. Commit `fix: derive cleanup reports from verified metadata and file outcomes`.

### 13. Improve identifier precision and show the evidence

**Files** — `scripts/common.py`, `scripts/scan_ids.py`, `scripts/lookup_isbn.py`, `scripts/build_manifest.py`, `tests/test_common.py`, `tests/test_scan_ids.py`, `tests/test_lookup_isbn.py`.

- [ ] Add the regression below and provider fixtures without identifiers, with an equivalent ISBN-10 and with contradictory author or edition. Run `python -m pytest skill/tests/test_common.py skill/tests/test_scan_ids.py skill/tests/test_lookup_isbn.py -q`. Current code accepts retail codes and can miss adjacent ISBNs.

```python
def test_two_isbns_and_a_retail_code():
    text = "9780486248981\n9783945749401\n4006381333931"
    assert extract_ids(text)["isbn"] == ["9780486248981", "9783945749401"]
```

- [ ] Strip recognized ISBN labels, hyphens and spaces. Validate complete tokens, permitting X only in the final ISBN-10 position. Keep the current check digit conversion, require 978 or 979 for ISBN-13 and reject malformed inputs without exceptions. Scan complete line candidates first. Only join split fragments if they form one unambiguous valid number. Preserve page number and label. Validate printed ISSNs separately and flag conflicting candidates.
- [ ] Normalize both sides of provider comparisons. Require a matching returned identifier for a confirmed lookup, then check title, author and edition against the curated evidence. Store provider, normalized ID, page or record URL and decision reason. Treat missing provider IDs as unconfirmed. Keep timeout, no match and contradiction distinct. Revalidate legacy cache hits before confirmation. Use local responses in tests.
- [ ] Verify a second run reuses confirmed cached results, while offline identifiers still require document evidence. A conflicting hit stays visible for review. Commit `fix: validate identifiers and record edition evidence`.

### 14. Improve classification, Unicode matching and duplicate review

**Files** — `scripts/build_manifest.py`, `scripts/dedupe.py`, `scripts/preview.py`, `tests/test_build_manifest.py`, `tests/test_dedupe.py`.

- [ ] Add the following tests in their respective modules. Run `python -m pytest skill/tests/test_build_manifest.py skill/tests/test_dedupe.py -q`. Today the suffix is dropped and unrelated titles collapse to the author.

```python
def test_edition_label_survives_date_conversion():
    name = normalize_magazine("Weekly - August 31, 2016 Special Edition UK")
    assert "31 August 2016 Special Edition" in name
```

```python
def test_distinct_unicode_titles_keep_their_identity():
    inventory = [ent("a.pdf", "one"), ent("b.pdf", "two")]
    manifest = [
        {"src": "a.pdf", "title": "東京記行", "author": "Sam", "isbn": "9780486248981"},
        {"src": "b.pdf", "title": "上海記行", "author": "Sam", "isbn": "9783945749401"},
    ]
    assert find_duplicates(inventory, manifest)["near_duplicates"] == []
```

- [ ] Use document metadata and first-page evidence to propose book or magazine. A recognized issue pattern may suggest a magazine. Leave insufficient evidence `unknown` with review action and a reason. Preserve trailing text with `s[m.end():]` in `_fix_date`, normalize repeated whitespace and keep country, edition and issue qualifiers. Recheck sanitized output names for collisions.
- [ ] Use Unicode normalization for comparison keys only. Preserve display text. Compare title and author independently. Use SHA-256 for exact groups, retain legacy MD5 only as a candidate until rehashed, and display the matching fields and conflicting evidence alongside the suggested keeper.

```python
import unicodedata

def text_key(value):
    text = unicodedata.normalize("NFKC", value or "").casefold()
    return " ".join("".join(c if c.isalnum() else " " for c in text).split())
```

- [ ] Prevent transitive grouping from bridging contradictory ISBNs through a third file with no ISBN. Distinguish same work in different formats from redundant copies. Test a plain PDF book, recognizable T3 issue, unknown scan, accented author, regional magazines and a three-entry conflict. Preserve keeper choice for the human. Commit `feat: show evidence for multilingual naming and duplicate decisions`.

### 15. Bound scan effort and isolate previews

**Files** — `scripts/render_pages.py`, `scripts/scan_ids.py`, `scripts/preview.py`, `tests/test_render_pages.py`, `tests/test_inventory.py`.

- [ ] Add a counter fixture and two equal basenames in different subfolders. Run `python -m pytest skill/tests/test_render_pages.py skill/tests/test_inventory.py -q`. Today all 2,000 pages are inspected and the second preview overwrites the first.

```python
def test_auto_selection_stops_after_two_blank_pages():
    class Pages:
        page_count = 2000
        reads = 0

        def __getitem__(self, index):
            self.reads += 1
            return self

        def get_text(self):
            return ""

    doc = Pages()
    assert pages_needing_attention(doc, limit=2) == [1, 2]
    assert doc.reads == 2
```

- [ ] Pass `limit` into `pages_needing_attention` and stop as soon as enough matches are found. Keep direct unlimited callers compatible. Add `--scan-limit` for auto mode, initially 40 pages to match the ID scanner. Record truncation. Respect explicit page requests, validate positive DPI and limits, and flag invalid ranges.
- [ ] Store previews under `pages/<source-path-digest>/` within each run. Key reuse on source hash, page, DPI and render settings. Keep existing leaf filenames. Link them from the review preview with the source path and page number. Avoid stale render reuse after a file changes.
- [ ] Measure a 16 MiB and a 64 MiB synthetic file and EPUB. Double-check a maximum read size of 1 MiB for hashing and copied assets. Record peak allocations, pages inspected and elapsed time. Require bounded streaming and early stop. Run a 1,000-entry preview with duplicate stems. Commit `perf: bound page inspection and isolate preview images`.

### 16. Protect updates and qualify the portable release

**Files** — `SETUP-PROMPT.md`, `UPDATE-PROMPT.md`, `README.md`, `workflow/DESIGN.md`, `skill/SKILL.md`, `skill/references/conventions.md`, `skill/scripts/install_agents.py`, `skill/requirements.txt`, new `tools/package_skill.py`, `.github/workflows/tests.yml`, `tests/test_install_agents.py`, `tests/test_end_to_end.py`, new `tests/test_cli.py`.

- [ ] Extend the installer dry-run test to put a preexisting agent at the destination. Inject a failure installing the second agent and compare all prior file hashes. Run `python -m pytest skill/tests/test_install_agents.py skill/tests/test_cli.py -q`. The current copy loop cannot roll back a partially installed agent set. The preview-preservation test below is a positive control.

```python
def test_agent_preview_preserves_custom_file(tmp_path):
    source = make_agents(tmp_path)
    target = tmp_path / "agents-installed"
    target.mkdir()
    existing = target / "pdf-auditor.md"
    existing.write_bytes(b"local customization")
    install_agents(source, target, "opencode v2.4.5", dry_run=True)
    assert existing.read_bytes() == b"local customization"
    assert not (target / "pdf-documenter.md").exists()
```

- [ ] Package the canonical skill using a file allowlist for instructions, scripts, references, agents, requirements and tests. Exclude caches, logs, generated previews, manifests and books. Verify the package in a clean temporary directory. Migrate legacy `work/` and `reports/` to a unique external history directory by copying and checking hashes before any replacement. Preserve unknown local files and changes. Check Git status before pulling.
- [ ] Stage updates to the skill and both managed agent files. Track the old version and the paths changed. Verify dependencies and package tests before activation. Recheck discovery afterward. Roll back the full set if any part fails, including an agent or discovery failure. For a linked checkout, pin the prior revision for rollback. Keep V1 skip and V2 installation tests. Rehearse a two-run upgrade with both histories and reports intact.
- [ ] Replace the fixed 81-test count in both prompts with successful collection and required regression suites. Remove unused dependencies after checking imports, replace the deprecated `fitz` import consistently, and record tested versions in reproducible constraints. Resolve compatible dependencies per supported interpreter. Test Python 3.10 and 3.14 on Windows and Linux. If the lower bound fails, resolve a compatible pin or document a deliberate support change before release.
- [ ] Run the matrix below in CI against the checkout and an unpacked skill. Exercise the real CLI with redirected output, spaces and Unicode paths, both archive modes, mixed formats, one failure, resume and a second run. Verify from independent file reads. Record the Calibre and OpenCode versions used for actual integration checks. Update all runner and agent examples to reference the same external run directory, reports and action policy. Commit `build: qualify the packaged skill and preserve history on update`.

## Definition of done for the CLI

Use this subprocess check in `skill/tests/test_cli.py` for both the checkout and the unpacked package. It protects the zero-input case through the actual command line. Use the same child-process environment in the mixed-format rehearsal, including for `apply.py` and `archive_done.py`.

```python
def test_absent_source_fails_at_cli(tmp_path):
    import os
    import subprocess
    import sys
    from pathlib import Path

    scripts = Path(__file__).resolve().parents[1] / "scripts"
    inventory = tmp_path / "inventory.json"
    result = subprocess.run(
        [sys.executable, str(scripts / "inventory.py"),
         str(tmp_path / "missing"), "-o", str(inventory)],
        cwd=tmp_path, env=dict(os.environ, PYTHONIOENCODING="cp1252"),
        capture_output=True, timeout=60,
    )
    assert result.returncode == 2
    assert not inventory.exists()
    assert b"Traceback" not in result.stderr
```

## Release rehearsal

Run the following from a clean implementation checkout with a fresh environment. The proposed packager takes a fresh destination and creates its `pdf-cleanup/` child. CI must also invoke installed scripts from outside that directory to catch accidental imports from the checkout.

```powershell
python -m pip install -r skill/requirements.txt
python -m pytest --collect-only -q
python -m pytest -q
python -m pytest skill/tests/test_cli.py skill/tests/test_end_to_end.py -q
python tools/package_skill.py --output build/rehearsal
python -m pytest build/rehearsal/pdf-cleanup/tests -q
```

| Rehearsal | Required evidence |
| --- | --- |
| Six files, Calibre absent | One clean PDF, one clean EPUB, one review PDF, one duplicate, one MOBI and one AZW3. Six unique outputs, two verified clean, two copied, one review and one duplicate. Archive mode moves two originals. Retain mode moves zero. |
| Alter a file after verification | Archive exits nonzero before the first move. The changed row and stale run ID appear in diagnostics. |
| Remove a chapter or truncate an output | Independent verification and audit fail. Reports identify the affected book and field or resource. |
| Kill the process during publication or archive | Resume either proves completion or exposes a conflict. Running resume twice produces the same final hashes and counts. |
| Restore and repeat | Restore to a vacant original path, keep archive and cleaned bytes, then refuse an unrelated newer file at that path. |
| Upgrade and roll back | Two historical runs remain readable, old agent files return after a simulated activation failure, and the candidate works from its packaged location. |
| Scale and integration | Record the task 15 measurements, live Calibre write/readback for both formats and skill discovery on each OpenCode version claimed. Keep live provider tests separate from the offline suite. |

**Release decision** — Require a clean checkout test run, a passing packaged rehearsal, zero unexplained file differences and a trace from every approved entry to its observed result. If a candidate fails, retain the previous installation and its dependencies, preserve the run evidence and inspect status before any retry. Never replay a historical archive report against a new library.
