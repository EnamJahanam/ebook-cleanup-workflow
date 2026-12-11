from report import build_report


def test_report_contains_sections_and_rows():
    manifest = [{"src": "a.pdf", "dst": "Books/A.pdf", "type": "book", "title": "A",
                 "author": "X", "publisher": "", "date": "", "subject": "", "keywords": "",
                 "isbn": "9780486248981", "issn": []}]
    inventory = [{"path": "a.pdf", "meta": {"title": "old"}}]
    verify = [{"src": "a.pdf", "dst": "Books/A.pdf", "ok": True, "problems": []}]
    md = build_report(manifest, inventory, verify)
    assert "## Summary" in md and "## Renames" in md and "## Metadata changes" in md
    assert "a.pdf" in md and "Books/A.pdf" in md
    assert "old" in md and "verified" in md.lower()
