---
name: pdf-cleanup
description: Identify, rename, and tag a folder of PDF, EPUB, MOBI, or AZW3 ebooks and CBZ or CBR comic archives on verified copies. Use when the user wants an ebook library organized or its metadata corrected.
---

# PDF Cleanup

Use the scripts in this skill to collect evidence, propose one action per source, and verify the resulting files. The user approves the exact proposal before the scripts write library files. Follow [the naming, metadata, and manifest conventions](references/conventions.md).

## Start a run

Use Python 3.10–3.14 with the dependencies in `requirements.txt`. Activate the verified environment for these commands or use its Python executable. Use absolute paths to the skill scripts and run them from outside the installation. Choose a new run directory under a user-selected data folder, separate from the installation, source, output, and archive. It must not exist yet: inventory creates it. Use a new dedicated output directory for each run. Reuse the recorded roots only when resuming that run.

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

Run `build_manifest.py` once. It refuses to overwrite a manifest, and `--replace` discards the curation. When the identifier scan cannot read a PDF, it records the error for that file in `ids.json`, saves the rest and exits with status 1. Note the file and carry on.

Read the inventory, identifier candidates and duplicate groups. Curate every manifest row using the cover, title page, imprint, embedded metadata, and corroborating catalogue records. Record the evidence and the reason for review, copy-only, duplicate or hold decisions. Use `hold` only for a file whose bytes cannot be read, or a path conflict that stays unresolved even for a `review` copy. A file whose pages or metadata inventory could not read, but which can still be copied, is `review`. A file that only cannot be written may be `copy_only` when its title is proven. Use `review` too when the identity, title, issue, edition or path still needs a decision.

The file itself must prove each proposal. For every `clean` or `copy_only` PDF or EPUB row, preview reads the text of the first 10 and the last 3 pages of a PDF, or the first 5 and the last 3 sections of an EPUB, each page once, plus the page readings described below. In an EPUB only visible text counts: the head, hidden elements and ruby readings do not. Kindle rows and rows with any other action are not checked.

- **Book**, which is every row that is not `type: magazine` or `type: comic`: the main title must be printed as a whole phrase on the first 10 pages of a PDF or in the first 5 sections of an EPUB, outside a list of other books. A subtitle in the row must be printed too. In a PDF row the main title is the part of `title` before the first colon and space, and the rest is the subtitle. Each of the two must be printed as one phrase, so do not join lines that are printed apart, such as a subtitle and an edition line. Keep one of them. The output name must contain the main title and, when the row has authors, the name of at least one of them. It may hold no word that is not in the title, subtitle or authors.
- **Author**, on a row of any type: each must be printed as one name. The source of a quotation, a translator, a foreword writer or a part of a longer name does not prove an author. A name of one character in a script written without spaces is never found by code and needs a reason.
- **Magazine**: the masthead must be printed, and the date and issue number where the name states them. The date must be printed together. Next-issue lines, on-sale dates and claims such as `#1 bestseller` are ignored, and the first issue number printed counts as the number of the file. Any other word of the name, apart from its country, must be printed, all on one page. In a name the tool finds no masthead in, usually one with no ` - `, what is left after the date, issue number and country is taken as the masthead. The country is not checked by code: confirm it from the cover picture. The output name must equal the title.
- **Comic**: the series must be printed, and the number and year where the name states them. An issue number is not proven by a volume number or the reverse. `#12` or `No. 12` counts only on a page that names the series. A bare number counts only alone on its own line, on a page that names the series and labels no number. The lines ignored for a magazine's number are ignored here too. The output name must equal the title.

Preview shows the printed line beside each title and author it finds, and the lines above and below a proven title. Compare them all with the proposal. When a line above or below belongs to the title, the title is cut: correct the row. Check the page picture too. An EPUB has no page picture: open its title page.

An empty value keeps what the file holds. An author kept that way in a cleaned PDF or EPUB is checked like a proposed one. The first draft copies a PDF's embedded author into the row. To take a wrong one out of a `clean` PDF, leave `author` blank, drop `authors` and set `"remove": ["author"]`. Do this for a magazine or comic saved as PDF too, unless the issue prints that author.

In an EPUB or a comic archive, replace a wrong author, or leave it out of `authors` when another author remains. If the EPUB write then fails with `ambiguous EPUB creator remapping`, set the row to `review`. The only author can be replaced but not removed. If no right name is known, set the row to `review`, or let the wrong name stay: leave `author` and `authors` empty, leave the name out of `dst`, say so in `title_reason`, and tell the user.

When the front pages do not settle a book, look at the back cover and the pages just before it. They often print the title, the author, the imprint and the ISBN. The identifier scan reads the last 3 pages of each PDF as well as the first 40 (`--max-pages`), so a back cover ISBN or ISSN becomes a candidate with its page number. It reads text layers only. For an ISBN you find in a page picture, cite that page with its `text`, set `isbn`, and name the page and the printed line in `isbn_reason`. Back pages often advertise other books, and a second printed ISBN sends the book to review as before.

Inspect only the pages needed for identification. Render incrementally to the run's `pages/` directory. Each request adds its pages to the source's record while the source bytes and render settings stay the same, so pages rendered separately can all be cited. A changed source or DPI starts a new record. `pages_inspected`, `truncated` and `scan_limit` describe only the latest request, and the command prints only the pages it was asked for. A carried page whose image is missing or altered stops the render. Request that page again to render it afresh. Rendering after approval changes the cache, not the approved evidence, and apply refuses to start while the two differ. Masked text, ambiguous scans, or images you cannot inspect require an explicit review reason. Read the actual rendered image before using it as evidence.

```powershell
python "$scriptDir\render_pages.py" "$source\sample.pdf" --source-path "sample.pdf" --pages 1-3 -o "$runDir\pages"
```

Every `clean` or `copy_only` PDF or comic archive row needs at least one rendered page. Without one, preview reports `No page picture: <src>. Render a page before approval.` Render page 1 of every PDF, and the cover and last 3 pages of every usable comic archive, in one batch:

```powershell
python "$scriptDir\render_pages.py" --inventory $inventory --source $source -o "$runDir\pages"
```

The batch uses the default DPI on purpose, so a later request for more pages of the same book at the default DPI adds to the same record. A PDF page too large for the picture limit at that DPI is drawn at the highest DPI that fits, and the command prints that DPI. One `FAIL <path>: <reason>` line names each PDF or comic archive it could not render, including one changed since inventory, and the rest are still rendered. The command exits with status 1 when any file failed. A PDF whose pages inventory could not read is listed as `FAIL <path>: inventory could not read this PDF` and is not rendered by the batch. Preview ignores any picture of a file with no page count, so rendering it on its own does not help. Keep its row at `review`. Render any other failed PDF on its own, or set its row to `review`. The batch does not render the back pages of a PDF. Render those for a book when you need them.

The title check cannot read a page without a usable text layer, such as a scan or a title drawn as artwork. For such a page, render it and give the bundled `pdf-reader` subagent only the image paths, with no manifest, proposal or title. Record what it returns as `"text"` on that page's citation, for example `{"source":"rendered_page","page":2,"text":"THE ART OF ELECTRONICS\nPaul Horowitz\nWinfield Hill"}`. A reading is searched on any cited page, and a proven match from it always shows as `found in AI page reading`, never as book text. A book title still counts only on the first 10 pages. When the title page comes later, the title stays `uncertain`: name that page in `title_reason`. An `uncertain` match shows its page and note, not whether it came from a reading. The reader can see the source file name in the image path. Its instructions tell it to ignore the path, but that is a stated limit, not a guarantee. Where subagents are not available, write the reading from the picture before proposing a title. That reading is weaker, because the same AI then proposes and proves the title. A `text` value must be a string. A blank reading is ignored.

When preview reports `Title not proven: <src>: <fields>. Correct the row or record title_reason.`, either correct the row or record in `title_reason` why the proposal is right. The same applies to a file name that differs. A field that is `uncertain` is printed, but in a way that does not prove the proposal. It needs the same answer as one that is `not found`, and the reason must answer the note shown, for example `title (printed only in a list of other books)`. Look at the page picture, or at the text of an EPUB, before writing a reason, and never write one without it. A reason such as `ok` proves nothing: name what you saw there.

When preview reports `Cannot read <src> for the title check: <error>`, check that the source can still be opened, or set its row to `review`. When it reports `Cannot write metadata: <src>: <error>`, correct the value the error names. If the file itself cannot be written, set the row to `review`, or to `copy_only` when its title is proven, and drop `remove`. Both copy the file unchanged.

Set `type: comic` from the cover for a comic saved as a PDF. The first draft does not recognize comics. Use one of three name forms under `Comics/`: `Comics/Series - Issue 012 (2016).pdf` for a single issue, `Comics/Series - Volume 03 (2016).pdf` for a collected volume, and `Comics/Series (2016).pdf` for a one-off with no number. Pad an issue number to three digits and a volume number to two. Include the year only when it is evidenced. The proposed title is the file name without folder and extension. Leave the author empty unless creators are printed on the pages, and use `remove` if the file holds one, since an empty author keeps it. Follow the magazine pattern for subject and keywords, with the series name as the keyword. A comic's pages are pictures, so its proof is usually a page reading of the cover and the small print on the first or last page.

### Comic archives

Comic archives (`.cbz`, `.cbr`) are listed with the other formats. What is inside decides whether a file is a zip or a RAR, not its name. A run started before this version ignores comic archives. Start a new run to include them.

The first draft gives a usable comic archive `type: comic`, `action: clean`, the file name as the title, and a destination under `Comics/` ending in `.cbz`. Correct the title from the cover, using the three name forms above with `.cbz`, for example `Comics/Saga - Issue 012 (2016).cbz`. When the archive has a `ComicInfo.xml`, the first draft copies its fields into the row's evidence as `{"source":"comic_info","fields":{...}}`. Those fields are a hint, never proof.

A comic archive has no text layer, so only page readings prove its title, and a `clean` or `copy_only` row needs at least one rendered page. The batch render makes the cover and the last 3 pages of each comic archive. Give exactly those pictures to `pdf-reader` and record its readings as `rendered_page` evidence. For more pages, run the single-file `render_pages.py` command above on the comic archive with `--pages`. A comic page is rendered from the picture itself, so `--auto` is refused for a comic archive and `--dpi` has no effect. A comic archive that is not usable is listed as `FAIL <path>: inventory could not read this comic archive`, and the batch exits with status 1 for it. Its row stays `review`.

A cleaned comic archive row must be `type: comic`, end in `.cbz`, and leave `subject`, `keywords`, `date`, `isbn` and `issn` empty. Unlike a comic saved as a PDF, do not repeat the series as a keyword. `authors` is allowed, and `author` stays the same names joined with a semicolon and a space, as for a book. Name authors only when the pages print them.

Apply writes `Series`, `Number` for an issue or `Volume` for a collected volume, `Year`, `Writer` and `Publisher` in `ComicInfo.xml`. The series, number and year come from the title, and `Writer` is the authors joined with a comma and a space. An empty value is not written. Only the first element of each of these names is set. Later copies of the same name and everything else in an existing tag file are kept. `Title` is not written. A tag file that is not valid XML, or whose root is not `ComicInfo`, is replaced by a new one, and the preview says so. The preview shows the page count of each usable comic archive and, for a `clean` row, the tags.

A cleaned CBR becomes a CBZ. Every entry except the top-level `ComicInfo.xml` is copied byte for byte, and the preview shows `Converted from RAR to zip. Pages are copied unchanged.` A `.cbr` that is really a zip shows `Named .cbr but is a zip. The copy is named .cbz.` The original is archived as any source is.

A comic archive that is not usable is a `review` row with the reason `Comic archive is not usable: <reason>` and is copied unchanged. An entry name in a reason is shown quoted. The reasons are:

- `is not a zip or RAR archive`, or `cannot be opened: <error>`
- `is one part of a multi-part RAR`
- `is password protected`
- `has more than 10000 entries`
- `entry name is not a safe relative path: <name>`: an empty name, an absolute path, a drive, `..` or a backslash, in a zip or a RAR, or a NUL in a zip
- `entry name is not ASCII and not marked UTF-8: <name>`: also a RAR name that could not be decoded, or a RAR3 name that is not ASCII and has no Unicode flag
- `entry name has a second, Unicode form that readers apply differently: <name>`: a zip entry marked UTF-8 that also holds an Info-ZIP Unicode Path field
- `two entries share the name <name>`
- `folder entry holds data: <name>`
- `entry uses a compression method this tool cannot read: <name>`
- `holds a symbolic link: <name>`
- `has more than one ComicInfo.xml at the top level`, where names that differ only in letter case count as the same
- `ComicInfo.xml is larger than 5000000 bytes`
- `needs a RAR program and none was found. Install 7-Zip with RAR support or unrar.`
- `the RAR program could not read it. Install 7-Zip with RAR support or unrar. (<error>)`
- `has no pages`
- any other error met while reading the archive, given as its own text

Do not change such a row to `clean` or `copy_only`. Preview refuses it.

For a book with no ISBN, search the catalogues by the title and authors as printed. Repeat `--author` for each author. The command replaces its output file, so use a separate file for each book, then copy the result object into the row's `evidence`. Its `status` is `confirmed`, `unconfirmed`, `contradiction`, `no_match`, `timeout` or `unavailable`. It informs only. It never fills in a title, author or ISBN.

```powershell
python "$scriptDir\lookup_isbn.py" --search --title $catalogueTitle --author $catalogueAuthor -o "$runDir\title-search-001.json"
```

The search sends the title and author to Open Library and Google Books, where the ISBN lookup sends only the ISBN. Run it only for the books that need it.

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
- `reports/preview.html` shows each rendered page as a small picture beside the proposal, with the row's `Type`, one result line per checked field and any `title_reason`. The user compares each picture with the proposed title, author and file name before approving. A field `found in AI page reading` deserves a closer look than one `found in book text`: compare the reading printed under its picture with the picture itself. A field approved on `title_reason` alone rests on that reason and the picture.
- Below the proposed values the page lists `Written`, `Kept from the file` and `Not written`. Compare the kept values too: they stay in the cleaned copy unless the row replaces them. For a `clean` row, `Not written` holds what this tool does not store in that file type, such as the `date` of a PDF. It stays a note in the run. For a Kindle file the page cannot show what is kept.
- Check the printed context of each ISBN. Leave incidental or uncertain candidates in evidence. Set `isbn` without `isbn_reason` only when exactly one supported candidate matches it and nothing contradicts it. The first draft marks a candidate `supported` when the document prints a single ISBN, with its label, beside its imprint. A catalogue lookup made later does not change that, even when it is `confirmed`, so name the printed page and the lookup in `isbn_reason`. A record that lists only some of the printed authors is `unconfirmed`, not a contradiction. For any other ISBN, including one with no candidate at all, enter the edition evidence in `isbn_reason`. A run approved under the earlier rule will not publish an unsupported ISBN. Start a new run that records the reason or leaves the ISBN blank. Keep each EPUB or PDF author as a separate string in `authors` and synchronize the semicolon-separated display field. An ampersand or semicolon can be part of a single organization name. A PDF proposal uses the ordered XMP creators when they agree with the Info author. If the two disagree, the row goes to review with both shown. A PDF author without `authors` is split at each `;` and `&`, and the preview warns about it.
- Generated PDF keywords merge with existing tags. Check the Info and XMP changes separately. Choose `"keyword_mode":"replace"` only for deliberate replacement and review removals before approval.
- Archive preview blocks an existing file in a destination directory path, Windows named streams or an inability to enumerate streams. Choose retain mode or an explicit non-archival action for affected originals. Preserve the original when its data cannot be transferred safely.

## Apply, verify and reconcile

Before approval, the user compares the source root, output root, archive mode and archive root beside the digest with the intended library locations. In retain mode the archive root shows as inactive. The digest binds these roots, so a changed root needs a new preview and digest. After the user approves the displayed digest, set `$approvedDigest` to that exact value. The digest records the proposed state alongside the approval decision. Stop the execution sequence if a command fails. When apply prints `FAIL <path>: <reason>` for a row, it has still published the other rows, each one checked, and exits with status 1. Keep them, fix the cause and run the same `apply.py` command again: it retries only what is missing. A row that keeps failing needs a new run. There, set it to `copy_only` when its title is proven, or else to `review` with a `dst` under `_REVIEW/`. Either way its file is copied unchanged.

A `HELD` line is not a failure. In retain mode carry on to verify, audit and the reports, and name the held files to the user. In archive mode one held row blocks archiving of every original and fails the audit. Resolve a path conflict in its row before approval. For a file that could not be read, changing the row does not help: ask the user to make it readable or to move it out of the source folder, then start a new run. Or start a new run in retain mode.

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

Run `recover.py status --run-dir $runDir` before resuming. If the records and files reconcile, use `recover.py resume --run-dir $runDir`. It publishes what is missing, checks every output and runs the audit, so `verify_report.json` and `audit.json` are new afterwards. In archive mode it also moves the verified originals, with no separate dry run, unless a row is on `hold`. Then it stops with status 1, moves nothing and writes no audit. When some originals are archived already, it only finishes the archive, with the recorded check, and runs the audit. The approved plan never changes. Continue with the independent review and the two reports. Investigate conflicting files in place and preserve their evidence. Changes to the approved decisions require a new proposal and run.

To restore a named archived original, use `recover.py restore --run-dir $runDir --src <original-relative-path>` to preview, then repeat with `--execute` after confirmation. Recovery retains the archived and cleaned copies. Re-run the audit and reports after recovery.

### Rechecks and report ownership

Every verification commits a separate attempt. Restore uses the proof recorded at archival, even if the cleaned output later fails. A new check or a restore makes an earlier audit stale. When the report says “Re-audit required”, run the audit again and regenerate both reports. The audit time describes a snapshot of the files.

A missing or stale verification view can be reconstructed from the last committed attempt after inspecting status. Reconstruction keeps a copy of any existing view and does not certify changed files.

~~~powershell
python "$scriptDir/recover.py" status --run-dir $runDir
python "$scriptDir/recover.py" rebuild-report --run-dir $runDir
~~~

Each copy is staged in its own `.pdf-cleanup-*` folder holding an ownership marker and one staged file. Apply, archive, resume and restore remove a leftover stage only when its marker, folder identity and contents match the run's records. Otherwise they print `KEPT <path>` and leave the folder in place. Staging folders recorded by older versions are never removed automatically. Inspect a kept folder before deleting anything in it.

Stop on an unexplained conflict. Preserve the paths and hashes shown, including private retirement locations. A restored original stays in place on resume. Moving that original again requires a separately approved run. If a restore was interrupted, repeat the same named restore preview and execution after checking the archive.

Use report extensions .md and .html. `reports/preview.html` is reserved for preview. An unchanged report owned by the run can be refreshed. To replace another existing report, inspect it first and use --replace-report only with explicit authorization. This flag cannot override library, input or extension protections.

Optional `--log` files for apply and archive use `.log`, at the run root or under `reports/`. Alternate `-o` output for verify and audit uses `.json` under `reports/`. A new path outside every run directory and library folder also works. An existing file is replaced only when the same command wrote it for this run. Otherwise choose a new path. A destination inside another run, a library folder, a linked folder or an input file is refused before any file changes.
