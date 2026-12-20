import io, os, re, struct, zipfile, zlib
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


def stored_rar(entries, *, method=0x30, file_flags=0, main_flags=0, ftime=0x5A210000, name_encoding="utf-8"):
    """RAR bytes for (name, bytes) entries. A name ending in / is a folder. ftime is 2025-01-01 00:00:00.

    method 0x33 marks an entry as compressed, file_flags 0x04 as password protected and 0x02 as
    continued in a next part, main_flags 0x0011 as a later part. The data is not really any of those.
    A name_encoding other than utf-8 writes the name in that code page without the Unicode flag."""
    out = b"Rar!\x1a\x07\x00" + _block(0x73, main_flags, b"\0" * 6)
    for name, data in entries:
        folder = name.endswith("/")
        raw = name.rstrip("/").replace("/", "\\").encode(name_encoding)
        flags = 0x8000 | file_flags | (0xE0 if folder else 0) | (0 if raw.isascii() or name_encoding != "utf-8" else 0x0200)
        body = struct.pack("<IIBIIBBHI", len(data), len(data), 0, zlib.crc32(data), ftime, 20,
                           0x30 if folder else method, len(raw), 0x10 if folder else 0x20) + raw
        out += _block(0x74, flags, body, data)
    return out + _block(0x7B, 0x4000, b"")


def no_tool(*args, **kwargs):
    raise rarfile.RarCannotExec("Cannot find working tool")


def rar_program():
    """Skip when this device has no working RAR program. The test devices must have one."""
    comic_archive._find_seven_zip()
    try:
        with rarfile.RarFile(FIXTURES / "rar5-quick-open.rar") as archive:
            archive.read("stest1.txt")
    except rarfile.Error as exc:
        if os.environ.get("PDF_CLEANUP_REQUIRE_RAR"):
            pytest.fail(f"this device must have a working RAR program: {exc}")
        pytest.skip(f"no working RAR program: {exc}")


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
    elif kind == "folder data":
        path.write_bytes(cbz(path, [("p1.png", page), ("extrasX", b"e" * 37)]).read_bytes().replace(b"extrasX", b"extras/"))
    elif kind == "zstd":
        # 93 is Zstandard, which Python 3.14 reads and Python 3.10 does not.
        raw = bytearray(cbz(path, [("p1.png", page)]).read_bytes())
        struct.pack_into("<H", raw, raw.index(b"PK\x03\x04") + 8, 93)
        struct.pack_into("<H", raw, raw.index(b"PK\x01\x02") + 10, 93)
        path.write_bytes(bytes(raw))
    return path


@pytest.mark.parametrize("kind, reason", [
    ("text", "is not a zip or RAR archive"), ("no pages", "has no pages"),
    ("same name", "two entries share the name 'p1.png'"),
    ("../p1.png", "entry name is not a safe relative path"), ("/p1.png", "entry name is not a safe relative path"),
    ("a\\p1.png", "entry name is not a safe relative path"),
    ("code page", "entry name is not ASCII and not marked UTF-8"), ("password", "is password protected"),
    ("two tags", "has more than one ComicInfo.xml at the top level"),
    ("folder data", "folder entry holds data: 'extras/'"),
    ("zstd", "entry uses a compression method this tool cannot read: 'p1.png'")])
def test_a_zip_that_is_not_usable(tmp_path, kind, reason):
    with pytest.raises(NotUsable, match=reason.replace(".", r"\.")):
        open_archive(_zip_case(tmp_path, kind))


def test_a_nul_in_a_zip_name_is_not_usable(tmp_path):
    # zipfile cuts a name at its first NUL, so this entry would be written back as "no".
    path = cbz(tmp_path / "a.cbz", [("p1.png", picture()), ("noXes.txt", b"n")])
    path.write_bytes(path.read_bytes().replace(b"noXes.txt", b"no\0es.txt"))
    with pytest.raises(NotUsable, match=re.escape("entry name is not a safe relative path: 'no\\x00es.txt'")):
        open_archive(path)


# Deliberate hand-roll: the test needs the exact bytes of an Info-ZIP Unicode Path extra field (0x7075)
# in both headers, whatever the running Python's zipfile does with extra fields when it writes.
def _unicode_path_zip(path, name_crc, flags=0):
    name, data, unicode_name = b"pagina1.png", picture(), "p\u00e1gina1.png".encode()
    extra = struct.pack("<HHBI", 0x7075, 5 + len(unicode_name), 1, name_crc) + unicode_name
    fields = (flags, 0, 0, 0x21, zlib.crc32(data), len(data), len(data), len(name), len(extra))
    local = struct.pack("<4sHHHHHIIIHH", b"PK\x03\x04", 20, *fields) + name + extra
    central = struct.pack("<4sHHHHHHIIIHHHHHII", b"PK\x01\x02", 20, 20, *fields, 0, 0, 0, 0, 0) + name + extra
    end = struct.pack("<4sHHHHIIH", b"PK\x05\x06", 0, 0, 1, 1, len(central), len(local) + len(data), 0)
    path.write_bytes(local + data + central + end)
    return path


# Python 3.14 applies a matching field and so sees a name that is not ASCII. Python 3.10 ignores the
# field, and so does every Python when the field's name check does not match. Other readers may apply it.
@pytest.mark.parametrize("name_crc", [zlib.crc32(b"pagina1.png"), 0])
def test_a_unicode_path_extra_field_is_not_usable(tmp_path, name_crc):
    with pytest.raises(NotUsable, match="entry name is not ASCII and not marked UTF-8"):
        open_archive(_unicode_path_zip(tmp_path / "a.cbz", name_crc))


# The UTF-8 flag does not settle it: Python 3.14 still applies a matching field and Python 3.10 does not.
@pytest.mark.parametrize("name_crc", [zlib.crc32(b"pagina1.png"), 0])
def test_a_unicode_path_extra_field_in_a_utf8_entry_is_not_usable(tmp_path, name_crc):
    with pytest.raises(NotUsable, match="entry name has a second, Unicode form that readers apply differently"):
        open_archive(_unicode_path_zip(tmp_path / "a.cbz", name_crc, flags=0x800))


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


def test_a_rar_name_in_a_code_page_is_not_usable(tmp_path, monkeypatch):
    monkeypatch.setattr(rarfile, "tool_setup", no_tool)
    path = tmp_path / "a.cbr"
    path.write_bytes(stored_rar([("p1.png", picture()), ("\u00e91.png", picture())], name_encoding="cp1252"))
    with pytest.raises(NotUsable, match="entry name is not ASCII and not marked UTF-8"):
        open_archive(path)


# No helper writes RAR5, so these give a stored RAR3 entry the name rarfile's RAR5 reader would produce:
# it keeps backslashes and turns bytes that are not UTF-8 into U+FFFD.
@pytest.mark.parametrize("name, reason", [
    ("..\\p1.png", "entry name is not a safe relative path"), ("a\\p1.png", "entry name is not a safe relative path"),
    ("p\ufffd1.png", "entry name is not ASCII and not marked UTF-8")])
def test_a_rar5_style_name_that_is_not_usable(tmp_path, monkeypatch, name, reason):
    monkeypatch.setattr(rarfile, "tool_setup", no_tool)
    infolist = rarfile.RarFile.infolist
    def renamed(self):
        infos = infolist(self)
        infos[0].filename = name
        return infos
    monkeypatch.setattr(rarfile.RarFile, "infolist", renamed)
    path = tmp_path / "a.cbr"; path.write_bytes(stored_rar([("p1.png", picture()), ("p2.png", picture())]))
    with pytest.raises(NotUsable, match=reason):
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
