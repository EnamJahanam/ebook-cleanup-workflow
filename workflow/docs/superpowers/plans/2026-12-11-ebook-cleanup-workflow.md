# Ebook Cleanup Workflow Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (or superpowers:subagent-driven-development) to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a reusable, AI-executed workflow (playbook + scripts + tests) that renames and tags a folder of PDF/EPUB/MOBI/AZW3 files accurately on copies, with mandatory verification.

**Architecture:** A set of small single-responsibility Python scripts sharing `common.py`; an AI fills the manifest (names, identifiers) and a human approves it before `apply.py` writes anything. `verify.py` gates reporting. `WORKFLOW.md` is the playbook the AI follows.

**Tech Stack:** Python 3.14, PyMuPDF (fitz), pikepdf, ebooklib/lxml, Calibre `ebook-meta`, pytest. Windows/PowerShell.

**Spec:** `PDF workflow/DESIGN.md`

## Global Constraints

- Never modify source files: all writes go under an output root chosen at run time (`apply.py --output`). `inventory.py` and `scan_ids.py` are read-only.
- UTF-8 everywhere: every file open uses `encoding="utf-8"`; JSON via `ensure_ascii=False`.
- Windows paths via `pathlib`; no shell string concatenation of paths.
- No git repository in this workspace: skip commit steps; a task is done when its tests pass.
- Scripts are importable modules in `scripts/`; tests in `tests/` add `scripts/` to `sys.path` via `tests/conftest.py`.
- Exit codes: `verify.py` and `apply.py` exit 1 if any entry fails; 0 otherwise.
- Manifest entry schema (single source of truth for all tasks):
  `{"src": str, "dst": str, "type": "book"|"magazine", "title": str, "author": str, "publisher": str, "date": str, "subject": str, "keywords": str, "isbn": str, "issn": list[str]}`
- No network in tests; fixture files are generated in `tmp_path`.

## Review Focus

These are the failure modes most likely to bite a person using this workflow; each gets a test in the task that owns the code:

1. A PDF whose text layer is mojibake - inventory must record it without crashing and never present it as good text. (Task 4)
2. Non-ASCII metadata (é, 日本語) - must round-trip through Info and XMP without mojibake. (Task 2)
3. A manifest path escaping the output root (`..\..\evil.pdf`) - must be rejected. (Task 1)
4. A bad ISBN (wrong check digit, or a valid ISBN-10) - must be rejected / correctly converted. (Task 1)
5. A password-protected or corrupt PDF - verify must fail the entry cleanly, not hang the batch. (Task 8)
6. An AZW3 when `ebook-meta` is unavailable - apply must copy and log, not crash. (Task 3)

---

### Task 1: Project skeleton + `common.py`

**Files:**
- Create: `PDF workflow/scripts/common.py`
- Create: `PDF workflow/tests/conftest.py`
- Create: `PDF workflow/tests/test_common.py`

**Interfaces:**
- Produces (used by every later task):
  - `FORMATS: set[str]` = `{".pdf", ".epub", ".mobi", ".azw3"}`
  - `load_json(path: Path) -> object`
  - `save_json(obj, path: Path) -> None`
  - `md5_file(path: Path) -> str`
  - `isbn13(value: str | None) -> str | None` - returns the 13-digit ISBN or None if invalid
  - `safe_join(root: Path, rel: str) -> Path` - raises `ValueError` if the result escapes `root`
  - `iter_ebooks(source: Path) -> list[Path]` - sorted recursive files with a suffix in FORMATS

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_common.py
from pathlib import Path
import pytest
from common import isbn13, safe_join, md5_file

def test_isbn13_valid_13():
    assert isbn13("978-0-486-24898-1") == "9780486248981"

def test_isbn13_converts_valid_10():
    assert isbn13("0-486-24898-4") == "9780486248981"

def test_isbn13_rejects_bad_check_digit():
    assert isbn13("9780486248982") is None

def test_isbn13_rejects_garbage():
    assert isbn13("hello") is None
    assert isbn13(None) is None

def test_safe_join_ok(tmp_path):
    assert safe_join(tmp_path, "Books/a.pdf") == tmp_path / "Books" / "a.pdf"

def test_safe_join_rejects_escape(tmp_path):
    with pytest.raises(ValueError):
        safe_join(tmp_path, "..\\..\\evil.pdf")

def test_md5_file(tmp_path):
    p = tmp_path / "x.bin"
    p.write_bytes(b"abc")
    assert md5_file(p) == "900150983cd24fb0d6963f7d28e17f72"
```

- [ ] **Step 2: Run to verify it fails**

Run: `python -m pytest tests/test_common.py -v` (install pytest first if `python -m pytest` is missing: `pip install pytest`)
Expected: FAIL with `ModuleNotFoundError: No module named 'common'`

- [ ] **Step 3: Create `tests/conftest.py` and implement `scripts/common.py`**

```python
# tests/conftest.py
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
```

`isbn13`: strip non-digits (keep X for ISBN-10 check), validate the check digit (ISBN-10 mod 11; ISBN-13 alternating 1/3 weights), convert 10 to 13 by prefixing 978 and recomputing the check digit, return `None` on any failure.
`safe_join`: `p = (root / rel).resolve()`; `root_r = root.resolve()`; if `root_r not in p.parents and p != root_r`: `raise ValueError(...)`; return `p`.
`md5_file`: `hashlib.md5(path.read_bytes()).hexdigest()`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_common.py -v`
Expected: 7 passed

---

### Task 2: `metadata.py` - PDF read/write

**Files:**
- Create: `PDF workflow/scripts/metadata.py`
- Create: `PDF workflow/tests/test_metadata_pdf.py`

**Interfaces:**
- Consumes: `common.isbn13`
- Produces:
  - `read_pdf_meta(path: Path) -> dict` - `{"pages": int, "meta": dict, "first_text": str}`
  - `write_pdf_meta(path: Path, entry: dict) -> None` - writes Info fields (title/author/subject/keywords), XMP `dc:title`, `dc:creator`, `dc:description`, `pdf:Keywords`, `dc:identifier` (`urn:isbn:...`), `dc:publisher`, and Info `/ISBN` when `entry["isbn"]` is set. Preserves creator/producer/dates.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_metadata_pdf.py
import fitz
from metadata import read_pdf_meta, write_pdf_meta

def make_pdf(tmp_path, text="Hello world", title="Old", author="Old Author"):
    p = tmp_path / "in.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    doc.set_metadata({"title": title, "author": author, "creator": "Keynote", "producer": "test"})
    doc.save(p)
    doc.close()
    return p

def test_read_pdf_meta(tmp_path):
    p = make_pdf(tmp_path)
    info = read_pdf_meta(p)
    assert info["pages"] == 1
    assert info["meta"]["title"] == "Old"
    assert "Hello world" in info["first_text"]

def test_write_pdf_meta_roundtrip_ascii(tmp_path):
    p = make_pdf(tmp_path)
    write_pdf_meta(p, {"title": "A: B", "author": "A & B", "subject": "Sub",
                       "keywords": "k1; k2", "isbn": "9780486248981",
                       "publisher": "Dover"})
    info = read_pdf_meta(p)
    assert info["meta"]["title"] == "A: B"
    assert info["meta"]["author"] == "A & B"
    assert info["meta"]["creator"] == "Keynote"          # preserved
    raw = p.read_bytes()
    assert b"9780486248981" in raw                        # ISBN in Info and/or XMP

def test_write_pdf_meta_non_ascii(tmp_path):
    p = make_pdf(tmp_path)
    write_pdf_meta(p, {"title": "Café 日本語", "author": "Zoë", "subject": "", "keywords": "",
                       "isbn": "", "publisher": ""})
    info = read_pdf_meta(p)
    assert info["meta"]["title"] == "Café 日本語"
    assert info["meta"]["author"] == "Zoë"
```

- [ ] **Step 2: Run to verify it fails**

Run: `python -m pytest tests/test_metadata_pdf.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'metadata'`

- [ ] **Step 3: Implement `scripts/metadata.py`**

`read_pdf_meta`: `fitz.open`, collect `doc.metadata` (non-empty), first non-empty page text as `first_text`, page count.
`write_pdf_meta`: read existing metadata, update title/author/subject/keywords (author falls back to existing when entry empty), `doc.set_metadata(meta)`, `doc.saveIncr()`, close. Then `pikepdf.open(path, allow_overwriting_input=True)`, set `pdf.docinfo["/ISBN"]` when ISBN, open `pdf.open_metadata(set_pikepdf_as_editor=False, update_docinfo=False)` and set the XMP fields listed in Interfaces, save to `str(path) + ".tmp"` with `compress_streams=False`, replace the original. Never pass a `publisher` key to `fit.metadata`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_metadata_pdf.py -v`
Expected: 3 passed

---

### Task 3: `metadata.py` - EPUB and Kindle formats

**Files:**
- Modify: `PDF workflow/scripts/metadata.py`
- Create: `PDF workflow/tests/test_metadata_epub.py`

**Interfaces:**
- Produces:
  - `read_epub_meta(path: Path) -> dict` - `{"title": list, "creator": list, "identifier": list, "publisher": list, "date": list, "language": list}`
  - `write_epub_meta(path: Path, entry: dict) -> None` - rewrites the OPF inside the zip (mimetype stays first and uncompressed): sets `dc:title`, `dc:creator` (opf:role="aut"), `dc:publisher`, `dc:date`, `dc:subject`; appends `dc:identifier` `urn:isbn:...` (id="isbn") when ISBN is set and not already present.
  - `write_kindle_meta(path: Path, entry: dict, ebook_meta: str | None) -> bool` - runs `ebook-meta` with `--title --authors --publisher --isbn --date --comments --tags`; returns False and leaves the file untouched when `ebook_meta` is None.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_metadata_epub.py
import zipfile
from pathlib import Path
from metadata import read_epub_meta, write_epub_meta, write_kindle_meta

OPF = '''<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" unique-identifier="uuid_id" version="2.0">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:opf="http://www.idpf.org/2007/opf">
<dc:title>Old Title</dc:title><dc:creator>Old Author</dc:creator>
<dc:identifier id="uuid_id">abc-123</dc:identifier><dc:language>en</dc:language>
</metadata><manifest/><spine/></package>'''

def make_epub(tmp_path):
    p = tmp_path / "in.epub"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", "<container/>")
        z.writestr("content.opf", OPF)
    return p

def test_epub_roundtrip(tmp_path):
    p = make_epub(tmp_path)
    write_epub_meta(p, {"title": "New Title", "author": "New Author",
                        "publisher": "Pub", "date": "2016-03", "subject": "Sub",
                        "isbn": "9783945749401"})
    m = read_epub_meta(p)
    assert m["title"] == ["New Title"]
    assert m["creator"] == ["New Author"]
    assert m["publisher"] == ["Pub"]
    assert any("9783945749401" in i for i in m["identifier"])
    with zipfile.ZipFile(p) as z:
        assert z.namelist()[0] == "mimetype"          # mimetype stays first
        assert z.getinfo("mimetype").compress_type == zipfile.ZIP_STORED

def test_kindle_meta_missing_tool_copies_nothing(tmp_path):
    p = tmp_path / "x.azw3"
    p.write_bytes(b"not really azw3")
    before = p.read_bytes()
    assert write_kindle_meta(p, {"title": "T", "author": "A"}, None) is False
    assert p.read_bytes() == before                    # untouched, no crash
```

- [ ] **Step 2: Run to verify it fails**

Run: `python -m pytest tests/test_metadata_epub.py -v`
Expected: FAIL with `ImportError: cannot import name 'read_epub_meta'`

- [ ] **Step 3: Implement in `scripts/metadata.py`**

`read_epub_meta`: open zip, find `*.opf`, regex-extract each `dc:` tag into lists.
`write_epub_meta`: read all zip entries, parse the OPF with `lxml.etree`, update/add the elements (helpers `_find_dc(root, tag)`, `_set_dc`), serialize with `xml_declaration=True, encoding="utf-8"`, rewrite the zip keeping entry order, `mimetype` stored first.
`write_kindle_meta`: if `ebook_meta` is None return False; else `subprocess.run([ebook_meta, str(path), "--title", ..., "--authors", entry["author"].replace(";", " &"), ...], capture_output=True)`; return `returncode == 0`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_metadata_epub.py -v`
Expected: 2 passed

---

### Task 4: `inventory.py`

**Files:**
- Create: `PDF workflow/scripts/inventory.py`
- Create: `PDF workflow/tests/test_inventory.py`

**Interfaces:**
- Consumes: `common.iter_ebooks`, `common.md5_file`, `metadata.read_pdf_meta`, `metadata.read_epub_meta`
- Produces: `inventory_dir(source: Path) -> list[dict]` with entries
  `{"path": rel, "ext", "size", "md5", "pages", "meta", "first_text", "epub_meta", "error"}`
  (`pages/meta/first_text` only for PDF; `epub_meta` only for EPUB; `error` set instead of raising when a file cannot be read).
  CLI: `python inventory.py <source_dir> -o inventory.json`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_inventory.py
import json, fitz
from inventory import inventory_dir

def make_pdf(p, text, title):
    doc = fitz.open(); page = doc.new_page(); page.insert_text((72,72), text)
    doc.set_metadata({"title": title}); doc.save(p); doc.close()

def test_inventory_basic(tmp_path):
    src = tmp_path / "src"; src.mkdir()
    make_pdf(src / "a.pdf", "Hello", "A")
    (src / "b.txt").write_text("ignore me")
    inv = inventory_dir(src)
    assert len(inv) == 1 and inv[0]["path"] == "a.pdf" and inv[0]["pages"] == 1
    assert inv[0]["meta"]["title"] == "A"

def test_inventory_mojibake_flagged_not_crashing(tmp_path):
    src = tmp_path / "src"; src.mkdir()
    make_pdf(src / "bad.pdf", "\u0001\u0002 garbage \u0003", "bad")
    inv = inventory_dir(src)
    assert inv[0]["error"] == "" and inv[0]["first_text"]          # recorded, no crash

def test_inventory_corrupt_pdf_records_error(tmp_path):
    src = tmp_path / "src"; src.mkdir()
    (src / "broken.pdf").write_bytes(b"%PDF-1.4 not really")
    inv = inventory_dir(src)
    assert inv[0]["error"]                                          # error recorded, no raise
```

- [ ] **Step 2: Run to verify it fails**

Run: `python -m pytest tests/test_inventory.py -v`
Expected: FAIL `ModuleNotFoundError: No module named 'inventory'`

- [ ] **Step 3: Implement `scripts/inventory.py`**

Walk `iter_ebooks(source)`; for each file build the entry, `try/except` around format readers, store `str(exc)` in `"error"`. CLI with `argparse` (`source_dir`, `-o/--output`), `save_json`.
Note: mojibake text is *recorded as-is*; the AI playbook is what decides it's low quality (the PUA/control-character check), so the test asserts it is captured, not cleaned.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_inventory.py -v`
Expected: 3 passed

---

### Task 5: `scan_ids.py`

**Files:**
- Create: `PDF workflow/scripts/scan_ids.py`
- Create: `PDF workflow/tests/test_scan_ids.py`

**Interfaces:**
- Consumes: `common.isbn13`
- Produces:
  - `extract_ids(text: str) -> dict` - `{"issn": [...], "isbn": [...]}`; ISSN only when the literal "ISSN" precedes the number; ISBN only when the check digit is valid.
  - `scan_pdf(path: Path, max_pages: int = 40) -> dict` - reads the first `max_pages` pages via fitz.
  - CLI: `python scan_ids.py inventory.json -o ids.json`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_scan_ids.py
from scan_ids import extract_ids

def test_issn_requires_literal_prefix():
    assert extract_ints := extract_ids("ISSN 0737-8939")["issn"] == ["0737-8939"]
    assert extract_ids("call us: 0737-8939")["issn"] == []

def test_isbn_valid_and_invalid():
    ids = extract_ids("ISBN 978-0-486-24898-1 and junk 978-0-486-24898-2")
    assert ids["isbn"] == ["9780486248981"]

def test_no_ids():
    assert extract_ids("nothing here") == {"issn": [], "isbn": []}
```

(Fix the first test before running: `assert extract_ids("ISSN 0737-8939")["issn"] == ["0737-8939"]`.)

- [ ] **Step 2: Run to verify it fails**

Run: `python -m pytest tests/test_scan_ids.py -v`
Expected: FAIL `ModuleNotFoundError: No module named 'scan_ids'`

- [ ] **Step 3: Implement `scripts/scan_ids.py`**

`ISSN_RE = re.compile(r"ISSN[^0-9]{0,12}(\d{4}-\d{3}[\dXx])", re.I)`; ISBN candidates via a dash pattern, kept only when `isbn13(candidate)` is not None, stored normalized.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_scan_ids.py -v`
Expected: 3 passed

---

### Task 6: `build_manifest.py`

**Files:**
- Create: `PDF workflow/scripts/build_manifest.py`
- Create: `PDF workflow/tests/test_build_manifest.py`

**Interfaces:**
- Consumes: inventory entries (Task 4)
- Produces:
  - `normalize_magazine(stem: str) -> str` - e.g. `"T3 Magazine - October 2016  UK"` -> `"T3 - October 2016 (UK)"`; `"Chip - August 2016  MY"` -> `"CHIP - August 2016 (MY)"`.
  - `build_entries(inventory: list[dict]) -> list[dict]` - manifest entries (schema in Global Constraints) with `dst` = `Magazines/<normalized>.pdf` or `Books/<original stem>.pdf|epub`, title initialized from the normalized name.
  - CLI: `python build_manifest.py inventory.json -o manifest.json`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_build_manifest.py
from build_manifest import normalize_magazine, build_entries

def test_normalize_country_and_spacing():
    assert normalize_magazine("T3 Magazine - October 2016  UK") == "T3 - October 2016 (UK)"

def test_normalize_chip_casing():
    assert normalize_magazine("Chip - August 2016  MY") == "CHIP - August 2016 (MY)"

def test_normalize_issue_number():
    assert normalize_magazine("3D Artist 97 - 2016  UK") == "3D Artist - Issue 97 (2016, UK)"

def test_normalize_date_order():
    assert normalize_magazine("Computeractive - August 31, 2016  UK") == "Computeractive - 31 August 2016 (UK)"

def test_build_entries_routes_by_ext(tmp_path):
    inv = [
        {"path": "x/T3 - September 2016  UK.pdf", "ext": ".pdf", "error": ""},
        {"path": "y/book.epub", "ext": ".epub", "error": ""},
    ]
    entries = build_entries(inv)
    assert entries[0]["dst"] == "Magazines/T3 - September 2016 (UK).pdf"
    assert entries[0]["type"] == "magazine"
    assert entries[1]["dst"] == "Books/book.epub"
```

- [ ] **Step 2: Run to verify it fails**

Run: `python -m pytest tests/test_build_manifest.py -v`
Expected: FAIL `ModuleNotFoundError: No module named 'build_manifest'`

- [ ] **Step 3: Implement `scripts/build_manifest.py`**

Port the rules proven on the real collection (country suffix split, date reorder, "Nth ED"->"Nth Edition", "Vol N"->"Volume N", "Name NNN - YYYY"->"Name - Issue NNN (YYYY)", name casing map, `Issue N`->`- Issue N`), with an `OVERRIDES: dict[str, str]` table for exceptions. EPUB -> `Books/`. Entries with `error` non-empty are still emitted but get `"type": "review"` and `dst = "_REVIEW/<stem><ext>"` so the AI must look at them.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_build_manifest.py -v`
Expected: 5 passed

---

### Task 7: `apply.py`

**Files:**
- Create: `PDF workflow/scripts/apply.py`
- Create: `PDF workflow/tests/test_apply.py`

**Interfaces:**
- Consumes: `common.safe_join`, `common.load_json`, `metadata.write_pdf_meta`, `metadata.write_epub_meta`, `metadata.write_kindle_meta`
- Produces:
  - `apply_manifest(manifest: list[dict], src_root: Path, out_root: Path, ebook_meta: str | None, dry_run: bool = False) -> list[str]` - returns a log of lines `"OK <dst>"` / `"SKIP <dst>: <reason>"` / `"FAIL <src>: <error>"`; never raises for one bad entry.
  - `main(argv)` CLI: `python apply.py manifest.json --source <dir> --output <dir> [--ebook-meta <exe>] [--dry-run]`; exit 1 if any FAIL.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_apply.py
import fitz
from apply import apply_manifest
from metadata import read_pdf_meta

def make_src(tmp_path):
    src = tmp_path / "src"; (src / "sub").mkdir(parents=True)
    p = src / "sub" / "a.pdf"
    doc = fitz.open(); doc.new_page(); doc.set_metadata({"title": "old"}); doc.save(p); doc.close()
    return src

def entry():
    return {"src": "sub/a.pdf", "dst": "Books/New Name.pdf", "type": "book",
            "title": "New Name", "author": "A", "publisher": "", "date": "",
            "subject": "", "keywords": "", "isbn": "", "issn": []}

def test_apply_copies_and_tags(tmp_path):
    src = make_src(tmp_path); out = tmp_path / "out"
    log = apply_manifest([entry()], src, out, ebook_meta=None)
    assert (out / "Books" / "New Name.pdf").exists()
    assert (src / "sub" / "a.pdf").exists()                       # original untouched
    assert read_pdf_meta(out / "Books" / "New Name.pdf")["meta"]["title"] == "New Name"
    assert log[0].startswith("OK ")

def test_apply_rejects_escaping_dst(tmp_path):
    src = make_src(tmp_path); out = tmp_path / "out"
    e = entry(); e["dst"] = "..\\..\\evil.pdf"
    log = apply_manifest([e], src, out, ebook_meta=None)
    assert log[0].startswith("FAIL ")
    assert not (tmp_path.parent / "evil.pdf").exists()

def test_apply_missing_src_logs_fail(tmp_path):
    out = tmp_path / "out"
    e = entry(); e["src"] = "nope.pdf"
    log = apply_manifest([e], tmp_path, out, ebook_meta=None)
    assert log[0].startswith("FAIL ")
```

- [ ] **Step 2: Run to verify it fails**

Run: `python -m pytest tests/test_apply.py -v`
Expected: FAIL `ModuleNotFoundError: No module named 'apply'`

- [ ] **Step 3: Implement `scripts/apply.py`**

Per entry: `try:` resolve `src_path = safe_join(src_root, entry["src"])`, `dst_path = safe_join(out_root, entry["dst"])`, check `src_path.is_file()`, `dst_path.parent.mkdir(parents=True, exist_ok=True)`, `shutil.copy2`, then dispatch on suffix: `.pdf` -> `write_pdf_meta`, `.epub` -> `write_epub_meta`, `.mobi/.azw3` -> `write_kindle_meta` (`SKIP` note appended when it returns False). `except Exception as exc:` append `"FAIL ..."`. `dry_run` logs what would happen without copying.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_apply.py -v`
Expected: 3 passed

---

### Task 8: `verify.py`

**Files:**
- Create: `PDF workflow/scripts/verify.py`
- Create: `PDF workflow/tests/test_verify.py`

**Interfaces:**
- Consumes: manifest, `common.safe_join`, `metadata.read_pdf_meta`, `metadata.read_epub_meta`
- Produces:
  - `verify_manifest(manifest: list[dict], src_root: Path, out_root: Path) -> list[dict]` - one row per entry `{"src", "dst", "ok": bool, "problems": [str]}`.
  - CLI: `python verify.py manifest.json --source <dir> --output <dir> [-o verify_report.json]`; exit 1 if any row is not ok.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_verify.py
import fitz
from apply import apply_manifest
from verify import verify_manifest

def setup_clean(tmp_path):
    src = tmp_path / "src"; src.mkdir()
    p = src / "a.pdf"
    doc = fitz.open(); doc.new_page(); doc.save(p); doc.close()
    e = {"src": "a.pdf", "dst": "Books/A.pdf", "type": "book", "title": "A",
         "author": "", "publisher": "", "date": "", "subject": "", "keywords": "", "isbn": "", "issn": []}
    out = tmp_path / "out"
    apply_manifest([e], src, out, ebook_meta=None)
    return src, out, e

def test_verify_ok(tmp_path):
    src, out, e = setup_clean(tmp_path)
    rows = verify_manifest([e], src, out)
    assert rows[0]["ok"], rows[0]["problems"]

def test_verify_missing_output(tmp_path):
    src, out, e = setup_clean(tmp_path)
    (out / "Books" / "A.pdf").unlink()
    rows = verify_manifest([e], src, out)
    assert not rows[0]["ok"] and any("missing" in p.lower() for p in rows[0]["problems"])

def test_verify_pagecount_mismatch(tmp_path):
    src, out, e = setup_clean(tmp_path)
    p = out / "Books" / "A.pdf"
    doc = fitz.open(p); doc.new_page(); doc.saveIncr(); doc.close()
    rows = verify_manifest([e], src, out)
    assert not rows[0]["ok"]

def test_verify_corrupt_output_fails_cleanly(tmp_path):
    src, out, e = setup_clean(tmp_path)
    (out / "Books" / "A.pdf").write_bytes(b"%PDF broken")
    rows = verify_manifest([e], src, out)
    assert not rows[0]["ok"]                                    # no exception raised
```

- [ ] **Step 2: Run to verify it fails**

Run: `python -m pytest tests/test_verify.py -v`
Expected: FAIL `ModuleNotFoundError: No module named 'verify'`

- [ ] **Step 3: Implement `scripts/verify.py`**

Checks per entry: output exists; for `.pdf` open both src and dst with fitz (in `try/except`) - page count equal, dst title equals `entry["title"]`, ISBN digits present in dst bytes when `entry["isbn"]`; for `.epub` - OPF title contains the manifest title and ISBN present; for kindle formats - existence only (metadata read needs the external tool, noted in the report as "unverified metadata"). CLI writes JSON and exits 1 on any failure.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_verify.py -v`
Expected: 4 passed

---

### Task 9: `report.py`

**Files:**
- Create: `PDF workflow/scripts/report.py`
- Create: `PDF workflow/tests/test_report.py`

**Interfaces:**
- Consumes: `manifest.json`, `inventory.json`, `verify_report.json`
- Produces:
  - `build_report(manifest: list[dict], inventory: list[dict], verify_rows: list[dict]) -> str` - markdown with a summary line, a renames table, a metadata-changes table (before from inventory, after from manifest), and a verification-status column.
  - CLI: `python report.py manifest.json inventory.json verify_report.json -o report.md`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_report.py
from report import build_report

def test_report_contains_sections_and_rows():
    manifest = [{"src": "a.pdf", "dst": "Books/A.pdf", "type": "book", "title": "A",
                 "author": "X", "publisher": "", "date": "", "subject": "", "keywords": "",
                 "isbn": "9780486248981", "issn": []}]
    inventory = [{"path": "a.pdf", "meta": {"title": "old"}}]
    verify = [{"src": "a.pdf", "dst": "Books/A.pdf", "ok": True, "problems": []}]
    md = build_report(manifest, inventory, verify)
    assert "## Summary" in md and "## Renames" in md and "## Metadata changes" in md
    assert "a.pdf" in md and "Books/A.pdf" in md
    assert "old" in md and "verified" in md.lower()
```

- [ ] **Step 2: Run to verify it fails**

Run: `python -m pytest tests/test_report.py -v`
Expected: FAIL `ModuleNotFoundError: No module named 'report'`

- [ ] **Step 3: Implement `scripts/report.py`**

Build markdown with `## Summary`, `## Renames` (table src|dst), `## Metadata changes` (table file|field|before|after, only changed fields), `## Verification` (table dst|status|problems). Empty values render as `-`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_report.py -v`
Expected: 1 passed

---

### Task 10: `WORKFLOW.md` + `README.md` + end-to-end smoke test

**Files:**
- Create: `PDF workflow/WORKFLOW.md`
- Create: `PDF workflow/README.md`
- Create: `PDF workflow/tests/test_end_to_end.py`

**Interfaces:**
- Consumes: every script from Tasks 1-9.
- Produces: the documented playbook and conventions.

- [ ] **Step 1: Write the failing end-to-end test**

```python
# tests/test_end_to_end.py
import json, fitz
from pathlib import Path
from inventory import inventory_dir
from build_manifest import build_entries
from apply import apply_manifest
from verify import verify_manifest
from report import build_report
from common import save_json

def test_pipeline_on_two_files(tmp_path):
    src = tmp_path / "src"; src.mkdir()
    for name, title in [("T3 Magazine - October 2016  UK.pdf", "T3"),
                        ("Chip - August 2016  MY.pdf", "Chip")]:
        doc = fitz.open(); doc.new_page(); doc.set_metadata({"title": title}); doc.save(src / name); doc.close()
    inv = inventory_dir(src)
    man = build_entries(inv)
    for e in man:
        e["title"] = e["title"] + " (verified)"
    out = tmp_path / "out"
    log = apply_manifest(man, src, out, ebook_meta=None)
    assert all(l.startswith("OK") for l in log), log
    rows = verify_manifest(man, src, out)
    assert all(r["ok"] for r in rows), rows
    md = build_report(man, inv, rows)
    assert "## Renames" in md and "## Verification" in md
```

- [ ] **Step 2: Run to verify it fails**

Run: `python -m pytest tests/test_end_to_end.py -v`
Expected: depends on implementation state - it may already pass once Tasks 1-9 are done; if so, keep it as the regression test and make Step 3's docs the only remaining change. If it fails, fix the wiring it exposes before continuing.

- [ ] **Step 3: Write `WORKFLOW.md` and `README.md`**

`WORKFLOW.md` (the AI playbook) must contain, in order: purpose and safety rules (copies only, human approval gate before apply); the 6 phases with exact commands; identifier policy (ISBN only when verified from the document or a web lookup, ISSN only when printed in the issue, never invent); ambiguity rules (regional editions, conflicting dates, broken text layers, no ISBN -> `_REVIEW/` or leave empty); verification gates and what to do on failure; what to report to the human (summary, counts, failures, skipped metadata); and a "future extensions" note for OCR/dedup/PDF-A.
`README.md` must document: folder layout, manifest schema, naming conventions (`Author - Title.ext` for books, `Magazine - Issue (Country).ext` for magazines), metadata field policy per format, and how to run the tests.

- [ ] **Step 4: Run the full suite**

Run: `python -m pytest tests/ -v`
Expected: all tests pass
