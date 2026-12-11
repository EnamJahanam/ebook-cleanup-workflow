import fitz

from apply import apply_manifest
from metadata import read_pdf_meta


def make_src(tmp_path):
    src = tmp_path / "src"
    (src / "sub").mkdir(parents=True)
    p = src / "sub" / "a.pdf"
    doc = fitz.open()
    doc.new_page()
    doc.set_metadata({"title": "old"})
    doc.save(p)
    doc.close()
    return src


def entry():
    return {"src": "sub/a.pdf", "dst": "Books/New Name.pdf", "type": "book",
            "title": "New Name", "author": "A", "publisher": "", "date": "",
            "subject": "", "keywords": "", "isbn": "", "issn": []}


def test_apply_copies_and_tags(tmp_path):
    src = make_src(tmp_path)
    out = tmp_path / "out"
    log = apply_manifest([entry()], src, out, ebook_meta=None)
    assert (out / "Books" / "New Name.pdf").exists()
    assert (src / "sub" / "a.pdf").exists()                       # original untouched
    assert read_pdf_meta(out / "Books" / "New Name.pdf")["meta"]["title"] == "New Name"
    assert log[0].startswith("OK ")


def test_apply_rejects_escaping_dst(tmp_path):
    src = make_src(tmp_path)
    out = tmp_path / "out"
    e = entry()
    e["dst"] = "..\\..\\evil.pdf"
    log = apply_manifest([e], src, out, ebook_meta=None)
    assert log[0].startswith("FAIL ")
    assert not (tmp_path.parent / "evil.pdf").exists()


def test_apply_missing_src_logs_fail(tmp_path):
    out = tmp_path / "out"
    e = entry()
    e["src"] = "nope.pdf"
    log = apply_manifest([e], tmp_path, out, ebook_meta=None)
    assert log[0].startswith("FAIL ")


def test_apply_rejects_duplicate_dst(tmp_path):
    src = make_src(tmp_path)
    out = tmp_path / "out"
    e1, e2 = entry(), entry()
    log = apply_manifest([e1, e2], src, out, ebook_meta=None)
    assert log[0].startswith("OK ")
    assert log[1].startswith("FAIL ") and "duplicate" in log[1].lower()


def test_apply_refuses_output_inside_source(tmp_path):
    src = make_src(tmp_path)
    log = apply_manifest([entry()], src, src / "out", ebook_meta=None)
    assert log[0].startswith("FAIL ")
    assert not (src / "Books").exists()


def test_apply_removes_partial_output_on_metadata_failure(tmp_path, monkeypatch):
    import apply as apply_mod

    src = make_src(tmp_path)
    out = tmp_path / "out"

    def boom(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(apply_mod, "write_pdf_meta", boom)
    log = apply_manifest([entry()], src, out, ebook_meta=None)
    assert log[0].startswith("FAIL ")
    assert not (out / "Books" / "New Name.pdf").exists()
