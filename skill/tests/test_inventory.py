import pymupdf as fitz
import rarfile

from inventory import inventory_dir
from test_comic_archive import cbz, no_tool, picture, stored_rar


def make_pdf(p, text, title):
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    doc.set_metadata({"title": title})
    doc.save(p)
    doc.close()


def test_inventory_basic(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    make_pdf(src / "a.pdf", "Hello", "A")
    (src / "b.txt").write_text("ignore me")
    inv = inventory_dir(src)
    assert len(inv) == 1 and inv[0]["path"] == "a.pdf" and inv[0]["pages"] == 1
    assert inv[0]["meta"]["title"] == "A"


def test_inventory_mojibake_flagged_not_crashing(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    make_pdf(src / "bad.pdf", "\u0001\u0002 garbage \u0003", "bad")
    inv = inventory_dir(src)
    assert inv[0]["error"] == "" and inv[0]["first_text"]          # recorded, no crash


def test_inventory_corrupt_pdf_records_error(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "broken.pdf").write_bytes(b"%PDF-1.4 not really")
    inv = inventory_dir(src)
    assert inv[0]["error"]                                          # error recorded, no raise


def test_missing_source_is_an_error(tmp_path):
    import pytest
    with pytest.raises(FileNotFoundError):
        inventory_dir(tmp_path / "absent")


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
