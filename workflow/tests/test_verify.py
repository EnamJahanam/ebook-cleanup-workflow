import fitz

from apply import apply_manifest
from verify import verify_manifest


def setup_clean(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    p = src / "a.pdf"
    doc = fitz.open()
    doc.new_page()
    doc.save(p)
    doc.close()
    e = {"src": "a.pdf", "dst": "Books/A.pdf", "type": "book", "title": "A",
         "author": "", "publisher": "", "date": "", "subject": "", "keywords": "",
         "isbn": "", "issn": []}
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
    doc = fitz.open(p)
    doc.new_page()
    doc.saveIncr()
    doc.close()
    rows = verify_manifest([e], src, out)
    assert not rows[0]["ok"]


def test_verify_corrupt_output_fails_cleanly(tmp_path):
    src, out, e = setup_clean(tmp_path)
    (out / "Books" / "A.pdf").write_bytes(b"%PDF broken")
    rows = verify_manifest([e], src, out)
    assert not rows[0]["ok"]                                    # no exception raised


def test_verify_normalizes_isbn10(tmp_path):
    src, out, e = setup_clean(tmp_path)
    e["isbn"] = "0-486-24898-4"          # apply writes 9780486248981
    apply_manifest([e], src, out, ebook_meta=None)
    rows = verify_manifest([e], src, out)
    assert rows[0]["ok"], rows[0]["problems"]


def test_verify_invalid_isbn_fails(tmp_path):
    src, out, e = setup_clean(tmp_path)
    e["isbn"] = "n/a"
    rows = verify_manifest([e], src, out)
    assert not rows[0]["ok"]


def test_verify_epub_title_with_ampersand(tmp_path):
    import zipfile
    src = tmp_path / "src"
    src.mkdir()
    epub = src / "b.epub"
    with zipfile.ZipFile(epub, "w") as z:
        z.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("content.opf", '<package xmlns="http://www.idpf.org/2007/opf" version="2.0">'
                   '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
                   "<dc:title>Old</dc:title></metadata><manifest/><spine/></package>")
    e = {"src": "b.epub", "dst": "Books/B.epub", "type": "book", "title": "A & B",
         "author": "", "publisher": "", "date": "", "subject": "", "keywords": "",
         "isbn": "", "issn": []}
    out = tmp_path / "out"
    apply_manifest([e], src, out, ebook_meta=None)
    rows = verify_manifest([e], src, out)
    assert rows[0]["ok"], rows[0]["problems"]
