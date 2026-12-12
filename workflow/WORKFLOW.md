# WORKFLOW - AI playbook for cleaning an ebook/PDF folder

You are the runner. You identify, decide, verify and confirm; the scripts only do
the mechanics. Work from the `PDF workflow` folder:

```
cd "PDF workflow"
```

## Safety rules (never break these)

1. **Copies only while processing.** `apply.py` writes exclusively under `--output`. Never modify,
   move or delete the source files *during processing*. Never point `--output` inside
   the source tree. The one sanctioned move is the post-verification archive
   (Phase 7): originals that verified OK go into the done folder - moved, never deleted.
2. **Human approval gate.** Show the manifest (or its summary) to the human and get
   approval BEFORE running `apply.py`. No approval, no writes.
3. **No guessing.** If identity, edition or identifier is uncertain, leave the field
   empty or route the file to `_REVIEW/`. A wrong ISBN is worse than no ISBN.
4. **Failures stop the report.** If `verify.py` exits non-zero, do not present the
   batch as done; fix or re-run first, and tell the human what failed.

## Phase 1 - Inventory (read-only)

```powershell
python scripts/inventory.py "<source folder>" -o work\inventory.json
```

Review the JSON: page counts, existing metadata, first-page text, `error` fields.
A non-empty `error` means the file could not be read - it will be routed to
`_REVIEW/`.

## Phase 2 - Exact duplicates (hash only)

```powershell
python scripts/dedupe.py work\inventory.json -o work\dedupe_exact.json --csv work\dedupe_exact.csv
```

Only the `exact` groups matter at this stage: byte-identical files - keep one and move
the losers to `_DUPLICATES-for-review\` (never delete). Ignore the `near` groups for
now; they are re-run in Phase 5 with curated metadata. Tell the human which file was kept.

## Phase 3 - Identifiers

```powershell
python scripts/scan_ids.py work\inventory.json --source "<source folder>" -o work\ids.json
```

`ids.json` holds ISSN/ISBN values printed inside the documents (strict: ISSN must
follow the literal "ISSN", ISBN must pass the check digit).

**Web access check** (before any online lookup)
- Prefer the Exa or Firecrawl tools when this device provides them; only fall
  back to the built-in web search when neither is available.
- If no web tool exists, try `lookup_isbn.py` (plain HTTPS to Google Books /
  Open Library).
- If there is no network path at all, advise the human that Exa or Firecrawl
  should be installed/configured for identifier lookups, and continue with
  document-only identifiers - never guess.

**Identifier policy**
- ISBN: use it only when it comes from the document itself or an authoritative
  lookup (publisher, ISBN database, library catalogue) that matches title AND
  author. Never derive or invent one. Use
  `python scripts/lookup_isbn.py <isbn> -o work\lookups.json --cache work\isbn_cache.json`
  to check an ISBN against Google Books / Open Library; reject any hit whose
  title or author contradicts the document.
- ISSN: only when printed in the issue. Magazines have no ISBN.
- Self-published ebooks often have no ISBN - leave the field empty and say so.

## Phase 3b - Vision rescue (image-only or broken text)

You are vision-enabled: you see images natively. The file-reading tool is only the
delivery mechanism - you are the one who looks at and analyses the page. Do not run
OCR on something you can see.

This is identification, not full reading: the goal is an accurate name and metadata,
so render only the cover, title page and imprint/copyright page (where ISBN/ISSN
live) - a handful of pages, never the whole document. `--auto` is capped by
`--limit` (default 10).

```powershell
# only the pages that have no usable text layer
python scripts/render_pages.py "<source folder>\file.pdf" --auto -o work\pages
# or specific pages (cover, index, a sample to check OCR quality)
python scripts/render_pages.py "<source folder>\file.pdf" --pages 1-3,120 --dpi 200 -o work\pages
```

Read the generated PNGs directly with your file-reading tool, then:
- identify the document from its cover (title, issue/month, country, author) and
  fill the manifest;
- spot-check any machine OCR text against the rendered page before trusting it;
- for a short document the human explicitly wants transcribed, do it as a separate
  task and save the text as a sidecar - it is not part of metadata work;
- record per page what you read, and flag pages you cannot read (blur, crop,
  handwriting).

**Honesty check:** before relying on vision, confirm one rendered page arrives as
actual image content you can perceive (an image content part - a `data:` URI
delivered as an image is fine, the provider decodes it). If the image arrives as
plain text/base64 inside a JSON string instead, you cannot see it in this session
- do not guess and never invent a title. In that case: say so, try machine OCR if
it is installed (OCRmyPDF/Tesseract, PaddleOCR, or cloud OCR if configured), and
otherwise mark the file `unverified image-only` in the manifest and the final
report, and ask the human for the cover text.

Rules: never invent text you cannot see; 150 dpi is enough to read, raise it to
300 for small print; rendered images stay under `work\`, never in the output library.

## Phase 4 - Candidate manifest

```powershell
python scripts/build_manifest.py work\inventory.json -o work\manifest.json
```

Now **you curate `manifest.json`**: fix names, fill `title`/`author`/`publisher`/
`date`/`subject`/`keywords`/`isbn`/`issn` for each entry. Rules of thumb:

- Books: `Books/<Author> - <Title>.<ext>` (same base name for every format of the
  same book).
- Magazines: `Magazines/<Magazine> - <Issue info> (<Country>).pdf`.
- Characters Windows forbids (`<>:"/\|?*`) are replaced with `-`.
- Compare each name with the document's first pages/metadata; the filename must
  describe what the document actually is.

**Ambiguity rules** - stop and ask the human, or route to `_REVIEW/`:

- regional editions with the same magazine name (e.g. HWM Malaysia vs Philippines)
- a filename date that contradicts the document text
- no usable text layer (image-only scan) - flag it; OCR is a separate workflow
- conflicting author/title between cover and embedded metadata

## Phase 5 - Near-duplicate review (after the manifest)

```powershell
python scripts/dedupe.py work\inventory.json --manifest work\manifest.json -o work\dedupe_near.json --csv work\dedupe_near.csv
```

Titles, authors and ISBNs are curated now, so `near` groups are trustworthy candidates
(same ISBN, or same normalized title+author). Decide per group: keep every format of one
book, keep the best copy of one edition, move the rest to `_DUPLICATES-for-review\`.
A page-count WARNING means different editions/issues - never merge those without reading
them first.

## Phase 6 - Apply (after human approval)

```powershell
python scripts/apply.py work\manifest.json --source "<source folder>" --output "<new folder>" --ebook-meta "<path to ebook-meta.exe>" --log work\apply_log.txt
```

- `--dry-run` first if the batch is large.
- Kindle formats need Calibre's `ebook-meta`; without it they are copied with
  `SKIP` log lines (filename still corrected).
- Any `FAIL` line: investigate that entry before continuing.

## Phase 7 - Verify (mandatory)

```powershell
python scripts/verify.py work\manifest.json --source "<source folder>" --output "<new folder>" -o work\verify_report.json
```

Exit code must be 0. It checks: output exists, PDF opens, page count unchanged,
title matches the manifest, ISBN present when set. On failure: compare the output
with its original, fix the manifest or the file, re-run. Never report success
with a failing verification.

### Archive originals (only after verification passes)

```powershell
python scripts/archive_done.py work\manifest.json work\verify_report.json --source "<source folder>" --done "<done folder>" --dry-run
```

Review the `MOVE` list, then run it again without `--dry-run`. Only files that
verified OK are moved, the done folder is created if missing, the original
structure is preserved inside it, and nothing is overwritten or deleted.
This is part of the standard workflow, not an optional extra: after a clean
verification, always archive unless the human explicitly says to leave the
originals in place.

## Phase 7b - Second-pass audit (independent agent)

```powershell
python scripts/audit_done.py work\manifest.json work\verify_report.json --source "<source folder>" --done "<done folder>" --output "<new folder>" -o work\audit.json
```

It cross-checks the three folders and flags: manifest files missing from `done\`,
manifest files still sitting in the source folder, outputs missing from the cleaned
folder, entries that never verified, and ebook files in the source that were never
processed at all. `orphan_done` (old done files from earlier runs) is informational.

Then have a **fresh agent** double-check the result - dispatch a subagent if the
harness supports it, otherwise re-read everything yourself with fresh eyes:
- give it `audit.json`, `manifest.json` and a folder listing;
- it must independently confirm the counts and spot-check at least 5 random
  archived files (open them, compare cover/content with the manifest name);
- any discrepancy it finds comes back to you for a fix and a re-run.
Do not let it see your reasoning - it must re-derive from the files.

## Phase 8b - Process documentation and HTML audit trail (independent agent)

Dispatch a **fresh agent** (subagent if available) to document the run - it must work
only from the work files, not from your recollection:

1. It writes `reports\process-YYYY-MM-DD.md`: what was processed, the naming and
   identifier decisions, anything skipped or routed to `_REVIEW/`, and the audit outcome.
2. It generates the HTML audit trail:
   ```powershell
   python scripts/make_audit_html.py work\manifest.json work\inventory.json work\verify_report.json work\audit.json -o reports\audit-trail-YYYY-MM-DD.html
   ```
3. It reads the HTML back and checks: row counts match the manifest, failures are
   visible, escaped titles are intact. It reports what it confirmed.

The HTML is self-contained (inline CSS, no JS, no external assets) - safe to archive or share.

## Phase 8 - Report and confirm

```powershell
python scripts/report.py work\manifest.json work\inventory.json work\verify_report.json -o reports\cleanup-report.md
```

Read `verify_report.json` yourself and confirm the counts. Then tell the human:
files processed, renames, ISBNs added, anything skipped or routed to `_REVIEW/`,
and where the report and cleaned files are.

## Future extensions (separate workflows)

- Machine OCR for image-only PDFs (OCRmyPDF + Tesseract, cloud OCR for hard cases)
  to make them searchable, on top of the vision rescue
- Perceptual-similarity dedup (cover hashes) on top of dedupe.py
- PDF/A conversion and validation (veraPDF)
- Long-term archival: checksums, backup rotation
