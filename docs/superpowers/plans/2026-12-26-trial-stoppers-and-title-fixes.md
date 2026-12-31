# Trial Stoppers and Title Check Fixes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A first run on a real library in retain mode finishes, its preview says exactly what will be written, and the title check stops accepting wrong titles without refusing correct ones.

**Architecture:** Fifteen findings of the full review of `be29a79` are fixed in place. No new script and no new dependency. The title check gains a third result, `uncertain`, for a value that is printed but does not prove the proposal. Preview tries each metadata write in memory before approval, and shows what is written, what stays in the file and what is not written.

**Tech Stack:** Python 3.10 to 3.14, PyMuPDF, pikepdf, lxml, the standard library, pytest.

**Spec:** The section "Findings and decisions" below is the spec. The earlier design is `docs/superpowers/specs/2026-12-19-title-accuracy-design.md`, and this plan changes it where the two differ.

## Global Constraints

- Work on branch `fix/trial-stoppers-and-titles`. Commit after every task. End each commit message with `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`.
- Python 3.10 to 3.14 on Windows and Linux. No change to `skill/requirements.txt` or `skill/constraints.txt`.
- Test first: write the failing test, see it fail, then write the code.
- Run tests from the repository root with `python -B -m pytest -q <path>`. The full suite is `python -B -m pytest -q`.
- A plan approved before this change must still rebuild to its digest, apply, verify, archive, resume and restore. New refusals go in `preview.py`, or in `prepare_row` behind `not historical`. Never put one in `library_path` or `validate_batch`, which old plans pass through.
- `reports/preview.html` stays a pure function of `preview.json`, and a `preview.json` from before this change still renders. Read every new key with `.get`.
- No switch, environment variable or flag may turn a title rule off.
- No em dash or en dash in any line you write. In code, write such a character as an escape. No personal path, user name or email in any committed file: the repository is public.
- Add tests to the existing test files, so `REQUIRED_FILES` in `tools/package_skill.py` does not change.

## Findings and decisions

| ID | Finding | Decision | Task |
| --- | --- | --- | --- |
| S8 | One damaged PDF ends the whole identifier scan with a traceback, and nothing is saved. PyMuPDF raises an error class that is not a `RuntimeError`. | Catch `Exception` per file and record it for that file. The same in the page renderer. | 1 |
| S1 | One failed event write leaves a gap in the event numbers, and every later command refuses the run. | A number is used only once its file is saved. | 2 |
| S6 | A carriage return in a page reading or a reason makes approval impossible. | Write and read report text with its line ends unchanged. | 3 |
| S4 | One `hold` row makes apply, verify, audit and resume exit 1, and the instructions say to stop on a failed command. | In retain mode a held row is not a failure. It is still listed. In archive mode it still blocks archiving, as documented. | 4 |
| S12 | Running `build_manifest.py` again overwrites the curated manifest. | Refuse unless `--replace` is given. | 5 |
| S5 | A write that cannot work passes preview and approval, then fails in apply, and the approved plan cannot be edited. | Preview runs the same metadata edit in memory and checks names and control characters. The temporary name gets short. | 6 |
| P1 | A cleared author stays in the file. The instructions tell the AI to clear a wrong one, and nobody is told it stays. | Show what is kept. Check a kept author like a proposed one. Add `"remove": ["author"]` for a cleaned PDF. | 7 |
| P2 | A PDF `date`, and an EPUB `keywords` or `issn`, are shown as proposed but never written. | Show them under "Not written". They stay allowed as notes. | 7 |
| T6 | `C#`, `C++` and `C` compare as equal. | `text_key` keeps `+` and `#` directly after a letter or digit. | 8 |
| T7 | Correct titles are refused for soft hyphens, broken words, spaced letters, `&`, accents and footnote marks. | Drop invisible characters everywhere. Accept the other differences as a match labelled `the printed spelling differs`. | 8, 9 |
| T1 | A wrong title passes when its words are anywhere on a checked page. | A title must stand as a whole phrase on a front page, outside a list of other books. Anything less is `uncertain`. | 9 |
| T2 | A wrong author passes from two people's names, a cover quote or another initial. | The name must be printed as one name. A quotation's source is `uncertain`. | 9 |
| T5 | "File name matches" is shown for a name with extra wrong words. | Any word that is not in the title, subtitle or authors makes it `differs`, and the words are named. | 9, 10 |
| T3 | A wrong magazine date passes from the verb "may" and a street number, and a wrong issue number from a "next issue" line. | The date must be printed together. What a page says about another issue is ignored. | 10 |
| T4 | A wrong comic number passes from "#1 bestseller" or "next issue #13". | The same, and `#N` or `No. N` needs the series on the page. | 10 |

`uncertain` works like `not_found`: the row needs a corrected value or a `title_reason`. It says why, for example `title (printed only in a list of other books)`, so the reason a person writes can answer it.

What this plan does not fix, on purpose:

- A title cut at a line break where the next line does not start with a joining word, for example `Dune` printed above `Messiah`. The printed line shown beside the result and the page picture stay the guard.
- A series or masthead that is part of a longer name (`Batman` in `Batman Beyond`). It keeps the present rule.
- The marker words are English, with four phrases in French, Spanish, German and Italian. Elsewhere a list of other books is not recognized.
- A PDF whose pages render differently after the save. Only a real write shows that, and apply still refuses it.
- Findings of the review that are not in the table, such as archive mode, Kindle files, file permissions, installing and hostile files.

## Review Focus

1. A plan approved before this change, with no `line` or `note` in its `title_checks` and no `remove`. Expected: it applies and resumes. The existing test `test_an_approval_made_before_this_change_still_applies` stays green after Tasks 7 and 9.
2. A name in a script without spaces, or in Arabic or Cyrillic. Expected: the title and author checks still find it. Task 9.
3. A Japanese or Chinese file name of 100 characters on Windows. Expected: allowed there, since Windows counts characters, not bytes. Task 6.
4. A book with no author in the row and none in the file. Expected: no new conflict. Task 7.
5. A book of 13 pages or fewer, where a back cover is also a front page. Expected: a title on page 10 proves, a title on page 11 does not. Task 9.

## File Structure

| File | Change |
| --- | --- |
| `skill/scripts/scan_ids.py`, `skill/scripts/render_pages.py` | One bad file is one recorded failure. |
| `skill/scripts/run_state.py` | `Events.add` order. A row error names its file. |
| `skill/scripts/report_output.py`, `skill/scripts/preview.py` | Exact line ends. Trial write, name checks, "Written", "Kept", "Not written", the printed line. |
| `skill/scripts/apply.py`, `verify.py`, `archive_done.py`, `audit_done.py`, `recover.py` | Held rows in retain mode. |
| `skill/scripts/build_manifest.py` | `--replace`, short names, damaged XMP goes to review. |
| `skill/scripts/metadata.py`, `skill/scripts/proposal.py` | `trial_write`, removing a PDF author, a short temporary name. |
| `skill/scripts/preflight.py` | `name_too_long`, `control_field`. |
| `skill/scripts/common.py`, `skill/scripts/title_check.py` | The new matching rules. |
| `skill/SKILL.md`, `skill/references/conventions.md` | Instructions. |

---

### Task 1: One damaged PDF does not stop a scan (S8)

**Files:**
- Modify: `skill/scripts/scan_ids.py:211`, `skill/scripts/render_pages.py:342` and `:399`
- Test: `skill/tests/test_scan_ids.py`, `skill/tests/test_render_pages.py`

**Interfaces:**
- Produces: test helper `null_page_pdf(path)` in `test_scan_ids.py`, imported by `test_render_pages.py`.

- [ ] **Step 1: Write the failing tests**

```python
def null_page_pdf(path):
    """Six pages, one of them an empty entry in the page tree. PyMuPDF counts 5 and cannot load the last."""
    whole = path.with_name("whole.tmp")
    with pymupdf.open() as doc:
        for number in range(6):
            doc.new_page().insert_text((30, 40), f"page {number}")
        doc.save(whole)
    with pikepdf.open(whole) as pdf:
        pdf.Root.Pages.Kids[4] = None
        pdf.save(path)
    whole.unlink()


def test_one_damaged_pdf_does_not_stop_the_scan(tmp_path):
    source = tmp_path / "in"; source.mkdir()
    null_page_pdf(source / "bad.pdf")
    with pymupdf.open() as doc:
        doc.new_page().insert_text((30, 40), "ISBN 9780486248981")
        doc.save(source / "good.pdf")
    inventory, ids = tmp_path / "inventory.json", tmp_path / "ids.json"
    inventory.write_text(json.dumps([{"path": n, "ext": ".pdf"} for n in ("bad.pdf", "good.pdf")]), encoding="utf-8")
    assert scan_ids.main([str(inventory), "--source", str(source), "-o", str(ids)]) == 1
    found = json.loads(ids.read_text(encoding="utf-8"))
    assert "page tree" in found["bad.pdf"]["error"] and "error" not in found["good.pdf"]
```

In `test_render_pages.py`, two tests:

- `render_pages.main` on `bad.pdf` with `--pages 5` returns 2 and prints one line that starts with `FAIL`.
- `render_pages.render_inventory` with `render_pages.render_pages` monkeypatched to raise `pymupdf.mupdf.FzErrorFormat("cycle in page tree")` returns no pages and one failure that starts with `FAIL bad.pdf:`. The batch renders page 1 only, which this file has, so the error is raised by hand.

- [ ] **Step 2: Run them and see both fail** with `FzErrorFormat: code=7: cycle in page tree`.
- [ ] **Step 3: Catch `Exception`** at the three places, in place of the listed classes. Add at each: `# PyMuPDF errors derive from Exception, not RuntimeError.` Leave the outer handlers for the inventory and output files as they are.
- [ ] **Step 4: Run** `python -B -m pytest -q skill/tests/test_scan_ids.py skill/tests/test_render_pages.py`. Expected: all pass.
- [ ] **Step 5: Commit** `Record a PDF that cannot be read instead of ending the scan`

---

### Task 2: A failed event write leaves no gap (S1)

**Files:**
- Modify: `skill/scripts/run_state.py` (`Events.add`, `Events._index`)
- Test: `skill/tests/test_run_state.py`

**Interfaces:**
- Produces: `Events.add(source, operation, **data)` with the same signature and return value.

- [ ] **Step 1: Write the failing tests** (use `Events(directory, "r", "d")` on a folder made by the test)

```python
def test_a_failed_event_write_leaves_no_gap(tmp_path, monkeypatch):
    events = run_state.Events(tmp_path, "r", "d")
    events.add("a.pdf", "apply_stage", stage_id="1")
    real, calls = run_state.save_once, []
    def failing(record, path):
        calls.append(path.name)
        if len(calls) == 1:
            raise PermissionError("locked")
        real(record, path)
    monkeypatch.setattr(run_state, "save_once", failing)
    with pytest.raises(PermissionError):
        events.add("a.pdf", "publish_intent", dst="x")
    assert events.get("a.pdf", "publish_intent") is None and events.sequence == 1
    events.add("a.pdf", "apply_stage_closed", stage_id="1")
    assert calls == ["000000000002.json", "000000000002.json"]
    assert run_state.Events(tmp_path, "r", "d").sequence == 2


def test_an_event_saved_before_an_interruption_is_kept(tmp_path, monkeypatch):
    events, real = run_state.Events(tmp_path, "r", "d"), run_state.save_once
    def interrupted(record, path):
        real(record, path)
        raise KeyboardInterrupt
    monkeypatch.setattr(run_state, "save_once", interrupted)
    with pytest.raises(KeyboardInterrupt):
        events.add("a.pdf", "published", dst="x")
    monkeypatch.setattr(run_state, "save_once", real)
    events.add("a.pdf", "apply_stage_closed", stage_id="1")
    assert run_state.Events(tmp_path, "r", "d").sequence == 2
```

Add one test that an event `_index` refuses today, an `archived` event with no `archive_intent`, still raises `ValueError` and now writes no file.

- [ ] **Step 2: Run them and see them fail.** The first fails on the file names, the second passes or fails on the gap.
- [ ] **Step 3: Implement.** Split the checks of `_index` that raise into `_check(event)`, which changes nothing. `__init__` and `add` call `_check` before `_index`. Then:

```python
        self._check(event)
        path = self.directory / f"{self.sequence + 1:012d}.json"
        try:
            save_once(event, path)
        except BaseException:
            # The run lock is held, so a file with this number is this event, saved before the interruption.
            if path.exists():
                self.sequence += 1
                self._index(event)
            raise
        self.sequence += 1
        self._index(event)
        return event
```

`_index` reads `self.sequence`, so raise the number first, as today.

- [ ] **Step 4: Run** `python -B -m pytest -q skill/tests/test_run_state.py skill/tests/test_recovery_history.py skill/tests/test_apply.py`. Expected: all pass.
- [ ] **Step 5: Commit** `Use an event number only once its record is saved`

---

### Task 3: A carriage return does not block approval (S6)

**Files:**
- Modify: `skill/scripts/report_output.py:113`, `skill/scripts/preview.py` (`require_displayed_page`)
- Test: `skill/tests/test_title_check.py`

- [ ] **Step 1: Write the failing test**

```python
@pytest.mark.parametrize("reading", ["DUNE\r\nSome Author", "DUNE\rSome Author", "DUNE\nSome Author"])
def test_line_ends_in_a_reading_do_not_block_approval(tmp_path, reading):
    run = Run(tmp_path, "r", title="Dune", body="x")
    edit(run, evidence=[{"source": "rendered_page", "page": 1, "text": reading}], title_reason="a\r\nb")
    run.approve()
    assert (run.run / "approved.json").is_file()
```

- [ ] **Step 2: Run it.** Expected: the two cases with `\r` fail with `does not match preview.json`.
- [ ] **Step 3: Implement.** Open the staged report with `newline=""`. In `require_displayed_page`, compare `page.target.read_bytes()` with `html_preview(displayed).encode("utf-8")`. A page an older version wrote on Windows no longer compares equal, and the existing message, run preview again, is then right.
- [ ] **Step 4: Run** `python -B -m pytest -q skill/tests/test_title_check.py skill/tests/test_report_output.py skill/tests/test_cli.py`. Expected: all pass.
- [ ] **Step 5: Commit** `Keep line ends exact between the preview page and its approval`

---

### Task 4: A held file does not stop a retain-mode run (S4)

**Files:**
- Modify: `skill/scripts/apply.py:220`, `skill/scripts/verify.py:527-531`, `skill/scripts/archive_done.py:50-52`, `skill/scripts/audit_done.py`, `skill/scripts/recover.py:186-191`
- Test: `skill/tests/test_review_regressions.py`

**Interfaces:**
- Produces: `audit.json` gains the list `held`. Verification rows do not change: a held row keeps `ok: false` and `outcome: "held"`.

- [ ] **Step 1: Write the failing tests.** Build a run with two PDFs, one row edited to `action: hold`, `dst: ""`, `reason: "Cannot be read"`. Parametrize the mode.

```python
# retain mode
assert call(apply, man)[1].splitlines().count("HELD b.pdf") == 1          # exit 0
code, text = call(verify, man)                                            # exit 0
assert "HELD b.pdf: Cannot be read" in text and "FAIL" not in text
call(archive_done, man, rep)                                              # exit 0, nothing eligible
call(audit_done, man, rep)                                                # exit 0
audit = read(run / "audit.json")
assert audit["held"] == ["b.pdf"] and audit["unverified"] == [] and audit["problems"] == []
```

A second retain test approves the run and calls only `recover.py resume`: exit 0, and `a.pdf` is published and verified. An archive-mode test expects apply and verify to exit 0, `archive_done` to exit 1 with `b.pdf is on hold, so no original can be archived`, both originals in place, and the audit to exit 1 with `unverified` equal to `["b.pdf"]`.

- [ ] **Step 2: Run them and see them fail** on the exit codes.
- [ ] **Step 3: Implement.**
  - `apply.main` and `recover.resume`: only a line that starts with `FAIL` is a failure.
  - `verify.main`: `bad` leaves out rows whose `outcome` is `held`. Print `HELD <src>: <problems>` for those. `FAIL` lines print `row["dst"] or row["src"]`.
  - `recover.resume`: a row that is not ok and not held raises, as today.
  - `archive_run`: for `row["action"] == "hold"`, `continue` in retain mode, and raise the message above in archive mode, before the general check.
  - `audit_run`: a held row in retain mode goes to `result["held"]`, not `unverified`. Leave `held` out of `problems` and out of the printed problem lines, as `orphan_done` is. Print `held: <names>` as its own line.
- [ ] **Step 4: Run** `python -B -m pytest -q skill/tests/test_review_regressions.py skill/tests/test_recovery_history.py skill/tests/test_audit_done.py skill/tests/test_report.py skill/tests/test_make_audit_html.py`. Expected: all pass.
- [ ] **Step 5: Commit** `Let a retain-mode run finish when a file is on hold`

---

### Task 5: The first draft never overwrites a curated manifest (S12)

**Files:**
- Modify: `skill/scripts/build_manifest.py` (`main`)
- Test: `skill/tests/test_build_manifest.py`

- [ ] **Step 1: Write the failing test.** Run `build_manifest.main` twice on one output. The first returns 0. Change the file. The second returns 2, prints a line with `already exists` and `--replace`, and leaves the bytes unchanged. A third call with `--replace` returns 0 and writes a new draft.
- [ ] **Step 2: Run it and see it fail.**
- [ ] **Step 3: Implement.** Add `--replace` (`action="store_true"`, help `overwrite an existing manifest and lose its edits`). Before building, raise `ValueError(f"{destination} already exists and may hold curated rows. Pass --replace to overwrite it.")`. If another test or tool relies on a second run, pass `--replace` there.
- [ ] **Step 4: Run** `python -B -m pytest -q skill/tests/test_build_manifest.py skill/tests/test_cli.py tools/test_release.py`. Expected: all pass.
- [ ] **Step 5: Commit** `Refuse to replace a curated manifest without --replace`

---

### Task 6: Preview finds a write that cannot work (S5)

**Files:**
- Modify: `skill/scripts/metadata.py`, `skill/scripts/preflight.py`, `skill/scripts/preview.py`, `skill/scripts/build_manifest.py`
- Test: `skill/tests/test_metadata_pdf.py`, `skill/tests/test_metadata_epub.py`, `skill/tests/test_build_manifest.py`, `skill/tests/test_title_check.py`

**Interfaces:**
- Produces:
  - `metadata.trial_write(path: Path, entry: dict) -> dict`: for a PDF or EPUB, makes the writer's edit in memory, saves nothing, and returns the values the file holds now under `title`, `author` (list), `publisher`, `subject`, `keywords`, `isbn` (list) and `date`, empty where the file has none. It raises what the writer would raise.
  - `preflight.name_too_long(part: str) -> bool`
  - `preflight.control_field(row: dict) -> str | None`: the first field that holds a control character.

- [ ] **Step 1: Write the failing tests**

```python
# test_metadata_pdf.py: book.pdf is any small PDF with embedded author "Old"
before = path.read_bytes()
assert trial_write(path, {"title": "New", "author": "Ann Lee"})["author"] == ["Old"]
assert path.read_bytes() == before and [p.name for p in tmp_path.iterdir()] == [path.name]
# a damaged XMP packet raises

# test_metadata_epub.py, with the OPF of test_epub_creator_ids_cannot_be_dropped_ambiguously
with pytest.raises(ValueError, match="ambiguous EPUB creator remapping"):
    trial_write(book, {"title": "T", "authors": ["Jon A", "Ann B"], "author": "Jon A; Ann B"})

# preflight
assert name_too_long("a" * 256) and not name_too_long("a" * 255)
assert name_too_long("\u672c" * 100) is (os.name != "nt")       # Windows counts characters, Linux bytes
assert control_field({"publisher": "Pub\x0bX"}) == "publisher"
assert control_field({"authors": ["A\x00"]}) == "authors"
assert control_field({"subject": "one\r\n\ttwo"}) is None
```

Preview tests, each expecting exit 1 and one conflict that names the file: a `publisher` of `"Pub\x0bX"` (`a.pdf: publisher holds a control character`), a `dst` with a 256 character name (`a.pdf: output name is longer than this system allows`), and `trial_write` raising (`Cannot write metadata: a.pdf: <error>. Correct the row, or use review or copy_only.`). One end-to-end test cleans a PDF whose output name has exactly 255 characters, through apply and verify. It fails today because of the temporary name.

Build tests: a PDF with a 300 character title gets a `dst` whose name passes `name_too_long`, ends in `.pdf` and is cut at a word. A title `Main: <300 characters>` gives a name with `Main` and no subtitle. An item with `meta.xmp_error` is drafted `review` with that error in `reason`.

- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
  - Move the edits of `write_pdf_meta`, from `xmp_isbn = ...` to `_write_xmp_isbn(...)`, into `_edit_pdf(pdf, entry)`. The writer calls it, then saves. `trial_write` reads `read_pdf_stores(path)` for the current values, then opens the file, calls `_edit_pdf` and closes it unsaved. For an EPUB it reads `observe_epub`, then calls `_update_epub_metadata`.
  - `_sibling_temp`: `prefix=".tag-"` in place of the file name. Say in a comment that the target name may already be as long as the system allows.
  - `name_too_long`: over 255 UTF-16 units on Windows (`len(part.encode("utf-16-le")) // 2`), over 255 UTF-8 bytes elsewhere.
  - `control_field`: look at `TEXT_FIELDS` without `title_reason`, then `main_title`, `subtitle` and each name in `authors`. A control character has Unicode category `Cc`, except tab, line feed and carriage return.
  - `preview`: for schema 2 rows, add the three conflicts. Run `trial_write` for each `clean` PDF and EPUB row, catch `Exception`, and keep its result for Task 7. Do not run it when `control_field` found something.
  - `build_manifest`: one function `_file_name(name: str, ext: str, short: str = "") -> str` returns `_portable_component(name) + ext`, or, when that is too long, the same for `short`, or that cut at the last space that fits, with trailing ` .-,;` removed. Books pass the title without its subtitle as `short`. Use it for books, magazines and comics. A cut name makes the file name check say `differs`, and the reason to record is that the name was shortened.
- [ ] **Step 4: Run** `python -B -m pytest -q skill/tests/test_metadata_pdf.py skill/tests/test_metadata_epub.py skill/tests/test_build_manifest.py skill/tests/test_title_check.py skill/tests/test_comic_run.py`. Expected: all pass.
- [ ] **Step 5: Commit** `Try each metadata write before approval`

---

### Task 7: The preview shows what is written, kept and not written (P1, P2)

**Files:**
- Modify: `skill/scripts/metadata.py` (`_edit_pdf`), `skill/scripts/proposal.py`, `skill/scripts/run_state.py:96-98`, `skill/scripts/verify.py` (`_verify_pdf`), `skill/scripts/title_check.py` (`check_row`, `unproven`), `skill/scripts/preview.py`
- Test: `skill/tests/test_metadata_pdf.py`, `skill/tests/test_title_check.py`

**Interfaces:**
- Consumes: the result of `trial_write` from Task 6.
- Produces:
  - Manifest key `remove`, only ever `["author"]`.
  - `preview.effects(row: dict, current: dict | None) -> dict` with the keys `written`, `kept` and `not_written`, each `{field: value}`. Each preview row in `preview.json` carries it as `effects`, outside the digest payload.
  - `check_row(row, book_text, read_text, kept_authors=())`. Each name in `kept_authors` adds a field `kept_author`, and `unproven` labels it `author <name> kept from the file`.

- [ ] **Step 1: Write the failing tests**

```python
WRITES = {".pdf": {"title", "author", "publisher", "subject", "keywords", "isbn", "issn"}}   # for reference

def test_effects_say_what_happens_to_each_value():
    row = {"src": "a.pdf", "action": "clean", "title": "T", "author": "", "date": "2016-03"}
    assert effects(row, {"title": "Old", "author": ["designer7"], "publisher": ""}) == {
        "written": {"title": "T"}, "kept": {"author": "designer7"}, "not_written": {"date": "2016-03"}}
    assert effects(dict(row, action="review"), None) == {
        "written": {}, "kept": {}, "not_written": {"title": "T", "date": "2016-03"}}
    assert effects(dict(row, remove=["author"]), {"author": ["designer7"]})["written"] == {
        "title": "T", "author": "(removed)"}


def test_a_cleared_author_that_stays_in_the_file_is_checked(tmp_path):
    run = Run(tmp_path, "r", title="Dune", body="Dune")           # embedded author: Some Author
    edit(run, author="", authors=[], dst="Books/Dune.pdf")
    record, _ = previewed(run, expect=1)
    assert any("author Some Author kept from the file" in c for c in record["conflicts"])
    row = read(run.man)[0]; row.pop("authors"); row["remove"] = ["author"]
    run.man.write_text(json.dumps([row]), encoding="utf-8")
    run.dst = run.base / "Output" / "Books" / "Dune.pdf"
    run.publish()
    info, xmp, _ = read_pdf_stores(run.dst)
    assert info["author"] == "" and xmp["author"] == []
```

Also test: verify fails when `remove` is approved and the output still has an author in either store. `remove` is refused with the file name in the message on an EPUB, on a row that is not `clean`, beside a nonblank `author`, and for any value but `["author"]`. A row with no author anywhere gets no new conflict. The preview page of a PDF with a `date` holds `Not written` and `2016-03`, and one with a kept author holds `Kept from the file` and the name, escaped. A Kindle row's page holds `Kindle tags are not read before approval`.

- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
  - The written fields per format: PDF `title author publisher subject keywords isbn issn`; EPUB `title author publisher subject date isbn`; Kindle `title author publisher subject keywords date isbn`; comic archives `title author publisher`. `main_title`, `subtitle`, `authors`, `keyword_mode` and `title_reason` stay in `proposed` and are not repeated. Join list values with `; `. `kept` holds the format's fields that the row leaves blank and `current` has. For a comic archive `current` is `{"author": Writer, "publisher": Publisher}` from the inventory's `comic_info`.
  - Kept authors go to the title check for `clean` PDF and EPUB rows with a blank author and no `remove`. Not for comic archives: their `Writer` tag is often right and seldom printed on the pages rendered, so it is only shown.
  - `_edit_pdf`: with `remove`, delete `/Author` from Info and `dc:creator` from XMP where present. `xmp.pop` works on the pinned pikepdf. `_verify_pdf`: both stores must be empty, and the field status is `confirmed`.
  - `prepare_row` checks `remove`. Only an unapproved row can have the key, so no `historical` test is needed.
  - `prepare` in `run_state.py`: put `<src>: ` before any `ValueError` from `prepare_row`.
  - `html_preview`: after the proposed values, one paragraph for each nonempty group: `Written:`, `Kept from the file:`, `Not written:`. For a row that is not `clean` the last one reads `Not written, the file is copied unchanged:`.
- [ ] **Step 4: Run** `python -B -m pytest -q skill/tests`. Expected: all pass.
- [ ] **Step 5: Commit** `Show what a cleaned copy keeps and what is never written`

---

### Task 8: Compare text without losing C++ or splitting soft hyphens (T6, part of T7)

**Files:**
- Modify: `skill/scripts/common.py` (`text_key`)
- Test: `skill/tests/test_common.py`, `skill/tests/test_dedupe.py`

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("value, key", [
    ("Programming in C++", "programming in c++"), ("Programming in C#", "programming in c#"),
    ("C++20", "c++ 20"), ("Issue #25", "issue 25"), ("Issue#25", "issue 25"), ("AT&T", "at t"),
    ("Ency\u00adclo\u00adpedia", "encyclopedia"), ("zero\u200bwidth", "zerowidth"),
    ("The O\ufb03ce", "the office"), ("\u6771\u4eac", "\u6771\u4eac"), ("\ue000x", "x"), ("+ #", "")])
def test_text_key(value, key):
    assert text_key(value) == key
```

In `test_dedupe.py`: `Programming C++` and `Programming C#` by one author are not in one near-duplicate group.

- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Replace `text_key`** with this proven code:

```python
_KEPT = "\ue000\ue001"      # private-use stand-ins while every other symbol becomes a space
_KEEP, _BACK = str.maketrans("+#", _KEPT), str.maketrans(_KEPT, "+#")


def text_key(value: str | None) -> str:
    """Normalize text for comparisons without removing marks from any script.

    Invisible format characters (soft hyphen, zero-width space) are dropped, not turned into spaces.
    A + or # that directly follows a letter or digit is kept, so C, C++ and C# stay different.
    A # before a digit is an issue number, as in Issue#25, and is a separator like any other symbol."""
    text = unicodedata.normalize("NFKC", value or "").casefold()
    text = "".join(" " if c in _KEPT else c for c in text if unicodedata.category(c) != "Cf")
    text = re.sub(r"(?<=\w)(\++|#+(?!\d))", lambda m: m[1].translate(_KEEP) + " ", text)
    return " ".join("".join(
        c if c.isalnum() or unicodedata.category(c).startswith("M") or c in _KEPT else " "
        for c in text
    ).split()).translate(_BACK)
```

- [ ] **Step 4: Run** `python -B -m pytest -q skill/tests`. Expected: all pass.
- [ ] **Step 5: Commit** `Keep C, C++ and C# apart and ignore invisible characters`

---

### Task 9: A title and an author must really be printed (T1, T2, T5, T7)

**Files:**
- Modify: `skill/scripts/title_check.py`, `skill/scripts/preview.py` (`check_lines`)
- Test: `skill/tests/test_title_check.py`

**Interfaces:**
- Consumes: `text_key` from Task 8, `kept_authors` from Task 7.
- Produces, for Task 10: `Hit(page, line="", note="", proven=True)`, `find_phrase(phrase, pages) -> Hit | None`, `find_author(name, pages) -> Hit | None`, `title_finder(authors, front)`, and `locate(finder, value, book_text, read_text) -> dict`, where every finder returns a `Hit` or None. `find_run` stays and returns a page number. `find_words` is gone.
- A found field has the keys `status`, `page`, and `line` and `note` when nonempty. An `uncertain` field also has `source` (`book_text` or `ai_reading`).

The code below was run against the tests of this task, about 90 wrong and right proposals and the existing suite before this plan was written. Use it as given. Change it only for a failing test, and say so in the report.

- [ ] **Step 1: Write the failing tests.** Replace the import of `find_words` with `find_author`, and add this helper so the older tests keep their meaning:

```python
def find_words(name, pages):
    hit = find_author(name, pages)
    return hit.page if hit and hit.proven else None


def title(value, *pages, authors=("Frank Herbert",), front=10):
    found = locate(title_finder(list(authors), front), value, list(pages), [])
    return found["status"], found.get("note", "")


LONGER, OTHERS, LATER = ("printed only inside a longer phrase", "printed only in a list of other books",
                         "printed only after the front pages")

@pytest.mark.parametrize("value, pages, note", [
    ("Dune Messiah", [(1, "DUNE\nFrank Herbert"), (2, "Copyright\nAlso by Frank Herbert\nDune Messiah")], OTHERS),
    ("Dune Messiah", [(1, "DUNE"), (400, "Dune Messiah\nby Frank Herbert")], LATER),
    ("Dune", [(11, "DUNE")], LATER),
    ("The Art", [(1, "THE ART OF\nElectronics")], LONGER),
    ("The Art", [(1, "The Art\nof Electronics")], LONGER),
    ("Dune", [(1, "DUNE MESSIAH\nFrank Herbert")], LONGER),
    ("Hobbit", [(1, "THE\nHOBBIT")], LONGER),
    ("Introduction", [(3, "Contents\nIntroduction 1")], "too general to prove a title")])
def test_a_title_that_is_printed_but_proves_nothing(value, pages, note):
    assert title(value, *pages) == ("uncertain", note)


@pytest.mark.parametrize("value, page", [
    ("Dune", "DUNE\nFrank Herbert"), ("Dune", "Dune by Frank Herbert"), ("Dune", "24 DUNE\ntext"),
    ("Dune", "DUNE\nAlso by Frank Herbert\nDune Messiah"), ("The Hobbit", "THE HOBBIT\nor There and Back Again"),
    ("Gone with the Wind", "GONE\nWITH THE\nWIND"), ("Rome: A History", "ROME: A HISTORY"),
    ("The Art of Electronics", "The Art of Electronics Third Edition"), ("Ender's Game", "Ender\u2019s Game"),
    ("Programming in C++", "Programming\nin C++"), ("\u6771\u4eac", "\u6771\u4eac\u306e\u672c"),
    ("\u0412\u043e\u0439\u043d\u0430 \u0438 \u043c\u0438\u0440", "\u0412\u041e\u0419\u041d\u0410 \u0418 \u041c\u0418\u0420"),
    ("The Encyclopedia", "The Ency\u00adclo\u00adpedia"), ("Dune", "DUNE")])
def test_a_title_printed_as_a_whole(value, page):
    assert title(value, (10, page)) == ("book_text", "")


@pytest.mark.parametrize("value, page", [
    ("The Art of Electronics", "The Art of Elec-\ntronics"), ("Dune", "D U N E"),
    ("War & Peace", "WAR AND PEACE"), ("L'\u00c9tranger", "L'ETRANGER")])
def test_a_title_printed_with_another_spelling(value, page):
    assert title(value, (1, page)) == ("book_text", "the printed spelling differs")


def author(name, page):
    found = locate(find_author, name, [(1, page)], [])
    return found["status"], found.get("note", "")


@pytest.mark.parametrize("name, page, status", [
    ("John Smith", "Mary Smith and John Brown", "not_found"), ("John Smith", "Mary Smith, John Brown", "not_found"),
    ("John Smith", "Mary Smith\nJohn Brown", "not_found"), ("Q. Herbert", "DUNE\nFrank Herbert", "not_found"),
    ("Neil Gaiman", "Praise for the book\nNeil Gaiman, author of Stardust", "not_found"),
    ("Stephen King", "THE RITUAL\nA triumph, Stephen King", "uncertain"),
    ("Stephen King", "\u201cA triumph\u201d\n\u2014 Stephen King", "uncertain")])
def test_an_author_who_is_not_the_author(name, page, status):
    assert author(name, page)[0] == status


@pytest.mark.parametrize("name, page, note", [
    ("John Smith", "SMITH, John", ""), ("John Smith", "JOHN\nSMITH", ""), ("John Smith", "John Q. Smith", ""),
    ("John Smith", "John Adam Smith", ""), ("John Q. Smith", "John Smith", ""), ("Herbert, Frank", "Frank Herbert", ""),
    ("J. R. R. Tolkien", "J.R.R. TOLKIEN", ""), ("J. R. R. Tolkien", "John Ronald Reuel Tolkien", ""),
    ("Winfield Hill", "Paul Horowitz, Winfield Hill", ""), ("Frank Herbert", "Dune, Frank Herbert", ""),
    ("Martin Luther King, Jr.", "Martin Luther King, Jr.", ""), ("Voltaire", "CANDIDE\nVoltaire", ""),
    ("Ursula K. Le Guin", "URSULA K. LE GUIN", ""), ("Research & Development Council", "Research & Development Council", ""),
    ("Paul Horowitz", "P. Horowitz", "printed with initials"),
    ("Paul Horowitz", "Paul Horowitz\u00b9, Winfield Hill\u00b2", "the printed spelling differs"),
    ("J\u00f6rg M\u00fcller", "JORG MULLER", "the printed spelling differs")])
def test_an_author_printed_in_a_usual_form(name, page, note):
    assert author(name, page) == ("book_text", note)


def file_name(value, authors, stem):
    return check_book({"src": "a.pdf", "title": value, "authors": authors, "dst": f"Books/{stem}.pdf"}, [], [])[-1]


def test_a_file_name_may_hold_nothing_else():
    wrong = file_name("Dune", ["Frank Herbert"], "Frank Herbert - Dune Messiah 2nd Edition")
    assert wrong["status"] == "differs" and wrong["note"] == "words not in the title or authors: messiah 2nd edition"
    assert file_name("Dune", ["Frank Herbert"], "Frank Herbert & Wrong Man - Dune")["status"] == "differs"
    for value, names, stem in (("Rome: A History", ["Ann Bee", "Carl Dee"], "Ann Bee & Carl Dee - Rome - A History"),
                               ("Rome: A History", ["Ann Bee", "Carl Dee"], "Ann Bee et al - Rome"),
                               ("War & Peace", ["Leo Tolstoy"], "Leo Tolstoy - War & Peace")):
        assert file_name(value, names, stem)["status"] == "matches", stem
```

Add: a proven AI reading wins over an uncertain match in the book text. An EPUB row uses 5 front pages, so a title in section 7 is `uncertain`. A preview of an EPUB titled `Dune Messiah` whose second section lists it under `Also by` exits 1 with `title (printed only in a list of other books)`. The preview page shows the printed line, escaped, and `uncertain`.

- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.** Import `NamedTuple` from `typing`. Replace `find_words` and `locate` with:

```python
class Hit(NamedTuple):
    """Where a value was found. proven is False when the match is real but does not settle the question."""
    page: int
    line: str = ""
    note: str = ""
    proven: bool = True


LOOSE = "the printed spelling differs"
# From a line that announces other books to the end of the page, a title belongs to another book.
OTHER_BOOKS = re.compile(
    r"\b(?:also (?:by|available|published|from)|by the same author|other (?:books|titles|works|novels)|"
    r"(?:more|further) (?:books|titles|novels) (?:by|from|in)|(?:books|novels|titles) (?:by|in this series)|"
    r"you (?:may|might) also (?:like|enjoy)|coming soon|forthcoming|du même auteur|del mismo autor|"
    r"vom selben autor|dello stesso autore)\b", re.I)
PRAISE = re.compile(r"\b(?:praise|acclaim) for\b", re.I)
GENERIC = frozenset(("introduction", "contents", "table of contents", "preface", "foreword", "prologue", "dedication",
                     "acknowledgements", "acknowledgments", "copyright", "cover", "title page", "index", "untitled",
                     "chapter 1", "chapter one", "about the author"))
ARTICLES = frozenset(("a", "an", "the"))
JOINERS = frozenset(("and", "at", "for", "from", "in", "of", "on", "to", "with", *ARTICLES))
CARRIES_ON = frozenset(("and", "for", "of", "to", "the"))       # a next line that starts so continues the title
BESIDE = frozenset(("by", "copyright", "written", "edited", "translated", "illustrated", "edition", "volume", "vol",
                    "first", "second", "third", "fourth", "fifth", "revised", "updated"))
# A mark that ends a phrase. A plain hyphen joins words, so it ends one only between spaces.
STOP = re.compile(r"[.,:;!?()\[\]{}|/\"\u201c\u201d\u00ab\u00bb\u2012-\u2015\u00a9\u00ae\u2122\u2022\u00b7=]|\s-\s")


class Word(NamedTuple):
    text: str
    line: int
    joined: bool        # no mark and no line end between this word and the one before


def _words(text: str) -> list[Word]:
    return [Word(word, number, index > 0)
            for number, line in enumerate(text.splitlines()) for part in STOP.split(line)
            for index, word in enumerate(text_key(part).split())]


def _printed(text: str, first: int, last: int) -> str:
    return " / ".join(line.strip() for line in text.splitlines()[first:last + 1] if line.strip())[:160]


def _loose(text: str) -> str:
    """The same text with ordinary typesetting differences removed."""
    text = re.sub(r"(\w)[-\u2010][ \t]*\n[ \t]*(\w)", r"\1\2", text)                # a word broken over two lines
    text = re.sub(r"(?<!\w)\w(?:[ \t]\w){2,}(?!\w)", lambda m: re.sub(r"\s", "", m[0]), text)      # D U N E
    text = re.sub("[\u0300-\u036f]", "", unicodedata.normalize("NFKD", text))       # Latin, Greek, Cyrillic marks
    return unicodedata.normalize("NFC", text).replace("&", " and ")


def _title_on(title: str, text: str, authors: list[str]) -> tuple[bool, str] | None:
    """(whole, printed line) for the title on one page, or None. whole is False when the words are only part
    of a longer phrase, such as The Art in The Art of Electronics."""
    key = text_key(title)
    if _no_space_script(key):
        return (True, "") if find_run(title, [(0, text)]) is not None else None
    want, words, part = key.split(), _words(text), None
    beside = BESIDE | {word for name in authors for word in text_key(name).split()}
    for start in range(len(words) - len(want) + 1) if want else ():
        end = start + len(want)
        if [word.text for word in words[start:end]] != want:
            continue
        printed = _printed(text, words[start].line, words[end - 1].line)
        before, after = words[start - 1] if start else None, words[end] if end < len(words) else None
        if before is None:
            left = True
        elif words[start].joined:
            left = before.text.isdecimal() or before.text in beside
        else:       # THE / HOBBIT: the line above ends in a word that needs this one
            left = not (before.line + 1 == words[start].line and before.text in JOINERS and want[0] not in ARTICLES)
        if after is None:
            right = True
        elif after.joined:
            right = after.text.isdecimal() or after.text in beside
        else:
            right = not (after.line == words[end - 1].line + 1 and after.text in CARRIES_ON)
        if left and right:
            return True, printed
        part = part or (False, printed)
    return part


def _best(pages: list[Page], look) -> Hit | None:
    """The first proven hit, else the first hit."""
    first = None
    for number, text in pages:
        hit = look(number, text)
        if hit and hit.proven:
            return hit
        first = first or hit
    return first


def title_finder(authors: list[str], front: int):
    """Find a book's title: whole, on one of the front pages, and outside a list of other books."""
    def on_page(title: str, number: int, text: str) -> Hit | None:
        found, note = _title_on(title, text, authors), ""
        if found is None or not found[0]:
            loose = _title_on(_loose(title), _loose(text), authors)
            if loose and (loose[0] or found is None):
                found, note = loose, LOOSE
        if found is None:
            return None
        whole, line = found
        if text_key(title) in GENERIC:
            return Hit(number, line, "too general to prove a title", False)
        if not whole:
            return Hit(number, line, "printed only inside a longer phrase", False)
        if number > front:
            return Hit(number, line, "printed only after the front pages", False)
        return Hit(number, line, note)

    def find(title: str, pages: list[Page]) -> Hit | None:
        own, others = [], []
        for number, text in pages:
            match = OTHER_BOOKS.search(text)
            cut = text.rfind("\n", 0, match.start()) + 1 if match else len(text)
            own.append((number, text[:cut]))
            others.append((number, text[cut:]))
        hit = _best(own, lambda number, text: on_page(title, number, text))
        if hit:
            return hit
        hit = _best(others, lambda number, text: on_page(title, number, text))
        return hit and hit._replace(note="printed only in a list of other books", proven=False)
    return find


def find_phrase(phrase: str, pages: list[Page]) -> Hit | None:
    """A subtitle, masthead or series: its words as one unbroken run anywhere on a page."""
    page = find_run(phrase, pages)
    if page is not None:
        return Hit(page)
    page = find_run(_loose(phrase), [(number, _loose(text)) for number, text in pages])
    return Hit(page, note=LOOSE) if page is not None else None


SUFFIXES = frozenset(("jr", "sr", "ii", "iii", "iv", "phd", "md"))
BETWEEN_NAMES = frozenset(("and", "with", "et", "und", "y", "by", "e"))


def _name_parts(name: str) -> tuple[list[str], str]:
    """The given names and initials in order, then the surname. Smith, John is read as John Smith."""
    last, comma, first = name.partition(",")
    if comma and text_key(first) and text_key(first).split()[0] not in SUFFIXES:
        name = f"{first} {last}"
    words = [word for word in text_key(name).split() if word not in SUFFIXES]
    surname = max((i for i, word in enumerate(words) if len(word) > 1), default=None)
    return (words[:surname], words[surname]) if surname is not None else ([], "")


def _same_given(given: list[str], printed: list[str]) -> bool | None:
    """True when printed says the same given names, None when it does so only by initials, False otherwise.

    An initial agrees with a name that starts with it. A name may be printed with extra initials or one
    extra middle name, and an initial of ours may be left out, but never a whole name."""
    if "".join(word[0] for word in given) == "".join(printed) and all(len(word) == 1 for word in given):
        return True                                                                  # J. R. R. printed as JRR
    exact, extra, rest = True, 0, list(printed)
    for index, word in enumerate(given):
        while rest and not (rest[0].startswith(word) if len(word) == 1 else rest[0] == word or rest[0] == word[0]):
            if index == 0:
                return False                        # the first name must be the first thing printed
            extra += len(rest.pop(0)) > 1
        if not rest:
            if len(word) > 1 or index == 0:
                return False
            continue
        exact &= len(word) == 1 or rest[0] == word
        rest.pop(0)
    extra += sum(len(word) > 1 for word in rest)
    return False if extra > 1 else True if exact else None


def _quoted(line: str, first: str) -> bool:
    """Whether a name is printed as the source of a quotation: after a closing quote, after a dash that
    starts the line, or after a comma that follows a lower-case word, as in `A triumph, Stephen King`."""
    found = re.search(rf"\b{re.escape(first)}", line, re.I)
    before = line[:found.start()] if found else ""
    return bool(re.search("[\u201d\"\u00bb][\\s,\u2012-\u2015-]*$|^\\s*[\u2012-\u2015~-]\\s*$", before)
                or re.search(r"(?<!\w)[a-z\u00df-\u00ff]+,\s*$", before))


def _author_on(name: str, number: int, text: str) -> Hit | None:
    given, surname = _name_parts(name)
    # A mark splits two names, but the point after an initial does not.
    words = _words(re.sub(r"\b(\w)\.", r"\1 ", text))
    lines, best = text.splitlines(), None

    def hit(first: int, last: int, start: str, note: str) -> Hit:
        line = _printed(text, first, last)
        return (Hit(number, line, "printed only as the source of a quotation", False)
                if _quoted(lines[first], start) else Hit(number, line, note))

    for at, word in enumerate(words):
        if word.text != surname:
            continue
        if not given:                               # a single name such as Voltaire
            found = _title_on(name, _printed(text, word.line, word.line), [])
            best = best or Hit(number, _printed(text, word.line, word.line), "", bool(found and found[0]))
            if best.proven:
                return best
            continue
        # John Smith, over two lines or with middle names. A name never runs past a mark or a word like and.
        for start in range(at - 1, max(at - len(given) - 5, -1), -1):
            if words[start].text in BETWEEN_NAMES or (not words[start + 1].joined
                                                      and words[start + 1].line == words[start].line):
                break
            same = _same_given(given, [word.text for word in words[start:at]])
            if same is False:
                continue
            clear = start == 0 or not words[start].joined or words[start - 1].text in BETWEEN_NAMES
            if same or clear:
                found = hit(words[start].line, word.line, words[start].text, "" if same else "printed with initials")
                if found.proven:
                    return found
                best = best or found
                break
        # Smith, John: nothing may be joined to either end, or Mary Smith, John Brown would name John Smith.
        if word.joined and words[at - 1].text not in BETWEEN_NAMES:
            continue
        for end in range(at + 1, min(at + len(given) + 3, len(words))):
            if words[end].line != word.line:
                break
            after = words[end + 1] if end + 1 < len(words) else None
            if after and after.joined and after.text not in BETWEEN_NAMES:
                continue
            same = _same_given(given, [w.text for w in words[at + 1:end + 1]])
            if same is not False:
                found = hit(word.line, word.line, word.text, "" if same else "printed with initials")
                if found.proven:
                    return found
                best = best or found
                break
    return best


def find_author(name: str, pages: list[Page]) -> Hit | None:
    """An author printed as one name, in either order, outside praise for the book."""
    key = text_key(name)
    if _no_space_script(key):
        # No word edges to split on, so match the whole name. One character would match almost any page.
        page = find_run(name, pages) if len(key.replace(" ", "")) > 1 else None
        return Hit(page) if page is not None else None
    if not _name_parts(name)[1]:
        return None

    def on_page(number: int, text: str) -> Hit | None:
        praise = PRAISE.search(text)
        text = text[:praise.start()] if praise else text
        found = _author_on(name, number, text)
        if found and found.proven:
            return found
        # Marks left out, and a footnote number after the name.
        plain = re.sub(r"(?<=[^\W\d_])\d{1,2}\b", "", _loose(unicodedata.normalize("NFKC", text)))
        loose = _author_on(_loose(name), number, plain)
        if loose and loose.proven:
            return loose._replace(note=loose.note or LOOSE)
        return found or loose
    return _best(pages, on_page)


def locate(finder, value: str, book_text: list[Page], read_text: list[Page]) -> dict:
    """Where value is found: proven in the book text, proven in the AI page readings, then uncertain in either."""
    hits = [("book_text", finder(value, book_text)), ("ai_reading", finder(value, read_text))]
    for source, hit in sorted(hits, key=lambda pair: not (pair[1] and pair[1].proven)):
        if hit:
            found = {"status": source if hit.proven else "uncertain", "page": hit.page}
            if not hit.proven:
                found["source"] = source
            return {**found, **{key: value for key, value in (("line", hit.line), ("note", hit.note)) if value}}
    return {"status": "not_found", "page": None}
```

Replace `check_book` with:

```python
def _name_words(row: dict) -> list[str]:
    """The words of the output name that are not in the title, the subtitle or an author."""
    main_title, subtitle = _title_parts(row)
    known = text_key(" ".join((main_title, subtitle, *_author_names(row)))).split()
    extra = []
    for word in text_key(_stem(row)).split():
        if word in known:
            known.remove(word)
        elif word not in ("and", "et", "al"):
            extra.append(word)
    return extra


def check_book(row: dict, book_text: list[Page], read_text: list[Page]) -> list[dict]:
    """Title, subtitle when nonblank, each author, then the file name."""
    main_title, subtitle = _title_parts(row)
    names = _author_names(row)
    front = EPUB_FIRST if str(row.get("src", "")).lower().endswith(".epub") else PDF_FIRST
    fields = [_field("title", main_title, locate(title_finder(names, front), main_title, book_text, read_text))]
    if subtitle.strip():
        fields.append(_field("subtitle", subtitle, locate(find_phrase, subtitle, book_text, read_text)))
    fields.extend(_author_fields(row, book_text, read_text))
    stem = _stem(row)
    name_page = [(0, stem)]
    extra = _name_words(row)
    matches = not extra and find_run(main_title, name_page) is not None and (
        not names or any(find_run(" ".join(text_key(name).split()), name_page) is not None for name in names))
    result = {"field": "file_name", "value": stem, "status": "matches" if matches else "differs"}
    if extra:
        result["note"] = f"words not in the title or authors: {' '.join(extra)}"
    fields.append(result)
    return fields
```

Then:
  - `_author_fields` uses `find_author`, and so does `kept_author`.
  - The subtitle, masthead and series use `find_phrase`. The remaining finders (`_date_finder`, `_issue_finder`, `_all_words`, `_comic_number_finder`, `_year_finder`) return `Hit(number)` in place of a number.
  - `unproven` counts `uncertain` too, and adds ` (<note>)` after a label that has a note.
  - `check_lines` in `preview.py`: `uncertain` shows as `uncertain, page N`. After any result, add the note in brackets and the printed line in quotes when present, both escaped, for example `title "Dune": found in book text, page 1: "DUNE"`.
- [ ] **Step 4: Run** `python -B -m pytest -q skill/tests`. Expected: all pass. The one existing assertion that changes is in Task 10.
- [ ] **Step 5: Commit** `Require a title and an author to be printed as such`

---

### Task 10: Magazine dates and issue numbers, comic numbers (T3, T4, T5)

**Files:**
- Modify: `skill/scripts/title_check.py`
- Test: `skill/tests/test_title_check.py`

**Interfaces:**
- Consumes: `Hit`, `locate`, `find_run` from Task 9.

- [ ] **Step 1: Write the failing tests.** In `test_comic_number_by_pattern_or_beside_the_series_name`, change the last page `"#12"` to `"SAGA #12"`: a bare `#12` now needs the series on its page.

```python
def magazine(name, *pages):
    row = {"src": "m.pdf", "title": name, "dst": f"Magazines/{name}.pdf"}
    return statuses(check_magazine(row, list(enumerate(pages, 1)), []))


def comic(name, *pages):
    row = {"src": "c.cbz", "title": name, "dst": f"Comics/{name}.cbz"}
    return statuses(check_comic(row, [], list(enumerate(pages, 1))))


IMPRINT = "No part may be reproduced. Copyright 2016 Future. 14 York Street"

@pytest.mark.parametrize("name, pages, field, status", [
    ("T3 - 14 May 2016 (UK)", ["T3 October 2016", IMPRINT], "date", "not_found"),
    ("RasPi - Issue 26", ["RasPi\nIssue 25", "Issue 26 on sale 12 October"], "issue_number", "not_found"),
    ("RasPi - Issue 26", ["RasPi\nIssue 25", "NEXT ISSUE\nIssue 26"], "issue_number", "not_found"),
    ("RasPi - Issue 24", ["RasPi\nIssue 25", "Back issues: Issue 24, Issue 23"], "issue_number", "uncertain"),
    ("T3 - October 2016 (UK)", ["T3\nOCTOBER 2016"], "date", "book_text"),
    ("Micro Mart - 14 May 2016", ["MICRO MART\n14-20 May 2016"], "date", "book_text"),
    ("Time - 14 May 2016", ["TIME\nMAY 14, 2016"], "date", "book_text"),
    ("Wired - October 2016", ["WIRED\nOctober/November 2016"], "date", "book_text"),
    ("RasPi - Issue 25", ["RasPi\nNo 25"], "issue_number", "book_text"),
    ("RasPi - Issue 25", ["RasPi\n#25"], "issue_number", "book_text")])
def test_magazine_date_and_number(name, pages, field, status):
    assert magazine(name, *pages)[field] == status


@pytest.mark.parametrize("name, pages, status", [
    ("Saga - Issue 001", ["SAGA\n12\n#1 New York Times bestseller"], "not_found"),
    ("Saga - Issue 013", ["SAGA\n12", "NEXT: Saga issue #13 on sale June"], "not_found"),
    ("Saga - Issue 013", ["SAGA\n12", "NEXT:\nSaga issue #13"], "not_found"),
    ("Saga - Issue 013", ["SAGA #12", "Saga #13 is great"], "uncertain"),
    ("Saga - Issue 012", ["SAGA\n12\n#1 New York Times bestseller"], "ai_reading"),
    ("Saga - Issue 012", ["SAGA", "SAGA #12, April 2013"], "ai_reading"),
    ("Saga - Issue 012", ["SAGA No. 12"], "ai_reading"), ("Saga - Volume 03", ["SAGA\nVOL. 3"], "ai_reading")])
def test_comic_number(name, pages, status):
    assert comic(name, *pages)["number"] == status
```

Also: a magazine or comic whose output name has one extra word gives `file_name` `differs`.

- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.** Import `MONTHS` from `build_manifest`. Replace `_date_finder` and `_issue_finder` with:

```python
NEXT_ISSUE = re.compile(r"\bnext (?:issue|month|week|time)\b|^[ \t]*(?:coming )?next[ \t]*(?:[:!.\u2012-\u2015-].*)?$", re.I | re.M)
ON_SALE = re.compile(r"\bon sale\b", re.I)
BESTSELLER = re.compile(r"best[ -]?sell|new york times|sunday times", re.I)


def _this_issue(text: str) -> str:
    """The page without what it says about another issue: from a next-issue line on, and any on-sale line."""
    match = NEXT_ISSUE.search(text)
    kept = text[:text.rfind("\n", 0, match.start()) + 1] if match else text
    return "\n".join(line for line in kept.splitlines() if not ON_SALE.search(line))


def _date_finder(year: int, month: str | None, day: int | None):
    """The parts of the date printed together: 14 May 2016, May 14, 2016 or October/November 2016."""
    months = {name.casefold(): name.casefold() for name in MONTHS}
    months.update({name[:3]: name for name in list(months)}, sept="september")
    number = re.compile(r"(\d{1,2})(?:st|nd|rd|th)?")

    def find(_value, pages: list[Page]) -> Hit | None:
        for page, text in pages:
            words = text_key(_this_issue(text)).split()
            for at, word in enumerate(words):
                if word != str(year):
                    continue
                if month is None:
                    return Hit(page)
                start = at
                while start and at - start < 7 and (words[start - 1] in months or words[start - 1] in ("to", "and")
                                                    or number.fullmatch(words[start - 1])):
                    start -= 1
                beside = words[start:at]
                days = {int(match[1]) for w in beside if (match := number.fullmatch(w))}
                if month in {months.get(w) for w in beside} and (day is None or day in days):
                    return Hit(page)
        return None
    return find


def _first_number(pages: list[Page], printed, wanted: int) -> Hit | None:
    """wanted on a page, uncertain when an earlier page prints a different number."""
    earlier = None
    for page, text in pages:
        numbers = printed(text)
        if wanted in numbers:
            if earlier is None:
                return Hit(page)
            return Hit(page, "", f"page {earlier[0]} prints {earlier[1]}", False)
        if numbers and earlier is None:
            earlier = (page, min(numbers))
    return None


def _issue_finder(issue: int):
    pattern = re.compile(rf"{ISSUE.pattern}|(?:\bno\s+|#)(\d+)\b", re.I)

    def printed(text: str) -> set[int]:
        return {int(match[1] or match[2]) for match in pattern.finditer(_this_issue(text))}
    return lambda _value, pages: _first_number(pages, printed, issue)
```

Replace `_comic_number_finder` with:

```python
def _comic_number_finder(series: str, kind: str | None, issue: int):
    labels = {"issue": r"\bissue\s*#?\s*(\d+)\b", "volume": r"\bvol(?:ume|\.)?\s*(\d+)\b"}
    volume = kind == "volume"
    own = re.compile(labels["volume" if volume else "issue"], re.I)
    other = re.compile(labels["issue" if volume else "volume"], re.I)
    short = re.compile(r"(?:#|\bno\.?\s*)(\d+)\b", re.I)            # needs the series on the same page
    bare = re.compile(rf"(?m)^[ \t]*0*({issue})[ \t\r]*$")

    def printed(text: str) -> set[int]:
        text = "\n".join(line for line in _this_issue(text).splitlines() if not BESTSELLER.search(line))
        numbers = {int(match[1]) for match in own.finditer(text)}
        if find_run(series, [(0, text)]) is not None:
            if not volume:
                numbers.update(int(match[1]) for match in short.finditer(text))
            # A bare number counts only alone on its own line, on a page that does not label the number as the
            # other kind. A price, "Book 3" or "3 of 6" proves nothing.
            if bare.search(text) and not other.search(text) and not short.search(text):
                numbers.add(issue)
        return numbers
    return lambda _value, pages: _first_number(pages, printed, issue)
```

In `check_magazine` and `check_comic`, the file name matches only when `text_key(title) == text_key(stem)`.

- [ ] **Step 4: Run** `python -B -m pytest -q skill/tests`. Expected: all pass.
- [ ] **Step 5: Commit** `Read a date or issue number only where the page states this issue`

---

### Task 11: Instructions and release check

**Files:**
- Modify: `skill/SKILL.md`, `skill/references/conventions.md`
- Test: `tools/test_release.py`, `tools/qualify_release.py` (run only)

- [ ] **Step 1: `skill/SKILL.md`.** Change what is now untrue, in plain words:
  - Line 40: use `hold` only for a file whose bytes cannot be read, or an unresolved path conflict. A damaged file that can still be copied stays `review`. `build_manifest.py` is run once, and `--replace` discards the curation.
  - The paragraph "The file itself must prove each proposal": a title must be printed as a whole phrase on the first 10 pages of a PDF or the first 5 sections of an EPUB, outside a list of other books. An author must be printed as one name. The date of a magazine must be printed together, and next-issue, on-sale and bestseller lines are ignored. The output name may hold no word that is not in the title, subtitle or authors. Remove the sentence that ends "so the page picture stays the guard" and say instead that preview shows the printed line, which for an EPUB is all there is to compare, since it has no page picture.
  - The same paragraph: an empty value keeps what the file holds. To take a wrong embedded author out of a PDF, leave `author` blank, drop `authors` and set `"remove": ["author"]`. In an EPUB or a comic archive it can be replaced but not removed.
  - The paragraph on `Title not proven`: `uncertain` needs the same answer as `not found`, and the reason must answer the note shown. Add `Cannot write metadata: <src>: <error>` and what to do about it.
  - "Check evidence before approval": the preview lists `Written`, `Kept from the file` and `Not written`. Compare the kept values too.
  - Line 134: `HELD` lines are not failures. In retain mode carry on to verify, audit and the reports. In archive mode a held row blocks archiving, so settle it before choosing that mode.
- [ ] **Step 2: `skill/references/conventions.md`.** Take `date` out of the PDF example and add one line that lists the fields each format can hold, from Task 7. Document `remove`, `effects`, the `held` list of `audit.json`, the status `uncertain`, the keys `line`, `note` and `source`, the field `kept_author`, and that a plan approved before them still applies. Correct the `hold` row of the action table: archival is blocked in archive mode only.
- [ ] **Step 3: Check the text.** No em dash or en dash in an added line: `git diff main | grep -nP "^\+.*[\x{2012}-\x{2015}]"` prints nothing. Run it in a UTF-8 locale.
- [ ] **Step 4: Run everything.** `python -B -m pytest -q` on Python 3.14 and on 3.10. Then `python -B tools/package_skill.py --output <new empty folder>` and, from outside the repository, `python -B <repo>/tools/qualify_release.py <that folder>/pdf-cleanup`. Expected: all pass, exit 0.
- [ ] **Step 5: Commit** `Describe the new title rules, kept values and held files`

After Task 11, run one whole-branch review before the branch is offered for merging.
