# Ebook cleanup conventions

## Run records

Choose separate paths for the installation, source, cleaned output, archive, and data. A run directory holds `run.json` (roots, mode, and capabilities), `inventory.json` (initial identities and read errors), `manifest.json` (editable decisions), `preview.json`, `approved.json`, `events/`, `verify_report.json`, `audit.json`, `pages/`, and `reports/`. Reports are `preview.html`, `cleanup-report.md`, and `audit-trail.html`. Retain each run's records together.

`run.json` `formats` is the sorted list of extensions the run lists, for example `[".azw3", ".cbr", ".cbz", ".epub", ".mobi", ".pdf"]`. The source listing and the audit's scans of the source, output and archive use it. A `run.json` with no `formats` key, from before comic archives, is read as the four book formats `.pdf`, `.epub`, `.mobi` and `.azw3`.

## Manifest

The JSON array has one entry per original path, including identical files at different paths. Book, magazine and comic `type` describe the content, and the title check follows it: `magazine` and `comic` get their own checks, and any other value is checked as a book. The optional `title_reason` is text that records why a `clean` or `copy_only` PDF, EPUB or comic archive row is right when the title check does not prove a field or the file name. Preview refuses a `title_reason` that is not text. The `action` controls how a row is processed. Use relative paths with forward slashes. The inventory supplies `source_sha256`. Use empty metadata values for unknown fields.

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
  "subject": "Short description",
  "keywords": "tag1; tag2",
  "isbn": "9780486248981",
  "issn": []
}
```

A cleaned copy can hold these fields. PDF: `title`, `author`, `publisher`, `subject`, `keywords`, `isbn`, `issn`. EPUB: `title`, `author`, `publisher`, `subject`, `date`, `isbn`. MOBI and AZW3: `title`, `author`, `publisher`, `subject`, `keywords`, `date`, `isbn`. Comic archive: `title`, `author`, `publisher`. Any other value in a row is only a note, and a cleaned comic archive row must leave the others empty.

An empty value keeps what the file holds, except that `"keyword_mode":"replace"` with empty `keywords` clears a PDF's tags. `remove` can only be `["author"]`, on a `clean` PDF row with a blank `author`. It takes the author out of both PDF stores, and verification fails if either still has one.

| Action | Output and observed outcome | Original |
| --- | --- | --- |
| `clean` | Tagged copy with content and metadata readback, `verified` on success | Eligible after the batch passes in archive mode |
| `review` | Byte-identical copy under `_REVIEW/` with reason, `review` | Retained |
| `duplicate` | Byte-identical copy under `_DUPLICATES-for-review/` with the selected `keeper_src`, `duplicate` | Retained |
| `copy_only` | Byte-identical copy at the approved destination, `copied` | Retained |
| `hold` | No output, `held` with reason | Retained. In archive mode it blocks archival of the whole batch |

A failure is recorded as `failed`. `ok` is success of the specified action. An older array manifest can supply proposals. A legacy `type: review` maps to `review`. Refresh source hashes through inventory and approve the displayed proposal for the current run. Use a current bound report to authorize archival.

## Naming

- Books use `Books/Author - Title.ext`. Keep the same base name across legitimate formats, with a separate manifest row for each path.
- Magazines use `Magazines/Magazine - Issue info (Country).pdf` where the country is evidenced, for example `Magazines/T3 - October 2016 (UK).pdf`.
- Comics saved as PDF use `type: comic` and one of three forms: `Comics/Series - Issue 012 (2016).pdf` for a single issue, `Comics/Series - Volume 03 (2016).pdf` for a collected volume, and `Comics/Series (2016).pdf` for a one-off with no number. Pad an issue number to three digits and a volume number to two. Include the year only where it is evidenced. The title is the file name without folder and extension, so the check reads the series, number and year from it. Leave the author empty unless creators are printed on the pages, with `remove` if the file holds one, and use the series name as the keyword.
- Comic archives (`.cbz`, `.cbr`) use the same three forms ending in `.cbz`, for example `Comics/Saga - Issue 012 (2016).cbz`. A cleaned comic archive row must be `type: comic`, end in `.cbz`, and leave `subject`, `keywords`, `date`, `isbn` and `issn` empty, so the series is not a keyword. `authors` is allowed, with `author` equal to the names joined with a semicolon and a space. Name authors only when the pages print them. A comic archive that is not usable cannot be `clean`. Every other action keeps the source extension.
- Use Unicode names with consistent spelling and spacing. Choose safe components across Windows and Linux. Avoid reserved device names, forbidden characters, trailing spaces or dots, and names that collide under Unicode or case normalization.
- Use the cover and imprint to resolve conflicts over region, issue, edition, date or creator. Preserve disagreements in the evidence and route the file for review.
- The proposer parses each issue clue from the filename, embedded title and first page into masthead, issue number, year, month, day and region. Known masthead aliases such as `T3 Magazine` and `T3` match, and `October 1, 2016` matches `1 October 2016`. A field a clue does not state never disagrees. Any two different stated values route the file to `_REVIEW/` with the disputed fields in the reason and each raw clue, source and page in the evidence. Without a conflict, the clue that states the most fields names the issue.

## Metadata and verification

- PDF updates supported Info and XMP fields. Verification compares both stores where applicable and checks page content. Treat readback or page-content changes as failures.
- EPUB uses the package declared in `META-INF/container.xml`. Verification checks the requested metadata, manifest and spine, and the contents of each unchanged archive member.
- Kindle metadata is written with Calibre `ebook-meta` when available and checked through a separate readback. Without Calibre, `copy_only` verifies byte identity and records the skipped metadata.
- Write ISBN only with credible title and author or edition evidence. Record ISSN printed in the issue. Preserve the source and page for identifiers and unresolved conflicts.
- The title check runs at preview only. Apply, verify, archive and recover trust the approved plan and do not run it again. A plan approved before the check existed has no `title_checks` list, still rebuilds to its digest and can be applied, verified, archived, resumed and restored as before. The same holds for a plan approved before `remove`, `uncertain`, `kept_author`, `line`, `note`, `source`, `above` and `below` existed.
- Duplicate suggestions are candidates for review. Consider identifier provenance, material title differences, edition, reading content, quality and format before selecting a keeper.

## Schema 2 and recovery

Keep verifications/, report_history/ and events/ alongside the other records. Each verification attempt has a unique ID and a digest covering the result and its time. The verification_completed event commits that attempt. verify_report.json is a replaceable view of the latest committed rows. Rebuild a damaged view with recover.py rebuild-report after checking status. Preserve the immutable attempts. Archive intent and completion refer to the original passing attempt. In a verification row, `source_sha256` and `output_sha256` are the expected hashes from the approved plan and the publication. `observed_source_sha256` and `observed_output_sha256` are what that check read, both sides always, and are null for a file that is missing or unreadable, with a path-specific entry in `observation_errors`. When a file changes during readback, `readback_change` keeps the observations before and after. The reports show expected and observed values for each failed row. Rows from before these fields existed show the observations as unavailable. A failed row never proves an archive.

Archive proof and current output health are separate checks. Archive proof binds an archived original to the publication that its passing attempt read back. New successful rows record that publication's event sequence. Older schema 2 rows use the last publication before the attempt. Archive, status and restore accept the proof only when that publication matches the attempt's source, destination, digests, run and plan. A later publication, recheck or failed check cannot revoke it. Verification and audit of the output always compare the newest publication. Publishing again is refused while an archive or restore is unfinished.

Audit evidence records the attempt ID, digest, event sequence and time. Regenerate stale audits after rechecks, moves and restores. Reports can refresh only owned, unchanged outputs automatically. An old schema 1 archive needs its approved plan, matching archive events, live bytes and a vacant path for restoration. Preserve ambiguous legacy interruptions for manual review.

In retain mode `audit.json` lists the held files under `held`, which is not a problem and does not fail the audit. In archive mode they are listed under `unverified`, which does. A held original that is changed or gone fails the audit under `source_changed`. A held file that could not be read at inventory has no fingerprint, so the audit can check only that it is still there, not that its contents are the same.

Archive and restore preserve the main file bytes and modification time. On Windows, named streams or enumeration failures block the move. File permissions, creation times, ownership and other filesystem attributes are outside this guarantee. Keep backups that preserve those properties if needed. Cleaned, archived and restored books, run files and reports get the permissions of an ordinary new file in their folder. Earlier versions could leave files that only their owner can open. Correct the permissions of those files while no command is running. The checks of a run do not look at permissions.

## Evidence fields

An EPUB proposal also carries `main_title` and `subtitle` from the main and subtitle title elements. `title` stays their display, joined with a colon and a space, and must match them. A colon inside the main title therefore keeps its place. Edit the components, not only `title`. Matching title elements are left as they are. A row with only `title` is split at a single colon when the book has a subtitle element, and stops when several divisions are possible. An empty `subtitle` on a book with a subtitle would orphan its refinement and stops for review, and a subtitle cannot be added where the book has no subtitle element. Verification compares each component with its approved value. Use an ordered authors array for EPUB and PDF creators. For one corporate name use ["Research & Development Council"]. A PDF row writes the array to XMP `dc:creator` and the display to Info `/Author`, and verification compares each store with its own approved value. Inventory records the XMP creators in `meta.authors` when the PDF has them. A proposal keeps that list when the display is unchanged. Rows without an authors array keep the legacy split at `;` and `&`. Keep author equal to the names joined with a semicolon and a space. Existing roles and refinements must still refer to the intended creators. A PDF keyword_mode of merge appends missing tags independently to each store. An explicit replace permits removals listed in the preview.

The identifier evidence includes printed context. An incidental ISBN stays a candidate. An ISBN needs exactly one supported, uncontradicted candidate that matches it, or a nonblank isbn_reason. This includes an ISBN with no candidate. A blank ISBN needs neither. Rebuilding an existing approval keeps the rule it was approved under, but apply refuses to publish such a row first. Cite a rendered page with {"source":"rendered_page","page":1} in evidence. Approval binds source identity, settings, selected pages and image hashes. Keep references in the frozen approval for subsequent recovery.

A `rendered_page` citation can carry a `text` field: an AI page reading of that picture, as printed, for example {"source":"rendered_page","page":2,"text":"THE ART OF ELECTRONICS\nPaul Horowitz\nWinfield Hill"}. The value must be a string, and a blank reading is ignored. The binding of cited pages ties the reading to the exact picture, so a changed picture needs a new preview. A proven match from a reading is labelled as an AI reading and is weaker proof than book text.

A title search result is copied into evidence as written by `lookup_isbn.py --search`: {"kind":"title_lookup","status":...,"title":...,"authors":[...],"source":...,"url":...,"matched_title":...,"matched_authors":[...],"attempts":[...]}. `status` is `confirmed` when a record has the same title and authors, `unconfirmed` when the best record has the same title and lists only some of the authors, `contradiction` when the best has the same title with different authors, `no_match` otherwise, and `timeout` or `unavailable` when neither provider answered. `source` is `googlebooks` or `openlibrary`. `matched_title` and `matched_authors` are null unless the status is `confirmed`, `unconfirmed` or `contradiction`. Each entry of `attempts` gives one provider's `source`, `url` and best `status`. The result informs only and never blocks.

A schema 2 preview and its approved plan hold `title_checks` beside `visual_evidence`, so the digest binds them. It lists one entry for each checked row, in `src` order: {"src":...,"kind":"book","fields":[{"field":"title","value":...,"status":"book_text","page":1,"line":"THE ART OF ELECTRONICS"}]}. `kind` is `book`, `magazine` or `comic`. A book has the fields `title`, `subtitle` when nonblank, one `author` per name, and `file_name`. A magazine has `masthead`, `date` and `issue_number` where its name states them, `other_words` for any word of the name that is none of those nor the country, one `author` per name, then `file_name`. When the name has no masthead the tool can tell apart, what is left after the date, issue number and country is the `masthead`. A comic has `series`, `number` and `year` where its name states them, one `author` per name, then `file_name`. A `clean` PDF or EPUB row with a blank `author` also gets `kept_author` fields at the end for what stays in the file: one for a stored value that is proven whole, otherwise one per name in it. The checked rows are the `clean` and `copy_only` PDF, EPUB and comic archive rows.

Each field except `file_name` has one of these statuses:

- `book_text` or `ai_reading`: proven, with the `page` where it was found.
- `uncertain`: printed on `page`, but in a way that does not prove it. `source` says whether that was `book_text` or `ai_reading`, and `note` says why.
- `not_found`: `page` is null.

`line` is the printed line, for a title or an author. `above` and `below` are the nearest nonblank lines above and below a proven title. A title or name in a script written without spaces has none of the three. A proven field can have a `note` too, such as `the printed spelling differs` or `printed with initials`. `file_name` has the status `matches` or `differs` and no page. With `differs`, its `note` says why. For a book, it names the words that are not in the title, subtitle or authors, and says when the name does not hold the whole main title or holds no author. Only `and`, `et` and `al` may be added. For a magazine or comic, it says that the name is not the same as the title. A row with any `not_found`, `uncertain` or `differs` field needs a nonblank `title_reason`.

The title check has these limits. The page picture and the printed lines are the guard. Compare the title with its own line and with the lines above and below it, and when one of them belongs to the title, correct the row. Look at the picture too, or at the title page of an EPUB.

- A title cut at a line break can pass: `Dune` on `DUNE` above `MESSIAH`, or `Gatsby` on `THE GREAT` above `GATSBY`. The cut is noticed when the next line starts with `and`, `&`, `for`, `of` or `to`, or the line above ends in a joining word such as `of` or `the`.
- A chapter title on a contents page, a series name or a publisher printed on its own line can pass as a title.
- A list of other books is not recognized when it runs on to the next page, or is in a language the check does not know. It knows English and one phrase each in French, Spanish, German and Italian.
- A credit line that says only `An introduction by Jane Doe` or `Introduction to the text by Jane Doe` counts as the author, because `An Introduction` and `Introduction to` are usual in subtitles.
- `Illustrated by Jane Doe` and `Edited by Jane Doe` prove Jane Doe as an author.
- When `ISSUE` stands alone on its line, the number that starts the next line is taken as a magazine's issue number, so `THE MUSIC` / `ISSUE` / `100 best songs` proves issue 100. Look at the number in the preview and on the cover.

Each row of `preview.json` has `effects`, outside the digest: {"written":{...},"kept":{...},"not_written":{...}}, each an object of field names and values. The page shows them as `Written`, `Kept from the file` and `Not written`. `written` is what the row puts in the cleaned copy, or `(removed)` for a field that loses its values. `kept` is every other value of these fields that the copy still holds. `not_written` is a value the format cannot hold, or any value of a row that is not `clean`. For a comic archive, `written` and `kept` use the `ComicInfo.xml` tag names, such as `Series`, `Number` and `Writer`. A kept `Writer` is shown but not checked. An EPUB's identifiers that are not ISBNs, its language and its creators who are not authors appear only in the Before column. A PDF's identifiers that are not valid ISBNs, and its XMP language, stay in the copy and are not shown. An `author` that holds no name, such as `;`, is a preview conflict on a `clean` row.

## Comic archives

Inventory reads a comic archive by its content, so a `.cbz` that holds a RAR is a RAR. A usable archive gets `pages` (the number of pages), `container` (`zip` or `rar`), `comic_info` (the text of each top-level `ComicInfo.xml` element that has no children, the first such element of each name, or `{}`) and `comic_info_error` (`""`, `not valid XML` or `root element is not ComicInfo`). A page is an entry named `.jpg`, `.jpeg`, `.png`, `.gif`, `.webp`, `.bmp`, `.tif`, `.tiff` or `.avif`, outside `__MACOSX`, whose name does not start with a dot. Pages are read in natural name order, ignoring case. An archive that is not usable has none of these fields, and its `error` and `metadata_error` hold the reason.

A schema 2 preview and its approved plan hold `payload["comic_archives"]` only when the run has a usable comic archive row. It lists one entry per such row, in `src` order: {"src":...,"pages":5,"container":"rar","tags":{"Series":"Saga","Number":"12","Year":"2016"},"notes":["Converted from RAR to zip. Pages are copied unchanged."]}. `tags` and `notes` are empty unless the row is `clean`. `tags` are the `ComicInfo.xml` values apply will write. `notes` holds `Converted from RAR to zip. Pages are copied unchanged.` for a RAR, `Named .cbr but is a zip. The copy is named .cbz.` for a zip named `.cbr`, and `ComicInfo.xml cannot be used and is replaced by a new one.` when `comic_info_error` is set. Approval rebuilds the list from the manifest and inventory, so the digest binds it. A payload with no comic archive row has no `comic_archives` key and keeps its earlier digest.

A comic archive's render record has the settings {"image":"page","max_pixels":24000000,"colorspace":"RGB","alpha":false,"pillow":"<Pillow version>"} in place of the PDF DPI settings. Each picture is the page entry decoded by Pillow, converted to RGB and scaled down to at most 24000000 pixels. A page entry larger than 200000000 bytes is not rendered.

Apply writes a new zip. It keeps a zip source's comment and copies every entry except the top-level `ComicInfo.xml` in order, with the same name, date and content, then writes `ComicInfo.xml` last. A date before 1980, or no date, becomes 1 January 1980. In an existing tag file it sets only the first element of each planned name. Verification hashes every entry except the top-level `ComicInfo.xml` in the source and the output, and their names, order and contents must match. The output must be a zip that passes its integrity test and holds a top-level `ComicInfo.xml`. Later copies of a planned name and every element this tool does not set must be unchanged. `title` is confirmed from `Series`, `Number`, `Volume` and `Year`, `author` from `Writer`, and `publisher` from `Publisher`, each where a value was planned. `date`, `subject`, `keywords`, `isbn` and `issn` are `skipped`. `observed_before` and `observed_after` hold `title` (the `Series`), `author` (the `Writer`), `publisher` and the full `comic_info`.
