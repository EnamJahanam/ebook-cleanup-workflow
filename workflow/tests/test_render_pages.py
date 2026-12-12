import fitz

from render_pages import parse_page_spec, pages_needing_attention, render_pages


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
    assert render_pages(p, [99], out, dpi=50) == []  # out of range ignored


def test_auto_respects_limit(tmp_path):
    p = tmp_path / "many.pdf"
    doc = fitz.open()
    for _ in range(5):
        doc.new_page()
    doc.save(p)
    doc.close()
    written = render_pages(p, None, tmp_path / "out", dpi=50, auto=True, limit=2)
    assert len(written) == 2                       # never renders the whole document
