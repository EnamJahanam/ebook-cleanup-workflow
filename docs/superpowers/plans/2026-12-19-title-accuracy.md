# Title Accuracy Checks Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The preview refuses a cleaned book, magazine or comic whose proposed title, author or file name the tool cannot find in the file itself, unless a written reason is recorded, and it shows the page pictures beside each proposal.

**Architecture:** One new pure module, `skill/scripts/title_check.py`, holds the matching rules and the text readers. `preview.py` calls it for every clean PDF and EPUB row, stores the results in the plan as `title_checks` beside `visual_evidence`, and reports a conflict for anything unproven. Everything after approval trusts the approved plan, so apply, verify, archive and recover are not touched.

**Tech Stack:** Python 3.10 to 3.14, PyMuPDF, lxml, the standard library, pytest. No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-19-title-accuracy-design.md`. Read it before starting a task.

## Global Constraints

- Work on branch `feat/title-accuracy`. Commit after every task. End each commit message with `Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>`.
- Python 3.10 to 3.14 on Windows and Linux. No new entry in `skill/requirements.txt` or `skill/constraints.txt`.
- Test first: write the failing test, see it fail, then write the code.
- Run tests from the repository root with `python -B -m pytest -q <path>`. The full suite is `python -B -m pytest -q`.
- A plan approved before this change has no `title_checks` key and must still rebuild to its digest and apply.
- `reports/preview.html` must stay a pure function of `preview.json`. Approval compares the two (`require_displayed_page` in `preview.py`).
- The new rules apply only where `config["schema_version"] == 2`, as `visual_evidence` does.
- No test-only switch, environment variable or flag may turn a new rule off. Fixtures must satisfy the rules.
- No em dash or en dash in any file you write. No personal path, user name or email in any committed file: the repository is public.
- A new script or test file must be added to `REQUIRED_FILES` in `tools/package_skill.py`, or the release inventory test fails.
- Normalize text for comparison only with `common.text_key`.

## Review Focus

Inputs the spec implies but does not spell out. Each has a test in the task named.

1. A title in a script written without spaces (Japanese, Chinese, Thai). Expected: found when the title's characters appear in the page, since there are no word edges to respect. Task 1.
2. A book shorter than 13 pages, down to one page. Expected: each page is read once, never twice, and nothing fails. Task 3.
3. A PDF that is password protected or damaged when the preview runs. Expected: one conflict naming that file, no traceback, every other row still listed. Task 4.
4. An EPUB section that is not well formed, or holds only a cover image. Expected: it counts as empty text and the check carries on. Task 3.
5. A page reading whose `text` is not a string. Expected: a conflict naming the row and the page. A blank reading is ignored. Tasks 3 and 4.

## File Structure

| File | Responsibility |
| --- | --- |
| `skill/scripts/title_check.py` (new) | Matching rules; book, magazine and comic checks; reading PDF pages, EPUB sections and AI readings. No file writes. |
| `skill/tests/test_title_check.py` (new) | Tests for the module and for its use by preview. |
| `skill/scripts/common.py` | Gains `edge_positions`, shared by the title check and the identifier scan. |
| `skill/scripts/epub_package.py` | `EpubPackage` keeps the spine member names. |
| `skill/scripts/preflight.py` | `title_reason` joins `TEXT_FIELDS`. |
| `skill/scripts/preview.py` | Runs the check, the picture rule, and renders the page. |
| `skill/scripts/run_state.py` | `approved_plan` carries `title_checks` from the approval. |
| `skill/scripts/render_pages.py` | Batch render of page 1 for a whole inventory. |
| `skill/scripts/scan_ids.py` | Reads the last 3 pages too. |
| `skill/scripts/lookup_isbn.py` | Search by title and author. |
| `skill/agents/pdf-reader.md` (new) | The blind page reader. |
| `skill/scripts/install_agents.py`, `tools/package_skill.py`, `tools/qualify_release.py`, `tools/test_*.py` | Learn the third agent and satisfy the new rules. |
| `skill/SKILL.md`, `skill/references/conventions.md`, `README.md`, `SETUP-PROMPT.md`, `UPDATE-PROMPT.md` | Instructions. |

---

### Task 1: Matching rules and the book check

**Files:**
- Create: `skill/scripts/title_check.py`, `skill/tests/test_title_check.py`
- Modify: `tools/package_skill.py` (add `scripts/title_check.py` and `tests/test_title_check.py` to `REQUIRED_FILES`, in alphabetical place)

**Interfaces:**
- Consumes: `common.text_key`, `metadata.split_creators`.
- Produces:
  - `Page = tuple[int, str]`: a 1-based page number, or spine position, and its raw text.
  - `find_run(phrase: str, pages: list[Page]) -> int | None`: first page where the words of `phrase` appear as one unbroken run of whole words.
  - `find_words(name: str, pages: list[Page]) -> int | None`: first page that holds every word of `name` longer than one character, in any order.
  - `locate(finder, value: str, book_text: list[Page], read_text: list[Page]) -> dict`: `{"status": "book_text" | "ai_reading" | "not_found", "page": int | None}`. `book_text` is tried first.
  - `check_book(row: dict, book_text: list[Page], read_text: list[Page]) -> list[dict]`: one dict per checked field, `{"field", "value", "status", "page"}`. Fields in order: `title`, `subtitle` when nonblank, one `author` per name, then `file_name` with status `matches` or `differs` and no `page` key.

- [ ] **Step 1: Write the failing tests** in `skill/tests/test_title_check.py`

```python
from title_check import check_book, find_run, find_words

COVER = [(1, "cover"), (2, "THE ART OF\nElectronics\nThird Edition\nPaul Horowitz")]

def test_title_found_across_line_break_and_case():
    assert find_run("The Art of Electronics", COVER) == 2

def test_title_needs_whole_words():
    assert find_run("Art", [(1, "Party time")]) is None
    assert find_run("", COVER) is None and find_run("?!", COVER) is None

def test_ligature_in_page_text():
    assert find_run("The Office", [(1, "The O\ufb03ce")]) == 1

def test_script_without_spaces_matches_inside_a_line():
    assert find_run("東京", [(1, "東京の本")]) == 1
    assert find_run("東京", [(1, "京都の本")]) is None

def test_author_words_in_any_order():
    assert find_words("John Smith", [(1, "SMITH, John")]) == 1
    assert find_words("J. R. R. Tolkien", [(3, "by JRR Tolkien")]) == 3
    assert find_words("John Smith", [(1, "John"), (2, "Smith")]) is None
    assert find_words("X", [(1, "X marks the spot")]) is None

def test_book_fields_and_sources():
    row = {"src": "a.pdf", "dst": "Books/Paul Horowitz - The Art of Electronics.pdf",
           "title": "The Art of Electronics: Third Edition",
           "authors": ["Paul Horowitz", "Winfield Hill"]}
    fields = check_book(row, COVER, [(1, "Winfield Hill"), (2, "The Art of Electronics")])
    assert [(f["field"], f["value"], f["status"], f.get("page")) for f in fields] == [
        ("title", "The Art of Electronics", "book_text", 2),      # book text wins over the reading
        ("subtitle", "Third Edition", "book_text", 2),
        ("author", "Paul Horowitz", "book_text", 2),
        ("author", "Winfield Hill", "ai_reading", 1),
        ("file_name", "Paul Horowitz - The Art of Electronics", "matches", None)]

def test_epub_components_keep_a_colon_in_the_main_title():
    row = {"src": "a.epub", "dst": "Books/Rome_ A History.epub", "title": "Rome: A History: Volume 1",
           "main_title": "Rome: A History", "subtitle": "Volume 1", "author": ""}
    fields = check_book(row, [(1, "ROME: A HISTORY")], [])
    assert [(f["field"], f["status"]) for f in fields] == [
        ("title", "book_text"), ("subtitle", "not_found"), ("file_name", "matches")]

def test_file_name_must_carry_title_and_one_author():
    row = {"src": "a.pdf", "dst": "Books/Someone Else - Other Book.pdf", "title": "Dune", "author": "Frank Herbert"}
    assert check_book(row, [(1, "Dune Frank Herbert")], [])[-1]["status"] == "differs"
```

- [ ] **Step 2: Run them and see them fail**

Run: `python -B -m pytest -q skill/tests/test_title_check.py`
Expected: collection error, `No module named 'title_check'`.

- [ ] **Step 3: Implement the functions in `skill/scripts/title_check.py`**

Decisions the signatures do not settle:
- `find_run`: with `key = text_key(phrase)` and `page = text_key(text)`, a hit is `f" {key} " in f" {page} "`. An empty key never matches. If `key` holds any character whose `unicodedata.name` starts with `CJK`, `HIRAGANA`, `KATAKANA` or `THAI`, a hit is also `key.replace(" ", "") in page.replace(" ", "")`. Mark that branch with a `# ponytail:` comment naming the four scripts as the ceiling.
- `find_words`: no word longer than one character means no match.
- Title split: when the row has `main_title`, use it and `row.get("subtitle", "")`. Otherwise split `title` at the first `": "`. No such colon means the whole title is the main title.
- Author names: `row["authors"]` when present, else `split_creators(row.get("author", ""))`.
- `file_name`: the stem of `dst`. It `matches` when `find_run(main_title, [(0, stem)])` hits and either there are no author names or `find_words(name, [(0, stem)])` hits for at least one.

- [ ] **Step 4: Run the tests and the release inventory**

Run: `python -B -m pytest -q skill/tests/test_title_check.py tools/test_release.py -k "title_check or release_inventory"`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add skill/scripts/title_check.py skill/tests/test_title_check.py tools/package_skill.py
git commit -m "Check a proposed book title and authors against page text"
```

---

### Task 2: The magazine and comic checks

**Files:**
- Modify: `skill/scripts/title_check.py`, `skill/tests/test_title_check.py`

**Interfaces:**
- Consumes: Task 1; `build_manifest.issue_fields`, `build_manifest.ISSUE`, `build_manifest.MONTHS`.
- Produces:
  - `comic_parts(title: str) -> dict`: `{"series": str, "kind": "issue" | "volume" | None, "number": int | None, "year": int | None}`.
  - `check_magazine(row, book_text, read_text) -> list[dict]`: fields `masthead`, `date`, `issue_number` for the parts the title states, then `file_name`.
  - `check_comic(row, book_text, read_text) -> list[dict]`: fields `series`, `number` and `year` for the parts the title states, then `file_name`.
  - `check_row(row: dict, book_text: list[Page], read_text: list[Page]) -> dict | None`: `None` unless `action` is `clean` and the source ends in `.pdf` or `.epub`. Otherwise `{"src": row["src"], "kind": "book" | "magazine" | "comic", "fields": [...]}`. `kind` follows `row.get("type")`: `magazine`, `comic`, anything else is `book`.
  - `unproven(check: dict) -> list[str]`: a label for each field whose status is `not_found` or `differs`. An author's label is `author <name>`. Others use the field name.

- [ ] **Step 1: Write the failing tests**

```python
from title_check import check_comic, check_magazine, check_row, comic_parts, unproven

def statuses(fields):
    return {f["field"]: f["status"] for f in fields}

def test_magazine_parts_are_checked_separately():
    row = {"src": "t3.pdf", "dst": "Magazines/T3 - October 2016 (UK).pdf", "title": "T3 - October 2016 (UK)"}
    assert statuses(check_magazine(row, [(4, "Published Oct 2016")], [(1, "T3")])) == {
        "masthead": "ai_reading", "date": "book_text", "file_name": "matches"}   # no region field, no issue field
    assert statuses(check_magazine(row, [(1, "T3"), (4, "2016")], []))["date"] == "not_found"

def test_magazine_issue_number_needs_an_issue_pattern():
    row = {"src": "r.pdf", "dst": "Magazines/RasPi - Issue 25 (2016, UK).pdf", "title": "RasPi - Issue 25 (2016, UK)"}
    assert statuses(check_magazine(row, [(1, "RasPi"), (3, "No. 25 2016")], []))["issue_number"] == "book_text"
    assert statuses(check_magazine(row, [(1, "RasPi 25 2016")], []))["issue_number"] == "not_found"

def test_comic_name_forms():
    assert comic_parts("Saga - Issue 012 (2016)") == {"series": "Saga", "kind": "issue", "number": 12, "year": 2016}
    assert comic_parts("Maus - Volume 01") == {"series": "Maus", "kind": "volume", "number": 1, "year": None}
    assert comic_parts("Watchmen (1987)") == {"series": "Watchmen", "kind": None, "number": None, "year": 1987}

def test_comic_number_by_pattern_or_beside_the_series_name():
    row = {"src": "s.pdf", "dst": "Comics/Saga - Issue 012 (2016).pdf", "title": "Saga - Issue 012 (2016)", "type": "comic"}
    assert statuses(check_comic(row, [], [(1, "SAGA\n12"), (2, "(c) 2016 Image Comics")])) == {
        "series": "ai_reading", "number": "ai_reading", "year": "ai_reading", "file_name": "matches"}
    assert statuses(check_comic(row, [], [(1, "SAGA"), (2, "page 12")]))["number"] == "not_found"
    assert statuses(check_comic(row, [], [(1, "SAGA"), (2, "#12")]))["number"] == "ai_reading"

def test_check_row_picks_the_kind_and_skips_other_rows():
    base = {"src": "a.pdf", "dst": "Books/A.pdf", "title": "A", "author": ""}
    assert check_row(dict(base, action="review"), [], []) is None
    assert check_row(dict(base, action="clean", src="a.mobi"), [], []) is None
    assert check_row(dict(base, action="clean"), [], [])["kind"] == "book"            # no type
    assert check_row(dict(base, action="clean", type="unknown"), [], [])["kind"] == "book"
    assert check_row(dict(base, action="clean", type="comic"), [], [])["kind"] == "comic"

def test_unproven_names_each_failing_field():
    check = {"src": "a.pdf", "kind": "book", "fields": [
        {"field": "title", "value": "A", "status": "book_text", "page": 1},
        {"field": "author", "value": "Ann Lee", "status": "not_found", "page": None},
        {"field": "file_name", "value": "x", "status": "differs"}]}
    assert unproven(check) == ["author Ann Lee", "file_name"]
```

- [ ] **Step 2: Run them and see them fail**

Run: `python -B -m pytest -q skill/tests/test_title_check.py`
Expected: `ImportError` for the new names.

- [ ] **Step 3: Implement**

- Magazine: take `issue_fields(row["title"])`. `masthead` uses `find_run`. `date` is found on a page whose `text_key` words include the year, and the month's full name or its first three letters when a month is stated, and the day number when a day is stated. `issue_number` is found on a page where `ISSUE.finditer(raw text)` yields that number. `region` never produces a field. `file_name` matches when `find_run(row["title"], [(0, stem)])` hits.
- Comic: `comic_parts` uses `^(?P<series>.+?)(?: - (?P<kind>Issue|Volume) (?P<number>\d+))?(?: \((?P<year>(?:19|20)\d{2})\))?$`. `number` is found on any page whose raw text matches, without regard to case, `(?:#|\bno\.?\s*|\bissue\s*#?\s*|\bvol(?:ume|\.)?\s*)0*N\b`, or on a page where `find_run(series, ...)` hits and a digits-only word equals `N`. `year` is found on a page whose words include it.

- [ ] **Step 4: Run the tests**

Run: `python -B -m pytest -q skill/tests/test_title_check.py`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add skill/scripts/title_check.py skill/tests/test_title_check.py
git commit -m "Check magazine issue names and comic names against the pages"
```

---

### Task 3: Reading the file: PDF pages, EPUB sections and AI readings

**Files:**
- Modify: `skill/scripts/common.py`, `skill/scripts/epub_package.py`, `skill/scripts/title_check.py`, `skill/tests/test_title_check.py`, `skill/tests/test_common.py`

**Interfaces:**
- Produces:
  - `common.edge_positions(count: int, first: int, last: int) -> list[int]`: 1-based positions of the first `first` and last `last` of `count` items, ascending, none repeated.
  - `EpubPackage.spine: list[str]`: archive member names in spine order.
  - `title_check.PDF_FIRST, PDF_LAST, EPUB_FIRST, EPUB_LAST = 10, 3, 5, 3`.
  - `title_check.pdf_pages_text(path: Path) -> list[Page]`.
  - `title_check.epub_pages_text(path: Path, rootfile: str | None = None) -> list[Page]`.
  - `title_check.readings(row: dict) -> list[Page]`: from evidence entries with `"source": "rendered_page"` and a nonblank `text`. Raises `ValueError(f"page reading must be text: {src} page {page}")` when `text` is present and not a string.

- [ ] **Step 1: Write the failing tests**

```python
# test_common.py
def test_edge_positions():
    assert edge_positions(20, 10, 3) == [*range(1, 11), 18, 19, 20]
    assert edge_positions(11, 10, 3) == list(range(1, 12))
    assert edge_positions(1, 10, 3) == [1] and edge_positions(0, 10, 3) == []

# test_title_check.py
def numbered_pdf(path, count, password=None):
    with pymupdf.open() as doc:
        for n in range(1, count + 1):
            doc.new_page().insert_text((30, 40), f"page {n}")
        doc.save(path, **({"encryption": pymupdf.PDF_ENCRYPT_AES_256, "user_pw": password} if password else {}))
    return path

def test_pdf_reads_first_ten_and_last_three(tmp_path):
    pages = pdf_pages_text(numbered_pdf(tmp_path / "a.pdf", 20))
    assert [(n, text.strip()) for n, text in pages] == [(n, f"page {n}") for n in [*range(1, 11), 18, 19, 20]]

def test_short_pdf_reads_each_page_once(tmp_path):
    assert [n for n, _ in pdf_pages_text(numbered_pdf(tmp_path / "a.pdf", 1))] == [1]
    assert [n for n, _ in pdf_pages_text(numbered_pdf(tmp_path / "b.pdf", 12))] == list(range(1, 13))

def test_protected_pdf_is_refused(tmp_path):
    with pytest.raises(ValueError, match="password protected"):
        pdf_pages_text(numbered_pdf(tmp_path / "a.pdf", 2, password="x"))

def test_epub_reads_first_five_and_last_three_sections(tmp_path):
    book = epub_with_sections(tmp_path, [f"<p>section {n}</p>" for n in range(1, 10)])
    assert [(n, text.strip()) for n, text in epub_pages_text(book)] == [
        (n, f"section {n}") for n in [1, 2, 3, 4, 5, 7, 8, 9]]

def test_broken_or_picture_only_section_is_empty_text(tmp_path):
    book = epub_with_sections(tmp_path, ["<p>Dune", '<img src="cover.jpg"/><script>x</script>', "<p>Frank Herbert</p>"])
    assert [text.strip() for _, text in epub_pages_text(book)] == ["Dune", "", "Frank Herbert"]

def test_readings_come_from_cited_pages():
    row = {"src": "a.pdf", "evidence": [{"source": "filename", "value": "a"},
           {"source": "rendered_page", "page": 2, "text": "SAGA\n12"}, {"source": "rendered_page", "page": 3},
           {"source": "rendered_page", "page": 4, "text": "  "}]}
    assert readings(row) == [(2, "SAGA\n12")]
    row["evidence"].append({"source": "rendered_page", "page": 5, "text": 7})
    with pytest.raises(ValueError, match="page reading must be text: a.pdf page 5"):
        readings(row)
```

`epub_with_sections(tmp_path, bodies)` is a test helper you write beside these tests. Build it on `make_epub` from `test_metadata_epub.py`, or write the archive directly the way `make_epub` does, with one XHTML member per body, each listed in the manifest and the spine in order. A body is written as given, so the unclosed `<p>Dune` stays malformed.

- [ ] **Step 2: Run them and see them fail**

Run: `python -B -m pytest -q skill/tests/test_title_check.py skill/tests/test_common.py`
Expected: `ImportError` for the new names.

- [ ] **Step 3: Implement**

- `EpubPackage.__init__` already builds the spine's resource names in a local. Keep them as `self.spine`.
- `pdf_pages_text`: open with `pymupdf`, raise `ValueError("PDF is password protected")` when `doc.needs_pass`, then `doc[n - 1].get_text()` for `edge_positions(doc.page_count, PDF_FIRST, PDF_LAST)`.
- `epub_pages_text`: for each position in `edge_positions(len(package.spine), EPUB_FIRST, EPUB_LAST)`, read the member as bytes, parse it with `lxml.html.fromstring`, drop `script` and `style` elements, and take `text_content()`. Any exception while parsing one section gives `""` for that section. `lxml.html` is used here, and not the strict `parse_xml`, because real books contain sections that are not well formed.

- [ ] **Step 4: Run the tests**

Run: `python -B -m pytest -q skill/tests/test_title_check.py skill/tests/test_common.py skill/tests/test_metadata_epub.py`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add skill/scripts/common.py skill/scripts/epub_package.py skill/scripts/title_check.py skill/tests/test_title_check.py skill/tests/test_common.py
git commit -m "Read the first and last pages of a PDF or EPUB for the title check"
```

---

### Task 4: The preview enforces the check

**Files:**
- Modify: `skill/scripts/preflight.py`, `skill/scripts/preview.py`, `skill/scripts/run_state.py`, `skill/tests/test_title_check.py`
- Modify for fixtures: `skill/tests/test_review_regressions.py`, `skill/tests/test_cli.py`, `skill/tests/test_report_output.py`, `skill/tests/test_metadata_pdf.py`, `skill/tests/test_render_pages.py`, `tools/qualify_release.py`, and any other test the full suite shows failing.

**Interfaces:**
- Consumes: `check_row`, `unproven`, `pdf_pages_text`, `epub_pages_text`, `readings` from Tasks 1 to 3.
- Produces:
  - `title_reason`: an optional text field on a manifest row. `preflight.TEXT_FIELDS` gains it, so a non-string is refused like any other text field.
  - `payload["title_checks"]`: the list of `check_row` results that are not `None`, in `src` order. Present in every schema 2 preview, empty when nothing was checked.
  - Each entry of `record["rows"]` gains `"type"` (the row's `type` or `""`) and `"title_check"` (that row's check or `None`), and `proposed` gains `title_reason` when set.
  - Conflict texts, exact:
    - `Title not proven: <src>: <labels joined by ", ">. Correct the row or record title_reason.`
    - `Cannot read <src> for the title check: <error>`
  - `run_state.approved_plan` copies `title_checks` from the approval when the approval has that key, and adds nothing when it does not.

- [ ] **Step 1: Write the failing tests** in `skill/tests/test_title_check.py`, using `Run`, `call` and `read` from `test_review_regressions.py`. They also need `json`, `apply`, `preview`, `render_pages` and `run_state.plan_digest`.

```python
def previewed(run, expect=0):
    code, text = call(preview, "--run-dir", run.run, expect=expect)
    return read(run.run / "preview.json"), text

def edit(run, **changes):
    row = read(run.man)[0]; row.update(changes)
    run.man.write_text(json.dumps([row]), encoding="utf-8")

def test_unproven_title_blocks_the_preview_until_a_reason_is_recorded(tmp_path):
    run = Run(tmp_path, "r", title="Wrong Title", body="A Real Book by Some Author")
    record, _ = previewed(run, expect=1)
    assert any(c.startswith(f"Title not proven: {run.row['src']}: title") for c in record["conflicts"])
    edit(run, title_reason="Title page is artwork; confirmed from the cover picture")
    record, _ = previewed(run)
    assert record["payload"]["title_checks"][0]["fields"][0]["status"] == "not_found"
    assert record["rows"][0]["proposed"]["title_reason"].startswith("Title page is artwork")

def test_title_printed_in_the_book_passes(tmp_path):
    run = Run(tmp_path, "r", title="Dune", body="Dune by Some Author")
    record, _ = previewed(run)
    assert unproven(record["payload"]["title_checks"][0]) == []

def test_a_page_reading_proves_a_scanned_title(tmp_path):
    run = Run(tmp_path, "r", title="Dune", body="x")
    call(render_pages, run.src, "--source-path", run.row["src"], "--pages", "1", "-o", run.run / "pages")
    edit(run, evidence=[{"source": "rendered_page", "page": 1, "text": "DUNE\nSome Author"}])
    fields = previewed(run)[0]["payload"]["title_checks"][0]["fields"]
    assert {f["status"] for f in fields if f["field"] != "file_name"} == {"ai_reading"}

def test_title_reason_must_be_text(tmp_path):
    run = Run(tmp_path, "r"); edit(run, title_reason=5)
    assert "title_reason must be text" in call(preview, "--run-dir", run.run, expect=2)[1]

def test_unreadable_source_is_one_conflict_not_a_crash(tmp_path, monkeypatch):
    run = Run(tmp_path, "r", title="Dune", body="Dune by Some Author")
    monkeypatch.setattr(preview, "pdf_pages_text", lambda path: (_ for _ in ()).throw(ValueError("PDF is password protected")))
    record, text = previewed(run, expect=1)
    assert f"Cannot read {run.row['src']} for the title check: PDF is password protected" in record["conflicts"]
    assert "Traceback" not in text and len(record["rows"]) == 1

def test_a_reading_that_is_not_text_is_a_conflict(tmp_path):
    run = Run(tmp_path, "r", title="Dune", body="Dune by Some Author")
    call(render_pages, run.src, "--source-path", run.row["src"], "--pages", "1", "-o", run.run / "pages")
    edit(run, evidence=[{"source": "rendered_page", "page": 1, "text": 7}])
    assert any("page reading must be text" in c for c in previewed(run, expect=1)[0]["conflicts"])

def test_an_approval_made_before_this_change_still_applies(tmp_path):
    run = Run(tmp_path, "r", title="Dune", body="Dune by Some Author"); run.approve()
    approval = read(run.run / "approved.json")
    del approval["payload"]["title_checks"]                     # what an older version recorded
    approval["digest"] = plan_digest(approval["payload"])
    (run.run / "approved.json").write_text(json.dumps(approval), encoding="utf-8")
    call(apply, run.man)
    assert run.dst.is_file()

def test_a_changed_title_check_invalidates_the_approval(tmp_path):
    run = Run(tmp_path, "r", title="Dune", body="Dune by Some Author"); run.approve()
    approval = read(run.run / "approved.json")
    approval["payload"]["title_checks"][0]["fields"][0]["status"] = "ai_reading"
    (run.run / "approved.json").write_text(json.dumps(approval), encoding="utf-8")
    assert "plan changed" in call(apply, run.man, expect=None)[1]
```

- [ ] **Step 2: Run them and see them fail**

Run: `python -B -m pytest -q skill/tests/test_title_check.py`
Expected: the eight new tests fail, the first on a missing `Title not proven` conflict.

- [ ] **Step 3: Implement**

- In `preview.preview`, inside the existing `schema_version == 2` handling, for each row: build `book_text` with `pdf_pages_text(library_path(source, src))` or `epub_pages_text(...)` (pass `row.get("epub_rootfile")`), build `read_text` with `readings(row)`, and call `check_row`. Catch `Exception` around the reading of one source and add the `Cannot read` conflict; a `ValueError` from `readings` is added as a conflict with its own message. Import the reader names into `preview` so the test can replace them.
- A check with a nonempty `unproven(check)` and a blank or missing `title_reason` adds the `Title not proven` conflict.
- Rows that are not checked (`check_row` returns `None`) need no source read.

- [ ] **Step 4: Make the existing suite pass under the new rule**

Run: `python -B -m pytest -q`
Expected at first: failures in tests that approve a clean PDF or EPUB whose pages do not print its title and author.

Fix the fixtures, not the rule. Where a test does not depend on the page text, make the fixture print its title and author on page 1. Where it does, add `"title_reason": "fixture"` to the row. Do the same for the generated PDF in `tools/qualify_release.py`. Then run the full suite again.
Expected: all pass. The counts of tests collected before this task and after it differ only by the tests this plan adds.

- [ ] **Step 5: Commit**

```bash
git add -A skill tools
git commit -m "Refuse a preview whose titles are not proven by the file"
```

---

### Task 5: Every cleaned PDF needs a page picture, and a batch render to make them

**Files:**
- Modify: `skill/scripts/preview.py`, `skill/scripts/render_pages.py`, `skill/tests/test_render_pages.py`, `skill/tests/test_title_check.py`, the same fixture files as Task 4, `tools/qualify_release.py`

**Interfaces:**
- Produces:
  - Conflict text, exact: `No page picture: <src>. Render a page before approval.` Raised for every schema 2 row with `action: clean` and a `.pdf` source that has no entry in `payload["visual_evidence"]`.
  - `render_pages.render_inventory(inventory: list[dict], source: Path, out_dir: Path, dpi: int = 150) -> tuple[list[Path], list[str]]`: renders page 1 of every `.pdf` item that has no `read_error`, with `source_path` set to the item's `path`. Returns the image paths and one `FAIL <path>: <reason>` line per PDF that could not be rendered. One failure does not stop the others.
  - CLI: `render_pages.py --inventory <inventory.json> --source <source dir> -o <pages dir> [--dpi N]`. The `pdf` positional becomes optional. Exactly one of `pdf` and `--inventory` is required. `--pages`, `--auto` and `--source-path` are refused together with `--inventory`. Exit status 0 when every PDF rendered, 1 when any failed, 2 on a usage or input error.

- [ ] **Step 1: Write the failing tests**

```python
# test_title_check.py
def test_a_cleaned_pdf_without_a_picture_blocks_the_preview(tmp_path):
    run = Run(tmp_path, "r", title="Dune", body="Dune by Some Author", render=False)
    record, _ = previewed(run, expect=1)
    assert f"No page picture: {run.row['src']}. Render a page before approval." in record["conflicts"]
    call(render_pages, "--inventory", run.inv, "--source", run.src.parent, "-o", run.run / "pages")
    assert not previewed(run)[0]["conflicts"]

# test_render_pages.py
def test_batch_renders_page_one_of_every_pdf(tmp_path):
    source, out = library(tmp_path, pdfs=["a.pdf", "sub/b.pdf"], others=["c.epub"])
    written, failures = render_inventory(inventory_dir(source), source, out)
    assert sorted(p.name for p in written) == ["a - page 001.png", "b - page 001.png"] and failures == []
    assert load_json(render_record_path(out, "sub/b.pdf"))["pages"][0]["page"] == 1

def test_batch_reports_a_bad_pdf_and_renders_the_rest(tmp_path):
    source, out = library(tmp_path, pdfs=["a.pdf"], broken=["bad.pdf"])
    code, text = call(render_pages, "--inventory", saved_inventory(tmp_path, source), "--source", source, "-o", out, expect=1)
    assert "FAIL bad.pdf:" in text and (render_record_path(out, "a.pdf")).is_file()

def test_batch_page_merges_with_a_later_request(tmp_path):
    source, out = library(tmp_path, pdfs=["a.pdf"], pages=3)
    render_inventory(inventory_dir(source), source, out)
    render_pages(source / "a.pdf", "2-3", out, source_path="a.pdf")
    assert [p["page"] for p in load_json(render_record_path(out, "a.pdf"))["pages"]] == [1, 2, 3]

def test_batch_refuses_single_file_options(tmp_path):
    assert call(render_pages, "--inventory", "i.json", "--source", tmp_path, "--pages", "1", "-o", tmp_path, expect=2)
```

`library` and `saved_inventory` are helpers you write beside the tests. `Run` gains a `render=True` keyword that renders page 1 right after inventory; this is the fixture change that keeps the rest of the suite passing.

- [ ] **Step 2: Run them and see them fail**

Run: `python -B -m pytest -q skill/tests/test_render_pages.py skill/tests/test_title_check.py`
Expected: failures on the missing conflict and the missing `render_inventory`.

- [ ] **Step 3: Implement**

- The batch keeps the default 150 DPI on purpose: a later request for more pages of the same book merges into the record only when the DPI is the same. Say so in a comment.
- A PDF whose bytes no longer match the inventory's `sha256` is a failure with the reason `changed since inventory`.

- [ ] **Step 4: Make the whole suite pass**

Run: `python -B -m pytest -q`
Fix fixtures as in Task 4: they render page 1 before previewing a clean PDF. `tools/qualify_release.py` does the same for its generated PDF.
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add -A skill tools
git commit -m "Require a page picture for each cleaned PDF and render them in one batch"
```

---

### Task 6: The preview page shows pictures, results and readings

**Files:**
- Modify: `skill/scripts/preview.py` (`html_preview` only), `skill/tests/test_title_check.py`, `skill/tests/test_render_pages.py` (the test that asserts on the page link)

**Interfaces:**
- Consumes: `record["rows"][n]["type"]`, `["title_check"]`, `["proposed"]["title_reason"]` and the row's evidence, all from Task 4.
- Produces, in `reports/preview.html`:
  - Each rendered page as `<a href="…"><img src="…" alt="Page N" loading="lazy"></a>`, with the same relative address the link uses today. CSS limits the picture to about 9rem wide.
  - Under a picture that has a reading: `AI page reading, page N` and the text in a `<pre>`.
  - In the Action cell: `Type: <type>` when the row has one.
  - Under the proposal, one line per checked field, in these exact words:
    - `<field> "<value>": found in book text, page N`
    - `<field> "<value>": found in AI page reading, page N`
    - `<field> "<value>": not found`
    - `file name "<value>": matches` or `file name "<value>": differs`
  - Every value passes through the existing `escape`.

- [ ] **Step 1: Write the failing tests**

```python
def test_preview_page_shows_pictures_results_and_readings(tmp_path):
    run = Run(tmp_path, "r", title="Dune", body="Dune")
    edit(run, type="book", title_reason="Author is on the spine only",
         evidence=[{"source": "rendered_page", "page": 1, "text": "<b>DUNE</b>"}])
    previewed(run)
    page = (run.run / "reports" / "preview.html").read_text(encoding="utf-8")
    assert 'alt="Page 1" loading="lazy"' in page and "page%20001.png" in page     # the address is URL-quoted
    assert 'title &quot;Dune&quot;: found in book text, page 1' in page
    assert 'author &quot;Some Author&quot;: not found' in page
    assert "AI page reading, page 1" in page and "&lt;b&gt;DUNE&lt;/b&gt;" in page and "<b>DUNE" not in page
    assert "Type: book" in page and "Author is on the spine only" in page

def test_preview_page_renders_a_record_from_before_this_change():
    old = {"digest": "d", "counts": {}, "conflicts": [], "space": [],
           "payload": {"config": {"source": "s", "output": "o", "archive_mode": "retain", "done": None}},
           "rows": [{"src": "a.pdf", "dst": "Books/A.pdf", "action": "clean", "reason": "", "keeper_src": None,
                     "before": {}, "proposed": {}, "isbn_candidates": [], "accepted_isbn": "", "evidence": [],
                     "original": "s/a.pdf", "source_sha256": "0" * 64}]}
    assert "Books/A.pdf" in html_preview(old)
```

- [ ] **Step 2: Run them and see them fail**

Run: `python -B -m pytest -q skill/tests/test_title_check.py -k preview_page`
Expected: the first fails on the missing `<img`, the second passes or fails on a `KeyError`.

- [ ] **Step 3: Implement in `html_preview`**

Read every new key with `.get`, so an older `preview.json` still renders. Keep the function a pure function of `record`.

- [ ] **Step 4: Run the suite**

Run: `python -B -m pytest -q`
Expected: all pass, including the existing test that approval needs the page to match `preview.json`. Update the one test in `test_render_pages.py` that asserts on the text link so it asserts on the picture.

- [ ] **Step 5: Commit**

```bash
git add skill/scripts/preview.py skill/tests
git commit -m "Show page pictures, check results and page readings in the preview"
```

---

### Task 7: The identifier scan reads the last pages

**Files:**
- Modify: `skill/scripts/scan_ids.py`, `skill/tests/test_scan_ids.py`

**Interfaces:**
- Consumes: `common.edge_positions`.
- Produces: `scan_ids.LAST_PAGES = 3`. `scan_pdf` reads pages `edge_positions(doc.page_count, max_pages, LAST_PAGES)`. `pages_inspected` is how many pages were read. `truncated` is true when that is fewer than the page count. Evidence keeps real page numbers.

- [ ] **Step 1: Write the failing tests**

```python
def test_back_cover_isbn_is_found_in_a_long_book(tmp_path):
    result = scan_pdf(pdf_with_text(tmp_path, pages=60, text={60: "ISBN 978-0-486-24898-1"}))
    assert [(e["value"], e["page"]) for e in result["evidence"] if e["kind"] == "isbn"] == [("9780486248981", 60)]
    assert result["pages_inspected"] == 43 and result["truncated"] is True

def test_middle_pages_stay_unread(tmp_path):
    assert scan_pdf(pdf_with_text(tmp_path, pages=60, text={50: "ISBN 978-0-486-24898-1"}))["evidence"] == []

def test_short_book_pages_are_read_once(tmp_path):
    result = scan_pdf(pdf_with_text(tmp_path, pages=30, text={30: "ISBN 978-0-486-24898-1"}))
    assert len(result["evidence"]) == 1 and result["pages_inspected"] == 30 and result["truncated"] is False
```

`pdf_with_text` is a helper beside the tests. Match the shape of the evidence values to what the existing tests in this file assert.

- [ ] **Step 2: Run them and see them fail**

Run: `python -B -m pytest -q skill/tests/test_scan_ids.py`
Expected: the first test fails with an empty evidence list.

- [ ] **Step 3: Implement** the page selection in `scan_pdf`.

- [ ] **Step 4: Run the tests**

Run: `python -B -m pytest -q skill/tests/test_scan_ids.py skill/tests/test_build_manifest.py`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add skill/scripts/scan_ids.py skill/tests/test_scan_ids.py
git commit -m "Scan the last pages of a PDF for identifiers"
```

---

### Task 8: Catalogue search by title and author

**Files:**
- Modify: `skill/scripts/lookup_isbn.py`, `skill/tests/test_lookup_isbn.py`

**Interfaces:**
- Consumes: `_http_get_json`, `_google_records`, `_author_keys`, `_failure`, `text_key`, all already in the file.
- Produces:
  - `compare_title(record: dict, title: str, authors: list[str]) -> str`: `confirmed` when the record's title, or its main title, has the same `text_key` as `title` or as the part of `title` before the first `": "`, and `_author_keys` of both sides are equal. `contradiction` when the title agrees and the authors differ. Otherwise `no_match`.
  - `search_title(title: str, authors: list[str], fetch=_http_get_json) -> dict`: `{"kind": "title_lookup", "status", "title", "authors", "source", "url", "matched_title", "matched_authors", "attempts"}`. `status` is the best over all records of both providers, in this order: `confirmed`, `contradiction`, `no_match`, `timeout`, `unavailable`. Google Books is asked first, and Open Library is asked unless the result is already `confirmed`.
  - Request addresses, built with `urllib.parse.urlencode`:
    - `https://www.googleapis.com/books/v1/volumes?` with `q=intitle:"<title>" inauthor:"<first author>"` and `maxResults=5`.
    - `https://openlibrary.org/search.json?` with `title=<title>`, `author=<first author>`, `fields=key,title,subtitle,author_name` and `limit=5`. A returned document's link is `https://openlibrary.org` followed by its `key`.
  - CLI: `lookup_isbn.py --search --title T --author A [--author B] -o <file.json>`. The `isbns` positional becomes `nargs="*"`. `--search` needs a title and at least one author and takes no ISBN. Without `--search` at least one ISBN is required. Each misuse exits 2 with a `FAIL:` line. The output file holds the one result object. No cache is used for a search. The AI copies that object into the row's `evidence`, and the preview already prints evidence, so no preview change is needed here.

- [ ] **Step 1: Write the failing tests**

```python
OL = {"docs": [{"key": "/works/OL1W", "title": "Dune", "author_name": ["Frank Herbert"]}]}
GB = {"items": [{"id": "g1", "volumeInfo": {"title": "Dune", "authors": ["Brian Herbert"]}}]}

def fetcher(google, openlibrary, seen=None):
    def fetch(url):
        if seen is not None: seen.append(url)
        answer = google if "googleapis" in url else openlibrary
        if isinstance(answer, Exception): raise answer
        return answer
    return fetch

def test_title_and_authors_must_both_agree():
    record = {"title": "Dune: A Novel", "main_title": "Dune", "authors": ["Frank Herbert"]}
    assert compare_title(record, "Dune", ["Frank Herbert"]) == "confirmed"
    assert compare_title(record, "Dune", ["Brian Herbert"]) == "contradiction"
    assert compare_title(record, "Emma", ["Frank Herbert"]) == "no_match"

def test_a_confirmed_record_wins_over_a_contradiction():
    seen = []
    result = search_title("Dune", ["Frank Herbert"], fetcher(GB, OL, seen))
    assert (result["kind"], result["status"], result["source"]) == ("title_lookup", "confirmed", "openlibrary")
    assert result["url"] == "https://openlibrary.org/works/OL1W" and len(result["attempts"]) == 2
    assert "maxResults=5" in seen[0] and "limit=5" in seen[1] and "Dune" in seen[1]

def test_other_books_in_the_results_are_no_match():
    other = {"docs": [{"key": "/works/OL2W", "title": "Emma", "author_name": ["Jane Austen"]}]}
    assert search_title("Dune", ["Frank Herbert"], fetcher({"items": []}, other))["status"] == "no_match"

def test_provider_failure_is_reported_not_raised():
    assert search_title("Dune", ["Frank Herbert"], fetcher(TimeoutError(), OSError("down")))["status"] == "timeout"

def test_search_needs_a_title_and_an_author(tmp_path):
    assert call(lookup_isbn, "--search", "--title", "Dune", "-o", tmp_path / "o.json", expect=2)
    assert call(lookup_isbn, "--search", "9780486248981", "--title", "Dune", "--author", "X", "-o", tmp_path / "o.json", expect=2)
    assert call(lookup_isbn, "-o", tmp_path / "o.json", expect=2)
```

Use whatever `call` helper this test file already has, or write one that invokes `lookup_isbn.main`.

- [ ] **Step 2: Run them and see them fail**

Run: `python -B -m pytest -q skill/tests/test_lookup_isbn.py`
Expected: `ImportError` for `compare_title`.

- [ ] **Step 3: Implement.** Before writing the two request formats, confirm them against the current provider pages (`https://openlibrary.org/dev/docs/api/search` and `https://developers.google.com/books/docs/v1/using`). They were checked when this plan was written.

- [ ] **Step 4: Run the tests**

Run: `python -B -m pytest -q skill/tests/test_lookup_isbn.py skill/tests/test_cli.py`
Expected: all pass. The existing ISBN lookup tests are unchanged.

- [ ] **Step 5: Commit**

```bash
git add skill/scripts/lookup_isbn.py skill/tests/test_lookup_isbn.py
git commit -m "Search the catalogues by title and author"
```

---

### Task 9: The `pdf-reader` subagent

**Files:**
- Create: `skill/agents/pdf-reader.md`
- Modify: `skill/scripts/install_agents.py` (`AGENT_NAMES`, module docstring), `tools/package_skill.py` (`REQUIRED_FILES`), `tools/test_discovery.py` (`OWN_RULES`, `DESCRIPTIONS`, the agent list in the `server` fixture), `tools/test_release.py`, `skill/tests/test_install_agents.py`

**Interfaces:**
- Produces: `AGENT_NAMES = ("pdf-auditor.md", "pdf-documenter.md", "pdf-reader.md")`. Everything that iterates `AGENT_NAMES` (`install_agents`, `tools/check_discovery.py`, `tools/update_skill.py`, `tools/activation.py`) then handles three agents with no further change.

The file, exactly:

```markdown
---
name: pdf-reader
description: Transcribes the text printed on rendered ebook page images without seeing the proposal
mode: subagent
permissions:
  - action: edit
    resource: "*"
    effect: deny
  - action: shell
    resource: "*"
    effect: deny
---

Open only the page images the caller names. Do not open the manifest, the
inventory, the preview or any other file of the run. The file and folder names
in an image path are not evidence: ignore them.

For each image, return the page number and the text printed on the page, line
by line from top to bottom, with the same spelling, capitals, numbers and
punctuation. Do not correct, translate, complete or reorder anything. Write
`[unreadable]` in place of a word you cannot read, and say so when a page has
no text.

Do not say what the title, the author or the issue is, and do not guess from
artwork. Return one block for each page: a line `Page N:` followed by the text.
```

- [ ] **Step 1: Write the failing tests**

```python
# skill/tests/test_install_agents.py
def test_a_release_with_a_new_agent_installs_it_beside_the_updated_ones(tmp_path):
    previous, incoming, target = two_agent_release(tmp_path), three_agent_release(tmp_path), tmp_path / "agents"
    install_agents(previous, target, "2.5.1")
    log = install_agents(incoming, target, "2.5.1", previous_source=previous)
    assert sorted(line.split()[1] for line in log) == ["INSTALL", "UPDATE", "UPDATE"]
    assert (target / "pdf-reader.md").read_bytes() == (incoming / "pdf-reader.md").read_bytes()

def test_a_failed_check_removes_the_newly_installed_agent(tmp_path):
    previous, incoming, target = two_agent_release(tmp_path), three_agent_release(tmp_path), tmp_path / "agents"
    install_agents(previous, target, "2.5.1")
    before = agent_hashes(target)
    with pytest.raises(OSError, match="discovery failed"):
        install_agents(incoming, target, "2.5.1", previous_source=previous,
                       check=lambda: (_ for _ in ()).throw(OSError("discovery failed")))
    assert agent_hashes(target) == before and not (target / "pdf-reader.md").exists()
```

`two_agent_release` writes only the auditor and the documenter. `three_agent_release` writes all three, and its auditor and documenter must differ from the earlier release's, or they report `UNCHANGED`. Installing it needs `AGENT_NAMES` narrowed for that one call: use `monkeypatch.setattr(install_agents_module, "AGENT_NAMES", AGENT_NAMES[:2])` around it, or write the two target files directly. Reuse `make_agents` and `agent_hashes` already in this file.

In `tools/test_discovery.py`, add the reader to `OWN_RULES` (`edit` deny, `shell` deny, in that order), to `DESCRIPTIONS` with the description above, and to the list the `server` fixture builds. Add the name to the agent lists in `tools/test_release.py`.

- [ ] **Step 2: Run them and see them fail**

Run: `python -B -m pytest -q skill/tests/test_install_agents.py tools`
Expected: failures naming `pdf-reader.md`.

- [ ] **Step 3: Add the agent file and extend `AGENT_NAMES` and `REQUIRED_FILES`.** In `install_agents.py` the docstring says "both managed subagents": make it "the managed subagents".

- [ ] **Step 4: Run the tests**

Run: `python -B -m pytest -q skill/tests/test_install_agents.py tools`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add skill/agents/pdf-reader.md skill/scripts/install_agents.py skill/tests/test_install_agents.py tools
git commit -m "Add the pdf-reader subagent for blind page readings"
```

---

### Task 10: Instructions, then qualify the release

**Files:**
- Modify: `skill/SKILL.md`, `skill/references/conventions.md`, `skill/agents/pdf-auditor.md`, `README.md`, `SETUP-PROMPT.md`, `UPDATE-PROMPT.md`
- Modify if the discovery tests compare agent text: `tools/test_discovery.py` reads the bundled files, so no value there changes.

**What to write.** Plain sentences in the voice of the existing text. No em dash or en dash.

`skill/SKILL.md`:
- In "Identify titles and review the proposal": the proposal must be proven by the file. Say which pages the check reads (the first 10 and last 3 PDF pages, the first 5 and last 3 EPUB sections), that the back cover and the pages before it are worth looking at when the front does not settle a book, and that the identifier scan now reads the last 3 pages.
- The batch command, in the existing PowerShell block style: `python "$scriptDir\render_pages.py" --inventory $inventory --source $source -o "$runDir\pages"`, with the rule that every cleaned PDF needs at least one page picture and that the batch uses the default DPI so later page requests merge.
- Page readings: for a page whose text the tool cannot read (a scan, or a title drawn as artwork), give the `pdf-reader` subagent only the image paths, and record what it returns as `"text"` on that page's `rendered_page` citation. Where subagents are not available, write the reading from the picture before proposing a title, and say that this is weaker.
- `title_reason`: when the preview reports `Title not proven`, either correct the row or record why the proposal is right. Never write a reason without looking at the page picture.
- Comics: `type: comic`, the three name forms, padded numbers, author left empty unless creators are printed.
- The title search command, and one sentence that it sends the title and author to Open Library and Google Books.
- In "Check evidence before approval": the person compares each picture with the proposal, and a result marked `found in AI page reading` deserves a closer look than `found in book text`.

`skill/references/conventions.md`:
- Manifest: `title_reason`, and `comic` as a `type`.
- Naming: the comic forms, with `Comics/Series - Issue 012 (2016).pdf`, `Comics/Series - Volume 03 (2016).pdf` and `Comics/Series (2016).pdf`.
- Evidence fields: the `text` field of a `rendered_page` citation, the `title_lookup` evidence and its statuses, and `title_checks` in the approved plan with its field and status names.
- Under verification: the title check runs at preview only, and a plan approved before it existed keeps working.

`skill/agents/pdf-auditor.md`: add one line. For each sampled book, compare the approved title with its page picture, and report any row approved on `title_reason` alone.

`README.md`, `SETUP-PROMPT.md`, `UPDATE-PROMPT.md`: where they say "both" subagents or "either" managed agent, say "all three" or "each", and name `pdf-reader` where the agents are listed.

- [ ] **Step 1: Make the edits above.**

- [ ] **Step 2: Check the documents**

Run: `python -B -m pytest -q tools`
Expected: all pass. The discovery tests compare the bundled agent files with what OpenCode would report, so an edit to an agent file must keep them passing.

Then search every changed file for an em dash or en dash and for the words "both subagents". Expected: none.

- [ ] **Step 3: Run the whole suite**

Run: `python -B -m pytest --collect-only -q` then `python -B -m pytest -q`
Expected: collection succeeds and every test passes. On Windows there are no skips beyond the two the suite had before this plan.

- [ ] **Step 4: Qualify the packaged release**, as CI does

```bash
python -B -m pytest -q tools/test_release.py -k release_inventory
python -B tools/package_skill.py --output <a fresh empty directory outside the checkout>
cd <a directory outside the checkout>
python -B <checkout>/tools/qualify_release.py <that directory>/pdf-cleanup
```

Expected: the inventory test passes, and the qualifier ends without a failure. Run it on Python 3.10 and on 3.14.

- [ ] **Step 5: Commit**

```bash
git add skill README.md SETUP-PROMPT.md UPDATE-PROMPT.md
git commit -m "Describe the title check, page readings and comics in the skill"
```

**Not verifiable in this checkout:** that a running OpenCode discovers the third subagent. `tools/check_discovery.py` proves it on a device during the normal update. Say so in the pull request.
