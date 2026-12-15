---
name: pdf-cleanup
description: Identify, rename, and tag a folder of PDF, EPUB, MOBI, or AZW3 ebooks on verified copies. Use when the user wants an ebook library organized or its metadata corrected.
---

# PDF Cleanup

Use the scripts in this skill to collect evidence, propose one action per source, and verify the resulting files. The user approves the exact proposal before the scripts write library files. Follow [the naming, metadata, and manifest conventions](references/conventions.md).

## Start a run

Use Python 3.10–3.14 with the dependencies in `requirements.txt`. Activate the verified environment for these commands or use its Python executable. Use absolute paths to the skill scripts and run them from outside the installation. Choose a new run directory under a user-selected data folder, separate from the installation, source, output, and archive. Use a new dedicated output directory for each run. Reuse the recorded roots only when resuming that run.

Use separate source, output and archive directories. Use storage that supports hard links for run records, reports, cleaned files, archived originals and any restore destination. Keep the `.pdf-cleanup-owner` file with any output being resumed.

Agree on `retain` (keep every original) or `archive` (move eligible originals after verification). Specify the mode during inventory. For Kindle metadata, set `--ebook-meta` during inventory when the executable is outside PATH. Without Calibre, the proposal uses `copy_only` for eligible Kindle titles and keeps their originals.

```powershell
$scriptDir = 'C:\LibraryTools\pdf-cleanup\scripts'
$source = 'C:\Library\Incoming'
$runDir = 'C:\LibraryData\runs\sample-001'
$manifest = "$runDir\manifest.json"
$inventory = "$runDir\inventory.json"
$verifyReport = "$runDir\verify_report.json"
python "$scriptDir\inventory.py" $source --run-dir $runDir --output-root 'C:\Library\Cleaned-001' --archive-mode retain
```

New runs use schema 2. A schema 1 directory supports historical reporting, status and explicit restore when the original archive is proven. Keep the entire old run together. To process more books, inventory the current sources into a separate run and approve a fresh preview. Never edit a saved schema number or delete an event to bypass a conflict.

For archive mode, use `--archive-mode archive --done 'C:\Library\Archived'`. An empty inventory ends the run with no work.

## Identify titles and review the proposal

```powershell
python "$scriptDir\dedupe.py" $inventory -o "$runDir\exact.json" --csv "$runDir\exact.csv"
python "$scriptDir\scan_ids.py" $inventory --source $source -o "$runDir\ids.json"
python "$scriptDir\build_manifest.py" $inventory --ids "$runDir\ids.json" -o $manifest
```

Read the inventory, identifier candidates and duplicate groups. Curate every manifest row using the cover, title page, imprint, embedded metadata, and corroborating catalogue records. Record the evidence and the reason for review, copy-only, duplicate or hold decisions. Use `hold` for unreadable files and unresolved path conflicts. Use `review` when the bytes can be preserved but identity, title, issue, or edition still needs a decision.

Inspect only the pages needed for identification. Render incrementally to the run's `pages/` directory. Each request adds its pages to the source's record while the source bytes and render settings stay the same, so pages rendered separately can all be cited. A changed source or DPI starts a new record. `pages_inspected`, `truncated` and `scan_limit` describe only the latest request, and the command prints only the pages it was asked for. A carried page whose image is missing or altered stops the render. Request that page again to render it afresh. Rendering after approval changes the cache, not the approved evidence, and apply refuses to start while the two differ. Masked text, ambiguous scans, or images you cannot inspect require an explicit review reason. Read the actual rendered image before using it as evidence.

```powershell
python "$scriptDir\render_pages.py" "$source\sample.pdf" --source-path "sample.pdf" --pages 1-3 -o "$runDir\pages"
```

For ISBN lookup, compare both title and author with the document. Save provider matches and cache within the run. Treat an identifier checksum and provider availability as separate from evidence that the identifier belongs to this edition. Keep ISSN evidence from the issue itself. Supply the title and author
as observed in the document. Compare provider records with the manifest evidence
before accepting an identifier.

```powershell
python "$scriptDir\lookup_isbn.py" $candidateIsbn --title $catalogueTitle --author $catalogueAuthor -o "$runDir\lookups.json" --cache "$runDir\isbn_cache.json"
python "$scriptDir\dedupe.py" $inventory --manifest $manifest -o "$runDir\near.json" --csv "$runDir\near.csv"
python "$scriptDir\preview.py" --run-dir $runDir
```

Resolve duplicate suggestions with the user when the edition or keeper is uncertain. Keep each legitimate format and record the selected keeper for a duplicate. Show `reports/preview.html` with the digest, the full source and output roots, the archive mode and archive root, each destination and action, reasons, conflicts, copy-space estimate and intended archive moves. After any edit, build and show a new preview.

Preview publishes `reports/preview.html` with a receipt for this run. If that page already exists and this run's preview did not write it, preview stops before writing anything. Review the existing page, then rename it or rerun preview with `--replace-report`. Approval requires the page written for the current `preview.json`. If the page could not be written, run preview again before approving.

### Check evidence before approval

- Cite inspected pages with entries such as `{"source":"rendered_page","page":1}` in the evidence list. Keep the images and their render records until publication. A change to any linked image requires another preview. Older attempts can still be audited or restored after the image cache is removed.
- Check the printed context of each ISBN. Leave incidental or uncertain candidates in evidence. Set `isbn` without `isbn_reason` only when exactly one supported candidate matches it and nothing contradicts it. For any other ISBN, including one with no candidate at all, enter the edition evidence in `isbn_reason`. A run approved under the earlier rule will not publish an unsupported ISBN. Start a new run that records the reason or leaves the ISBN blank. Keep each EPUB or PDF author as a separate string in `authors` and synchronize the semicolon-separated display field. An ampersand or semicolon can be part of a single organization name. A PDF proposal uses the ordered XMP creators when they agree with the Info author. If the two disagree, the row goes to review with both shown. A PDF author without `authors` is split at each `;` and `&`, and the preview warns about it.
- Generated PDF keywords merge with existing tags. Check the Info and XMP changes separately. Choose `"keyword_mode":"replace"` only for deliberate replacement and review removals before approval.
- Archive preview blocks an existing file in a destination directory path, Windows named streams or an inability to enumerate streams. Choose retain mode or an explicit non-archival action for affected originals. A hold blocks the archive batch. Preserve the original when its data cannot be transferred safely.

## Apply, verify and reconcile

Before approval, the user compares the source root, output root, archive mode and archive root beside the digest with the intended library locations. In retain mode the archive root shows as inactive. The digest binds these roots, so a changed root needs a new preview and digest. After the user approves the displayed digest, set `$approvedDigest` to that exact value. The digest records the proposed state alongside the approval decision. Stop the execution sequence if a command fails.

```powershell
python "$scriptDir\preview.py" --run-dir $runDir --approve $approvedDigest
python "$scriptDir\apply.py" $manifest --run-dir $runDir
python "$scriptDir\verify.py" $manifest --run-dir $runDir
```

Proceed with archival only in `archive` mode after successful batch verification. Use the recorded report from the same run. Inspect the dry run before moving originals. Only verified `clean` rows can be moved.

```powershell
python "$scriptDir\archive_done.py" $manifest $verifyReport --run-dir $runDir --dry-run
python "$scriptDir\archive_done.py" $manifest $verifyReport --run-dir $runDir
```

In both modes, run the audit. Reconcile the approved paths and observed file identities with the audit and verification files. Where the bundled OpenCode subagents are available, give the auditor the script directory and the same external run directory for independent review. Otherwise check the evidence and file samples directly.

```powershell
python "$scriptDir\audit_done.py" $manifest $verifyReport --run-dir $runDir
python "$scriptDir\report.py" $manifest $inventory $verifyReport -o "$runDir\reports\cleanup-report.md"
python "$scriptDir\make_audit_html.py" $manifest $inventory $verifyReport "$runDir\audit.json" -o "$runDir\reports\audit-trail.html"
```

Use observed outcomes when reporting success, failures, pending review, copied Kindle files, and archive counts. Reports are written under the same run's `reports/` directory. For incomplete runs, report the evidence available and the exact failing paths. Preserve event records and completed outputs.

## Resume or restore

Run `recover.py status --run-dir $runDir` before resuming. If the records and files reconcile, use `recover.py resume --run-dir $runDir`. Investigate conflicting files in place and preserve their evidence. Changes to the approved decisions require a new proposal and run.

To restore a named archived original, use `recover.py restore --run-dir $runDir --src <original-relative-path>` to preview, then repeat with `--execute` after confirmation. Recovery retains the archived and cleaned copies. Re-run the audit and reports after recovery.

### Rechecks and report ownership

Every verification commits a separate attempt. Restore uses the proof recorded at archival, even if the cleaned output later fails. A new check or a restore makes an earlier audit stale. When the report says “Re-audit required”, run the audit again and regenerate both reports. The audit time describes a snapshot of the files.

A missing or stale verification view can be reconstructed from the last committed attempt after inspecting status. Reconstruction keeps a copy of any existing view and does not certify changed files.

~~~powershell
python "$scriptDir/recover.py" status --run-dir $runDir
python "$scriptDir/recover.py" rebuild-report --run-dir $runDir
~~~

Each copy is staged in a private `.pdf-cleanup-*` folder holding an ownership marker and one staged file. Apply, archive, resume and restore remove a leftover stage only when its marker, folder identity and contents match the run's records. Otherwise they print `KEPT <path>` and leave the folder in place. Staging folders recorded by older versions are never removed automatically. Inspect a kept folder before deleting anything in it.

Stop on an unexplained conflict. Preserve the paths and hashes shown, including private retirement locations. A restored original stays in place on resume. Moving that original again requires a separately approved run. If a restore was interrupted, repeat the same named restore preview and execution after checking the archive.

Use report extensions .md and .html. `reports/preview.html` is reserved for preview. An unchanged report owned by the run can be refreshed. To replace another existing report, inspect it first and use --replace-report only with explicit authorization. This flag cannot override library, input or extension protections.

Optional `--log` files for apply and archive use `.log`, at the run root or under `reports/`. Alternate `-o` output for verify and audit uses `.json` under `reports/`. A new path outside every run directory and library folder also works. An existing file is replaced only when the same command wrote it for this run. Otherwise choose a new path. A destination inside another run, a library folder, a linked folder or an input file is refused before any file changes.
