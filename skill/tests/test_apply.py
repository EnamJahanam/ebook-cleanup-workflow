import pymupdf as fitz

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
    assert log[0].startswith("FAIL")
    assert not (tmp_path.parent / "evil.pdf").exists()


def test_apply_missing_src_logs_fail(tmp_path):
    out = tmp_path / "out"
    e = entry()
    e["src"] = "nope.pdf"
    log = apply_manifest([e], tmp_path, out, ebook_meta=None)
    assert log[0].startswith("FAIL")


def test_apply_rejects_duplicate_dst(tmp_path):
    src = make_src(tmp_path)
    out = tmp_path / "out"
    e1, e2 = entry(), entry()
    log = apply_manifest([e1, e2], src, out, ebook_meta=None)
    assert log[0].startswith("FAIL") and "duplicate" in log[0].lower()
    assert not out.exists()


def test_apply_refuses_output_inside_source(tmp_path):
    src = make_src(tmp_path)
    log = apply_manifest([entry()], src, src / "out", ebook_meta=None)
    assert log[0].startswith("FAIL")
    assert not (src / "Books").exists()


def test_apply_removes_partial_output_on_metadata_failure(tmp_path, monkeypatch):
    import apply as apply_mod

    src = make_src(tmp_path)
    out = tmp_path / "out"

    def boom(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(apply_mod, "write_pdf_meta", boom)
    log = apply_manifest([entry()], src, out, ebook_meta=None)
    assert log[0].startswith("FAIL")
    assert not (out / "Books" / "New Name.pdf").exists()


def test_alias_batch_writes_nothing(tmp_path):
    source = make_src(tmp_path)
    second = source / "b.pdf"
    first = source / "sub/a.pdf"
    second.write_bytes(first.read_bytes())
    before = first.read_bytes(), second.read_bytes()
    rows = [entry(), dict(entry(), src="b.pdf", dst="Books\\New Name.pdf")]
    output = tmp_path / "clean"
    for dry in (True, False):
        log = apply_manifest(rows, source, output, None, dry_run=dry)
        assert any("duplicate destination" in line for line in log)
        assert not output.exists()
        assert (first.read_bytes(), second.read_bytes()) == before


def test_ancestor_output_cannot_overwrite_originals(tmp_path):
    source = make_src(tmp_path)
    original = source / "sub/a.pdf"
    copied = source / "b.pdf"
    copied.write_bytes(b"previous original")
    row = dict(entry(), dst="src/b.pdf")
    assert apply_manifest([row], source, tmp_path, None)[0].startswith("FAIL")
    assert copied.read_bytes() == b"previous original"
    assert original.is_file()


def test_previous_result_survives_retry(tmp_path):
    source, output = make_src(tmp_path), tmp_path / "clean"
    dst = output / entry()["dst"]
    dst.parent.mkdir(parents=True)
    dst.write_bytes(b"previous result")
    assert apply_manifest([entry()], source, output, None)[0].startswith("FAIL")
    assert dst.read_bytes() == b"previous result"


def test_review_is_a_byte_copy(tmp_path):
    source, output = make_src(tmp_path), tmp_path / "out"
    path = source / "sub/a.pdf"
    path.write_bytes(b"damaged scan")
    row = dict(entry(), type="review", action="review", reason="parse failed",
               dst="_REVIEW/sub/a.pdf")
    log = apply_manifest([row], source, output, None)
    assert log[0].startswith("REVIEW")
    assert (output / row["dst"]).read_bytes() == path.read_bytes()

def test_interrupted_copy_leaves_no_output(tmp_path, monkeypatch):
    import publish

    source = make_src(tmp_path)
    output = tmp_path / "clean"

    def interrupt(reader, writer, length=0):
        writer.write(b"partial")
        raise OSError("interrupted")

    monkeypatch.setattr(publish.shutil, "copyfileobj", interrupt)
    assert apply_manifest([entry()], source, output, None)[0].startswith("FAIL")
    assert not (output / entry()["dst"]).exists()
    assert not list(output.rglob(".pdf-cleanup-*"))


def test_competing_publication_wins_without_clobber(tmp_path, monkeypatch):
    import apply
    from publish import publish_new

    source = make_src(tmp_path)
    output = tmp_path / "clean"

    def compete(staged, target):
        target.write_bytes(b"competing result")
        publish_new(staged, target)

    monkeypatch.setattr(apply, "publish_new", compete)
    assert apply_manifest([entry()], source, output, None)[0].startswith("FAIL")
    assert (output / entry()["dst"]).read_bytes() == b"competing result"

def test_staged_change_after_readback_prevents_publish(tmp_path, monkeypatch):
    import verify

    source, output = make_src(tmp_path), tmp_path / "out"
    verify_file = verify.verify_file

    def swap_after_readback(original, staged, row, tool):
        result = verify_file(original, staged, row, tool)
        assert result["ok"]
        staged.write_bytes(b"changed after readback")
        return result

    monkeypatch.setattr(verify, "verify_file", swap_after_readback)
    result = apply_manifest([entry()], source, output, None)
    assert any("staged output changed" in line for line in result)
    assert not (output / entry()["dst"]).exists()
