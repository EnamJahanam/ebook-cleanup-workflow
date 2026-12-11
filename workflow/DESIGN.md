# Ebook/PDF Cleanup Workflow - Design

Date: 2026-12-11
Status: approved by user

## Goal

A reusable, AI-executed workflow that cleans a folder of PDF/EPUB/MOBI/AZW3 files:
accurate renaming from content, accurate metadata (including ISBN/ISSN), on copies,
with mandatory verification before results are reported.

## Runner model (decided)

The runner is an AI agent, not the human:

- **AI**: identifies files from content, resolves identifiers, decides names, fills
  the manifest, runs the scripts, verifies and confirms the result.
- **Human**: approves the manifest before anything is written; settles ambiguous
  identifications (e.g. regional editions).
- **Scripts**: deterministic mechanics only (scan, copy, rename, write metadata,
  verify). A script never decides a name and never guesses an identifier.

## Deliverable

`PDF workflow/` with:

- `WORKFLOW.md` - the playbook the AI executes (phases, gates, stop-and-ask rules).
- `README.md` - naming conventions and metadata field rules.
- `scripts/` - `common.py`, `inventory.py`, `scan_ids.py`, `build_manifest.py`,
  `apply.py`, `verify.py`, `report.py`.
- `tests/` - pytest tests for every script, using generated fixture files.
- `docs/superpowers/plans/` - this design's implementation plan.

## Pipeline

1. **Inventory** (`inventory.py`): walk source dir (read-only), hash files, extract
   page count / existing metadata / first-page text (PDF) and OPF data (EPUB).
2. **Identify**: AI reads the inventory, extracts identifiers (`scan_ids.py`),
   resolves ISBN/ISSN (document text first, then web), flags ambiguity.
3. **Manifest** (`build_manifest.py` -> AI curates `manifest.json`): old path ->
   new path + metadata fields. **Human approves before anything is written.**
4. **Apply** (`apply.py`): copies to a new output folder and writes metadata only
   on the copies. Originals are never modified. Idempotent, logged.
5. **Verify** (`verify.py`): per output - file exists, opens, page count unchanged,
   title matches manifest, ISBN present when set. Non-zero exit blocks reporting.
6. **Report** (`report.py`): before/after renames and metadata diffs.
7. **Confirm**: AI reviews verify output and the report, then reports to the human.

## Rules baked in

- Originals untouched; output in a new folder.
- Ambiguous files go to `_REVIEW/` instead of being guessed.
- ISBN written only when verified; ISSN only when printed in the issue.
- Any verification failure stops the pipeline (no partial success reported as success).
- Broken text layers / image-only pages are flagged (OCR is a separate, later workflow).

## Scope

v1: rename + metadata + verification. Out of scope: OCR, deduplication, PDF/A.

## Stack

Python 3.14 (PyMuPDF for PDF reads/writes, pikepdf for XMP, ebooklib/lxml for EPUB,
Calibre `ebook-meta` for MOBI/AZW3), Windows/PowerShell compatible.
