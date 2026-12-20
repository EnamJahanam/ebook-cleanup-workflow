# CBZ and CBR Comics Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** CBZ and CBR comics are listed, proven from their own pages, renamed, tagged in `ComicInfo.xml` and verified entry by entry, and a cleaned CBR becomes a CBZ.

**Architecture:** Two new modules. `comic_archive.py` opens a zip or RAR comic behind one small class, decides whether it is usable, and writes the output zip. `comic_info.py` reads and writes `ComicInfo.xml` and knows nothing about archives. Each existing step gains one small branch that calls them: inventory, first draft, row rules, page pictures, preview, apply and verify. A run that holds no comic archive behaves exactly as before.

**Tech Stack:** Python 3.10 to 3.14, the standard library `zipfile`, lxml, Pillow (already installed, now listed), `rarfile` 4.5 (new), pytest.

**Spec:** `docs/superpowers/specs/2026-12-19-cbz-cbr-comics-design.md`. Read it before starting a task.

## Global Constraints

- Work on branch `feat/cbz-cbr`. Commit after every task. End each commit message with `Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>`. Do not push.
- Python 3.10 to 3.14 on Windows and Linux.
- Dependencies: `rarfile` 4.5 is the only new package. `pillow` becomes a listed requirement, and it is already installed and pinned in `skill/constraints.txt`. Nothing else is added. No RAR program is bundled.
- Test first: write the failing test, see it fail, then write the code.
- Run tests from the repository root with `python -B -m pytest -q <path>`. The full suite is `python -B -m pytest -q`.
- An approval made before this change must still rebuild to its digest: a payload with no comic archive row gains no key, and a `run.json` with no `formats` key is read as the four book formats.
- `reports/preview.html` must stay a pure function of `preview.json`. Approval compares the two (`require_displayed_page` in `preview.py`).
- New rules apply only where `config["schema_version"] == 2`, as `visual_evidence` and `title_checks` do, except the two extension rules in `preflight.py` and `verify.py`, which apply to every run.
- No test-only switch may turn a rule off. Fixtures must satisfy the rules.
- No em dash or en dash in any file you write. No personal path, user name or email in any committed file: the repository is public.
- A new script or test module goes into `REQUIRED_FILES` in `tools/package_skill.py`, in alphabetical place, or the release inventory test fails. A fixture file goes there too, or it is not packaged.
- The exact reason texts in this plan reach the owner. Copy them as written.
- Nothing inside an archive is ever dropped, renamed, reordered or recompressed in a way that changes its bytes. When in doubt, the archive is not usable and goes to review.

## Facts checked while planning

These were run on Python 3.10 and 3.14, so do not check them again.

- PyMuPDF 1.28.2 cannot decode WebP. Pillow 12.3.0 (Python 3.10) and 13.0.0 (Python 3.14) decode JPEG, PNG, GIF, BMP, WebP, TIFF and AVIF, and give a picture's size before decoding it. So Pillow decodes comic pages.
- `rarfile` 4.5 reads a stored entry in pure Python and runs a program for a compressed one. It tries `unrar`, `unar`, `7z`, `7zz`, then `bsdtar`. Its 7-Zip check (`7z i`) passes even when 7-Zip has no RAR part, so only a real read proves the program works.
- With 7-Zip on Windows, `rarfile` read RAR3, RAR5 and solid test archives, also when the file was named `.cbz`.
- `rarfile.RarFile(path, errors="strict")` raises `NeedFirstVolume` for a later part, `BadRarFile` when the next part is missing, and lists more than one volume when all parts are there.
- A zip entry written with a backslash in its name is read by Python on Windows with `/` in `filename` and the backslash only in `orig_filename`.
- The ComicInfo 2.0 schema is one ordered sequence of 40 optional elements. `Number` is text. `Volume` and `Year` are integers. A file with only `Series`, `Number`, `Year`, `Writer` and `Publisher` validates.
- Not checked: `unar` on Linux. The continuous integration run in Task 10 shows it.

## Review Focus

Inputs the spec implies but does not spell out. Each has a test in the task named.

1. A zip whose entry names use a backslash (old Windows zips). Expected: not usable, on Windows and on Linux alike, because the name could not be written back unchanged. Task 2.
2. Two top-level tag files that differ only in letter case, or a tag file that sits only in a subfolder. Expected: the first is not usable. The second gets a new top-level tag file and keeps the subfolder one as an ordinary entry. Tasks 2 and 9.
3. A RAR program that is found but cannot read RAR, such as 7-Zip without its RAR part. Expected: not usable, and the reason names what to install. Task 2.
4. A `.cbz` and a `.cbr` with the same name in one folder. Expected: both first drafts propose the same output name, so both go to review by the existing collision rule. Nothing crashes. Task 4.
5. Windows with 7-Zip installed but not on the PATH, which is how its installer leaves it. Expected: it is found in Program Files. Task 2.

## File Structure

| File | Responsibility |
| --- | --- |
| `skill/scripts/comic_archive.py` (new) | Open a zip or RAR comic, decide whether it is usable, list pages in reading order, hash entries, write the output zip. No XML. |
| `skill/scripts/comic_info.py` (new) | Read, plan and write `ComicInfo.xml`; the comic part of the preview payload. No archive code. |
| `skill/tests/test_comic_archive.py`, `test_comic_info.py`, `test_comic_run.py` (new) | Tests. `test_comic_archive.py` also holds the helpers `picture`, `cbz` and `stored_rar` that the other two import. |
| `skill/tests/fixtures/` (new) | Two small RAR files from the `rarfile` test suite, the ComicInfo 2.0 schema, and a `README.md` with their license notes. |
| `skill/scripts/common.py` | `BOOK_FORMATS`, `COMIC_FORMATS`; `iter_ebooks` takes the formats to list. |
| `skill/scripts/run_state.py` | A new run records its formats. `source_paths` and `approved_plan` use them. |
| `skill/scripts/audit_done.py` | The output and archive scans use the run's formats. |
| `skill/scripts/inventory.py`, `build_manifest.py` | Inventory fields and the first draft for a comic archive. |
| `skill/scripts/preflight.py`, `proposal.py` | The extension exception and the rules for a cleaned comic archive row. |
| `skill/scripts/render_pages.py`, `title_check.py`, `preview.py` | Page pictures, the proof, and the preview. |
| `skill/scripts/apply.py`, `verify.py` | Build the CBZ and verify it. |
| `skill/requirements.txt`, `skill/constraints.txt`, `tools/package_skill.py`, `tools/qualify_release.py`, `.github/workflows/tests.yml` | Dependencies, release list, release check, a RAR program on the Linux test device. |
| `skill/SKILL.md`, `skill/references/conventions.md`, `README.md`, `SETUP-PROMPT.md`, `UPDATE-PROMPT.md` | Instructions. |

## Order and parallel work

Task 1 is first. Tasks 2 and 3 do not depend on each other and may run at the same time. If they share one checkout, the coordinator makes their two `REQUIRED_FILES` edits and their commits. Tasks 4 to 10 run in order after both.

---

### Task 1: Formats, the run's format record, requirements and fixtures

**Files:**
- Modify: `skill/scripts/common.py`, `skill/scripts/run_state.py`, `skill/scripts/audit_done.py`, `skill/requirements.txt`, `skill/constraints.txt`, `tools/package_skill.py`
- Create: `skill/tests/fixtures/rar5-quick-open.rar`, `skill/tests/fixtures/rar3-solid.rar`, `skill/tests/fixtures/ComicInfo-2.0.xsd`, `skill/tests/fixtures/README.md`
- Test: `skill/tests/test_common.py`, `skill/tests/test_run_state.py`

**Interfaces:**
- Produces:
  - `common.BOOK_FORMATS = frozenset({".pdf", ".epub", ".mobi", ".azw3"})`, `common.COMIC_FORMATS = frozenset({".cbz", ".cbr"})`, `common.FORMATS = BOOK_FORMATS | COMIC_FORMATS`.
  - `common.iter_ebooks(source, excluded=(), formats=FORMATS) -> list[Path]`.
  - `run_state.run_formats(config: dict) -> frozenset[str]`: `frozenset(config["formats"])`, or `BOOK_FORMATS` when the key is absent.
  - `run.json` of a new run holds `"formats": sorted(FORMATS)`.

- [ ] **Step 1: Install the requirements and add the fixtures**

Add `rarfile>=4.5,<5` and `pillow` to `skill/requirements.txt` above the `-c` line. Add `rarfile==4.5` to `skill/constraints.txt` in alphabetical place. Run `python -m pip install -r skill/requirements.txt`, then `python -m pip check`.

Download the three fixture files and check each SHA-256 before keeping it:

| File | Source | SHA-256 |
| --- | --- | --- |
| `rar5-quick-open.rar` | `https://raw.githubusercontent.com/markokr/rarfile/v4.5/test/files/rar5-quick-open.rar` | `85990e15ab7cf2fb5b84beabcffe3e4f102c2ba37419b87e99dff59c5e355a8b` |
| `rar3-solid.rar` | `https://raw.githubusercontent.com/markokr/rarfile/v4.5/test/files/rar3-solid.rar` | `0944932546b994f282cdb3ac724112c312d406b4c1aecfe1eaf9e734e8f96aa2` |
| `ComicInfo-2.0.xsd` | `https://raw.githubusercontent.com/anansi-project/comicinfo/main/schema/v2.0/ComicInfo.xsd` | `3d9109effff705014f5f6076d92b0ad8c8dad90d993f2592d744c10bad45311c` |

`skill/tests/fixtures/README.md` names each file, its source, and its license in full: the ISC license of `rarfile` (copyright Marko Kreen, from the `LICENSE` file at the `v4.5` tag) and the MIT license of `anansi-project/comicinfo` (from its `LICENSE` file). Add the four fixture paths to `REQUIRED_FILES`.

- [ ] **Step 2: Write the failing tests**

In `skill/tests/test_common.py`:

```python
def test_comic_formats_are_listed_unless_the_caller_narrows_them(tmp_path):
    for name in ("a.pdf", "b.cbz", "c.CBR", "d.txt"):
        (tmp_path / name).write_bytes(b"x")
    assert [p.name for p in iter_ebooks(tmp_path)] == ["a.pdf", "b.cbz", "c.CBR"]
    assert [p.name for p in iter_ebooks(tmp_path, formats=BOOK_FORMATS)] == ["a.pdf"]
```

In `skill/tests/test_run_state.py`, importing `Run`, `call` and `read` from `test_review_regressions` as `test_title_check.py` does:

```python
def test_a_new_run_records_its_formats(tmp_path):
    source = tmp_path / "in"; source.mkdir()
    (source / "a.pdf").write_bytes(b"x"); (source / "b.cbz").write_bytes(b"x")
    config = initialize(tmp_path / "run", source, tmp_path / "out", None, "retain")
    assert config["formats"] == sorted(FORMATS) and source_paths(config) == {"a.pdf", "b.cbz"}
    earlier = {key: value for key, value in config.items() if key != "formats"}
    assert run_formats(earlier) == BOOK_FORMATS and source_paths(earlier) == {"a.pdf"}

def test_an_unknown_format_in_run_json_is_refused(tmp_path):
    r = Run(tmp_path, "r", "retain")
    config = read(r.run / "run.json"); config["formats"] = [".exe"]
    (r.run / "run.json").write_text(json.dumps(config), encoding="utf-8")
    assert "unrecognized run configuration" in call(preview, "--run-dir", r.run, expect=2)[1]

def test_an_earlier_run_keeps_ignoring_comic_files(tmp_path):
    r = Run(tmp_path, "r", "retain")
    config = read(r.run / "run.json"); del config["formats"]
    (r.run / "run.json").write_text(json.dumps(config), encoding="utf-8")
    (r.src.parent / "stray.cbz").write_bytes(b"x")
    r.publish()
    call(audit_done, r.man, r.rep)
    assert read(r.audit)["problems"] == []

def test_a_new_run_notices_a_comic_file_added_after_inventory(tmp_path):
    r = Run(tmp_path, "r", "retain")
    (r.src.parent / "stray.cbz").write_bytes(b"x")
    assert "source membership changed since inventory" in call(preview, "--run-dir", r.run, expect=1)[1]
```

- [ ] **Step 3: Run them and see them fail**

Run: `python -B -m pytest -q skill/tests/test_common.py skill/tests/test_run_state.py`
Expected: failures on `BOOK_FORMATS`, `run_formats` and the `formats` key.

- [ ] **Step 4: Implement**

- `common.py`: the three constants and the `formats` parameter.
- `run_state.initialize`: add `"formats": sorted(FORMATS)` to the config.
- `run_state.load_config`: when `formats` is present it must be a list of text values, each in `FORMATS`, else `ValueError("unrecognized run configuration")`.
- `run_state.source_paths`: pass `run_formats(config)` to `iter_ebooks`.
- `audit_done.audit_run`: pass `run_formats(config)` to its two `iter_ebooks` calls (the output scan and the archive scan). The standalone `audit` function keeps `FORMATS`.

- [ ] **Step 5: Run the tests**

Run: `python -B -m pytest -q`
Expected: all pass. The count of skipped tests does not grow.

- [ ] **Step 6: Commit**

```bash
git add skill/requirements.txt skill/constraints.txt skill/tests/fixtures skill/scripts/common.py skill/scripts/run_state.py skill/scripts/audit_done.py skill/tests/test_common.py skill/tests/test_run_state.py tools/package_skill.py
git commit -m "List comic archives in new runs and record the run's formats"
```

---

### Task 2: The comic archive module

**Files:**
- Create: `skill/scripts/comic_archive.py`, `skill/tests/test_comic_archive.py`
- Modify: `tools/package_skill.py` (two `REQUIRED_FILES` entries)

**Interfaces:**
- Consumes: `rarfile`, `zipfile`, the fixtures from Task 1.
- Produces:
  - `PICTURE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".tif", ".tiff", ".avif")`
  - `TAG_NAME = "ComicInfo.xml"`, `MAX_ENTRIES = 10_000`, `MAX_TAG_BYTES = 5_000_000`
  - `class NotUsable(ValueError)`: its text is the reason, with no file name in front.
  - `natural_key(name: str) -> tuple`: the sort key for reading order.
  - `open_archive(path: Path) -> ComicArchive`: raises `NotUsable`. Use it as a context manager.
  - `ComicArchive` attributes: `container` (`"zip"` or `"rar"`), `names` (every entry in the archive's own order, a folder ending in `/`), `pages` (page entry names in reading order), `tag` (the name of the top-level tag file, or `None`), `comment` (the zip comment as bytes, `b""` for a RAR).
  - `ComicArchive` methods: `read(name) -> bytes`, `stream(name)` (a readable binary stream, used with `with`), `size(name) -> int`, `date(name) -> tuple` (six numbers, never before 1980), `close()`.
  - `entry_hashes(archive: ComicArchive) -> list[tuple[str, str]]`: `(name, SHA-256)` for every entry except the top-level tag file, in the archive's order. A folder has the SHA-256 of empty bytes.
  - `write_cbz(source: ComicArchive, target: Path, tag_xml: bytes) -> None`
  - `seven_zip_in_program_files(environ) -> str | None`

- [ ] **Step 1: Write the test helpers** at the top of `skill/tests/test_comic_archive.py`

```python
import io, os, struct, zipfile, zlib
from pathlib import Path

import pytest
import rarfile
from PIL import Image

import comic_archive
from comic_archive import NotUsable, entry_hashes, natural_key, open_archive, write_cbz

FIXTURES = Path(__file__).parent / "fixtures"
STAMP = (2020, 2, 3, 4, 5, 6)


def picture(color=(200, 30, 30), size=(8, 12), kind="PNG"):
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, kind)
    return buffer.getvalue()


def cbz(path, entries, comment=b""):
    """A zip of (name, bytes) entries, each dated STAMP. A name ending in / is a folder."""
    with zipfile.ZipFile(path, "w") as archive:
        archive.comment = comment
        for name, data in entries:
            info = zipfile.ZipInfo("x", STAMP)
            info.filename = name          # set after construction so a backslash survives on Windows
            archive.writestr(info, data)
    return path


# Deliberate hand-roll: no free tool or library writes a RAR, and the tests need RAR files that hold
# pictures. This writes the RAR 2.9 container with stored (uncompressed) entries only, which rarfile
# reads without any program. It is test code and is never used on an owner's file.
def _block(kind, flags, body, data=b""):
    head = struct.pack("<BHH", kind, flags, 7 + len(body)) + body
    return struct.pack("<H", zlib.crc32(head) & 0xFFFF) + head + data


def stored_rar(entries, *, method=0x30, file_flags=0, main_flags=0, ftime=0x5A210000):
    """RAR bytes for (name, bytes) entries. A name ending in / is a folder. ftime is 2025-01-01 00:00:00.

    method 0x33 marks an entry as compressed, file_flags 0x04 as password protected and 0x02 as
    continued in a next part, main_flags 0x0011 as a later part. The data is not really any of those."""
    out = b"Rar!\x1a\x07\x00" + _block(0x73, main_flags, b"\0" * 6)
    for name, data in entries:
        folder = name.endswith("/")
        raw = name.rstrip("/").replace("/", "\\").encode("utf-8")
        flags = 0x8000 | file_flags | (0xE0 if folder else 0) | (0 if raw.isascii() else 0x0200)
        body = struct.pack("<IIBIIBBHI", len(data), len(data), 0, zlib.crc32(data), ftime, 20,
                           0x30 if folder else method, len(raw), 0x10 if folder else 0x20) + raw
        out += _block(0x74, flags, body, data)
    return out + _block(0x7B, 0x4000, b"")


def no_tool(*args, **kwargs):
    raise rarfile.RarCannotExec("Cannot find working tool")


def rar_program():
    """Skip when this device has no working RAR program. The test devices must have one."""
    try:
        with rarfile.RarFile(FIXTURES / "rar5-quick-open.rar") as archive:
            archive.read("stest1.txt")
    except rarfile.Error as exc:
        if os.environ.get("PDF_CLEANUP_REQUIRE_RAR"):
            pytest.fail(f"this device must have a working RAR program: {exc}")
        pytest.skip(f"no working RAR program: {exc}")
```

- [ ] **Step 2: Write the failing tests**

```python
def test_natural_order_ignores_case_and_counts_numbers():
    names = ["Page10.jpg", "page2.jpg", "b/1.png", "a/12.png", "a/3.png", "PAGE1.jpg"]
    assert sorted(names, key=natural_key) == ["a/3.png", "a/12.png", "b/1.png", "PAGE1.jpg", "page2.jpg", "Page10.jpg"]


def test_zip_pages_tag_and_entries(tmp_path):
    path = cbz(tmp_path / "a.cbz", [
        ("p10.png", picture()), ("comicinfo.XML", b"<ComicInfo/>"), ("p2.webp", picture(kind="WEBP")),
        ("__MACOSX/p1.png", b"x"), (".hidden.png", b"x"), ("Thumbs.db", b"x"),
        ("sub/ComicInfo.xml", b"y"), ("\u00e91.txt", b"n")], comment=b"hello")
    with open_archive(path) as archive:
        assert (archive.container, archive.comment, archive.tag) == ("zip", b"hello", "comicinfo.XML")
        assert archive.pages == ["p2.webp", "p10.png"]
        assert archive.names[0] == "p10.png" and len(archive.names) == 8
        assert archive.read("\u00e91.txt") == b"n" and archive.size("\u00e91.txt") == 1
        assert archive.date("p10.png") == STAMP
        with archive.stream("Thumbs.db") as stream:
            assert stream.read() == b"x"


def test_the_container_comes_from_the_content_not_the_name(tmp_path, monkeypatch):
    monkeypatch.setattr(rarfile, "tool_setup", no_tool)
    zipped = cbz(tmp_path / "a.cbr", [("1.png", picture())])
    rar = tmp_path / "b.cbz"; rar.write_bytes(stored_rar([("1.png", picture())]))
    with open_archive(zipped) as a, open_archive(rar) as b:
        assert (a.container, b.container) == ("zip", "rar")


def test_a_stored_rar_is_read_without_a_rar_program(tmp_path, monkeypatch):
    monkeypatch.setattr(rarfile, "tool_setup", no_tool)
    page = picture()
    path = tmp_path / "a.cbr"
    path.write_bytes(stored_rar([("art/", b""), ("art/p1.png", page), ("ComicInfo.xml", b"<ComicInfo/>")]))
    with open_archive(path) as archive:
        assert archive.names == ["art/", "art/p1.png", "ComicInfo.xml"]
        assert archive.pages == ["art/p1.png"] and archive.tag == "ComicInfo.xml" and archive.comment == b""
        assert archive.read("art/p1.png") == page and archive.date("art/p1.png") == (2025, 1, 1, 0, 0, 0)


def test_a_missing_or_early_date_becomes_1980():
    assert comic_archive.zip_date(None) == comic_archive.zip_date((1979, 12, 31, 23, 59, 58)) == (1980, 1, 1, 0, 0, 0)
    assert comic_archive.zip_date(STAMP) == STAMP


def _zip_case(tmp_path, kind):
    path = tmp_path / "a.cbz"
    page = picture()
    if kind == "text":
        path.write_bytes(b"hello")
    elif kind == "no pages":
        cbz(path, [("notes.txt", b"n")])
    elif kind == "same name":
        with pytest.warns(UserWarning):
            cbz(path, [("p1.png", page), ("p1.png", page)])
    elif kind in ("../p1.png", "/p1.png", "a\\p1.png"):
        cbz(path, [(kind, page)])
    elif kind == "code page":
        path.write_bytes(cbz(path, [("pX1.png", page)]).read_bytes().replace(b"pX1.png", b"p\x821.png"))
    elif kind == "password":
        raw = bytearray(cbz(path, [("p1.png", page)]).read_bytes())
        raw[raw.index(b"PK\x01\x02") + 8] |= 1
        path.write_bytes(bytes(raw))
    elif kind == "two tags":
        cbz(path, [("p1.png", page), ("ComicInfo.xml", b"<ComicInfo/>"), ("comicinfo.xml", b"<ComicInfo/>")])
    return path


@pytest.mark.parametrize("kind, reason", [
    ("text", "is not a zip or RAR archive"), ("no pages", "has no pages"),
    ("same name", "two entries share the name 'p1.png'"),
    ("../p1.png", "entry name is not a safe relative path"), ("/p1.png", "entry name is not a safe relative path"),
    ("a\\p1.png", "entry name is not a safe relative path"),
    ("code page", "entry name is not ASCII and not marked UTF-8"), ("password", "is password protected"),
    ("two tags", "has more than one ComicInfo.xml at the top level")])
def test_a_zip_that_is_not_usable(tmp_path, kind, reason):
    with pytest.raises(NotUsable, match=reason.replace(".", r"\.")):
        open_archive(_zip_case(tmp_path, kind))


def test_limits_on_entries_and_on_the_tag_file(tmp_path, monkeypatch):
    path = cbz(tmp_path / "a.cbz", [("p1.png", picture()), ("p2.png", picture()), ("ComicInfo.xml", b"<ComicInfo/>")])
    monkeypatch.setattr(comic_archive, "MAX_ENTRIES", 2)
    with pytest.raises(NotUsable, match="has more than 2 entries"):
        open_archive(path)
    monkeypatch.setattr(comic_archive, "MAX_ENTRIES", 10)
    monkeypatch.setattr(comic_archive, "MAX_TAG_BYTES", 5)
    with pytest.raises(NotUsable, match="ComicInfo.xml is larger than 5 bytes"):
        open_archive(path)


@pytest.mark.parametrize("options, reason", [
    ({"file_flags": 0x04}, "is password protected"), ({"main_flags": 0x0011}, "is one part of a multi-part RAR"),
    ({"file_flags": 0x02}, "cannot be opened"),
    ({"method": 0x33}, "needs a RAR program and none was found. Install 7-Zip with RAR support or unrar.")])
def test_a_rar_that_is_not_usable(tmp_path, monkeypatch, options, reason):
    monkeypatch.setattr(rarfile, "tool_setup", no_tool)
    path = tmp_path / "a.cbr"; path.write_bytes(stored_rar([("p1.png", picture())], **options))
    with pytest.raises(NotUsable, match=reason.replace(".", r"\.")):
        open_archive(path)


def test_a_rar_program_that_cannot_read_rar(tmp_path, monkeypatch):
    def broken(*args, **kwargs):
        raise rarfile.RarFatalError("boom")
    monkeypatch.setattr(rarfile, "tool_setup", broken)
    path = tmp_path / "a.cbr"; path.write_bytes(stored_rar([("p1.png", picture())], method=0x33))
    with pytest.raises(NotUsable, match=r"the RAR program could not read it\. Install 7-Zip with RAR support or unrar\. \(.*boom"):
        open_archive(path)


def test_seven_zip_is_found_in_program_files(tmp_path):
    tool = tmp_path / "7-Zip" / "7z.exe"; tool.parent.mkdir(); tool.write_bytes(b"")
    assert comic_archive.seven_zip_in_program_files(
        {"ProgramFiles(x86)": str(tmp_path / "none"), "ProgramFiles": str(tmp_path)}) == str(tool)
    assert comic_archive.seven_zip_in_program_files({}) is None


def test_write_cbz_copies_every_entry_and_puts_the_tag_last(tmp_path):
    page = picture()
    path = cbz(tmp_path / "a.cbz", [("b/", b""), ("b/p1.png", page), ("ComicInfo.xml", b"<old/>"),
                                    ("Thumbs.db", b"t" * 50), ("sub/ComicInfo.xml", b"kept")], comment=b"note")
    with open_archive(path) as source:
        write_cbz(source, tmp_path / "out.cbz", b"<ComicInfo/>")
        before = entry_hashes(source)
    assert [name for name, _ in before] == ["b/", "b/p1.png", "Thumbs.db", "sub/ComicInfo.xml"]
    with zipfile.ZipFile(tmp_path / "out.cbz") as output:
        assert output.testzip() is None and output.comment == b"note"
        assert output.namelist() == ["b/", "b/p1.png", "Thumbs.db", "sub/ComicInfo.xml", "ComicInfo.xml"]
        assert output.read("ComicInfo.xml") == b"<ComicInfo/>" and output.read("b/p1.png") == page
        assert output.getinfo("b/p1.png").compress_type == zipfile.ZIP_STORED
        assert output.getinfo("Thumbs.db").compress_type == zipfile.ZIP_DEFLATED
        assert output.getinfo("b/p1.png").date_time == STAMP
    with open_archive(tmp_path / "out.cbz") as output:
        assert entry_hashes(output) == before and output.tag == "ComicInfo.xml"


def test_a_stored_rar_becomes_a_zip_with_the_same_entries(tmp_path, monkeypatch):
    monkeypatch.setattr(rarfile, "tool_setup", no_tool)
    path = tmp_path / "a.cbr"
    path.write_bytes(stored_rar([("art/", b""), ("art/p1.png", picture()), ("art/p2.png", picture((1, 2, 3)))]))
    with open_archive(path) as source:
        write_cbz(source, tmp_path / "out.cbz", b"<ComicInfo/>")
        with open_archive(tmp_path / "out.cbz") as output:
            assert output.container == "zip" and entry_hashes(output) == entry_hashes(source)
            assert output.date("art/p1.png") == (2025, 1, 1, 0, 0, 0)


@pytest.mark.parametrize("name", ["rar5-quick-open.rar", "rar3-solid.rar"])
def test_a_compressed_rar_converts_with_the_rar_program(name, tmp_path, monkeypatch):
    rar_program()
    # The fixtures hold text files, so text files count as pages here.
    monkeypatch.setattr(comic_archive, "PICTURE_EXTENSIONS", (".txt",))
    with open_archive(FIXTURES / name) as source:
        assert source.container == "rar" and len(source.read("stest1.txt")) == 2048
        write_cbz(source, tmp_path / "out.cbz", b"<ComicInfo/>")
        with open_archive(tmp_path / "out.cbz") as output:
            assert entry_hashes(output) == entry_hashes(source)
```

- [ ] **Step 3: Run them and see them fail**

Run: `python -B -m pytest -q skill/tests/test_comic_archive.py`
Expected: collection error, `No module named 'comic_archive'`.

- [ ] **Step 4: Implement `skill/scripts/comic_archive.py`**

Decisions the signatures and tests do not settle:

- **Container:** `rarfile.is_rarfile(path)` first, then `zipfile.is_zipfile(path)`. Neither: `NotUsable("is not a zip or RAR archive")`.
- **Opening:** a zip with `zipfile.ZipFile(path)`, a RAR with `rarfile.RarFile(path, errors="strict")`. `rarfile.NeedFirstVolume`, or more than one name in `volumelist()`, is `"is one part of a multi-part RAR"`. Any other `rarfile.Error`, `zipfile.BadZipFile` or `OSError` while opening is `f"cannot be opened: {exc}"`.
- **Checks, in this order,** each raising `NotUsable` with the text given:
  1. Password: any zip entry with `flag_bits & 1`, or `needs_password()` on a RAR. `"is password protected"`
  2. More than `MAX_ENTRIES` entries. `f"has more than {MAX_ENTRIES} entries"`
  3. A name that is empty, starts with `/`, holds a NUL, has a `..` part, has a drive (`PureWindowsPath(name).anchor`), or holds a backslash (in a zip, looked for in `orig_filename`; in a RAR, in the name as read). `f"entry name is not a safe relative path: {name!r}"`
  4. A name whose encoding is not certain: in a zip, a name that is not ASCII in an entry without the UTF-8 flag (`flag_bits & 0x800`); in a RAR3, a raw name that is not ASCII in an entry without the Unicode flag (`0x0200`); in a RAR5, a name that could not be decoded as UTF-8 (it holds U+FFFD). `f"entry name is not ASCII and not marked UTF-8: {name!r}"`
  5. Two entries with exactly the same name. `f"two entries share the name {name!r}"`
  6. In a RAR, an entry for which `is_symlink()` is true. `f"holds a symbolic link: {name!r}"`
  7. More than one top-level entry whose name, compared with `casefold()`, is `comicinfo.xml`. `"has more than one ComicInfo.xml at the top level"`
  8. A tag file larger than `MAX_TAG_BYTES`. `f"ComicInfo.xml is larger than {MAX_TAG_BYTES} bytes"`
  9. In a RAR, read the smallest file entry whose `compress_type` is not `rarfile.RAR_M0`, if there is one. `rarfile.RarCannotExec` is `"needs a RAR program and none was found. Install 7-Zip with RAR support or unrar."` Any other `rarfile.Error` is `f"the RAR program could not read it. Install 7-Zip with RAR support or unrar. ({exc})"`. This read is the only proof that the program works.
  10. No pages. `"has no pages"`
  Read the limit constants at call time, as module attributes, so a test can change them.
- **A page** is a file entry whose name, lower-cased, ends in one of `PICTURE_EXTENSIONS` (read at call time), whose last path part does not start with a dot, and none of whose path parts is `__MACOSX`.
- **Reading order:** `sorted(pages, key=natural_key)`. `natural_key(name)` splits the case-folded name on `/`, turns each part into `re.split(r"(\d+)", part)` with every odd index made an `int`, and ends with the name itself as the tie-break.
- **7-Zip on Windows:** before the first RAR read in the process, when `os.name == "nt"` and `shutil.which(rarfile.SEVENZIP_TOOL)` finds nothing, call `seven_zip_in_program_files(os.environ)` and assign a hit to `rarfile.SEVENZIP_TOOL`. The function returns the first existing `<folder>/7-Zip/7z.exe` for the keys `ProgramFiles` then `ProgramFiles(x86)`, or `None`.
- **`zip_date(value)`:** the six-number tuple itself, or `(1980, 1, 1, 0, 0, 0)` when it is `None` or its year is before 1980. `date(name)` returns `zip_date` of the entry's `date_time`.
- **`write_cbz`:** `zipfile.ZipFile(target, "w")`. The comment is `source.comment`. For every name in `source.names` except `source.tag`, in order: a new `zipfile.ZipInfo`, its `filename` set to the name, `date_time` set to `source.date(name)`, `file_size` set to `source.size(name)` before opening so that large entries get zip64. A page-extension entry is `ZIP_STORED`, any other file is `ZIP_DEFLATED`, a folder is written empty. Copy the bytes with `shutil.copyfileobj` from `source.stream(name)`. Last, `tag_xml` under the name `TAG_NAME`, deflated, dated 1980-01-01.
- `entry_hashes` hashes each stream in blocks. It never holds a whole entry in memory.

- [ ] **Step 5: Run the tests and the release inventory**

Add `scripts/comic_archive.py` and `tests/test_comic_archive.py` to `REQUIRED_FILES`.
Run: `python -B -m pytest -q skill/tests/test_comic_archive.py tools/test_release.py -k "comic_archive or release_inventory"`
Expected: all pass. On a device with no RAR program the two compressed tests skip with the reason shown.

- [ ] **Step 6: Commit**

```bash
git add skill/scripts/comic_archive.py skill/tests/test_comic_archive.py tools/package_skill.py
git commit -m "Open comic archives, judge them usable and write the output zip"
```

---

### Task 3: The ComicInfo module

**Files:**
- Create: `skill/scripts/comic_info.py`, `skill/tests/test_comic_info.py`
- Modify: `tools/package_skill.py` (two `REQUIRED_FILES` entries)

**Interfaces:**
- Consumes: `title_check.comic_parts`, `metadata.split_creators`, `epub_package.parse_xml`, the schema fixture from Task 1.
- Produces:
  - `FIELDS = ("Series", "Number", "Volume", "Year", "Writer", "Publisher")`
  - `SCHEMA_ORDER`: the 40 element names of the ComicInfo 2.0 schema, in its order.
  - `read_tag(data: bytes | None) -> tuple[dict[str, str], str]`: the fields and an error text. `None` gives `({}, "")`. A tag file that cannot be used gives `({}, reason)`.
  - `planned_tags(row: dict) -> dict[str, str]`: the fields this tool will write for the row, in `FIELDS` order, without empty ones.
  - `write_tag(data: bytes | None, tags: dict[str, str]) -> bytes`
  - `kept_part(data: bytes | None, tags) -> list[bytes]`: every child element except the first one of each name in `tags` (the one `write_tag` sets), in order, each as canonical XML without its tail. A later copy of a planned name is kept and compared. `[]` for `None` or an unusable tag file.

- [ ] **Step 1: Write the failing tests** in `skill/tests/test_comic_info.py`

```python
from pathlib import Path

from lxml import etree

from comic_info import FIELDS, SCHEMA_ORDER, kept_part, planned_tags, read_tag, write_tag

XSD = Path(__file__).parent / "fixtures" / "ComicInfo-2.0.xsd"
OLD = b"""<?xml version="1.0"?>
<ComicInfo xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <Title>Chapter One</Title>
  <Number>1</Number>
  <Summary>Kept.</Summary>
  <Vendor app="x">kept unknown</Vendor>
  <Publisher>Old</Publisher>
  <Pages><Page Image="0" Type="FrontCover"/></Pages>
</ComicInfo>"""


def names(data):
    return [child.tag for child in etree.fromstring(data)]


def test_schema_order_matches_the_official_schema():
    xs = "{http://www.w3.org/2001/XMLSchema}"
    sequence = etree.parse(str(XSD)).getroot().find(f"{xs}complexType[@name='ComicInfo']/{xs}sequence")
    assert list(SCHEMA_ORDER) == [element.get("name") for element in sequence]
    assert set(FIELDS) <= set(SCHEMA_ORDER)


def test_planned_tags_for_each_name_form():
    issue = {"title": "Saga - Issue 012 (2016)", "authors": ["Brian K. Vaughan", "Fiona Staples"], "publisher": "Image"}
    assert list(planned_tags(issue).items()) == [("Series", "Saga"), ("Number", "12"), ("Year", "2016"),
                                                ("Writer", "Brian K. Vaughan, Fiona Staples"), ("Publisher", "Image")]
    assert planned_tags({"title": "Saga - Volume 03 (2016)", "author": "A; B"}) == {
        "Series": "Saga", "Volume": "3", "Year": "2016", "Writer": "A, B"}
    assert planned_tags({"title": "One Shot", "author": "", "publisher": ""}) == {"Series": "One Shot"}


def test_a_new_tag_file_holds_only_the_planned_fields_and_validates():
    tags = planned_tags({"title": "Saga - Issue 012 (2016)", "author": "A", "publisher": "Image"})
    for start in (None, b"<ComicInfo><Series>broken</ComicInfo>"):
        data = write_tag(start, tags)
        assert names(data) == ["Series", "Number", "Year", "Writer", "Publisher"]
        assert etree.XMLSchema(etree.parse(str(XSD))).validate(etree.fromstring(data))
        assert read_tag(data) == (tags, "")


def test_an_existing_tag_file_keeps_everything_else_where_it_is():
    data = write_tag(OLD, {"Series": "Saga", "Volume": "3", "Year": "2016", "Publisher": "Image"})
    assert names(data) == ["Title", "Series", "Number", "Volume", "Summary", "Year", "Vendor", "Publisher", "Pages"]
    fields, error = read_tag(data)
    assert error == "" and fields["Publisher"] == "Image" and fields["Number"] == "1" and fields["Title"] == "Chapter One"
    assert kept_part(data, ("Series", "Volume", "Year", "Publisher")) == kept_part(OLD, ("Series", "Volume", "Year", "Publisher"))
    assert len(kept_part(OLD, ("Publisher",))) == 5 and b'app="x"' in kept_part(OLD, ())[3]


def test_reading_a_tag_file():
    assert read_tag(None) == ({}, "")
    fields, error = read_tag(OLD)
    assert error == "" and fields == {"Title": "Chapter One", "Number": "1", "Summary": "Kept.",
                                     "Vendor": "kept unknown", "Publisher": "Old"}
    for bad in (b"", b"<ComicInfo><Series>x</ComicInfo>", b"<Other/>",
                b"<!DOCTYPE a [<!ENTITY x 'y'>]><ComicInfo>&x;</ComicInfo>"):
        fields, error = read_tag(bad)
        assert fields == {} and error
    assert kept_part(b"<Other/>", ()) == []
```

- [ ] **Step 2: Run them and see them fail**

Run: `python -B -m pytest -q skill/tests/test_comic_info.py`
Expected: collection error, `No module named 'comic_info'`.

- [ ] **Step 3: Implement `skill/scripts/comic_info.py`**

- Parse only with `epub_package.parse_xml`, so entities are not resolved and a document type is refused. A tag file is unusable when it does not parse or its root element is not `ComicInfo`. The error text is `"not valid XML"` in the first case and `"root element is not ComicInfo"` in the second.
- `read_tag` fields: each direct child element that has no child elements, as `{tag: stripped text}`. When a name appears twice the first one counts.
- `planned_tags`: with `parts = comic_parts(row.get("title", ""))`: `Series` is `parts["series"]`; `Number` is the number as text when `parts["kind"] == "issue"`; `Volume` is the number as text when it is `"volume"`; `Year` is the year as text. `Writer` is the names joined with `", "`, where the names are `row["authors"]` when the row has that key, else `split_creators(row.get("author", ""))`. `Publisher` is `row.get("publisher")`. A field with no value is left out.
- `write_tag` on a usable tag file: for each tag, the first existing child with that name gets the new text. A missing one is created and placed right after the last existing child whose name comes before it in `SCHEMA_ORDER`, and it takes that child's tail so the layout stays even. With no such child it becomes the first child, with the root's text as its tail. Children that `SCHEMA_ORDER` does not know never move and are never used as an anchor.
- `write_tag` on `None` or an unusable tag file: a new `ComicInfo` root with the namespace prefixes `xsi` (`http://www.w3.org/2001/XMLSchema-instance`) and `xsd` (`http://www.w3.org/2001/XMLSchema`), the tags in `SCHEMA_ORDER` order, indented with `etree.indent`.
- Both return `etree.tostring(tree, xml_declaration=True, encoding="utf-8")`.
- `kept_part`: `etree.tostring(child, method="c14n", with_tail=False)` for each child element except the first one of each name in `tags`.

- [ ] **Step 4: Run the tests and the release inventory**

Add `scripts/comic_info.py` and `tests/test_comic_info.py` to `REQUIRED_FILES`.
Run: `python -B -m pytest -q skill/tests/test_comic_info.py tools/test_release.py -k "comic_info or release_inventory"`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add skill/scripts/comic_info.py skill/tests/test_comic_info.py tools/package_skill.py
git commit -m "Read, plan and write ComicInfo tags"
```

---

### Task 4: Inventory and the first draft

**Files:**
- Modify: `skill/scripts/inventory.py`, `skill/scripts/build_manifest.py`
- Test: `skill/tests/test_inventory.py`, `skill/tests/test_build_manifest.py`, `skill/tests/test_dedupe.py`

**Interfaces:**
- Consumes: `open_archive`, `NotUsable` (Task 2); `read_tag` (Task 3); `COMIC_FORMATS` (Task 1).
- Produces: a usable comic archive's inventory entry gains `pages` (a count), `container`, `comic_info` (a dict) and `comic_info_error` (text). A not usable one has `metadata_error` set to the `NotUsable` text and none of those keys except `pages: None`.

- [ ] **Step 1: Write the failing tests**

In `skill/tests/test_inventory.py`, importing `cbz`, `picture`, `stored_rar` and `no_tool` from `test_comic_archive`:

```python
def test_comic_archives_are_inventoried(tmp_path, monkeypatch):
    monkeypatch.setattr(rarfile, "tool_setup", no_tool)
    cbz(tmp_path / "a.cbz", [("p1.png", picture()), ("p2.png", picture()),
                             ("ComicInfo.xml", b"<ComicInfo><Series>Saga</Series></ComicInfo>")])
    (tmp_path / "b.cbr").write_bytes(stored_rar([("p1.png", picture()), ("ComicInfo.xml", b"<broken")]))
    (tmp_path / "c.cbr").write_bytes(stored_rar([("p1.png", picture())], method=0x33))
    a, b, c = inventory_dir(tmp_path)
    assert (a["pages"], a["container"], a["comic_info"], a["comic_info_error"], a["error"]) == (
        2, "zip", {"Series": "Saga"}, "", "")
    assert len(a["sha256"]) == 64 and a["ext"] == ".cbz"
    assert (b["pages"], b["container"], b["comic_info"], b["comic_info_error"]) == (1, "rar", {}, "not valid XML")
    assert c["metadata_error"].startswith("needs a RAR program and none was found") and c["pages"] is None
    assert c["read_error"] == "" and len(c["sha256"]) == 64
```

In `skill/tests/test_build_manifest.py`:

```python
def comic_item(path, **more):
    return {"path": path, "ext": path[-4:].lower(), "sha256": "a" * 64, "pages": 3, "container": "zip",
            "comic_info": {}, "comic_info_error": "", "meta": {}, "epub_meta": {}, "first_text": "",
            "error": "", "read_error": "", "metadata_error": "", **more}

def test_first_draft_of_a_comic_archive():
    row, = build_entries([comic_item("in/Saga 012 (2016).cbr", comic_info={"Series": "Saga"})])
    assert (row["type"], row["action"], row["title"], row["dst"]) == (
        "comic", "clean", "Saga 012 (2016)", "Comics/Saga 012 (2016).cbz")
    assert row["reason"] == "Comic archive. Confirm the series, number and year from the cover."
    assert {"source": "comic_info", "fields": {"Series": "Saga"}} in row["evidence"]
    assert (row["author"], row["subject"], row["keywords"], row["date"], row["isbn"], row["issn"]) == ("", "", "", "", "", [])

def test_a_not_usable_comic_archive_goes_to_review():
    row, = build_entries([comic_item("a.cbr", pages=None, metadata_error="has no pages", error="has no pages")])
    assert (row["action"], row["dst"], row["reason"]) == (
        "review", "_REVIEW/a.cbr", "Comic archive is not usable: has no pages")

def test_two_archives_with_one_name_collide_into_review():
    rows = build_entries([comic_item("a.cbr"), comic_item("a.cbz")])
    assert [row["action"] for row in rows] == ["review", "review"]
    assert sorted(row["dst"] for row in rows) == ["_REVIEW/a.cbr", "_REVIEW/a.cbz"]
```

In `skill/tests/test_dedupe.py`:

```python
def test_identical_comic_archives_are_exact_duplicates():
    item = {"ext": ".cbz", "sha256": "b" * 64, "md5": "c" * 32, "pages": 3, "size": 10, "meta": {}, "epub_meta": {}}
    result = find_duplicates([dict(item, path="a.cbz"), dict(item, path="copy/a.cbz")])
    assert result["exact_duplicates"] == [["a.cbz", "copy/a.cbz"]]
```

- [ ] **Step 2: Run them and see them fail**

Run: `python -B -m pytest -q skill/tests/test_inventory.py skill/tests/test_build_manifest.py skill/tests/test_dedupe.py`
Expected: the new inventory and first draft tests fail. The dedupe test may already pass: it pins behavior that must not change.

- [ ] **Step 3: Implement**

- `inventory.inventory_dir`: a third branch beside PDF and EPUB, for `entry["ext"] in COMIC_FORMATS`. Open the archive, read the tag file bytes when `archive.tag` is set, and update the entry with `pages=len(archive.pages)`, `container`, `comic_info` and `comic_info_error` from `read_tag`. A `NotUsable` is caught by the existing `except Exception` and becomes `metadata_error`.
- `build_manifest.build_entries`, for `ext in COMIC_FORMATS`, after the `read_error` check and the review destination are set and before any book or magazine logic:
  - With an error: the reason is `f"Comic archive is not usable: {error}"`, and the row stays `review`.
  - Without: `type="comic"`, `action="clean"`, `title=stem`, `dst=f"Comics/{_portable_component(stem)}.cbz"`, the reason `"Comic archive. Confirm the series, number and year from the cover."`, and, when `comic_info` is not empty, the evidence entry `{"source": "comic_info", "fields": comic_info}`.
  - Either way, `continue`: no identifier scan, no embedded metadata, no book or magazine rules.

- [ ] **Step 4: Run the tests**

Run: `python -B -m pytest -q skill/tests/test_inventory.py skill/tests/test_build_manifest.py skill/tests/test_dedupe.py`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add skill/scripts/inventory.py skill/scripts/build_manifest.py skill/tests/test_inventory.py skill/tests/test_build_manifest.py skill/tests/test_dedupe.py
git commit -m "Inventory comic archives and draft their rows"
```

---

### Task 5: Row rules for a comic archive

**Files:**
- Modify: `skill/scripts/preflight.py`, `skill/scripts/proposal.py`
- Test: `skill/tests/test_run_state.py`

**Interfaces:**
- Consumes: `COMIC_FORMATS`.
- Produces: `validate_batch` accepts a `clean` comic archive row only with a `.cbz` destination. `prepare_row` enforces the rules of a cleaned comic archive row.

- [ ] **Step 1: Write the failing tests** in `skill/tests/test_run_state.py`, importing `validate_batch` from `preflight` and `prepare_row` from `proposal`

```python
def comic_row(**more):
    return {"src": "a.cbr", "dst": "Comics/Saga - Issue 012 (2016).cbz", "action": "clean", "type": "comic",
            "title": "Saga - Issue 012 (2016)", **more}

def test_a_cleaned_comic_archive_is_written_as_cbz(tmp_path):
    source = tmp_path / "in"; source.mkdir(); (source / "a.cbr").write_bytes(b"x")
    out = tmp_path / "out"
    assert validate_batch([comic_row()], source, out)[0]["dst"] == "Comics/Saga - Issue 012 (2016).cbz"
    with pytest.raises(ValueError, match="a cleaned comic archive is written as .cbz"):
        validate_batch([comic_row(dst="Comics/Saga.cbr")], source, out)
    with pytest.raises(ValueError, match="source and destination extensions differ"):
        validate_batch([comic_row(action="copy_only", dst="Comics/Saga.cbz")], source, out)
    assert validate_batch([comic_row(action="copy_only", dst="Comics/Saga.cbr")], source, out)

def test_rules_of_a_cleaned_comic_archive_row():
    item = {"metadata_error": ""}
    row = comic_row(authors=["Brian K. Vaughan", "Fiona Staples"])
    prepare_row(row, item)
    assert row["author"] == "Brian K. Vaughan; Fiona Staples"
    for change, message in (({"type": "book"}, "a cleaned comic archive must have type comic"),
                            ({"subject": "x"}, "subject cannot be written to a comic archive. Leave it empty."),
                            ({"keywords": "x"}, "keywords cannot be written to a comic archive. Leave it empty."),
                            ({"date": "2016"}, "date cannot be written to a comic archive. Leave it empty."),
                            ({"isbn": "9780306406157", "isbn_reason": "r"}, "isbn cannot be written to a comic archive. Leave it empty."),
                            ({"issn": ["0317-8471"]}, "issn cannot be written to a comic archive. Leave it empty.")):
        with pytest.raises(ValueError, match=message.replace(".", r"\.")):
            prepare_row(comic_row(**change), item)
    with pytest.raises(ValueError, match="this comic archive is not usable and cannot be cleaned"):
        prepare_row(comic_row(), {"metadata_error": "has no pages"})
    prepare_row(comic_row(action="review", type="unknown", subject="x"), {"metadata_error": "has no pages"})
```

- [ ] **Step 2: Run them and see them fail**

Run: `python -B -m pytest -q skill/tests/test_run_state.py`
Expected: the two new tests fail.

- [ ] **Step 3: Implement**

- `preflight.validate_batch`: where the extensions are compared, a row with `action == "clean"` and a source in `COMIC_FORMATS` must have a destination ending in `.cbz`, else `"a cleaned comic archive is written as .cbz"`. Every other row keeps the rule and the message it has.
- `proposal.prepare_row`: `authors` is also allowed when the source is in `COMIC_FORMATS`. Change the refusal text to `"authors is for EPUB, PDF and comic archives only"` and update any test that pins the old text. For a `clean` row with a source in `COMIC_FORMATS`, before the ISBN decision check, in this order: the type rule, the not usable rule (`item.get("metadata_error")`), then `subject`, `keywords`, `date`, `isbn`, `issn`, each refused when not empty. The texts are in the test.

- [ ] **Step 4: Run the tests**

Run: `python -B -m pytest -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add skill/scripts/preflight.py skill/scripts/proposal.py skill/tests
git commit -m "Refuse a cleaned comic archive row that cannot be written as approved"
```

---

### Task 6: Page pictures and the proof

**Files:**
- Modify: `skill/scripts/render_pages.py`, `skill/scripts/title_check.py`, `skill/scripts/preview.py`
- Test: `skill/tests/test_render_pages.py`, `skill/tests/test_title_check.py`
- Create: `skill/tests/test_comic_run.py` (add it to `REQUIRED_FILES`)

**Interfaces:**
- Consumes: `open_archive` (Task 2), `COMIC_FORMATS`, `common.edge_positions`.
- Produces:
  - `render_pages.MAX_PAGE_BYTES = 200_000_000`
  - `render_pages.render_pages(...)` accepts a comic archive as `src`. Same record file, same picture name (`<source name without extension> - page 001.png`), same merge and regeneration behavior as for a PDF.
  - A comic render record has `settings == {"image": "page", "max_pixels": <int>, "colorspace": "RGB", "alpha": False, "pillow": "<version>"}`.
  - `render_inventory` renders page 1 and the last 3 pages of every usable comic archive.
  - `title_check.is_checked(row)` is true for a `clean` or `copy_only` row whose source ends in `.pdf`, `.epub`, `.cbz` or `.cbr`.
  - `test_comic_run.ComicRun`: the test helper described in Step 1, used by Tasks 7 to 9.

- [ ] **Step 1: Write the test helper** in `skill/tests/test_comic_run.py`

`ComicRun(root, name, mode="archive", file="Saga 012.cbz", entries=None, data=None)` mirrors `Run` in `test_review_regressions.py`: it makes `Input`, `Output`, `Done` and `Run` folders under `root / name`, writes the source (with `cbz(path, entries)`, or `data` as raw bytes for a RAR), then calls the inventory, the batch render and the first draft through `call`. The batch render is called with `expect=None`, because it reports a failure for an archive that is not usable. It keeps `src`, `done`, `run`, `man`, `inv`, `rep`, `audit`, `orig` and `row` as `Run` does, and has the same `approve`, `publish` and `archive` methods. The default entries are five pages `p1.png` to `p5.png`, each a different color.

`READING = "SAGA\n#12\nImage Comics 2016\nBrian K. Vaughan"` and `ComicRun.propose(**changes)` rewrites the one manifest row with `title="Saga - Issue 012 (2016)"`, `dst="Comics/Saga - Issue 012 (2016).cbz"`, `evidence=[{"source": "rendered_page", "page": 1, "text": READING}]`, then `changes`.

- [ ] **Step 2: Write the failing tests**

In `skill/tests/test_render_pages.py`, importing `cbz`, `picture`, `stored_rar` and `no_tool` from `test_comic_archive`:

```python
def png_size(path):
    with Image.open(path) as image:
        return image.size, image.mode

def test_a_comic_page_picture_is_the_page_itself(tmp_path):
    src = cbz(tmp_path / "Saga.cbz", [("p2.webp", picture((1, 2, 3), (30, 40), "WEBP")), ("p1.jpg", picture(kind="JPEG"))])
    first, second = render_pages.render_pages(src, [1, 2], tmp_path / "pages", source_path="in/Saga.cbz")
    assert (first.name, second.name) == ("Saga - page 001.png", "Saga - page 002.png")
    assert png_size(first) == ((8, 12), "RGB") and png_size(second) == ((30, 40), "RGB")
    record = load_json(render_pages.render_record_path(tmp_path / "pages", "in/Saga.cbz"))
    assert record["settings"] == {"image": "page", "max_pixels": render_pages.MAX_PIXELS, "colorspace": "RGB",
                                  "alpha": False, "pillow": PIL.__version__}
    assert [page["page"] for page in record["pages"]] == [1, 2]

def test_a_comic_page_defaults_to_the_cover_and_a_later_request_merges(tmp_path):
    src = cbz(tmp_path / "a.cbz", [(f"p{n}.png", picture((n, n, n))) for n in range(1, 6)])
    render_pages.render_pages(src, None, tmp_path / "pages", source_path="a.cbz")
    render_pages.render_pages(src, "4-5", tmp_path / "pages", source_path="a.cbz")
    record = load_json(render_pages.render_record_path(tmp_path / "pages", "a.cbz"))
    assert [page["page"] for page in record["pages"]] == [1, 4, 5]

def test_a_large_comic_page_is_scaled_down_and_keeps_its_shape(tmp_path, monkeypatch):
    monkeypatch.setattr(render_pages, "MAX_PIXELS", 5000)
    src = cbz(tmp_path / "a.cbz", [("p1.png", picture(size=(200, 100)))])
    path, = render_pages.render_pages(src, [1], tmp_path / "pages", source_path="a.cbz")
    (width, height), _ = png_size(path)
    assert width * height <= 5000 and width == 2 * height

def test_comic_page_failures_name_the_page(tmp_path, monkeypatch):
    src = cbz(tmp_path / "a.cbz", [("p1.png", b"not a picture"), ("p2.png", picture())])
    with pytest.raises(ValueError, match="page 1 cannot be decoded"):
        render_pages.render_pages(src, [1], tmp_path / "pages", source_path="a.cbz")
    with pytest.raises(ValueError, match="page numbers must be between 1 and 2"):
        render_pages.render_pages(src, [3], tmp_path / "pages", source_path="a.cbz")
    with pytest.raises(ValueError, match="--auto is for PDFs"):
        render_pages.render_pages(src, None, tmp_path / "pages", auto=True, source_path="a.cbz")
    monkeypatch.setattr(render_pages, "MAX_PAGE_BYTES", 10)
    with pytest.raises(ValueError, match="page 2 is larger than 10 bytes"):
        render_pages.render_pages(src, [2], tmp_path / "pages", source_path="a.cbz")

def test_batch_renders_the_cover_and_the_last_three_pages_of_a_comic(tmp_path, monkeypatch):
    monkeypatch.setattr(rarfile, "tool_setup", no_tool)
    source = tmp_path / "in"; source.mkdir()
    cbz(source / "a.cbz", [(f"p{n}.png", picture((n, n, n))) for n in range(1, 9)])
    (source / "b.cbr").write_bytes(stored_rar([("p1.png", picture()), ("p2.png", picture())]))
    (source / "c.cbr").write_bytes(stored_rar([("p1.png", picture())], method=0x33))
    written, failures = render_pages.render_inventory(inventory_dir(source), source, tmp_path / "pages")
    assert [path.name for path in written] == ["a - page 001.png", "a - page 006.png", "a - page 007.png",
                                               "a - page 008.png", "b - page 001.png", "b - page 002.png"]
    assert failures == ["FAIL c.cbr: inventory could not read this comic archive"]

def test_descriptors_keep_pdf_and_comic_settings_apart(tmp_path):
    src = cbz(tmp_path / "a.cbz", [("p1.png", picture())])
    render_pages.render_pages(src, [1], tmp_path / "pages", source_path="a.cbz")
    record = load_json(render_pages.render_record_path(tmp_path / "pages", "a.cbz"))
    record = {key: record[key] for key in ("src", "source_sha256", "settings", "pages")}
    rows = [{"src": "a.cbz", "source_sha256": record["source_sha256"]}]
    inventory = [{"path": "a.cbz", "pages": 1}]
    render_pages.validate_descriptors([record], rows, inventory)
    pdf_settings = {"dpi": 150, "colorspace": "RGB", "alpha": False, "annotations": True, "pymupdf": "1.28.2"}
    with pytest.raises(ValueError, match="invalid render settings"):
        render_pages.validate_descriptors([dict(record, settings=pdf_settings)], rows, inventory)
```

In `skill/tests/test_comic_run.py`:

```python
def test_a_cleaned_comic_needs_a_page_picture_and_a_reading(tmp_path):
    run = ComicRun(tmp_path, "r")
    assert sorted(path.name for path in (run.run / "pages").rglob("*.png")) == [
        "Saga 012 - page 001.png", "Saga 012 - page 003.png", "Saga 012 - page 004.png", "Saga 012 - page 005.png"]
    run.propose(evidence=[])
    record, _ = previewed(run, expect=1)
    assert any(c.startswith("Title not proven: Saga 012.cbz: series, number, year") for c in record["conflicts"])
    run.propose()
    record, _ = previewed(run)
    check, = record["payload"]["title_checks"]
    assert check["kind"] == "comic" and {field["status"] for field in check["fields"]} == {"ai_reading", "matches"}

def test_a_comic_with_no_rendered_page_cannot_be_approved(tmp_path):
    run = ComicRun(tmp_path, "r")
    shutil.rmtree(run.run / "pages")
    run.propose(evidence=[], title_reason="Read from the cover by the owner")
    record, _ = previewed(run, expect=1)
    assert "No page picture: Saga 012.cbz. Render a page before approval." in record["conflicts"]
```

`previewed` is imported from `test_title_check`.

- [ ] **Step 3: Run them and see them fail**

Run: `python -B -m pytest -q skill/tests/test_render_pages.py skill/tests/test_comic_run.py`
Expected: the new tests fail.

- [ ] **Step 4: Implement**

- `render_pages.render_pages`: when `src` ends in a comic extension, take the comic path. `auto=True` raises `ValueError("--auto is for PDFs")`. No pages requested means page 1. `dpi` is not used. Page `n` is `archive.pages[n - 1]`. The record, the lock, the cache key, the reuse of an intact earlier picture, the regeneration of a damaged one and the source-changed check work as for a PDF. Share that code: do not copy it. The changed-source text for a comic is `"comic archive changed during rendering"`.
- One page: refuse an entry larger than `MAX_PAGE_BYTES` with `f"page {n} is larger than {MAX_PAGE_BYTES} bytes"`. Open the bytes with `PIL.Image.open`, read the size, convert to `RGB`, and when width times height is above `MAX_PIXELS` resize both sides by `sqrt(MAX_PIXELS / (width * height))`, rounded down, never below 1. Save as PNG through the same temporary file and replace as `_save_preview`. Any exception from Pillow becomes `ValueError(f"page {n} cannot be decoded: {exc}")`. Read `MAX_PIXELS` and `MAX_PAGE_BYTES` at call time.
- Settings: `_comic_settings(max_pixels, version)` returns the dict above, with `PIL.__version__`.
- `validate_descriptors`: a source may end in `.pdf` or a comic extension. A comic record's settings must equal `_comic_settings(settings["max_pixels"], settings["pillow"])` with an integer `max_pixels` of at least 1 and a nonblank `pillow` text. A PDF record's settings are checked as today. Anything else is `invalid render settings`.
- `render_inventory`: a comic item with a `read_error` is skipped. One with a `metadata_error` or no pages adds `f"FAIL {rel}: inventory could not read this comic archive"`. Otherwise it renders `edge_positions(item["pages"], 1, 3)`. The fingerprint check is the one PDFs get.
- The command line: the positional help says it takes a PDF or a comic archive, and the batch summary says `files failed` in place of `PDFs failed`. Update any test that pins the old words.
- `title_check.is_checked`: add the two comic extensions. Update its docstring and `check_row`'s.
- `preview.visual_evidence`: a row is considered when its source ends in `.pdf` or a comic extension.
- `preview.title_check`: for a comic archive the book text is `[]`. The source is not opened.
- `preview.preview`: the `No page picture` rule covers comic archive rows as it covers PDF rows.

- [ ] **Step 5: Run the tests**

Add `tests/test_comic_run.py` to `REQUIRED_FILES`.
Run: `python -B -m pytest -q`
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add skill/scripts/render_pages.py skill/scripts/title_check.py skill/scripts/preview.py skill/tests tools/package_skill.py
git commit -m "Render comic pages and prove comic names from their readings"
```

---

### Task 7: The preview shows and binds the comic data

**Files:**
- Modify: `skill/scripts/comic_info.py`, `skill/scripts/preview.py`, `skill/scripts/run_state.py`
- Test: `skill/tests/test_comic_info.py`, `skill/tests/test_comic_run.py`

**Interfaces:**
- Consumes: `planned_tags` (Task 3), `ComicRun` (Task 6).
- Produces:
  - `comic_info.CONVERTED = "Converted from RAR to zip. Pages are copied unchanged."`
  - `comic_info.MISNAMED = "Named .cbr but is a zip. The copy is named .cbz."`
  - `comic_info.TAG_REPLACED = "ComicInfo.xml is not valid XML and is replaced by a new one."`
  - `comic_info.comic_archives(entries: list[dict], items: dict[str, dict]) -> list[dict]`: one dict per comic archive row whose inventory item has a `container`, in the order of `entries`: `{"src", "pages", "container", "tags", "notes"}`. `tags` is `planned_tags(row)` and `notes` is the list of lines that apply, for a `clean` row. Both are empty for any other action.
  - `payload["comic_archives"]`: present only when that list is not empty.

- [ ] **Step 1: Write the failing tests**

In `skill/tests/test_comic_info.py`:

```python
def test_the_preview_entry_of_each_kind_of_comic_row():
    rows = [{"src": "a.cbr", "action": "clean", "title": "Saga - Issue 012 (2016)", "publisher": "Image"},
            {"src": "b.cbr", "action": "clean", "title": "One Shot"},
            {"src": "c.cbz", "action": "copy_only", "title": "Kept"},
            {"src": "d.cbz", "action": "review", "title": "d"},
            {"src": "e.pdf", "action": "clean", "title": "A Book"}]
    items = {"a.cbr": {"pages": 24, "container": "rar", "comic_info_error": ""},
             "b.cbr": {"pages": 3, "container": "zip", "comic_info_error": "not valid XML"},
             "c.cbz": {"pages": 5, "container": "zip", "comic_info_error": ""},
             "d.cbz": {"pages": None, "metadata_error": "has no pages"}, "e.pdf": {"pages": 9}}
    assert comic_archives(rows, items) == [
        {"src": "a.cbr", "pages": 24, "container": "rar",
         "tags": {"Series": "Saga", "Number": "12", "Year": "2016", "Publisher": "Image"}, "notes": [CONVERTED]},
        {"src": "b.cbr", "pages": 3, "container": "zip", "tags": {"Series": "One Shot"}, "notes": [MISNAMED, TAG_REPLACED]},
        {"src": "c.cbz", "pages": 5, "container": "zip", "tags": {}, "notes": []}]
```

In `skill/tests/test_comic_run.py`:

```python
def test_the_preview_shows_and_binds_the_comic_data(tmp_path, monkeypatch):
    monkeypatch.setattr(rarfile, "tool_setup", no_tool)
    pages = [(f"p{n}.png", picture((n, n, n))) for n in range(1, 6)]
    run = ComicRun(tmp_path, "r", file="Saga 012.cbr", data=stored_rar(pages))
    run.propose(publisher="Image Comics")
    record, _ = previewed(run)
    assert record["payload"]["comic_archives"] == [{
        "src": "Saga 012.cbr", "pages": 5, "container": "rar", "notes": [CONVERTED],
        "tags": {"Series": "Saga", "Number": "12", "Year": "2016", "Publisher": "Image Comics"}}]
    page = (run.run / "reports" / "preview.html").read_text(encoding="utf-8")
    for text in ("Pages: 5", "ComicInfo tags: Series: Saga; Number: 12; Year: 2016; Publisher: Image Comics", CONVERTED):
        assert text in page
    run.approve()
    payload, digest = approved_plan(run.run, load_config(run.run), read(run.man))
    assert digest == record["digest"] and payload["comic_archives"] == record["payload"]["comic_archives"]
    run.propose(publisher="Someone Else")
    with pytest.raises(ValueError, match="plan changed"):
        approved_plan(run.run, load_config(run.run), read(run.man))

def test_a_run_with_no_comic_archive_has_no_comic_key(tmp_path):
    r = Run(tmp_path, "r", "retain", body="Title by Author")
    assert "comic_archives" not in previewed(r)[0]["payload"]
```

- [ ] **Step 2: Run them and see them fail**

Run: `python -B -m pytest -q skill/tests/test_comic_info.py skill/tests/test_comic_run.py`
Expected: the new tests fail.

- [ ] **Step 3: Implement**

- `comic_archives`: a row counts when its `src` ends in a comic extension and its item has a `container`. For a `clean` row the notes are, in this order: `CONVERTED` when the container is `rar`; `MISNAMED` when the source ends in `.cbr` and the container is `zip`; `TAG_REPLACED` when `comic_info_error` is not empty.
- `preview.preview`, schema 2 only: after `title_checks` is set, compute the list from the entries and the inventory and set `payload["comic_archives"]` only when it is not empty. The diagnostics row's `before` shows `comic_info` for a comic archive.
- `run_state.approved_plan`, schema 2 only: compute the same list from the rebuilt entries and the inventory, and set the key only when it is not empty. It is recomputed, not copied from the approval, so a change in what will be written makes the plan differ and stops with the existing `plan changed` error.
- `preview.html_preview`: for a row whose `src` is in `record["payload"].get("comic_archives", [])`, add to the proposed column: `Pages: <n>`; when `tags` is not empty, `ComicInfo tags: ` followed by `name: value` pairs joined with `; `; then each note as its own paragraph. Escape every value. Read every key with `.get`, so an earlier `preview.json` still renders.

- [ ] **Step 4: Run the tests**

Run: `python -B -m pytest -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add skill/scripts/comic_info.py skill/scripts/preview.py skill/scripts/run_state.py skill/tests
git commit -m "Show the comic tags and the conversion in the preview and bind them"
```

---

### Task 8: Verification of a cleaned comic archive

**Files:**
- Modify: `skill/scripts/verify.py`
- Test: `skill/tests/test_verify.py`

**Interfaces:**
- Consumes: `open_archive`, `entry_hashes`, `write_cbz`, `NotUsable` (Task 2); `read_tag`, `planned_tags`, `write_tag`, `kept_part` (Task 3).
- Produces: `verify_file(src, dst, entry, ebook_meta=None)` verifies a `clean` comic archive whose output ends in `.cbz`.

- [ ] **Step 1: Write the failing tests** in `skill/tests/test_verify.py`

```python
ROW = {"src": "a.cbz", "dst": "Comics/Saga - Issue 012 (2016).cbz", "action": "clean", "type": "comic",
       "title": "Saga - Issue 012 (2016)", "author": "Brian K. Vaughan", "publisher": "Image"}
OLD_TAG = b"<ComicInfo><Series>Old</Series><Summary>Kept.</Summary><Vendor>x</Vendor></ComicInfo>"

def comic_pair(tmp_path, source_entries, row=ROW, name="a.cbz", data=None):
    src = tmp_path / name
    src.write_bytes(data) if data else cbz(src, source_entries)
    dst = tmp_path / "out.cbz"
    with open_archive(src) as archive:
        old = archive.read(archive.tag) if archive.tag else None
        write_cbz(archive, dst, write_tag(old, planned_tags(row)))
    return src, dst

def rewrite(dst, change):
    """Rebuild the output zip with one deliberate fault."""
    with zipfile.ZipFile(dst) as archive:
        entries = [(info.filename, archive.read(info)) for info in archive.infolist()]
    dst.unlink()
    cbz(dst, change(entries))

PAGES = [("p1.png", picture((1, 1, 1))), ("p2.png", picture((2, 2, 2))), ("ComicInfo.xml", OLD_TAG), ("Thumbs.db", b"t")]

def test_a_cleaned_comic_archive_verifies(tmp_path):
    src, dst = comic_pair(tmp_path, PAGES)
    result = verify_file(src, dst, ROW)
    assert result["ok"] and result["outcome"] == "verified", result["problems"]
    assert result["field_status"] == {"title": "confirmed", "author": "confirmed", "publisher": "confirmed",
                                      "date": "skipped", "subject": "skipped", "keywords": "skipped",
                                      "isbn": "skipped", "issn": "skipped"}
    assert result["content_checks"]["comic_entries"] == 3 and result["content_checks"]["comic_pages"] == [2, 2]
    assert result["observed_before"]["title"] == "Old" and result["observed_after"]["title"] == "Saga"
    assert result["observed_after"]["comic_info"]["Summary"] == "Kept."

def test_a_stored_rar_verifies_against_its_zip(tmp_path, monkeypatch):
    monkeypatch.setattr(rarfile, "tool_setup", no_tool)
    src, dst = comic_pair(tmp_path, None, name="a.cbr", data=stored_rar(PAGES[:2]))
    assert verify_file(src, dst, dict(ROW, src="a.cbr"))["ok"]

@pytest.mark.parametrize("fault, problem", [
    (lambda e: [(n, d + b"x" if n == "p2.png" else d) for n, d in e], "comic entry changed: p2.png"),
    (lambda e: [x for x in e if x[0] != "Thumbs.db"], "comic entry missing: Thumbs.db"),
    (lambda e: [e[1], e[0], *e[2:]], "comic entries are in a different order"),
    (lambda e: [("extra.png", b"x"), *e], "comic entry added: extra.png"),
    (lambda e: [x for x in e if x[0] != "ComicInfo.xml"], "output has no top-level ComicInfo.xml"),
    (lambda e: [(n, d.replace(b"Saga", b"Sago") if n == "ComicInfo.xml" else d) for n, d in e], "ComicInfo title mismatch"),
    (lambda e: [(n, d.replace(b"<Vendor>x</Vendor>", b"") if n == "ComicInfo.xml" else d) for n, d in e],
     "ComicInfo.xml fields this tool does not set changed")])
def test_a_faulty_comic_output_fails(tmp_path, fault, problem):
    src, dst = comic_pair(tmp_path, PAGES)
    rewrite(dst, fault)
    result = verify_file(src, dst, ROW)
    assert not result["ok"] and any(problem in text for text in result["problems"]), result["problems"]

def test_formats_must_still_match_outside_the_one_exception(tmp_path):
    row = dict(ROW, src="a.cbr")
    src, dst = comic_pair(tmp_path, PAGES, row, name="a.cbr")        # a zip inside, named .cbr
    assert verify_file(src, dst, row)["ok"]
    assert "source and output ebook formats differ" in verify_file(src, dst, dict(row, action="copy_only"))["problems"]
    renamed = dst.with_suffix(".cbr"); dst.rename(renamed)
    assert "source and output ebook formats differ" in verify_file(src, renamed, row)["problems"]

def test_a_byte_copy_named_cbz_is_not_a_conversion(tmp_path, monkeypatch):
    monkeypatch.setattr(rarfile, "tool_setup", no_tool)
    src = tmp_path / "a.cbr"; src.write_bytes(stored_rar(PAGES[:2]))
    dst = tmp_path / "out.cbz"; dst.write_bytes(src.read_bytes())
    assert "output is not a zip" in verify_file(src, dst, dict(ROW, src="a.cbr"))["problems"]
```

- [ ] **Step 2: Run them and see them fail**

Run: `python -B -m pytest -q skill/tests/test_verify.py`
Expected: the new tests fail with `source and output ebook formats differ` or `unsupported ebook format`.

- [ ] **Step 3: Implement in `skill/scripts/verify.py`**

- The format rule in `verify_file`: a row with action `clean` and a source in `COMIC_FORMATS` needs an output ending in `.cbz`. Every other row needs equal extensions, as today. The text stays `"source and output ebook formats differ"`.
- A `clean` branch for a source in `COMIC_FORMATS`, calling `_verify_comic(src, dst, entry, result)`:
  1. Open both with `open_archive`. A `NotUsable` on either is a problem: `f"comic source is not usable: {exc}"` or `f"comic output is not usable: {exc}"`.
  2. The output's container must be `zip`, else `"output is not a zip"`. `zipfile.ZipFile(dst).testzip()` must return `None`, else `f"output zip failed its integrity test: {name}"`.
  3. Compare `entry_hashes` of both. When they differ, report one problem, the first that applies: `f"comic entry missing: {name}"` for the first source name the output lacks; `f"comic entry added: {name}"` for the first output name the source lacks; `f"comic entry changed: {name}"` for the first name whose hash differs; `"comic entries are in a different order"` when only the order differs.
  4. `content_checks["comic_entries"]` is the number of source entries compared. `content_checks["comic_pages"]` is `[source pages, output pages]`.
  5. The output's `tag` must be exactly `ComicInfo.xml`, else `"output has no top-level ComicInfo.xml"`. Its `read_tag` error, if any, is a problem.
  6. With `tags = planned_tags(entry)`, record three fields through `_record_field` with the label `ComicInfo`: `title` matches when `Series`, `Number`, `Volume` and `Year` each read back as planned (a name not in `tags` is not compared); `author` when `Writer` does; `publisher` when `Publisher` does. `requested` is whether `tags` holds any of that field's names. The other five fields get `"skipped"`.
  7. `kept_part(source tag bytes, tags)` must equal `kept_part(output tag bytes, tags)`, else `"ComicInfo.xml fields this tool does not set changed"`. A source with no tag file, or an unusable one, has an empty kept part.
  8. `observed_before` and `observed_after` are `{"title": Series, "author": Writer, "publisher": Publisher, "comic_info": all fields}` read from each side, with `""` for a missing one.

- [ ] **Step 4: Run the tests**

Run: `python -B -m pytest -q skill/tests/test_verify.py`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add skill/scripts/verify.py skill/tests/test_verify.py
git commit -m "Verify a cleaned comic archive entry by entry"
```

---

### Task 9: Apply builds the CBZ, and a whole run

**Files:**
- Modify: `skill/scripts/apply.py`
- Test: `skill/tests/test_comic_run.py`

**Interfaces:**
- Consumes: everything above. `metadata._sibling_temp`, as `verify.py` already imports a private helper from `metadata`.
- Produces: apply publishes a `.cbz` for a cleaned comic archive.

- [ ] **Step 1: Write the failing tests** in `skill/tests/test_comic_run.py`

```python
def published(run):
    return run.src.parent.parent / "Output" / "Comics" / "Saga - Issue 012 (2016).cbz"

def test_a_cbz_is_cleaned_tagged_archived_and_audited(tmp_path):
    pages = [(f"p{n}.png", picture((n, n, n))) for n in range(1, 6)]
    old = b"<ComicInfo><Series>Old</Series><Summary>Kept.</Summary></ComicInfo>"
    run = ComicRun(tmp_path, "r", entries=[*pages, ("art/ComicInfo.xml", b"inner"), ("ComicInfo.xml", old)])
    run.propose(authors=["Brian K. Vaughan"], publisher="Image Comics")
    run.archive()
    with zipfile.ZipFile(published(run)) as output:
        assert output.namelist() == [*(name for name, _ in pages), "art/ComicInfo.xml", "ComicInfo.xml"]
        assert [output.read(name) for name, _ in pages] == [data for _, data in pages]
        assert output.read("art/ComicInfo.xml") == b"inner"
        fields, error = read_tag(output.read("ComicInfo.xml"))
    assert error == "" and fields == {"Series": "Saga", "Number": "12", "Summary": "Kept.", "Year": "2016",
                                     "Writer": "Brian K. Vaughan", "Publisher": "Image Comics"}
    assert read(run.audit)["problems"] == [] and read(run.rep)[0]["outcome"] == "verified"
    assert sorted(path.name for path in published(run).parent.iterdir()) == ["Saga - Issue 012 (2016).cbz"]

def test_a_cbr_becomes_a_cbz_and_the_original_is_archived(tmp_path, monkeypatch):
    monkeypatch.setattr(rarfile, "tool_setup", no_tool)
    pages = [(f"p{n}.png", picture((n, n, n))) for n in range(1, 6)]
    run = ComicRun(tmp_path, "r", file="Saga 012.cbr", data=stored_rar([("art/", b""), *pages]))
    run.propose()
    run.archive()
    with open_archive(published(run)) as output:
        assert output.container == "zip" and output.names == ["art/", *(name for name, _ in pages), "ComicInfo.xml"]
        assert [output.read(name) for name, _ in pages] == [data for _, data in pages]
    assert run.done.read_bytes() == run.orig and run.done.suffix == ".cbr"

def test_a_tag_file_in_a_subfolder_only_gets_a_new_top_level_one(tmp_path):
    run = ComicRun(tmp_path, "r", "retain", entries=[("p1.png", picture()), ("art/ComicInfo.xml", b"inner")])
    run.propose()
    run.publish()
    with zipfile.ZipFile(published(run)) as output:
        assert output.namelist() == ["p1.png", "art/ComicInfo.xml", "ComicInfo.xml"]

def test_a_not_usable_archive_is_copied_unchanged_to_review(tmp_path):
    run = ComicRun(tmp_path, "r", "retain", file="Broken.cbz", entries=[("notes.txt", b"n")])
    assert (run.row["action"], run.row["dst"]) == ("review", "_REVIEW/Broken.cbz")
    run.publish()
    assert (run.src.parent.parent / "Output" / "_REVIEW" / "Broken.cbz").read_bytes() == run.orig

def test_a_failed_comic_write_publishes_nothing(tmp_path, monkeypatch):
    run = ComicRun(tmp_path, "r", "retain")
    run.propose()
    run.approve()
    monkeypatch.setattr(apply, "write_cbz", lambda *args: (_ for _ in ()).throw(OSError("disk full")))
    code, text = call(apply, run.man, expect=1)
    assert "FAIL Saga 012.cbz: disk full" in text and not published(run).exists()
    assert not any(published(run).parent.glob("*/*.cbz"))        # no staged file is left behind
```

- [ ] **Step 2: Run them and see them fail**

Run: `python -B -m pytest -q skill/tests/test_comic_run.py`
Expected: the new tests fail at apply, because a comic archive falls into the Kindle branch.

- [ ] **Step 3: Implement in `skill/scripts/apply.py`**

In the `clean` branch, test the source first: `if source_path.suffix.lower() in COMIC_FORMATS`, before the checks on the staged file's extension, call `_write_comic(source_path, staged, row)`. That function opens `source_path` with `open_archive`, reads the old tag bytes when `archive.tag` is set, builds the new ones with `write_tag(old, planned_tags(row))`, writes the zip with `write_cbz` to `_sibling_temp(staged)`, and replaces `staged` with it. The temporary file is removed in a `finally`, so the stage folder holds only its marker and the staged file when it is discarded. `stage.register()` and everything after it stay as they are. Import `write_cbz` by name into `apply`, so the test can replace it.

The archive is read from the original, not from the staged copy: the staged copy has the output's `.cbz` name whatever is inside it.

- [ ] **Step 4: Run the tests**

Run: `python -B -m pytest -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add skill/scripts/apply.py skill/tests/test_comic_run.py
git commit -m "Build the tagged CBZ at apply"
```

---

### Task 10: Instructions, the release check and the test devices

**Files:**
- Modify: `skill/SKILL.md`, `skill/references/conventions.md`, `README.md`, `SETUP-PROMPT.md`, `UPDATE-PROMPT.md`, `tools/qualify_release.py`, `.github/workflows/tests.yml`

- [ ] **Step 1: The release check cleans one CBZ end to end**

In `tools/qualify_release.py`, `_check_workflow` adds a second source file to the same run: `comic.cbz`, a zip with one PNG page made with Pillow. Its row is `{"src": "comic.cbz", "dst": "Comics/Qualified Comic - Issue 001 (2016).cbz", "action": "clean", "type": "comic", "title": "Qualified Comic - Issue 001 (2016)", "evidence": [{"source": "rendered_page", "page": 1, "text": "QUALIFIED COMIC\n#1\n2016"}]}`. After the run, fail with `OSError("Retain-mode qualification failed: the comic archive was not cleaned as approved")` unless: there are two verify rows and both are `ok` and `verified`; the output zip's page bytes equal the source's; and its `ComicInfo.xml` holds `Series` `Qualified Comic`, `Number` `1` and `Year` `2016`. The checks on the PDF row stay, found by `src` in place of `rows[0]`.

Run: `python -B tools/package_skill.py --output <a new empty folder>` then `python -B tools/qualify_release.py <that folder>/pdf-cleanup` from another folder.
Expected: exit code 0.

- [ ] **Step 2: A RAR program on the Linux test device**

In `.github/workflows/tests.yml`, before the dependencies are installed, add a step that runs only when `runner.os == 'Linux'`, with `shell: bash`: `sudo apt-get update && sudo apt-get install -y unar`. Set the job-level environment variable `PDF_CLEANUP_REQUIRE_RAR: '1'`, so a device with no working RAR program fails the two compressed RAR tests and cannot skip them. The Windows device has 7-Zip.

- [ ] **Step 3: The instructions**

Each file says the following, in the plain style it already has. Change nothing else.

`skill/SKILL.md`:
- Comic archives (`.cbz`, `.cbr`) are listed with the other formats. What is inside decides whether a file is a zip or a RAR, not its name.
- The first draft gives a usable one `type: comic`, `action: clean`, the file name as the title, and a destination under `Comics/` ending in `.cbz`. Correct the title from the cover, using the three existing name forms with `.cbz`. The `comic_info` fields in the row's evidence are a hint, never proof.
- The batch render makes the cover and the last 3 pages of each comic archive. Give exactly those pictures to `pdf-reader` and record its readings as `rendered_page` evidence. More pages: `render_pages.py <file> --pages ...`. `--auto` and `--dpi` do not apply.
- A cleaned comic archive row must be `type: comic`, end in `.cbz`, and leave `subject`, `keywords`, `date`, `isbn` and `issn` empty. Do not repeat the series as a keyword. `authors` is allowed. Name authors only when the pages print them.
- What is written: `Series`, `Number` for an issue or `Volume` for a collected volume, `Year`, `Writer`, `Publisher` in `ComicInfo.xml`. Everything else in an existing tag file is kept. `Title` is not written.
- A cleaned CBR becomes a CBZ. Every entry is copied byte for byte, and the preview shows the conversion line. The original is archived as any source is.
- A not usable archive is a `review` row with the reason and is copied unchanged. List the reasons from Task 2. Do not change such a row to `clean`.
- A run started before this version ignores comic archives. Start a new run to include them.

`skill/references/conventions.md`:
- Inventory fields `pages`, `container`, `comic_info`, `comic_info_error`.
- The `Comics/` name forms with `.cbz`, and the row rules above.
- `payload["comic_archives"]`: its shape, that it is present only when the run has comic archive rows, and that the digest binds it.
- The comic render settings record.
- The verification fields: `title`, `author` and `publisher` are confirmed from `ComicInfo.xml`, and the other five are `skipped`.
- `run.json` `formats`.

`README.md`, `SETUP-PROMPT.md`, `UPDATE-PROMPT.md`:
- `rarfile` is a new requirement, installed by the existing `pip install -r` step.
- A compressed CBR needs a RAR program on the device: 7-Zip with RAR support, or `unrar`. On Windows, 7-Zip in its usual Program Files folder is found without being on the PATH. On Debian and Ubuntu the RAR part of 7-Zip is the separate `7zip-rar` package. Without a program, compressed CBR files go to review with a reason that says so. CBZ files and stored CBR files need no program.
- The setup and update prompts report whether a RAR program was found.

- [ ] **Step 4: Run everything**

Run: `python -B -m pytest -q`, then the package and qualify commands of Step 1 again.
Expected: all pass, exit code 0. Then check no file in the diff holds an em dash, an en dash, a personal path or an email: `git diff main --stat` and a search of the diff.

- [ ] **Step 5: Commit**

```bash
git add skill/SKILL.md skill/references/conventions.md README.md SETUP-PROMPT.md UPDATE-PROMPT.md tools/qualify_release.py .github/workflows/tests.yml
git commit -m "Document comic archives and qualify one in the release check"
```
