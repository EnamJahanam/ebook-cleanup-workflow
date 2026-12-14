import pymupdf as fitz

from inventory import inventory_dir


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
