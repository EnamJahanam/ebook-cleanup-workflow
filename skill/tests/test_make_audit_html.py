from make_audit_html import render_html


def audit_clean():
    return {"problems": [], "orphan_done": [], "missing_from_done": [], "still_in_source": [],
            "outputs_missing": [], "unverified": [], "unprocessed_source": []}


def manifest():
    return [{"src": "a.pdf", "dst": "Books/A & B.pdf", "type": "book", "title": "A & B",
             "author": "X", "publisher": "", "date": "", "subject": "", "keywords": "",
             "isbn": "9780486248981", "issn": []}]


def test_render_html_is_self_contained_and_escapes():
    html = render_html(manifest(), [{"path": "a.pdf", "meta": {"title": "old"}}],
                       [{"src": "a.pdf", "dst": "Books/A & B.pdf", "ok": True, "problems": []}],
                       audit_clean(), generated_at="2026-12-12")
    assert html.lstrip().lower().startswith("<!doctype html>")
    assert "A &amp; B" in html                      # escaped
    assert "<style>" in html and "<script" not in html.lower()  # self-contained, no JS
    assert "9780486248981" in html
    assert "2026-12-12" in html
    assert "verified" in html.lower()
    assert "<th>Problem or reason</th>" in html     # a row without a problem shows its reason there


def test_render_html_marks_failures():
    ver = [{"src": "a.pdf", "dst": "Books/A & B.pdf", "ok": False,
            "problems": ["title mismatch: 'x' != 'y'"]}]
    audit = audit_clean()
    audit["outputs_missing"] = ["Books/A & B.pdf"]
    audit["problems"] = ["outputs_missing: 1"]
    html = render_html(manifest(), [], ver, audit, generated_at="2026-12-12")
    assert "FAILED" in html
    assert "title mismatch" in html
    assert "outputs_missing" in html
