# Ebook cleanup conventions

## Run records

Choose separate paths for the installation, source, cleaned output, archive, and data. A run directory holds `run.json` (roots, mode, and capabilities), `inventory.json` (initial identities and read errors), `manifest.json` (editable decisions), `preview.json`, `approved.json`, `events/`, `verify_report.json`, `audit.json`, `pages/`, and `reports/`. Reports are `preview.html`, `cleanup-report.md`, and `audit-trail.html`. Retain each run's records together.

## Manifest

The JSON array has one entry per original path, including identical files at different paths. Book, magazine and comic `type` describe the content, and the title check follows it: `magazine` and `comic` get their own checks, and any other value is checked as a book. The optional `title_reason` is text that records why a `clean` or `copy_only` PDF or EPUB row is right when the title check does not prove a field or the file name. Preview refuses a `title_reason` that is not text. The `action` controls how a row is processed. Use relative paths with forward slashes. The inventory supplies `source_sha256`. Use empty metadata values for unknown fields.

```json
{
  "src": "Incoming title.pdf",
  "dst": "Books/Author - Title.pdf",
  "type": "book",
  "action": "clean",
  "reason": "Title and author confirmed on the title page",
  "source_sha256": "<hash recorded in inventory.json>",
  "evidence": [{"source": "title page", "page": 2}],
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

| Action | Output and observed outcome | Original |
| --- | --- | --- |
| `clean` | Tagged copy with content and metadata readback, `verified` on success | Eligible after the batch passes in archive mode |
| `review` | Byte-identical copy under `_REVIEW/` with reason, `review` | Retained |
| `duplicate` | Byte-identical copy under `_DUPLICATES-for-review/` with the selected `keeper_src`, `duplicate` | Retained |
| `copy_only` | Byte-identical copy at the approved destination, `copied` | Retained |
| `hold` | No output, `held` with reason | Retained and archival blocked |

A failure is recorded as `failed`. `ok` is success of the specified action. An older array manifest can supply proposals. A legacy `type: review` maps to `review`. Refresh source hashes through inventory and approve the displayed proposal for the current run. Use a current bound report to authorize archival.

## Naming

- Books use `Books/Author - Title.ext`. Keep the same base name across legitimate formats, with a separate manifest row for each path.
- Magazines use `Magazines/Magazine - Issue info (Country).pdf` where the country is evidenced, for example `Magazines/T3 - October 2016 (UK).pdf`.
- Comics saved as PDF use `type: comic` and one of three forms: `Comics/Series - Issue 012 (2016).pdf` for a single issue, `Comics/Series - Volume 03 (2016).pdf` for a collected volume, and `Comics/Series (2016).pdf` for a one-off with no number. Pad an issue number to three digits and a volume number to two. Include the year only where it is evidenced. The title is the file name without folder and extension, so the check reads the series, number and year from it. Leave the author empty unless creators are printed on the pages, and use the series name as the keyword.
- Use Unicode names with consistent spelling and spacing. Choose safe components across Windows and Linux. Avoid reserved device names, forbidden characters, trailing spaces or dots, and names that collide under Unicode or case normalization.
- Use the cover and imprint to resolve conflicts over region, issue, edition, date or creator. Preserve disagreements in the evidence and route the file for review.
- The proposer parses each issue clue from the filename, embedded title and first page into masthead, issue number, year, month, day and region. Known masthead aliases such as `T3 Magazine` and `T3` match, and `October 1, 2016` matches `1 October 2016`. A field a clue does not state never disagrees. Any two different stated values route the file to `_REVIEW/` with the disputed fields in the reason and each raw clue, source and page in the evidence. Without a conflict, the clue that states the most fields names the issue.

## Metadata and verification

- PDF updates supported Info and XMP fields. Verification compares both stores where applicable and checks page content. Treat readback or page-content changes as failures.
- EPUB uses the package declared in `META-INF/container.xml`. Verification checks the requested metadata, manifest and spine, and the contents of each unchanged archive member.
- Kindle metadata is written with Calibre `ebook-meta` when available and checked through a separate readback. Without Calibre, `copy_only` verifies byte identity and records the skipped metadata.
- Write ISBN only with credible title and author or edition evidence. Record ISSN printed in the issue. Preserve the source and page for identifiers and unresolved conflicts.
- The title check runs at preview only. Apply, verify, archive and recover trust the approved plan and do not run it again. A plan approved before the check existed has no `title_checks` list, still rebuilds to its digest and can be applied, verified, archived, resumed and restored as before.
- Duplicate suggestions are candidates for review. Consider identifier provenance, material title differences, edition, reading content, quality and format before selecting a keeper.

## Schema 2 and recovery

Keep verifications/, report_history/ and events/ alongside the other records. Each verification attempt has a unique ID and a digest covering the result and its time. The verification_completed event commits that attempt. verify_report.json is a replaceable view of the latest committed rows. Rebuild a damaged view with recover.py rebuild-report after checking status. Preserve the immutable attempts. Archive intent and completion refer to the original passing attempt. In a verification row, `source_sha256` and `output_sha256` are the expected hashes from the approved plan and the publication. `observed_source_sha256` and `observed_output_sha256` are what that check read, both sides always, and are null for a file that is missing or unreadable, with a path-specific entry in `observation_errors`. When a file changes during readback, `readback_change` keeps the observations before and after. The reports show expected and observed values for each failed row. Rows from before these fields existed show the observations as unavailable. A failed row never proves an archive.

Archive proof and current output health are separate checks. Archive proof binds an archived original to the publication that its passing attempt read back. New successful rows record that publication's event sequence. Older schema 2 rows use the last publication before the attempt. Archive, status and restore accept the proof only when that publication matches the attempt's source, destination, digests, run and plan. A later publication, recheck or failed check cannot revoke it. Verification and audit of the output always compare the newest publication. Publishing again is refused while an archive or restore is unfinished.

Audit evidence records the attempt ID, digest, event sequence and time. Regenerate stale audits after rechecks, moves and restores. Reports can refresh only owned, unchanged outputs automatically. An old schema 1 archive needs its approved plan, matching archive events, live bytes and a vacant path for restoration. Preserve ambiguous legacy interruptions for manual review.

Archive and restore preserve the main file bytes and modification time. On Windows, named streams or enumeration failures block the move. File permissions, creation times, ownership and other filesystem attributes are outside this guarantee. Keep backups that preserve those properties if needed.

## Evidence fields

An EPUB proposal also carries `main_title` and `subtitle` from the main and subtitle title elements. `title` stays their display, joined with a colon and a space, and must match them. A colon inside the main title therefore keeps its place. Edit the components, not only `title`. Matching title elements are left as they are. A row with only `title` is split at a single colon when the book has a subtitle element, and stops when several divisions are possible. An empty `subtitle` on a book with a subtitle would orphan its refinement and stops for review, and a subtitle cannot be added where the book has no subtitle element. Verification compares each component with its approved value. Use an ordered authors array for EPUB and PDF creators. For one corporate name use ["Research & Development Council"]. A PDF row writes the array to XMP `dc:creator` and the display to Info `/Author`, and verification compares each store with its own approved value. Inventory records the XMP creators in `meta.authors` when the PDF has them. A proposal keeps that list when the display is unchanged. Rows without an authors array keep the legacy split at `;` and `&`. Keep author equal to the names joined with a semicolon and a space. Existing roles and refinements must still refer to the intended creators. A PDF keyword_mode of merge appends missing tags independently to each store. An explicit replace permits removals listed in the preview.

The identifier evidence includes printed context. An incidental ISBN stays a candidate. An ISBN needs exactly one supported, uncontradicted candidate that matches it, or a nonblank isbn_reason. This includes an ISBN with no candidate. A blank ISBN needs neither. Rebuilding an existing approval keeps the rule it was approved under, but apply refuses to publish such a row first. Cite a rendered page with {"source":"rendered_page","page":1} in evidence. Approval binds source identity, settings, selected pages and image hashes. Keep references in the frozen approval for subsequent recovery.

A `rendered_page` citation can carry a `text` field: an AI page reading of that picture, as printed, for example {"source":"rendered_page","page":2,"text":"THE ART OF ELECTRONICS\nPaul Horowitz\nWinfield Hill"}. The value must be a string, and a blank reading is ignored. The binding of cited pages ties the reading to the exact picture, so a changed picture needs a new preview. A match from a reading is labelled as an AI reading and is weaker proof than book text.

A title search result is copied into evidence as written by `lookup_isbn.py --search`: {"kind":"title_lookup","status":...,"title":...,"authors":[...],"source":...,"url":...,"matched_title":...,"matched_authors":[...],"attempts":[...]}. `status` is `confirmed` when a record has the same title and authors, `contradiction` when none is confirmed and a record has the same title with different authors, `no_match` otherwise, and `timeout` or `unavailable` when neither provider answered. `source` is `googlebooks` or `openlibrary`. `matched_title` and `matched_authors` are null unless the status is `confirmed` or `contradiction`. Each entry of `attempts` gives one provider's `source`, `url` and best `status`. The result informs only and never blocks.

A schema 2 preview and its approved plan hold `title_checks` beside `visual_evidence`, so the digest binds them. It lists one entry for each checked row, in `src` order: {"src":...,"kind":"book","fields":[{"field":"title","value":...,"status":"book_text","page":1}]}. `kind` is `book`, `magazine` or `comic`. A book has the fields `title`, `subtitle` when nonblank, one `author` per name, and `file_name`. A magazine has `masthead`, `date` and `issue_number` where its name states them, `other_words` for any word of the name that is none of those nor the country, one `author` per name, then `file_name`. When the name has no masthead the tool can tell apart, what is left after the date, issue number and country is the `masthead`. A comic has `series`, `number` and `year` where its name states them, one `author` per name, then `file_name`. The checked rows are the `clean` and `copy_only` PDF and EPUB rows. Each field except `file_name` has the status `book_text` or `ai_reading` with the page where it was found, or `not_found` with a null page. `file_name` has the status `matches` or `differs` and no page. A row with any `not_found` or `differs` field needs a nonblank `title_reason`.
