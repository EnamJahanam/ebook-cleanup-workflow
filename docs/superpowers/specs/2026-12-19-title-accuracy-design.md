# Title accuracy checks: design

Date: 2026-12-19. Status: waiting for approval.

## Intent

A wrong title or author on a cleaned book is the worst quiet failure this skill can have. The file is renamed, retagged, verified and reported as correct, and nobody notices.

Today the title depends on one AI reading the pages well and on a person noticing a mistake in the preview. The tool has strict proof rules for an ISBN and none for a title. This change gives the title the same treatment: the tool itself must find the proposed title and author in the book, or a written reason must be recorded, and the person approving sees the page next to the proposal.

## What is true today

- A `clean` book row needs no title evidence. The first draft (`build_manifest.py`) proposes `clean` when the embedded metadata has a title and an author, without comparing either with any page.
- `inventory.py` keeps the text of only one page: the first of the first three pages that has text (`read_pdf_meta` in `metadata.py`).
- The preview page lists rendered pages as text links (`html_preview` in `preview.py`). Nothing requires a row to have a rendered page.
- The catalogue lookup (`lookup_isbn.py`) needs an ISBN.
- A magazine's name comes from issue clues in the file name, the embedded title and the first 400 characters of one page (`build_entries` in `build_manifest.py`). Two clues that disagree send the file to review. A name that only the file name states is accepted with nothing in the magazine confirming it.
- Rendered pages cited in a row's evidence are already bound to the approval by source fingerprint, render settings and image fingerprint (`visual_evidence` in `preview.py`, `validate_descriptors` in `render_pages.py`).
- `render_pages.py` already tells a page with a usable text layer from one without (`MIN_TEXT`, `text_badness`).
- The tool has no notion of a comic: no type, no folder, no naming rule. A comic saved as a PDF is drafted as a book or a magazine, whichever its clues resemble. CBZ and CBR files are not opened at all (`FORMATS` in `common.py` lists PDF, EPUB, MOBI and AZW3).
- The identifier scan (`scan_pdf` in `scan_ids.py`) reads the first 40 pages only. An ISBN printed on the back cover of a longer book is never seen.

## Goals

1. Code checks the proposed title, subtitle and each author of a book against the book's own text, and each part of a magazine's issue name against the magazine.
2. A title or author that is not found cannot be cleaned without a written reason. Same shape as the ISBN rule.
3. Scanned books, which have no text for code to read, are covered by a separate AI reading of the page pictures.
4. The preview page shows the page pictures and the check result next to each proposal, so a person can confirm a title at a glance.
5. Books without an ISBN can be looked up in the catalogues by title and author.
6. A comic saved as a PDF has its own type, folder, naming rule and check.

## Non-goals

- CBZ and CBR comic files. The library has them, and they need their own project after this one: see "Follow-up project" at the end.
- Kindle files (MOBI, AZW3). The tool does not read their text today. This includes Kindle `copy_only` rows, which are renamed without any check. A `copy_only` PDF or EPUB is checked like a `clean` one: the review of the finished branch found it was a way to rename a file with no check.
- OCR programs. The AI's vision reads scanned pages.
- New report content. The check result lives in the preview and in the approved plan. The cleanup report and audit trail are not changed.
- Checking publisher, date or subject against the book.

## Anti-goals

- A check that blocks so often that people write "ok" as the reason for every book. A found result must be easy to reach for a correctly titled book.
- A check that the same AI can satisfy by writing its own guess twice without anyone seeing it. Where the proof comes from an AI reading, the preview must say so.
- Breaking a run that was approved before this change.

## Constraints

- Python 3.10 to 3.14, Windows and Linux, no new dependency. PyMuPDF, lxml and the standard library cover everything here.
- An existing approval must still rebuild to the same digest (`approved_plan` in `run_state.py` rebuilds the payload and compares it with `approved.json`).
- The preview page must stay reproducible from `preview.json`, because approval compares the page on disk with a fresh render of it (`require_displayed_page`).
- No personal paths or names in anything committed. The repository is public.

## Approaches considered

**A. Code check against the book's text, AI vision for scans, pictures in the preview, catalogue search (chosen).** Code reads the text layer where one exists, which is proof no AI can bend. Where there is no text layer, a separate AI reading stands in for it and the preview says so. No new dependency. The weak spot is scanned books: the proof there is an AI reading checked against an AI proposal, with the person's eye on the picture as the last guard.

**B. An OCR program for scanned pages.** PyMuPDF can call Tesseract (`Page.get_textpage_ocr`). The check would be fully mechanical for scans too. It needs Tesseract and its language data installed and found on every device, and OCR of decorative title pages is often poor. Not chosen: the project owner decided the AI's vision should read scanned pages.

**C. A second AI reads every book and code compares the two readings.** Not chosen for text books: it doubles the AI cost per book, and code reading the real text is stronger proof than a second AI. The idea is kept for scanned books only, as part of A.

## Design

### 1. The title check

Runs in `preview.py` for every row with `action: clean` or `copy_only` whose source is a PDF or an EPUB. A row with `type: magazine` gets the magazine check below, and a row with `type: comic` gets the comic check. Every other row, including one with no `type` or `unknown`, is checked as a book. Nothing validates `type` today, so the preview also shows each row's `type`.

**Book text.**
- PDF: the text layer of each of the first 10 pages and the last 3 pages, page by page. The back cover and the pages just before it often carry the title, the author and the imprint.
- EPUB: the visible text of each of the first 5 and the last 3 spine documents, document by document. Position 1 is the first spine document.
- A short book is read once: pages that fall in both ranges are not read twice.
- Plus the AI page readings described in part 2.

**Matching.** Both sides are normalized with the existing `text_key` (case, punctuation and spacing ignored, line breaks become spaces).
- Title: found when the words of the main title appear as one unbroken run of words in the text of a single page.
- Subtitle: checked the same way, on its own, when the row has one. An EPUB row uses its `main_title` and `subtitle`. A PDF row is split at the first colon followed by a space; with no such colon the whole title is the main title.
- Authors: each name in `authors` (or the legacy split of `author`) is checked on its own. A name is found when every word of it longer than one character appears in the text of a single page, in any order. So `SMITH, John` matches `John Smith`, and `J. R. R. Tolkien` needs only `tolkien`.
- An empty author or an empty subtitle has nothing to check.
- File name: the output file name (`dst`, without folder and extension) is what the person sees in the library, and today nothing ties it to the title field. It is found when it contains the words of the main title as one unbroken run and every word, longer than one character, of at least one author. With no author, the title alone is enough. Characters replaced for portability do not matter, because `text_key` ignores punctuation.

**Result.** For title, subtitle and each author: `found in book text` with the page, `found in AI page reading` with the page, or `not found`. Book text wins when both would match. For the file name: `matches title and author` or `differs`.

**Rule.** If any checked field is `not found`, or the file name `differs`, the row needs a nonblank `title_reason`. Without one, preview reports a conflict naming the row and the fields, and the plan cannot be approved. `title_reason` is a new optional manifest field, shown in the preview beside the result.

**Where the result is kept.** In the approved plan, as a new top-level list beside `visual_evidence`, so the digest binds it. Apply and the later steps do not run the check again: they trust the approved plan, as they do for every other decision.

**Older runs.** A plan approved before this change has no such list. It still rebuilds to its digest and can be applied, verified, archived, resumed and restored exactly as before. The rule binds every new preview.

**Known ceiling.** A very short title such as `It` or `Emma` can be found by accident in almost any book. The check proves the words are printed in the first pages, not that they are the title. The picture in the preview is the guard for that.

### 1b. The magazine check

A magazine has no title page and no author. Its proposed title is an issue name such as `T3 - October 2016 (UK)`. The existing parser (`issue_fields` in `build_manifest.py`) splits that name into parts, and each part the name states is checked against the same text as a book: the first 10 and last 3 pages, plus AI page readings.

- Magazine name (masthead): found when its words appear as one unbroken run on a single page.
- Date: found when the year and, where the name states them, the month and the day appear on one page. A month matches by its full name or its first three letters.
- Issue number: found when the number appears on a page in an issue pattern, such as `Issue 25` or `No. 25`, by the existing `ISSUE` rule.
- Country or region: not checked by code. It is rarely printed in a way code can trust. It stays a decision the person confirms from the cover picture.
- Other words: any word of the name that is not the masthead, the date, the issue number or the country must be found, together with the other such words, on one page. A name the issue parser finds no masthead in, usually one with no ` - `, takes what is left after the date, issue number and country as its masthead.
- Authors: checked as for a book, when the row has any.
- File name: `matches` when it contains the words of the proposed title as one unbroken run.

The results, the `title_reason` rule and the place the result is kept are the same as for a book. A masthead is usually artwork, so the usual proof for it will be an AI reading of the cover, labelled as such. The contents or imprint page normally prints the date and issue number as real text.

The existing clue rules are not changed. A magazine whose clues disagree still goes to review before this check is reached.

### 1c. Comics saved as PDF

A new `type: comic`, kept in a `Comics/` folder. The proposing AI sets it from the cover. The first draft is not taught to recognise comics.

**Naming.** In the same style as magazines:

- A single issue: `Comics/Series - Issue 012 (2016).pdf`. The issue number is padded to three digits so a series sorts in order.
- A collected volume: `Comics/Series - Volume 03 (2016).pdf`. The volume number is padded to two digits.
- A one-off with no number: `Comics/Series (2016).pdf`.
- The year is included when it is evidenced, and left out otherwise.

The proposed title is the same text as the file name, without folder and extension. The author field stays empty unless creators are evidenced on the pages. Subject and keywords follow the magazine pattern, with the series name as the keyword.

**The check.** The parts are taken from the proposed title, so the name and the check cannot drift apart. Each is checked against the first 10 and last 3 pages plus AI page readings.

- Series name: found when its words appear as one unbroken run on a single page.
- Issue or volume number: found when it appears in a pattern such as `#12`, `No. 12`, `Issue 12`, `Vol. 3` or `Volume 3`, or stands alone on its own line on a page where the series name is also found. Covers often print only the bare number. A number labelled as the other kind does not count: `Vol. 3` does not prove issue 3. Leading zeros do not matter.
- Year: found when it appears on a page. The small print with the publisher and date is usually on the first or the last page.
- File name: `matches` when it contains the words of the proposed title as one unbroken run.

The results, the `title_reason` rule and the place the result is kept are the same as for a book.

A comic's pages are pictures, so code will rarely find anything in a text layer. In practice the proof for a comic is an AI reading of the cover and the small print, labelled as an AI reading, with the cover picture beside it in the preview.

### 2. Scanned books

**A third bundled subagent, `pdf-reader`.** It is given page pictures from the run's `pages/` folder and nothing else: no manifest and no proposed title. It returns the text printed on each page as it is printed, without correcting or guessing, and marks anything it cannot read. It cannot edit files or run commands.

A rendered picture is named after its source file (`<source name> - page 001.png`), and that name is part of what old approvals bind, so it stays. The reader therefore sees the source file name in the path. Its instructions tell it to transcribe only what is printed and to ignore the path. This is a stated limit, not a guarantee.

**Recording a reading.** The reading goes into the row's existing citation for that page, as a new `text` field:

```json
{"source": "rendered_page", "page": 2, "text": "THE ART OF ELECTRONICS\nPaul Horowitz\nWinfield Hill"}
```

The existing binding of cited pages already ties this to the exact picture, so a changed picture needs a new preview.

**Use in the check.** A reading counts for any cited page, with or without a text layer. Many scans carry a poor OCR layer, and many digital books print the title as artwork, so limiting readings to pages with no text would push most of those books to a written reason. The guard is the label: a match that comes from a reading always shows as `found in AI page reading`, never as `found in book text`, and the reading is printed beside its picture in the preview.

**Where subagents are not available.** The main AI writes the reading down from the picture before it proposes a title. The result is still shown as `found in AI page reading`. This is weaker, and the skill instructions say so.

**Honest limit.** Code cannot prove who wrote a reading or that it was written blind. For scanned books the proof is two AI readings that agree, plus the person comparing the picture and the reading in the preview.

### 3. The preview page

- Each rendered page of a row is shown as a small picture that opens the full image, in place of the text link. Pictures load lazily, so a large library still opens.
- Under the proposal: one line per checked field with its result and page, then `title_reason` when there is one.
- An AI page reading is shown as text beside its picture.
- Every `clean` or `copy_only` PDF row, whatever its type, needs at least one rendered page. A picture of a PDF whose page count inventory could not read is ignored. Without one, preview reports a conflict. EPUB and Kindle rows are not rendered today and are exempt.
- To make that rule practical for a large library, `render_pages.py` gains a batch mode that renders page 1 of every PDF in the run's inventory. This is my call: without it, the AI would run one command per book.

### 4. Catalogue search by title and author

`lookup_isbn.py` gains a search mode for books with no ISBN. It asks Open Library and Google Books for the title and author and compares each returned record's title and authors with the row, using the same normalization as `compare_record`. `compare_record` itself needs an ISBN and treats any different title as a contradiction, which would be wrong for search results that naturally include other books, so the search has its own outcome rules:

- `confirmed`: a returned record has the same title and the same authors.
- `contradiction`: no record is confirmed, and a record has the same title with different authors.
- `no_match`: neither of the above.
- `unavailable` or `timeout`: the provider could not be asked.

`confirmed` wins over the others. The outcome is saved as evidence of kind `title_lookup` with the provider and record link.

The preview shows it. It never blocks and never fills in a title, author or ISBN by itself.

This sends a book's title and author to those two services, where the ISBN lookup sends only the ISBN. It runs only when the command is run for that book. The skill instructions say this.

### 5. Identifiers at the back

`scan_ids.py` also reads the last 3 pages of each PDF, so a back cover ISBN or ISSN becomes a candidate with its page number. The existing context rules still apply: one printed among adverts or "also by" lists stays marked as such.

Side effect, stated plainly: back pages often advertise other books. A second ISBN found there makes the existing "multiple printed identifiers" rule send the book to review. That costs a look, and never makes a result less accurate. That rule is not changed here.

### 6. Instructions

`SKILL.md`, `references/conventions.md` and the agent files are updated to tell the AI to look at the back cover and the last pages when the front pages do not settle a book, and to describe the check, `title_reason`, the reader subagent, the picture rule, the batch render and the title search. `install_agents.py`, `tools/package_skill.py` and discovery checking learn the third agent. An existing installation gets it through the normal update.

## My calls, for you to check

- The check looks at the first 10 and last 3 PDF pages, and the first 5 and last 3 EPUB spine documents.
- The ISBN scan also reads the last 3 PDF pages, and the rule for several ISBNs in one book stays as it is.
- Every clean or copy_only PDF or EPUB row is checked: as a magazine or comic when labelled one, otherwise as a book. The preview shows the label.
- A magazine's country or region is not checked by code.
- Comic names follow the three forms shown, with padded numbers, and the first draft does not detect comics.
- CBZ and CBR are a separate project after this one.
- The output file name must agree with the checked title and one author, or the row needs a written reason.
- An AI page reading counts on any cited page and is always labelled as an AI reading.
- The reader subagent can see the source file name in the picture path. It is told to ignore it.
- The title search has its own outcome rules, and a match on any returned record counts as confirmed.
- An author name matches on its words in any order, and single letters are ignored.
- Old approved runs keep working unchanged, where the ISBN rule chose to refuse them. Refusing here would block every old run, because none has title proof.
- The first draft (`build_manifest.py`) is left as it is. The preview rule catches what it proposes.
- The batch render of page 1 is included. It does not render back pages: the AI renders those for a book when it needs them.
- The title search informs only.

## Left to the builder

- The name and exact shape of the new list in the approved plan, and of the `title_lookup` evidence.
- How EPUB spine text is extracted, within lxml and the existing `epub_package.py` helpers.
- The preview's exact HTML and CSS, within "small picture, result lines, reading text".
- The batch render's flag names, and its DPI.
- The provider query formats, checked against the current Open Library and Google Books documentation.
- Test layout, following the existing `skill/tests` files, test first.

## Follow-up project: CBZ and CBR comics

Not part of this change. To be designed on its own once this one has landed, because it builds on the comic type and check above.

- A CBZ is a zip of page images and a CBR is a RAR of them. The tool must learn to inventory them, show their pages, and verify a copy page by page.
- Their metadata lives in a `ComicInfo.xml` file inside the archive, not in PDF or EPUB fields.
- RAR is the open question. Reading one needs an extra program or library on every device, and free tools cannot write one. The design will have to choose between copying CBR files unchanged and converting them.
