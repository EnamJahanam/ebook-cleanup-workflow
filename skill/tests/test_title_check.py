import zipfile

import pymupdf
import pytest

from test_metadata_epub import CONTAINER
from title_check import (check_book, check_comic, check_magazine, check_row, comic_parts, epub_pages_text,
                         find_run, find_words, pdf_pages_text, readings, unproven)

COVER = [(1, "cover"), (2, "THE ART OF\nElectronics\nThird Edition\nPaul Horowitz")]


def test_title_found_across_line_break_and_case():
    assert find_run("The Art of Electronics", COVER) == 2


def test_title_needs_whole_words():
    assert find_run("Art", [(1, "Party time")]) is None
    assert find_run("", COVER) is None and find_run("?!", COVER) is None


def test_ligature_in_page_text():
    assert find_run("The Office", [(1, "The O\ufb03ce")]) == 1


def test_script_without_spaces_matches_inside_a_line():
    assert find_run("東京", [(1, "東京の本")]) == 1
    assert find_run("東京", [(1, "京都の本")]) is None


def test_author_words_in_any_order():
    assert find_words("John Smith", [(1, "SMITH, John")]) == 1
    assert find_words("J. R. R. Tolkien", [(3, "by JRR Tolkien")]) == 3
    assert find_words("John Smith", [(1, "John"), (2, "Smith")]) is None
    assert find_words("X", [(1, "X marks the spot")]) is None


def test_book_fields_and_sources():
    row = {"src": "a.pdf", "dst": "Books/Paul Horowitz - The Art of Electronics.pdf",
           "title": "The Art of Electronics: Third Edition",
           "authors": ["Paul Horowitz", "Winfield Hill"]}
    fields = check_book(row, COVER, [(1, "Winfield Hill"), (2, "The Art of Electronics")])
    assert [(f["field"], f["value"], f["status"], f.get("page")) for f in fields] == [
        ("title", "The Art of Electronics", "book_text", 2),      # book text wins over the reading
        ("subtitle", "Third Edition", "book_text", 2),
        ("author", "Paul Horowitz", "book_text", 2),
        ("author", "Winfield Hill", "ai_reading", 1),
        ("file_name", "Paul Horowitz - The Art of Electronics", "matches", None)]


def test_epub_components_keep_a_colon_in_the_main_title():
    row = {"src": "a.epub", "dst": "Books/Rome_ A History.epub", "title": "Rome: A History: Volume 1",
           "main_title": "Rome: A History", "subtitle": "Volume 1", "author": ""}
    fields = check_book(row, [(1, "ROME: A HISTORY")], [])
    assert [(f["field"], f["status"]) for f in fields] == [
        ("title", "book_text"), ("subtitle", "not_found"), ("file_name", "matches")]


def test_file_name_must_carry_title_and_one_author():
    row = {"src": "a.pdf", "dst": "Books/Someone Else - Other Book.pdf", "title": "Dune", "author": "Frank Herbert"}
    assert check_book(row, [(1, "Dune Frank Herbert")], [])[-1]["status"] == "differs"


def statuses(fields):
    return {f["field"]: f["status"] for f in fields}


def test_magazine_parts_are_checked_separately():
    row = {"src": "t3.pdf", "dst": "Magazines/T3 - October 2016 (UK).pdf", "title": "T3 - October 2016 (UK)"}
    assert statuses(check_magazine(row, [(4, "Published Oct 2016")], [(1, "T3")])) == {
        "masthead": "ai_reading", "date": "book_text", "file_name": "matches"}   # no region field, no issue field
    assert statuses(check_magazine(row, [(1, "T3"), (4, "2016")], []))["date"] == "not_found"


def test_magazine_issue_number_needs_an_issue_pattern():
    row = {"src": "r.pdf", "dst": "Magazines/RasPi - Issue 25 (2016, UK).pdf", "title": "RasPi - Issue 25 (2016, UK)"}
    assert statuses(check_magazine(row, [(1, "RasPi"), (3, "No. 25 2016")], []))["issue_number"] == "book_text"
    assert statuses(check_magazine(row, [(1, "RasPi 25 2016")], []))["issue_number"] == "not_found"


def test_comic_name_forms():
    assert comic_parts("Saga - Issue 012 (2016)") == {"series": "Saga", "kind": "issue", "number": 12, "year": 2016}
    assert comic_parts("Maus - Volume 01") == {"series": "Maus", "kind": "volume", "number": 1, "year": None}
    assert comic_parts("Watchmen (1987)") == {"series": "Watchmen", "kind": None, "number": None, "year": 1987}


def test_comic_number_by_pattern_or_beside_the_series_name():
    row = {"src": "s.pdf", "dst": "Comics/Saga - Issue 012 (2016).pdf", "title": "Saga - Issue 012 (2016)", "type": "comic"}
    assert statuses(check_comic(row, [], [(1, "SAGA\n12"), (2, "(c) 2016 Image Comics")])) == {
        "series": "ai_reading", "number": "ai_reading", "year": "ai_reading", "file_name": "matches"}
    assert statuses(check_comic(row, [], [(1, "SAGA"), (2, "page 12")]))["number"] == "not_found"
    assert statuses(check_comic(row, [], [(1, "SAGA"), (2, "#12")]))["number"] == "ai_reading"


def test_check_row_picks_the_kind_and_skips_other_rows():
    base = {"src": "a.pdf", "dst": "Books/A.pdf", "title": "A", "author": ""}
    assert check_row(dict(base, action="review"), [], []) is None
    assert check_row(dict(base, action="clean", src="a.mobi"), [], []) is None
    assert check_row(dict(base, action="clean"), [], [])["kind"] == "book"            # no type
    assert check_row(dict(base, action="clean", type="unknown"), [], [])["kind"] == "book"
    assert check_row(dict(base, action="clean", type="comic"), [], [])["kind"] == "comic"


def test_unproven_names_each_failing_field():
    check = {"src": "a.pdf", "kind": "book", "fields": [
        {"field": "title", "value": "A", "status": "book_text", "page": 1},
        {"field": "author", "value": "Ann Lee", "status": "not_found", "page": None},
        {"field": "file_name", "value": "x", "status": "differs"}]}
    assert unproven(check) == ["author Ann Lee", "file_name"]


def numbered_pdf(path, count, password=None):
    with pymupdf.open() as doc:
        for n in range(1, count + 1):
            doc.new_page().insert_text((30, 40), f"page {n}")
        doc.save(path, **({"encryption": pymupdf.PDF_ENCRYPT_AES_256, "user_pw": password} if password else {}))
    return path


def epub_with_sections(tmp_path, bodies):
    """An EPUB with one XHTML spine member per body, each body written as given."""
    items = "".join(f'<item id="s{n}" href="s{n}.xhtml" media-type="application/xhtml+xml"/>'
                    for n in range(1, len(bodies) + 1))
    spine = "".join(f'<itemref idref="s{n}"/>' for n in range(1, len(bodies) + 1))
    opf = ('<?xml version="1.0" encoding="utf-8"?>'
           '<package xmlns="http://www.idpf.org/2007/opf" unique-identifier="uid" version="2.0">'
           '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>T</dc:title>'
           '<dc:identifier id="uid">abc</dc:identifier><dc:language>en</dc:language></metadata>'
           f'<manifest>{items}</manifest><spine>{spine}</spine></package>')
    path = tmp_path / "sections.epub"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", CONTAINER)
        z.writestr("OPS/main.opf", opf)
        for n, body in enumerate(bodies, 1):
            z.writestr(f"OPS/s{n}.xhtml", '<?xml version="1.0" encoding="utf-8"?>'
                       f'<html xmlns="http://www.w3.org/1999/xhtml"><body>{body}</body></html>')
    return path


def test_pdf_reads_first_ten_and_last_three(tmp_path):
    pages = pdf_pages_text(numbered_pdf(tmp_path / "a.pdf", 20))
    assert [(n, text.strip()) for n, text in pages] == [(n, f"page {n}") for n in [*range(1, 11), 18, 19, 20]]


def test_short_pdf_reads_each_page_once(tmp_path):
    assert [n for n, _ in pdf_pages_text(numbered_pdf(tmp_path / "a.pdf", 1))] == [1]
    assert [n for n, _ in pdf_pages_text(numbered_pdf(tmp_path / "b.pdf", 12))] == list(range(1, 13))


def test_protected_pdf_is_refused(tmp_path):
    with pytest.raises(ValueError, match="password protected"):
        pdf_pages_text(numbered_pdf(tmp_path / "a.pdf", 2, password="x"))


def test_epub_reads_first_five_and_last_three_sections(tmp_path):
    book = epub_with_sections(tmp_path, [f"<p>section {n}</p>" for n in range(1, 10)])
    assert [(n, text.strip()) for n, text in epub_pages_text(book)] == [
        (n, f"section {n}") for n in [1, 2, 3, 4, 5, 7, 8, 9]]


def test_broken_or_picture_only_section_is_empty_text(tmp_path):
    book = epub_with_sections(tmp_path, ["<p>Dune", '<img src="cover.jpg"/><script>x</script>', "<p>Frank Herbert</p>"])
    assert [text.strip() for _, text in epub_pages_text(book)] == ["Dune", "", "Frank Herbert"]


def test_readings_come_from_cited_pages():
    row = {"src": "a.pdf", "evidence": [{"source": "filename", "value": "a"},
           {"source": "rendered_page", "page": 2, "text": "SAGA\n12"}, {"source": "rendered_page", "page": 3},
           {"source": "rendered_page", "page": 4, "text": "  "}]}
    assert readings(row) == [(2, "SAGA\n12")]
    row["evidence"].append({"source": "rendered_page", "page": 5, "text": 7})
    with pytest.raises(ValueError, match="page reading must be text: a.pdf page 5"):
        readings(row)


def test_readings_ignore_evidence_that_is_not_a_citation():
    assert readings({"src": "a.pdf", "evidence": None}) == []
    assert readings({"src": "a.pdf", "evidence": ["note", 3, {"source": "rendered_page", "page": 1, "text": "DUNE"}]}) == [(1, "DUNE")]
