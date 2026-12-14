import pymupdf as fitz
import pytest

import render_pages as renderer
from common import load_json, sha256_file
from render_pages import parse_page_spec, pages_needing_attention, render_pages, render_record_path


def make_pdf(tmp_path):
    p = tmp_path / "scan.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "This page has a proper text layer with plenty of words.")
    doc.new_page()  # image-only / blank page
    page = doc.new_page()
    page.insert_text((72, 72), "\u0001\u0002\u0003\u0001\u0002\u0003 garbage \u0001\u0002\u0003")
    doc.save(p)
    doc.close()
    return p


def test_parse_page_spec():
    assert parse_page_spec("1-3,7") == [1, 2, 3, 7]
    assert parse_page_spec("5") == [5]
    assert parse_page_spec("") == []


def test_pages_needing_attention_flags_blank_and_garbage(tmp_path):
    p = make_pdf(tmp_path)
    doc = fitz.open(p)
    pages = pages_needing_attention(doc)
    doc.close()
    assert pages == [2, 3]


def test_render_pages_writes_pngs(tmp_path):
    p = make_pdf(tmp_path)
    out = tmp_path / "pages"
    written = render_pages(p, [1, 2], out, dpi=50)
    assert [w.name for w in written] == ["scan - page 001.png", "scan - page 002.png"]
    assert written[0].read_bytes().startswith(b"\x89PNG")


def test_render_pages_auto_and_range_guard(tmp_path):
    p = make_pdf(tmp_path)
    out = tmp_path / "pages"
    written = render_pages(p, None, out, dpi=50, auto=True)
    assert len(written) == 2                       # only pages 2 and 3
    with pytest.raises(ValueError, match="page numbers"):
        render_pages(p, [99], out, dpi=50)


def test_auto_respects_limit(tmp_path):
    p = tmp_path / "many.pdf"
    doc = fitz.open()
    for _ in range(5):
        doc.new_page()
    doc.save(p)
    doc.close()
    written = render_pages(p, None, tmp_path / "out", dpi=50, auto=True, limit=2)
    assert len(written) == 2                       # never renders the whole document


def test_auto_selection_stops_after_two_blank_pages():
    class Pages:
        page_count = 2000
        reads = 0

        def __getitem__(self, index):
            self.reads += 1
            return self

        def get_text(self):
            return ""

    doc = Pages()
    assert pages_needing_attention(doc, limit=2) == [1, 2]
    assert doc.reads == 2


def test_render_auto_records_scan_limit_and_explicit_pages_are_respected(tmp_path):
    p = make_pdf(tmp_path)
    root = tmp_path / "pages"
    source_path = "sub/scan.pdf"
    written = render_pages(p, None, root, source_path=source_path, scan_limit=1, dpi=50)
    assert [path.name for path in written] == ["scan - page 001.png"]
    record_path = render_record_path(root, source_path)
    auto = load_json(record_path)
    assert auto["truncated"] and auto["pages_inspected"] == 1
    assert auto["settings"]["dpi"] == 50
    render_pages(p, "3", root, source_path=source_path, scan_limit=1, dpi=50)
    explicit = load_json(record_path)
    assert not explicit["truncated"] and explicit["pages_inspected"] == 0
    assert [row["page"] for row in explicit["pages"]] == [3]


def test_equal_basenames_in_different_folders_keep_their_images(tmp_path):
    root = tmp_path / "pages"
    paths = []
    for sub in ("a", "b"):
        folder = tmp_path / sub
        folder.mkdir()
        p = make_pdf(folder)
        with fitz.open(p) as doc:
            doc[0].insert_text((72, 120), f"Document {sub}")
            doc.saveIncr()
        source_path = f"{sub}/scan.pdf"
        paths.extend(render_pages(p, [1], root, source_path=source_path, dpi=50))
        index = render_record_path(root, source_path)
        record = load_json(index)
        assert record["src"] == source_path
        assert record["source_sha256"] == sha256_file(p)
        assert index.parent / record["pages"][0]["file"] == paths[-1]
    assert paths[0] != paths[1] and all(path.is_file() for path in paths)
    assert paths[0].name == paths[1].name and sha256_file(paths[0]) != sha256_file(paths[1])


def test_preview_reuse_checks_pdf_digest_page_and_dpi(tmp_path, monkeypatch):
    p = make_pdf(tmp_path)
    root = tmp_path / "pages"
    calls = []
    save = renderer._save_preview

    def record_call(page, path, dpi):
        calls.append((page.number + 1, dpi))
        return save(page, path, dpi)

    monkeypatch.setattr(renderer, "_save_preview", record_call)
    first = render_pages(p, [1], root, dpi=50)
    assert render_pages(p, [1], root, dpi=50) == first
    render_pages(p, [1, 2], root, dpi=50)
    changed_dpi = render_pages(p, [1], root, dpi=75)
    assert changed_dpi != first
    with fitz.open(p) as doc:
        doc[0].insert_text((72, 120), "New document revision")
        doc.saveIncr()
    assert render_pages(p, [1], root, dpi=50) != first
    assert calls == [(1, 50), (2, 50), (1, 75), (1, 50)]


@pytest.mark.parametrize("spec", ["-1", "0", "3-1", "2,", "1--2", "1-1000000000"])
def test_invalid_page_requests_are_rejected(spec):
    with pytest.raises(ValueError, match="page range"):
        parse_page_spec(spec, max_page=10)


@pytest.mark.parametrize("option", ["dpi", "limit", "scan_limit"])
def test_renderer_requires_positive_parameters(tmp_path, option):
    with pytest.raises(ValueError, match="positive integers"):
        render_pages(make_pdf(tmp_path), None, tmp_path / "pages", **{option: 0})


@pytest.mark.parametrize("change", ["missing", "both", "dpi", "duplicate", "traversal", "added", "removed"])
def test_rendered_evidence_must_match_approval_at_publication(tmp_path, change):
    import apply
    from common import save_json
    from test_review_regressions import Run, call, read

    run = Run(tmp_path, "image", "retain")
    root = run.run / "pages"
    src = run.src.name
    def render(dpi):
        return render_pages(run.src, [1], root, dpi=dpi, source_path=src)[0]

    if change != "added":
        image = render(50)
    run.approve()
    sidecar = render_record_path(root, src)
    if change == "added":
        render(50)
    elif change == "removed":
        sidecar.unlink()
    elif change == "dpi":
        render(70)
    elif change == "missing":
        image.unlink()
    else:
        data = read(sidecar)
        page = data["pages"][0]
        if change == "duplicate":
            data["pages"].append(page)
        elif change == "traversal":
            page["file"] = "../outside.png"
        else:
            image.write_bytes(image.read_bytes() + b"changed")
            page["sha256"] = sha256_file(image)
        save_json(data, sidecar)
    assert call(apply, run.man, expect=None)[0] != 0
    assert not run.dst.exists()


def test_missing_cited_image_prevents_preview_and_omits_link(tmp_path):
    import preview
    from common import save_json
    from test_review_regressions import Run, call, read

    run = Run(tmp_path, "citation", "retain")
    run.row["evidence"].append({"source": "rendered_page", "page": 1})
    save_json([run.row], run.man)
    call(preview, "--run-dir", run.run, expect=1)
    assert read(run.run / "preview.json")["conflicts"]
    html = run.run / "reports" / "preview.html"
    assert "<a href=" not in html.read_text(encoding="utf-8")
    render_pages(run.src, [1], run.run / "pages", dpi=50, source_path=run.src.name)
    run.approve()
    assert "<a href=" in html.read_text(encoding="utf-8")


def test_restore_uses_frozen_evidence_without_cache(tmp_path):
    import shutil
    from test_review_regressions import Run

    run = Run(tmp_path, "frozen")
    root = run.run / "pages"
    render_pages(run.src, [1], root, dpi=50, source_path=run.src.name)
    run.archive()
    shutil.rmtree(root)
    assert run.recover("restore", "--execute", "--src", run.src.name)[0] == 0
    assert run.src.read_bytes() == run.orig
