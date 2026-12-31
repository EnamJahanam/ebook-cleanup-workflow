import json

import pikepdf
import pymupdf
import pytest

import scan_ids
from scan_ids import extract_ids, scan_pdf


def test_issn_requires_literal_prefix():
    assert extract_ids("ISSN 0737-8939")["issn"] == ["0737-8939"]
    assert extract_ids("call us: 0737-8939")["issn"] == []


def test_isbn_valid_and_invalid():
    ids = extract_ids("ISBN 978-0-486-24898-1 and junk 978-0-486-24898-2")
    assert ids["isbn"] == ["9780486248981"]


def test_no_ids():
    assert extract_ids("nothing here") == {"issn": [], "isbn": []}


@pytest.mark.parametrize("separator", ["\n", " "])
def test_two_isbns_and_a_retail_code(separator):
    text = separator.join(["9780486248981", "9783945749401", "4006381333931"])
    result = extract_ids(text, with_evidence=True)
    assert result["isbn"] == ["9780486248981", "9783945749401"]
    assert result["conflicts"]["isbn"] == result["isbn"]


def test_split_isbn_keeps_the_label_and_page():
    result = extract_ids("ISBN-13: 978-0-486-\n24898-1\nISSN 0737-8930", page=9, with_evidence=True)
    assert result["isbn"] == ["9780486248981"]
    assert result["issn"] == []
    assert result["evidence"] == [{"kind": "isbn", "value": "9780486248981", "page": 9,
                                   "line": 1, "label": "ISBN-13", "printed": "978-0-486-\n24898-1",
                                   "context": "ISBN-13: 978-0-486- 24898-1 ISSN 0737-8930",
                                   "context_kind": "unknown"}]


def test_labeled_identifier_formats_allow_print_edition_qualifiers():
    result = extract_ids("ISBN-13 978-0-486\n-24898-1\nISSN (Print): 0737-8939", with_evidence=True)
    assert result["isbn"] == ["9780486248981"]
    assert result["issn"] == ["0737-8939"]
    assert [row["label"] for row in result["evidence"]] == ["ISBN-13", "ISSN (Print)"]


def test_scan_pdf_limits_pages_and_binds_evidence_to_source(tmp_path):
    path = tmp_path / "sample.pdf"
    with pymupdf.open() as doc:
        for text in ("Copyright", "eISBN 9783945749401", "ISBN 9780486248981", "", "", ""):
            doc.new_page().insert_text((72, 72), text)
        doc.save(path)
    found = scan_pdf(path, 2)
    assert found["isbn"] == ["9783945749401"]
    assert found["evidence"][0]["page"] == 2
    assert found["evidence"][0]["source_sha256"] == found["source_sha256"]
    assert found["evidence"][0]["label"] == "eISBN"
    assert found["pages_inspected"] == 5 and found["truncated"]
    assert scan_pdf(path, 2, expected_sha256=found["source_sha256"]) == found
    with pytest.raises(ValueError, match="changed since inventory"):
        scan_pdf(path, 2, expected_sha256="0" * 64)


def test_context_is_local_and_bounded():
    text = "outside\n" + "a" * 500 + "\nISBN 9780486248981\n" + "b" * 500 + "\noutside"
    finding, = extract_ids(text, with_evidence=True)["evidence"]
    assert finding["context"] == "a" * 240 + " ISBN 9780486248981 " + "b" * 240


def pdf_with_text(tmp_path, pages, text):
    """A PDF of the given page count, with text on the 1-based pages named in text."""
    path = tmp_path / "book.pdf"
    with pymupdf.open() as doc:
        for number in range(1, pages + 1):
            doc.new_page().insert_text((72, 72), text.get(number, f"Page {number}"))
        doc.save(path)
    return path


def test_back_cover_isbn_is_found_in_a_long_book(tmp_path):
    result = scan_pdf(pdf_with_text(tmp_path, pages=60, text={60: "ISBN 978-0-486-24898-1"}))
    assert [(e["value"], e["page"]) for e in result["evidence"] if e["kind"] == "isbn"] == [("9780486248981", 60)]
    assert result["pages_inspected"] == 43 and result["truncated"] is True


def test_middle_pages_stay_unread(tmp_path):
    assert scan_pdf(pdf_with_text(tmp_path, pages=60, text={50: "ISBN 978-0-486-24898-1"}))["evidence"] == []


def test_short_book_pages_are_read_once(tmp_path):
    result = scan_pdf(pdf_with_text(tmp_path, pages=30, text={30: "ISBN 978-0-486-24898-1"}))
    assert len(result["evidence"]) == 1 and result["pages_inspected"] == 30 and result["truncated"] is False


def null_page_pdf(path):
    """Six pages, one of them an empty entry in the page tree. PyMuPDF counts 5 and cannot load the last."""
    whole = path.with_name("whole.tmp")
    with pymupdf.open() as doc:
        for number in range(6):
            doc.new_page().insert_text((30, 40), f"page {number}")
        doc.save(whole)
    with pikepdf.open(whole) as pdf:
        pdf.Root.Pages.Kids[4] = None
        pdf.save(path)
    whole.unlink()


def test_one_damaged_pdf_does_not_stop_the_scan(tmp_path):
    source = tmp_path / "in"; source.mkdir()
    null_page_pdf(source / "bad.pdf")
    with pymupdf.open() as doc:
        doc.new_page().insert_text((30, 40), "ISBN 9780486248981")
        doc.save(source / "good.pdf")
    inventory, ids = tmp_path / "inventory.json", tmp_path / "ids.json"
    inventory.write_text(json.dumps([{"path": n, "ext": ".pdf"} for n in ("bad.pdf", "good.pdf")]), encoding="utf-8")
    assert scan_ids.main([str(inventory), "--source", str(source), "-o", str(ids)]) == 1
    found = json.loads(ids.read_text(encoding="utf-8"))
    assert "page tree" in found["bad.pdf"]["error"] and "error" not in found["good.pdf"]
