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
    # A row without a problem shows its reason there, so the heading must allow for both.
    assert "| Original | Problem or reason |" in md

def test_copy_does_not_count_as_tagged():
    from report import summarize

    row = {"src": "book.azw3", "outcome": "copied", "ok": True,
           "observed_before": {}, "observed_after": {},
           "field_status": {"isbn": "skipped"}}
    counts = summarize([row])
    assert counts["copied"] == 1
    assert counts["isbn_added"] == 0
