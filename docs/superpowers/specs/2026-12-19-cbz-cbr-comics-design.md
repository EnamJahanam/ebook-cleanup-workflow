# CBZ and CBR comics design

Date: 2026-12-19

## Intent

The tool cleans PDF, EPUB and Kindle files. Comics saved as PDF were added with the title check. Most comics are not PDFs: they are CBZ and CBR files. A CBZ is a zip of page pictures. A CBR is a RAR of page pictures.

The owner wants these files handled with the same care as a comic PDF: listed, proven from their own pages, renamed, tagged, and verified, on copies, behind an approval.

## Goals

- CBZ and CBR files are listed, fingerprinted and checked for exact duplicates like every other file.
- The series, the issue or volume number and the year must be proven from the comic's own pages before approval, using the comic check that exists for comic PDFs.
- A cleaned comic gets the standard comic name and gets its tags written into `ComicInfo.xml` inside the file.
- A cleaned CBR becomes a CBZ. The owner decided this: a CBR cannot be tagged, because free tools cannot write a RAR.
- Every page in the output is byte for byte the same as in the source. This is checked page by page before the output is published.

## Non-goals

- Other comic containers: CB7 (7z), CBT (tar), and comics as folders of pictures.
- Changing pages in any way: no recompressing, resizing, renaming, reordering or removing of pages or of any other file inside the archive.
- Other tag formats: ComicBookInfo, CoMet, MetronInfo. A zip comment that holds one is kept as it is.
- Looking comics up in online comic databases.
- Finding the same comic in two different containers (the same pages in a CBR and a CBZ). Exact duplicates are found by file fingerprint as today. This can be added later from the page fingerprints this design already computes for verification.
- Reading an ISBN or barcode from a comic.
- Changing how comic PDFs work.

## Anti-goals

- A conversion that loses, alters or reorders a page without failing.
- A CBR that is converted without the preview saying so.
- Tags inside the file being accepted as proof of what the comic is. They are a hint only, as a PDF's embedded title is today.
- A device with no RAR program silently skipping CBR files.
- Breaking a run that was approved before this change.

## Constraints

- Python 3.10 to 3.14, Windows and Linux.
- One new dependency: `rarfile` 4.5 (ISC license, released 2026-08-02, needs Python 3.10 or newer). It reads the list of files in a RAR in pure Python. It also reads files stored without compression in pure Python. For compressed files it runs an external program: `unrar`, 7-Zip, or others.
- No RAR program is bundled. Reading a compressed CBR needs 7-Zip with RAR support or `unrar` on the device. On Debian and Ubuntu the RAR part of 7-Zip is the separate `7zip-rar` package.
- Everything else uses what is installed: the standard library `zipfile`, `lxml`, and PyMuPDF (which opens a CBZ and shows its pages; tested on PyMuPDF 1.28.2).
- No personal paths or names in anything committed. The repository is public.
- An existing approval must still rebuild to the same digest.

## Approaches considered

**A. Convert a cleaned CBR to a CBZ and tag it (chosen by the owner).** Tags live in a file inside the archive, so tagging means writing the archive, and only a zip can be written with free tools. The pages are copied byte for byte into a new zip and checked page by page. The original CBR is archived as any source is today. The cost: the output is a different file type from the source, which the tool refuses today, so that rule gets one narrow exception.

**B. Keep a CBR as a CBR: new name, no tags.** No conversion and no exception to the file type rule. Not chosen: the comic would carry no tags, and it still needs a RAR program to show the pages for the proof.

**C. Use the `comicbox` library for archives and tags.** It reads and writes every comic tag format and converts CBR to CBZ. Not chosen: it needs Python 3.11 or newer and this project supports 3.10, it brings about 30 other packages, it is LGPL, and it too needs `unrar` for CBR. `comicapi` was also looked at: last released in 2023.

## Design

### 1. What counts as a comic archive

- A file whose name ends in `.cbz` or `.cbr`. Both are added to the formats the tool lists.
- The tool looks inside the file to learn the container: zip or RAR. The name is not trusted. A `.cbr` that is really a zip is common and is read as a zip.
- **A page** is an entry whose name ends in a picture extension. Entries in a `__MACOSX` folder, entries whose name starts with a dot, and `Thumbs.db` are not pages.
- **Page order** is the natural order of the full entry names, ignoring letter case, so `page2` comes before `page10`. Page 1 is the cover. This is how comic readers order pages.
- **The tag file** is `ComicInfo.xml` at the top level of the archive, in any letter case.

An archive is **not usable** when any of these is true: it cannot be opened, it is password protected, it is one part of a multi-part RAR, it has no pages, two entries share a name, an entry name is an absolute path or contains `..`, a zip entry name is not plain ASCII and is not marked as UTF-8, or a compressed RAR is met and no RAR program is found.

The rule about zip entry names exists because of old zips, often manga, whose names are stored in a legacy code page. Python reads such a name as the wrong letters and would write those wrong letters back as UTF-8. A comic reader could then show and order the pages differently. Sending such a file to review keeps the promise that no page is renamed or reordered. A not usable archive follows the path a damaged PDF follows today: the inventory records the error, the first draft makes it a `review` row with the reason, and it is copied unchanged to the review folder. It is never renamed or tagged. For a missing RAR program the reason says so and names what to install.

### 2. Inventory

Each comic archive entry in the inventory gains:

- `pages`: the number of pages.
- `container`: `zip` or `rar`.
- `comic_info`: the fields found in the tag file, as text, or empty. A tag file that is not valid XML is recorded as an error text here and does not make the archive unusable.

The file fingerprints are computed as for any file. Duplicate detection is unchanged.

**Runs started before this change.** Every later step compares the files in the source folder with the run's inventory, and stops when a file appears that the inventory does not list (`source_paths` in `run_state.py`, used by preview, apply, verify, archive, recover and audit). Adding two formats would make an earlier run stop if its source folder holds comic files. So a new run records the formats it lists in `run.json`, and a run with no such record lists only the four formats that existed before: PDF, EPUB, MOBI and AZW3. An earlier run therefore goes on ignoring comic files, as it did when it was inventoried.

### 3. The first draft

Every usable comic archive gets a row with `type: comic`, `action: clean`, the title set to the file name without its extension, and the destination `Comics/<title>.cbz`. The proposing AI then corrects the title from the cover and the pages, with `comic_info` as a hint. The naming rules are the existing ones:

- `Comics/Series - Issue 012 (2016).cbz`
- `Comics/Series - Volume 03 (2016).cbz`
- `Comics/Series (2016).cbz`

A cleaned comic archive row must have `type: comic` and a destination ending in `.cbz`. Preview refuses anything else.

A cleaned comic archive row must also leave `subject`, `keywords`, `date`, `isbn` and `issn` empty, because the tag file has no place this tool writes them to (see part 6). Preview refuses a row that fills one, so an approved value is never silently left unwritten. The first draft leaves them empty, and the instructions say that the series name is not repeated as a keyword for a comic archive. The row may name `authors`, which today is allowed only for PDF and EPUB rows (`prepare_row` in `proposal.py`). A `copy_only`, `review` or `duplicate` row keeps the source's own extension, because it is a byte copy.

### 4. Page pictures

`render_pages.py` learns to take a comic archive as well as a PDF.

- A page picture is the page's own image, saved as PNG, scaled down only when it is larger than the existing pixel limit. The DPI setting does not apply.
- The picture name and the record keep the existing form (`<source name> - page 001.png`, bound to the source fingerprint), so the preview and the approval treat them as they treat PDF page pictures.
- The batch mode (`--inventory`) renders page 1 of every PDF as today, and for every usable comic archive it renders page 1 and the last 3 pages. A comic has no text layer, so the small print at the back is needed every time.
- A page that cannot be decoded is reported as a failure for that file, as an unreadable PDF is today.

### 5. The proof

The title check covers `clean` and `copy_only` rows whose source ends in `.cbz` or `.cbr`, in addition to PDF and EPUB rows.

- A comic archive has no book text. The proof is the AI page readings made by the blind `pdf-reader` subagent from the page pictures, recorded as citations exactly as for a scanned PDF.
- The existing comic check runs unchanged: series as one run of words, issue or volume number with its label rules, year, authors if the row names any, and the file name.
- The rule that a cleaned PDF needs a page picture applies to these rows too.
- Anything unproven blocks the preview until the row is corrected or carries a `title_reason`, as today.

### 6. Tags

For a `clean` row the tool writes `ComicInfo.xml` at the top level of the output. The values come from the approved row, with the comic name split by the existing `comic_parts`:

| ComicInfo field | Value |
|---|---|
| `Series` | the series name |
| `Number` | the issue number without padding, for an issue |
| `Volume` | the volume number without padding, for a collected volume |
| `Year` | the year, when the name has one |
| `Writer` | the row's authors joined with a comma and a space, when the row names any |
| `Publisher` | the row's publisher, when it has one |

- When the source has a tag file, it is the starting point, and keeping wins over tidiness. Only the fields in the table are set. Every other element is kept exactly as it is and where it is, including elements the official schema does not know, such as fields from newer drafts or from one app. A field in the table with no value in the row is left as the source had it.
- A field in the table that the source already has is changed in place. One it does not have is added where the official ComicInfo 2.0 schema orders it among the schema's own fields that are present.
- When the source has none, or it is not valid XML, a new one is made with only these fields, in schema order. A tag file that is not valid XML is replaced, and the preview says so.
- A tag file this tool makes new validates against the official ComicInfo 2.0 schema. A tag file it only updates is not promised to validate, because it may hold elements or values the schema does not allow, and those are kept.
- `Title` is not written. In ComicInfo it means the story's own title, which this tool does not establish.
- The tool's `subject`, `keywords`, `date`, `isbn` and `issn` fields are not written to a comic archive. Verification reports them as skipped.

### 7. Building the output

For a `clean` row, apply builds a new zip in the staging area:

- Every entry of the source except the tag file is written with the same name and the same bytes, in the source's own entry order.
- Pictures are stored without compression. They are already compressed.
- The new `ComicInfo.xml` is written last.
- A zip source keeps its archive comment and each entry's date.
- A RAR source goes through the same steps. The result is the conversion.

The source is never changed. It is archived after publication as any source is today.

### 8. Verification

The rule that source and output must be the same file type gets one exception: a comic archive source with a `clean` action and an output ending in `.cbz`.

For a `clean` comic archive, verification reopens both files and requires all of these:

- The output is a zip that passes its own integrity test.
- The output's entries are exactly the source's entries, apart from the tag file: same names, same count, same bytes (compared by SHA-256), same order.
- The output has one tag file at the top level. Reading it back gives the approved value for every field written, and the source's value for every other field.
- The source did not change while this ran, as today.

A failure on any point fails the row and nothing is published for it, as today. The byte copy check for `copy_only`, `review` and `duplicate` rows is unchanged.

### 9. The preview

A comic archive row shows what a comic PDF row shows: the page pictures, each check result and the AI readings. It also shows:

- The page count.
- The tag fields that will be written, with their values.
- For a source that is a RAR inside, whatever its name ends in, the line `Converted from RAR to zip. Pages are copied unchanged.`
- For a source named `.cbr` that is a zip inside, the line `Named .cbr but is a zip. The copy is named .cbz.`
- For a tag file that will be replaced because it is not valid XML, a line saying so.

All of this is part of the payload the approval digest binds. A payload with no comic archive rows is unchanged, so earlier approvals still rebuild. When an approved plan is rebuilt, the new comic data is taken from the approval or recomputed, in the way `visual_evidence` and `title_checks` are handled in `approved_plan` today.

### 10. Instructions and release

- `skill/SKILL.md` and `skill/references/conventions.md`: comic archives, the page pictures to read, the tag fields, the conversion, and what a not usable archive means.
- `README.md`, `SETUP-PROMPT.md`, `UPDATE-PROMPT.md`: the new `rarfile` requirement, and that CBR files need 7-Zip with RAR support or `unrar`. Without one, compressed CBR files go to review.
- `skill/requirements.txt` and `skill/constraints.txt` gain `rarfile`.
- The release file list and the release check cover the new files, and the release check cleans one CBZ end to end.

## My calls

These were not decided by the owner. Each is my choice and can be changed.

- A cleaned comic archive must be `type: comic`. A scanned book saved as a CBZ can only be copied or sent to review.
- Batch render shows page 1 and the last 3 pages of a comic archive. More pages can be rendered one file at a time.
- The first draft does not build the comic name from the tags inside the file. The proposing AI does, with the cover in front of it.
- An issue number goes to `Number` and a collected volume number goes to `Volume`.
- `Publisher` is written from the row without a check, as it is for a PDF today.
- A not usable archive goes to review. It is not held, so the owner still gets a copy to look at.
- Junk entries such as `Thumbs.db` are copied into the output unchanged. Nothing inside an archive is ever dropped.
- An archive in which a tag file sits only in a subfolder gets a new one at the top level. The one in the subfolder is kept as an ordinary entry.
- A zip whose entry names are in a legacy code page goes to review and is not cleaned. The other choice is to clean it and accept that those names change.
- A cleaned comic archive row may not carry a subject, keywords, date, ISBN or ISSN. Preview refuses it.
- An existing tag file keeps everything this tool does not set, even where that means the file does not pass the official schema.
- A run inventoried before this change keeps ignoring comic files until a new run is started.

### Added while planning

These came up when the build plan was written and the open facts were checked. They are also my choices.

- Pillow decodes the page pictures. PyMuPDF 1.28.2 cannot open WebP, which many comics use. Pillow is already installed and pinned, and is now listed as a requirement. AVIF pages are read too.
- More reasons make an archive not usable, each for the same promise that nothing is renamed, dropped or guessed: an entry name that holds a backslash, an entry name in a zip or a RAR whose encoding is not marked (found in review while building: such a RAR name would have been written back changed), two tag files at the top level that differ only in letter case, a tag file larger than 5 MB, more than 10,000 entries, and a symbolic link inside a RAR.
- A compressed RAR is judged usable only after one real read through the RAR program. A program can be present and still unable to read RAR, such as 7-Zip without its RAR part.
- On Windows, 7-Zip is also looked for in its usual Program Files folder, because its installer does not put it on the PATH.
- An invalid tag file is recorded in its own inventory field, `comic_info_error`, beside `comic_info`.
- When an approved plan is rebuilt, the comic data is computed again and not copied from the approval. If what would be written no longer matches what was approved, the run stops and asks for a new preview.
- The Linux test device installs `unar` as its RAR program, and the test devices fail, not skip, when no RAR program works.

### Added while building

These came from the reviews of the finished code. They are also my choices.

- Four more reasons make a zip not usable, for the same promise: a folder entry that holds data, an entry name that holds a NUL, an entry that carries a Unicode name field (Info-ZIP record 0x7075) without being marked UTF-8, and an entry in a compression method that not every supported Python version can read. The last two also stop the verdict from depending on the Python version.
- Only the first `ComicInfo.xml` element of each name this tool sets is written. A later element with the same name is kept and is verified as unchanged.
- The preview note for a replaced tag file reads "ComicInfo.xml cannot be used and is replaced by a new one.", because it is shown both for invalid XML and for a file whose root element is not `ComicInfo`.
- Known limit, not fixed: `rarfile` cuts a RAR entry name at a NUL before this tool sees it, so such an entry would be written under the cut name. It needs a damaged or crafted RAR. Closing it would mean reading RAR headers by hand.
- Open question for the owner: `Number`, `Volume` and `Year` values that the source tag file already has, and that the new name does not set, stay as they were. A file renamed from an issue to a volume keeps its old `Number` beside the new `Volume`.

## Left to the builder

- The module layout. One small module that opens either container behind the `zipfile` style of interface that `rarfile` shares is the likely shape.
- The exact list of picture extensions, and whether PyMuPDF or the already installed Pillow decodes a page for its picture. WebP must be checked on both supported Python versions.
- How natural order is implemented. It must be pinned by tests, including `page2` before `page10` and mixed letter case.
- How the missing RAR program is detected and worded.
- RAR test files. Free tools cannot make a RAR. Options: small RAR files from the `rarfile` test suite with its ISC license note, or a test helper that writes a stored RAR, marked as a deliberate hand-roll. Tests that need a RAR program must skip, with a reason, when none is found, and the continuous integration devices should have one installed so the tests do run there.
- A copy of the official ComicInfo 2.0 schema (MIT license) as a test fixture, with its license note, to check written tag files with `lxml`.
- Limits against hostile archives: a cap on the size of one entry read into memory and on the number of entries.
