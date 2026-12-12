# PDF workflow

AI-executed workflow for cleaning a folder of PDF/EPUB/MOBI/AZW3 files: accurate
renaming from content, accurate metadata (including ISBN/ISSN), on copies, with
mandatory verification.

Read `WORKFLOW.md` for the playbook the AI follows and `DESIGN.md` for the design.

## Layout

```
PDF workflow/
  WORKFLOW.md      # the playbook (phases, gates, stop-and-ask rules)
  DESIGN.md        # design decisions
  scripts/
    common.py      # shared constants/helpers (paths, json, hashing, ISBN, safe paths)
    inventory.py   # scan a folder -> inventory.json
    dedupe.py      # exact + near-duplicate review list (never deletes)
    scan_ids.py    # extract ISSN/ISBN from PDF text -> ids.json
    lookup_isbn.py # verify an ISBN against Google Books / Open Library (cached)
    render_pages.py # render pages to PNG for vision-enabled AI reading
    build_manifest.py  # inventory -> candidate manifest.json (AI curates it)
    metadata.py    # format-specific metadata readers/writers (PDF/EPUB/Kindle)
    apply.py       # execute manifest into an output folder (copies only)
    verify.py      # check outputs against originals + manifest
    archive_done.py # move verified originals into a done folder
    audit_done.py  # second-pass cross-check of source/done/output
    make_audit_html.py # self-contained HTML audit trail
    install_agents.py  # install the bundled subagents (OpenCode V2 only)
    report.py      # before/after change report
  agents/
    pdf-auditor.md     # independent second-pass auditor (read-only)
    pdf-documenter.md  # writes the process doc + HTML audit trail
  tests/           # pytest suite (generated fixtures, no network)
  docs/superpowers/plans/  # implementation plan
```

## Manifest schema

One JSON array entry per file:

```json
{
  "src": "relative/source/path.pdf",
  "dst": "Books/Author - Title.pdf",
  "type": "book",
  "title": "Title",
  "author": "Author",
  "publisher": "Publisher",
  "date": "2016-03",
  "subject": "Short description",
  "keywords": "tag1; tag2",
  "isbn": "9780486248981",
  "issn": []
}
```

`type` is `book`, `magazine` or `review`. Empty strings mean "unknown" - never fill
them with guesses.

## Naming conventions

- Books: `Author - Title.ext`; every format of the same book shares the base name.
- Magazines: `Magazine - Issue info (Country).pdf`, e.g. `T3 - October 2016 (UK).pdf`.
- No `<>:"/\|?*` (Windows), no double spaces.

## Metadata field policy

- **PDF**: Info dictionary gets title/author/subject/keywords; XMP gets
  `dc:title`, `dc:creator`, `dc:description`, `pdf:Keywords`, `dc:identifier`
  (`urn:isbn:...`) and `dc:publisher`; the ISBN also goes in Info `/ISBN`.
  Existing creator/producer/dates are preserved.
- **EPUB**: OPF `dc:title`, `dc:creator`, `dc:publisher`, `dc:date`, `dc:subject`,
  and an extra `dc:identifier` `urn:isbn:...` when the ISBN is known.
- **MOBI/AZW3**: via Calibre `ebook-meta` (title, authors, publisher, ISBN, date,
  comments, tags). If Calibre is unavailable the file is copied with a skip note.

Identifiers are only written when verified. ISSN only when printed in the issue;
ISBN only from the document or an authoritative lookup matching title and author.

## Running the tests

```powershell
cd "PDF workflow"
python -m pytest tests/ -v
```
