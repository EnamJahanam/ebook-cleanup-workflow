from pathlib import Path
import shutil
import zipfile

import pymupdf as fitz
import pytest
import rarfile

from apply import apply_manifest
from comic_archive import open_archive, write_cbz
from comic_info import planned_tags, write_tag
from test_comic_archive import cbz, no_tool, picture, stored_rar
from verify import _compare_pdf_pages, verify_file, verify_manifest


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
    from metadata import write_pdf_meta
    write_pdf_meta(out / e["dst"], e)
    rows = verify_manifest([e], src, out)
    assert rows[0]["ok"], rows[0]["problems"]


def test_verify_invalid_isbn_fails(tmp_path):
    src, out, e = setup_clean(tmp_path)
    e["isbn"] = "n/a"
    rows = verify_manifest([e], src, out)
    assert not rows[0]["ok"]


def test_verify_epub_title_with_ampersand(tmp_path):
    from test_metadata_epub import make_epub
    src = tmp_path / "src"
    src.mkdir()
    epub = make_epub(src)
    e = {"src": epub.name, "dst": "Books/B.epub", "type": "book", "title": "A & B",
         "author": "", "publisher": "", "date": "", "subject": "", "keywords": "",
         "isbn": "", "issn": []}
    out = tmp_path / "out"
    apply_manifest([e], src, out, ebook_meta=None)
    rows = verify_manifest([e], src, out)
    assert rows[0]["ok"], rows[0]["problems"]


def test_requested_issn_must_be_present(tmp_path):
    source, output, row = setup_clean(tmp_path)
    row["issn"] = ["0737-8939"]
    result = verify_manifest([row], source, output)[0]
    assert not result["ok"]
    assert any("issn" in p.casefold() for p in result["problems"])


def test_pdf_changed_visible_content_fails_with_same_title_and_page_count(tmp_path):
    src, out, entry = setup_clean(tmp_path)
    with fitz.open(out / entry["dst"]) as doc:
        doc[0].draw_rect(fitz.Rect(30, 30, 100, 100), fill=(0, 0, 0))
        doc.saveIncr()
    row = verify_manifest([entry], src, out)[0]
    assert not row["ok"]
    assert any("render" in problem.lower() for problem in row["problems"])


def test_pdf_changed_invisible_text_fails_independently(tmp_path):
    src, out, entry = setup_clean(tmp_path)
    with fitz.open(out / entry["dst"]) as doc:
        doc[0].insert_text((72, 72), "Invisible", render_mode=3)
        doc.saveIncr()
    row = verify_manifest([entry], src, out)[0]
    assert not row["ok"]
    assert any("text layer" in problem.lower() for problem in row["problems"])
    assert all("render" not in problem.lower() for problem in row["problems"])


def test_pdf_isbn_must_be_in_parsed_fields(tmp_path):
    import pikepdf

    src, out, entry = setup_clean(tmp_path)
    dst = out / entry["dst"]
    with pikepdf.open(dst, allow_overwriting_input=True) as pdf:
        pdf.docinfo["/Subject"] = "ISBN 9780486248981"
        pdf.save(dst)
    row = verify_manifest([dict(entry, isbn="9780486248981")], src, out)[0]
    assert not row["ok"]
    assert any("isbn" in problem.lower() for problem in row["problems"])


def test_pdf_missing_or_conflicting_xmp_fails(tmp_path):
    import pikepdf

    src, out, entry = setup_clean(tmp_path)
    dst = out / entry["dst"]
    with pikepdf.open(dst, allow_overwriting_input=True) as pdf:
        with pdf.open_metadata(update_docinfo=False) as xmp:
            xmp["dc:title"] = "Conflicting title"
        pdf.save(dst)
    result = verify_manifest([entry], src, out)[0]
    assert not result["ok"]
    assert any("xmp" in problem.lower() for problem in result["problems"])


def test_pdf_rejects_conflicting_xmp_isbn_alongside_the_expected_number(tmp_path):
    import pikepdf

    from metadata import write_pdf_meta

    src, out, entry = setup_clean(tmp_path)
    dst = out / entry["dst"]
    tagged = dict(entry, isbn="9780486248981")
    write_pdf_meta(dst, tagged)
    with pikepdf.open(dst, allow_overwriting_input=True) as pdf:
        with pdf.open_metadata(update_docinfo=False) as xmp:
            xmp["xmp:Identifier"] = {"urn:isbn:9780486248981", "urn:isbn:9783945749401"}
        pdf.save(dst)
    result = verify_file(src / entry["src"], dst, tagged)
    assert not result["ok"]
    assert result["field_status"]["isbn"] == "failed"


def test_pdf_issn_requires_literal_marker_in_both_stores(tmp_path):
    import pikepdf

    from metadata import write_pdf_meta

    src, out, entry = setup_clean(tmp_path)
    dst = out / entry["dst"]
    tagged = dict(entry, issn=["0737-8939"])
    write_pdf_meta(dst, tagged)
    with pikepdf.open(dst, allow_overwriting_input=True) as pdf:
        with pdf.open_metadata(update_docinfo=False) as xmp:
            xmp["pdf:Keywords"] = "ISSN  0737-8939"
        pdf.save(dst)
    result = verify_file(src / entry["src"], dst, tagged)
    assert not result["ok"]
    assert result["field_status"]["issn"] == "failed"


def test_pdf_middle_pages_cannot_be_swapped(tmp_path):
    from metadata import write_pdf_meta

    original, target = tmp_path / "original.pdf", tmp_path / "target.pdf"
    with fitz.open() as doc:
        for index in range(4):
            page = doc.new_page()
            page.insert_text((72, 72), str(index))
        doc.save(original)
    shutil.copyfile(original, target)
    row = {"title": "Book", "author": "Zoë; René"}
    write_pdf_meta(target, row)
    assert verify_file(original, target, row)["ok"]
    with fitz.open(target) as doc:
        doc.select([0, 2, 1, 3])
        doc.saveIncr()
    result = verify_file(original, target, row)
    assert not result["ok"]
    assert "page 2 rendering changed" in result["problems"]
    assert "page 3 text layer changed" in result["problems"]


RED, BLUE = bytes([255, 0, 0, 128, 0, 0]), bytes([0, 0, 255, 0, 0, 128])


def _pictures(path, *palettes):
    """One page per (number, colours): a picture that keeps its colours in the spare object of that number."""
    with fitz.open() as doc:
        spare = [doc.get_new_xref() for _ in range(3)]
        for index, (number, colours) in enumerate(palettes):
            image = fitz.Pixmap(fitz.csGRAY, 2, 1, bytes([index, 1 - index]), False)
            xref = doc.new_page(width=100, height=100).insert_image(fitz.Rect(10, 10, 90, 90), pixmap=image)
            doc.update_object(spare[number], "<<>>")
            doc.update_stream(spare[number], colours, new=True)
            doc.xref_set_key(xref, "ColorSpace", f"[/Indexed/DeviceRGB 1 {spare[number]} 0 R]")
        doc.save(path)


def _fonts(path, letter):
    """A page whose font is written inside the page and names its letters in a separate object."""
    with fitz.open() as doc:
        page = doc.new_page()
        page.insert_text((72, 72), "A")
        names = doc.get_new_xref()
        doc.update_object(names, f"<</Type/Encoding/Differences[65/{letter}]>>")
        doc.xref_set_key(page.xref, "Resources", "<</Font<</helv<</Type/Font/Subtype/Type1"
                         f"/BaseFont/Helvetica/Encoding {names} 0 R>>>>>>")
        doc.save(path)


def _page_problems(before, after):
    result = {"content_checks": {}, "problems": []}
    _compare_pdf_pages(before, after, result)
    return result["problems"]


def test_pdf_renumbered_colours_are_not_a_change(tmp_path):
    # Saving renumbers objects, so one number can mean different colours in the two open files.
    before, after = tmp_path / "before.pdf", tmp_path / "after.pdf"
    _pictures(before, (0, RED), (1, BLUE))
    _pictures(after, (1, RED), (2, BLUE))
    assert _page_problems(before, after) == []


def test_pdf_changed_colours_are_found_when_the_numbers_match(tmp_path):
    before, after = tmp_path / "before.pdf", tmp_path / "after.pdf"
    _pictures(before, (0, RED))
    _pictures(after, (0, BLUE))
    assert _page_problems(before, after) == ["page 1 rendering changed"]


def test_pdf_changed_font_is_found_when_the_numbers_match(tmp_path):
    before, after = tmp_path / "before.pdf", tmp_path / "after.pdf"
    for path, letter in ((before, "A"), (after, "B")):
        _fonts(path, letter)
        with fitz.open(path) as doc:
            assert doc[0].get_text().strip() == letter
    assert _page_problems(before, after) == ["page 1 rendering changed", "page 1 text layer changed"]


def test_pdf_cache_is_emptied_once_for_each_page_of_each_file(tmp_path, monkeypatch):
    # Every time costs: a large font or picture that all pages share is then loaded again.
    before, after, steps = tmp_path / "before.pdf", tmp_path / "after.pdf", []
    for path in (before, after):
        _pictures(path, (0, RED), (1, BLUE))
    monkeypatch.setattr("verify._render_digest",
                        lambda page: steps.append((Path(page.parent.name).stem, page.number)) or "")
    monkeypatch.setattr(fitz.TOOLS, "store_shrink", steps.append)
    assert _page_problems(before, after) == []
    assert steps == [100, ("before", 0), 100, ("after", 0), 100, ("before", 1), 100, ("after", 1)]


def _type3_font(doc, glyph):
    """A font of small drawings, without a name and without resources of its own. Browsers write such fonts."""
    font, letter = doc.get_new_xref(), doc.get_new_xref()
    doc.update_object(letter, "<<>>")
    doc.update_stream(letter, glyph, new=True)
    doc.update_object(font, "<</Type/Font/Subtype/Type3/FontBBox[0 0 1000 1000]/FontMatrix[.001 0 0 .001 0 0]"
                      f"/CharProcs<</a {letter} 0 R>>/Encoding<</Differences[97/a]>>"
                      "/FirstChar 97/LastChar 97/Widths[1000]>>")
    return font


def test_pdf_new_object_number_of_a_font_without_a_name_is_not_a_change(tmp_path):
    from metadata import write_pdf_meta

    original, target, row = tmp_path / "original.pdf", tmp_path / "target.pdf", {"title": "New title"}
    with fitz.open() as doc:
        page = doc.new_page(width=100, height=100)
        font = _type3_font(doc, b"1000 0 d0 0 0 800 800 re f")
        doc.xref_set_key(page.xref, "Resources", f"<</Font<</F {font} 0 R>>>>")
        content = doc.get_new_xref()
        doc.update_object(content, "<<>>")
        doc.update_stream(content, b"BT /F 60 Tf 20 20 Td (a) Tj ET", new=True)
        doc.xref_set_key(page.xref, "Contents", f"{content} 0 R")
        doc.save(original)
    shutil.copyfile(original, target)
    write_pdf_meta(target, row)
    names = []
    for path in (original, target):
        with fitz.open(path) as doc:
            names += [span["font"] for span in doc[0].get_texttrace()]
    assert len(set(names)) == 2, names      # MuPDF names the font after its number, and the new file has new numbers
    result = verify_file(original, target, row)
    assert result["ok"], result["problems"]


def test_pdf_changed_picture_is_found_in_a_font_that_borrows_it_from_the_page(tmp_path):
    # MuPDF keeps the resources of the first page that used such a font, so every page needs an empty cache.
    before, after = tmp_path / "before.pdf", tmp_path / "after.pdf"
    for path, colours in ((before, (RED, BLUE)), (after, (RED, RED))):
        with fitz.open() as doc:
            font = _type3_font(doc, b"1000 0 d0 800 0 0 800 0 0 cm /Im Do")
            for colour in colours:
                page = doc.new_page(width=100, height=100)
                image = page.insert_image(page.rect, pixmap=fitz.Pixmap(fitz.csRGB, 1, 1, colour[:3], False))
                doc.xref_set_key(page.xref, "Resources", f"<</Font<</F {font} 0 R>>/XObject<</Im {image} 0 R>>>>")
                doc.update_stream(page.get_contents()[0], b"BT /F 60 Tf 20 20 Td (a) Tj ET")
            doc.save(path)
    assert _page_problems(before, after) == ["page 2 rendering changed"]


def test_pdf_image_only_with_rotated_oversized_page(tmp_path):
    from metadata import write_pdf_meta

    original, target = tmp_path / "image.pdf", tmp_path / "target.pdf"
    # This synthetic grayscale pixmap exercises decoding without an extractable text layer.
    image = fitz.Pixmap(fitz.csGRAY, 6, 6, bytes([160] * 36), False)
    with fitz.open() as doc:
        page = doc.new_page(width=1536, height=123)
        page.insert_image(fitz.Rect(0, 0, 1536, 123), pixmap=image)
        page.set_rotation(90)
        doc.save(original)
    shutil.copyfile(original, target)
    row = {"title": "Image only"}
    write_pdf_meta(target, row)
    result = verify_file(original, target, row)
    assert result["ok"], result["problems"]
    assert result["content_checks"]["pdf_pages"][0]["geometry"] == "confirmed"


@pytest.mark.parametrize("user_password", ["", "locked"])
def test_pdf_empty_password_is_readable_but_locked_is_not(tmp_path, user_password):
    from metadata import write_pdf_meta

    original, target = tmp_path / "protected.pdf", tmp_path / "target.pdf"
    with fitz.open() as doc:
        doc.new_page()
        doc.save(original, encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw=user_password)
    shutil.copyfile(original, target)
    if user_password:
        assert not verify_file(original, target, {})["ok"]
    else:
        row = {"title": "Accessible"}
        write_pdf_meta(target, row)
        result = verify_file(original, target, row)
        assert result["ok"], result["problems"]


def test_epub_full_title_and_reading_resources(tmp_path):
    import shutil
    import zipfile

    from metadata import write_epub_meta
    from test_metadata_epub import make_epub

    source, output = tmp_path / "src", tmp_path / "out"
    source.mkdir()
    output.mkdir()
    book = make_epub(source)
    target = output / book.name
    shutil.copyfile(book, target)
    write_epub_meta(target, {"title": "Atlas: Europe"})
    row = {"src": book.name, "dst": book.name, "title": "Atlas: Asia"}
    assert not verify_manifest([row], source, output)[0]["ok"]
    row["title"] = "Atlas: Europe"
    assert verify_manifest([row], source, output)[0]["ok"]
    with zipfile.ZipFile(target) as archive:
        entries = [(info, archive.read(info)) for info in archive.infolist()]
    with zipfile.ZipFile(target, "w") as archive:
        for info, contents in entries:
            archive.writestr(info, b"changed image" if info.filename.endswith("art.png") else contents)
    result = verify_manifest([row], source, output)[0]
    assert not result["ok"]
    assert any("art.png" in problem for problem in result["problems"])
    with zipfile.ZipFile(target, "w") as archive:
        for info, contents in entries:
            if not info.filename.endswith("chapter.xhtml"):
                archive.writestr(info, contents)
    assert not verify_manifest([row], source, output)[0]["ok"]


def test_verify_rejects_removals_unless_approved_per_store(tmp_path):
    from metadata import write_pdf_meta
    from test_metadata_pdf import make_pdf

    src = make_pdf(tmp_path)
    dst = tmp_path / "out.pdf"
    write_pdf_meta(src, {"keywords": "private; ISSN 0317-8471"})
    shutil.copyfile(src, dst)
    write_pdf_meta(dst, {"keywords": "T3"})
    result = verify_file(src, dst, {"keywords": "T3", "keyword_mode": "merge"})
    assert not result["ok"]
    assert result["field_status"]["issn"] == result["field_status"]["keywords"] == "failed"
    result = verify_file(src, dst, {"keywords": "T3", "keyword_mode": "replace"})
    assert result["ok"]
    for store in ("Info", "XMP"):
        changes = result["keyword_changes"][store]
        assert changes["removed"] == ["private", "ISSN 0317-8471"] and changes["added"] == ["T3"]
        assert changes["issn_removed"] == ["0317-8471"]


ROW = {"src": "a.cbz", "dst": "Comics/Saga - Issue 012 (2016).cbz", "action": "clean", "type": "comic",
       "title": "Saga - Issue 012 (2016)", "author": "Brian K. Vaughan", "publisher": "Image"}
OLD_TAG = b"<ComicInfo><Series>Old</Series><Summary>Kept.</Summary><Vendor>x</Vendor></ComicInfo>"

def comic_pair(tmp_path, source_entries, row=ROW, name="a.cbz", data=None):
    src = tmp_path / name
    src.write_bytes(data) if data else cbz(src, source_entries)
    dst = tmp_path / "out.cbz"
    with open_archive(src) as archive:
        old = archive.read(archive.tag) if archive.tag else None
        write_cbz(archive, dst, write_tag(old, planned_tags(row)))
    return src, dst

def rewrite(dst, change):
    """Rebuild the output zip with one deliberate fault."""
    with zipfile.ZipFile(dst) as archive:
        entries = [(info.filename, archive.read(info)) for info in archive.infolist()]
    dst.unlink()
    cbz(dst, change(entries))

PAGES = [("p1.png", picture((1, 1, 1))), ("p2.png", picture((2, 2, 2))), ("ComicInfo.xml", OLD_TAG), ("Thumbs.db", b"t")]

def test_a_cleaned_comic_archive_verifies(tmp_path):
    src, dst = comic_pair(tmp_path, PAGES)
    result = verify_file(src, dst, ROW)
    assert result["ok"] and result["outcome"] == "verified", result["problems"]
    assert result["field_status"] == {"title": "confirmed", "author": "confirmed", "publisher": "confirmed",
                                      "date": "skipped", "subject": "skipped", "keywords": "skipped",
                                      "isbn": "skipped", "issn": "skipped"}
    assert result["content_checks"]["comic_entries"] == 3 and result["content_checks"]["comic_pages"] == [2, 2]
    assert result["observed_before"]["title"] == "Old" and result["observed_after"]["title"] == "Saga"
    assert result["observed_after"]["comic_info"]["Summary"] == "Kept."

def test_a_stored_rar_verifies_against_its_zip(tmp_path, monkeypatch):
    monkeypatch.setattr(rarfile, "tool_setup", no_tool)
    src, dst = comic_pair(tmp_path, None, name="a.cbr", data=stored_rar(PAGES[:2]))
    assert verify_file(src, dst, dict(ROW, src="a.cbr"))["ok"]

@pytest.mark.parametrize("fault, problem", [
    (lambda e: [(n, d + b"x" if n == "p2.png" else d) for n, d in e], "comic entry changed: p2.png"),
    (lambda e: [x for x in e if x[0] != "Thumbs.db"], "comic entry missing: Thumbs.db"),
    (lambda e: [e[1], e[0], *e[2:]], "comic entries are in a different order"),
    (lambda e: [("extra.png", b"x"), *e], "comic entry added: extra.png"),
    (lambda e: [x for x in e if x[0] != "ComicInfo.xml"], "output has no top-level ComicInfo.xml"),
    (lambda e: [(n, d.replace(b"Saga", b"Sago") if n == "ComicInfo.xml" else d) for n, d in e], "ComicInfo title mismatch"),
    (lambda e: [(n, d.replace(b"<Vendor>x</Vendor>", b"") if n == "ComicInfo.xml" else d) for n, d in e],
     "ComicInfo.xml fields this tool does not set changed")])
def test_a_faulty_comic_output_fails(tmp_path, fault, problem):
    src, dst = comic_pair(tmp_path, PAGES)
    rewrite(dst, fault)
    result = verify_file(src, dst, ROW)
    assert not result["ok"] and any(problem in text for text in result["problems"]), result["problems"]

def test_formats_must_still_match_outside_the_one_exception(tmp_path):
    row = dict(ROW, src="a.cbr")
    src, dst = comic_pair(tmp_path, PAGES, row, name="a.cbr")        # a zip inside, named .cbr
    assert verify_file(src, dst, row)["ok"]
    assert "source and output ebook formats differ" in verify_file(src, dst, dict(row, action="copy_only"))["problems"]
    renamed = dst.with_suffix(".cbr"); dst.rename(renamed)
    assert "source and output ebook formats differ" in verify_file(src, renamed, row)["problems"]

def test_a_byte_copy_named_cbz_is_not_a_conversion(tmp_path, monkeypatch):
    monkeypatch.setattr(rarfile, "tool_setup", no_tool)
    src = tmp_path / "a.cbr"; src.write_bytes(stored_rar(PAGES[:2]))
    dst = tmp_path / "out.cbz"; dst.write_bytes(src.read_bytes())
    assert "output is not a zip" in verify_file(src, dst, dict(ROW, src="a.cbr"))["problems"]


def test_an_output_that_gains_a_second_writer_fails(tmp_path):
    src, dst = comic_pair(tmp_path, PAGES)
    rewrite(dst, lambda e: [(n, d.replace(b"</ComicInfo>", b"<Writer>Someone Else</Writer></ComicInfo>")
                             if n == "ComicInfo.xml" else d) for n, d in e])
    result = verify_file(src, dst, ROW)
    assert not result["ok"] and "ComicInfo.xml fields this tool does not set changed" in result["problems"]

def test_a_source_with_two_writers_keeps_the_second(tmp_path):
    two = b"<ComicInfo><Writer>Old</Writer><Writer>Second</Writer></ComicInfo>"
    src, dst = comic_pair(tmp_path, [PAGES[0], ("ComicInfo.xml", two)])
    result = verify_file(src, dst, ROW)
    assert result["ok"], result["problems"]
    with zipfile.ZipFile(dst) as archive:
        assert b"<Writer>Second</Writer>" in archive.read("ComicInfo.xml")
