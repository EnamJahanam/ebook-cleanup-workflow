import fitz
import pytest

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


def test_write_pdf_meta_empty_preserves_both_stores(tmp_path):
    import pikepdf
    p = make_pdf(tmp_path)
    write_pdf_meta(p, {"title": "T", "author": "A", "subject": "First", "keywords": "k1",
                       "isbn": "", "publisher": ""})
    write_pdf_meta(p, {"title": "T", "author": "A", "subject": "", "keywords": "",
                       "isbn": "", "publisher": ""})
    assert read_pdf_meta(p)["meta"]["subject"] == "First"
    assert read_pdf_meta(p)["meta"]["keywords"] == "k1"
    with pikepdf.open(p) as q, q.open_metadata() as x:
        assert str(x.get("dc:description", "")) == "First"
        assert str(x.get("pdf:Keywords", "")) == "k1"


def test_write_pdf_meta_failure_leaves_original_and_no_temp(tmp_path, monkeypatch):
    import metadata
    p = make_pdf(tmp_path)
    before = p.read_bytes()

    def boom(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(metadata.pikepdf, "open", boom)
    with pytest.raises(RuntimeError):
        write_pdf_meta(p, {"title": "New", "author": "", "subject": "", "keywords": "",
                           "isbn": "", "publisher": ""})
    assert p.read_bytes() == before
    assert sorted(x.name for x in tmp_path.iterdir()) == ["in.pdf"]


def test_issn_written_to_keywords(tmp_path):
    p = make_pdf(tmp_path)
    write_pdf_meta(p, {"title": "X", "author": "", "subject": "", "keywords": "PC World",
                       "isbn": "", "publisher": "", "issn": ["0737-8939"]})
    assert "ISSN 0737-8939" in read_pdf_meta(p)["meta"]["keywords"]
