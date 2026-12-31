import zipfile

import pytest
from lxml import etree as ET

from metadata import read_epub_meta, trial_write, write_epub_meta, write_kindle_meta

OPF = '''<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" unique-identifier="uuid_id" version="2.0">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:opf="http://www.idpf.org/2007/opf">
<dc:title>Old Title</dc:title><dc:creator>Old Author</dc:creator>
<dc:identifier id="uuid_id">abc-123</dc:identifier><dc:language>en</dc:language>
</metadata><manifest><item id="chapter" href="chapter.xhtml" media-type="application/xhtml+xml"/>
<item id="asset" href="art.png" media-type="image/png"/></manifest>
<spine><itemref idref="chapter"/></spine></package>'''

CONTAINER = '''<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0">
<rootfiles><rootfile full-path="OPS/main.opf" media-type="application/oebps-package+xml"/>
</rootfiles></container>'''

CHAPTER = '<html xmlns="http://www.w3.org/1999/xhtml"><body><p>Reading content</p></body></html>'


def make_epub(tmp_path, opf=OPF, container=CONTAINER):
    p = tmp_path / "in.epub"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", container)
        z.writestr("decoy.opf", OPF.replace("Old Title", "Decoy Title"))
        z.writestr("OPS/main.opf", opf)
        z.writestr("OPS/chapter.xhtml", CHAPTER)
        image = zipfile.ZipInfo("OPS/art.png", (2024, 3, 1, 12, 30, 0))
        image.comment = b"artwork"
        image.external_attr = 0o644 << 16
        z.writestr(image, b"image data")
        z.comment = b"book comment"
    return p


def test_epub_roundtrip(tmp_path):
    p = make_epub(tmp_path)
    write_epub_meta(p, {"title": "New Title", "author": "New Author",
                        "publisher": "Pub", "date": "2016-03", "subject": "Sub",
                        "isbn": "9783945749401"})
    m = read_epub_meta(p)
    assert m["title"] == ["New Title"]
    assert m["creator"] == ["New Author"]
    assert m["publisher"] == ["Pub"]
    assert any("9783945749401" in i for i in m["identifier"])
    with zipfile.ZipFile(p) as z:
        assert z.namelist()[0] == "mimetype"          # mimetype stays first
        assert z.getinfo("mimetype").compress_type == zipfile.ZIP_STORED
        assert z.read("OPS/chapter.xhtml").decode() == CHAPTER
        assert b"Decoy Title" in z.read("decoy.opf")
        assert z.comment == b"book comment"
        assert z.getinfo("OPS/art.png").comment == b"artwork"
        assert z.getinfo("OPS/art.png").external_attr == 0o644 << 16


def test_kindle_meta_missing_tool_copies_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr("metadata.shutil.which", lambda executable: None)
    p = tmp_path / "x.azw3"
    p.write_bytes(b"not really azw3")
    before = p.read_bytes()
    assert write_kindle_meta(p, {"title": "T", "author": "A"}, None) is False
    assert p.read_bytes() == before                    # untouched, no crash


def test_epub_replaces_all_creators(tmp_path):
    p = make_epub(tmp_path, OPF.replace(
        "<dc:creator>Old Author</dc:creator>",
        "<dc:creator>Old Author</dc:creator><dc:creator>Co Author</dc:creator>"))
    write_epub_meta(p, {"title": "T", "author": "New Author", "publisher": "",
                        "date": "", "subject": "", "isbn": ""})
    assert read_epub_meta(p)["creator"] == ["New Author"]


def test_epub_single_isbn_identifier_after_rewrite(tmp_path):
    p = make_epub(tmp_path)
    e = {"title": "T", "author": "A", "publisher": "", "date": "",
         "subject": "", "isbn": "9783945749401"}
    write_epub_meta(p, e)
    write_epub_meta(p, e)
    identifiers = read_epub_meta(p)["identifier"]
    assert sum("9783945749401" in i for i in identifiers) == 1


def test_epub3_preserves_creator_ids_roles_refinements_and_subtitle(tmp_path):
    opf = OPF.replace('version="2.0"', 'version="3.0"').replace(
        "<dc:title>Old Title</dc:title><dc:creator>Old Author</dc:creator>",
        '<dc:title id="main">Old Title</dc:title><dc:title id="sub">Europe</dc:title>'
        '<meta refines="#main" property="title-type">main</meta>'
        '<meta refines="#sub" property="title-type">subtitle</meta>'
        '<dc:creator id="a">Old Author</dc:creator><dc:creator id="b">Co Author</dc:creator>'
        '<dc:creator id="c">Illustrator</dc:creator>'
        '<meta refines="#a" property="role" scheme="marc:relators">aut</meta>'
        '<meta refines="#b" property="file-as">Author, Co</meta>'
        '<meta refines="#c" property="role" scheme="marc:relators">ill</meta>')
    p = make_epub(tmp_path, opf)
    write_epub_meta(p, {"title": "Atlas: Europe", "author": "Zoë; Co Author"})
    with zipfile.ZipFile(p) as z:
        package = z.read("OPS/main.opf").decode()
    assert '<dc:title id="main">Atlas</dc:title>' in package
    assert '<dc:title id="sub">Europe</dc:title>' in package
    assert '<dc:creator id="a">Zoë</dc:creator>' in package
    assert '<dc:creator id="b">Co Author</dc:creator>' in package
    assert '<dc:creator id="c">Illustrator</dc:creator>' in package
    assert '<meta refines="#c" property="role" scheme="marc:relators">ill</meta>' in package
    root = ET.fromstring(package.encode())
    modified = root.find('.//{http://www.idpf.org/2007/opf}meta[@property="dcterms:modified"]')
    assert modified is not None and modified.text.endswith("Z")

    from shutil import copyfile

    from verify import verify_file

    target = p.with_name("tagged.epub")
    copyfile(p, target)
    original = make_epub(tmp_path, opf)
    result = verify_file(original, target, {"title": "Atlas: Europe", "author": "Zoë; Co Author"})
    assert result["ok"], result["problems"]
    assert result["observed_after"]["subtitle"] == "Europe"
    raw = read_epub_meta(original)
    assert raw["primary_title"] == "Old Title: Europe"
    assert raw["authors"] == ["Old Author", "Co Author"]
    assert raw["creator"] == ["Old Author", "Co Author", "Illustrator"]


def test_invalid_container_fails_without_changing_the_archive(tmp_path):
    book = make_epub(tmp_path, container="<container/>")
    before = book.read_bytes()
    with pytest.raises(ValueError, match="container"):
        write_epub_meta(book, {"title": "New"})
    assert book.read_bytes() == before


def test_epub_multiple_renditions_require_explicit_selection(tmp_path):
    container = CONTAINER.replace("</rootfiles>",
        '<rootfile full-path="OPS/alternate.opf" media-type="application/oebps-package+xml"/></rootfiles>')
    book = make_epub(tmp_path, container=container)
    with zipfile.ZipFile(book, "a") as archive:
        archive.writestr("OPS/alternate.opf", OPF.replace("Old Title", "Another Rendition"))
    with pytest.raises(ValueError, match="ambiguous"):
        read_epub_meta(book)
    write_epub_meta(book, {"title": "Tagged", "epub_rootfile": "OPS/main.opf"})
    assert read_epub_meta(book, "OPS/main.opf")["title"] == ["Tagged"]
    assert read_epub_meta(book, "OPS/alternate.opf")["title"] == ["Another Rendition"]


def test_epub_creator_ids_cannot_be_dropped_ambiguously(tmp_path):
    opf = OPF.replace("<dc:creator>Old Author</dc:creator>",
                     '<dc:creator id="a">Old Author</dc:creator><dc:creator id="b">Co Author</dc:creator>')
    book = make_epub(tmp_path, opf)
    before = book.read_bytes()
    with pytest.raises(ValueError, match="ambiguous EPUB creator"):
        write_epub_meta(book, {"author": "Revised One; Revised Two"})
    assert book.read_bytes() == before


def test_epub_orphaned_refinement_fails(tmp_path):
    opf = OPF.replace("</metadata>", '<meta refines="#missing" property="role">aut</meta></metadata>')
    book = make_epub(tmp_path, opf)
    with pytest.raises(ValueError, match="orphaned"):
        write_epub_meta(book, {"author": "New Author"})


def test_epub_duplicate_member_names_fail(tmp_path):
    book = make_epub(tmp_path)
    with zipfile.ZipFile(book, "a") as archive, pytest.warns(UserWarning, match="Duplicate name"):
        archive.writestr("OPS/chapter.xhtml", CHAPTER)
    with pytest.raises(ValueError, match="duplicate"):
        read_epub_meta(book)


def test_epub_crc_check_fails_before_replace(tmp_path):
    book = make_epub(tmp_path)
    before = book.read_bytes().replace(b"image data", b"other data")
    book.write_bytes(before)
    with pytest.raises(zipfile.BadZipFile, match="CRC"):
        write_epub_meta(book, {"title": "New"})
    assert book.read_bytes() == before


@pytest.mark.parametrize("version", ["2.0", "3.0"])
def test_structured_creator_roles_survive_changes(tmp_path, version):
    from verify import verify_file

    role = ('<dc:creator id="a" opf:role="aut">Old Author</dc:creator>'
            '<dc:creator id="t" opf:role="trl">Translator</dc:creator>')
    if version == "3.0":
        role = ('<dc:creator id="a">Old Author</dc:creator><dc:creator id="t">Translator</dc:creator>'
                '<meta refines="#a" property="role">aut</meta><meta refines="#t" property="role">trl</meta>')
    book = make_epub(tmp_path, OPF.replace('version="2.0"', f'version="{version}"').replace(
        "<dc:creator>Old Author</dc:creator>", role))
    target = tmp_path / "tagged.epub"
    target.write_bytes(book.read_bytes())
    entry = {"authors": ["Research & Development Council"]}
    write_epub_meta(target, entry)
    with zipfile.ZipFile(target) as archive:
        root = ET.fromstring(archive.read("OPS/main.opf"))
    creators = root.xpath("//*[local-name()='creator']")
    assert [(el.get("id"), el.text) for el in creators] == [("a", entry["authors"][0]), ("t", "Translator")]
    if version == "2.0":
        assert [el.get("{http://www.idpf.org/2007/opf}role") for el in creators] == ["aut", "trl"]
    else:
        assert root.xpath("//*[local-name()='meta' and @refines='#t']/text()") == ["trl"]
    assert verify_file(book, target, entry)["ok"]
    assert not verify_file(book, target, {"authors": ["Research", "Development Council"]})["ok"]


def test_r09_colon_in_main_title(tmp_path):
    from inventory import inventory_dir
    from build_manifest import build_entries
    opf = OPF.replace('version="2.0"', 'version="3.0"').replace(
        "<dc:title>Old Title</dc:title>",
        '<dc:title id="main">Travel: Italy</dc:title>'
        '<dc:title id="sub">Rome</dc:title>'
        '<meta refines="#main" property="title-type">main</meta>'
        '<meta refines="#sub" property="title-type">subtitle</meta>')
    book = make_epub(tmp_path, opf)
    row, = build_entries(inventory_dir(tmp_path))
    write_epub_meta(book, row)
    assert read_epub_meta(book)["title"] == ["Travel: Italy", "Rome"]


def titled_opf(main, sub, extra=""):
    return OPF.replace('version="2.0"', 'version="3.0"').replace(
        "<dc:title>Old Title</dc:title>",
        f'<dc:title id="main">{main}</dc:title><dc:title id="sub">{sub}</dc:title>'
        '<meta refines="#main" property="title-type">main</meta>'
        '<meta refines="#sub" property="title-type">subtitle</meta>' + extra)


EXTRAS = ('<dc:title id="coll">Series</dc:title>'
          '<meta refines="#coll" property="title-type">collection</meta>'
          '<meta refines="#main" property="alternate-script" xml:lang="it">Viaggio: Italia</meta>')


def members(book):
    with zipfile.ZipFile(book) as archive:
        return {info.filename: archive.read(info) for info in archive.infolist()}


def proposed(tmp_path, opf):
    from inventory import inventory_dir
    from build_manifest import build_entries
    tmp_path.mkdir(exist_ok=True)
    book = make_epub(tmp_path, opf)
    row, = build_entries(inventory_dir(tmp_path))
    return book, row


def test_r09_shifted_boundary_with_same_display_fails(tmp_path):
    from verify import verify_file
    source, row = proposed(tmp_path / "a", titled_opf("Travel: Italy", "Rome"))
    assert (row["title"], row["main_title"], row["subtitle"]) == ("Travel: Italy: Rome", "Travel: Italy", "Rome")
    (tmp_path / "b").mkdir()
    shifted = make_epub(tmp_path / "b", titled_opf("Travel", "Italy: Rome"))
    legacy = {key: value for key, value in row.items() if key not in ("main_title", "subtitle")}
    for entry in (row, legacy):
        result = verify_file(source, shifted, entry)
        assert not result["ok"] and "EPUB OPF title mismatch" in result["problems"]


@pytest.mark.parametrize("change", ["unchanged", "subtitle", "main"])
def test_r09_components_are_written_and_verified(tmp_path, change):
    from shutil import copyfile
    from verify import verify_file
    source, row = proposed(tmp_path, titled_opf("Travel: Italy", "Rome", EXTRAS))
    if change == "subtitle":
        row.update(subtitle="Florence", title="Travel: Italy: Florence")
    elif change == "main":
        row.update(main_title="Journeys: Italy", title="Journeys: Italy: Rome")
    target = tmp_path / "out.epub"
    copyfile(source, target)
    before = members(target)
    write_epub_meta(target, row)
    after = members(target)
    assert {k: v for k, v in after.items() if k != "OPS/main.opf"} == {
        k: v for k, v in before.items() if k != "OPS/main.opf"}
    meta = read_epub_meta(target)
    assert (meta["main_title"], meta["subtitle"]) == (row["main_title"], row["subtitle"])
    package = after["OPS/main.opf"].decode()
    for kept in ('<dc:title id="coll">Series</dc:title>', 'property="alternate-script" xml:lang="it">Viaggio: Italia<',
                 '<meta refines="#sub" property="title-type">subtitle</meta>'):
        assert kept in package
    result = verify_file(source, target, row)
    assert result["ok"] and result["field_status"]["title"] == "confirmed", result["problems"]


def test_r09_single_title_with_colons_and_selected_rendition(tmp_path):
    from verify import verify_file
    container = CONTAINER.replace("</rootfiles>",
        '<rootfile full-path="OPS/alternate.opf" media-type="application/oebps-package+xml"/></rootfiles>')
    book = make_epub(tmp_path, OPF.replace("Old Title", "Atlas: Europe: Maps"), container)
    with zipfile.ZipFile(book, "a") as archive:
        archive.writestr("OPS/alternate.opf", OPF.replace("Old Title", "Another Rendition"))
    original = tmp_path / "original.epub"
    original.write_bytes(book.read_bytes())
    entry = {"title": "Atlas: Europe: Maps", "main_title": "Atlas: Europe: Maps", "subtitle": "",
             "epub_rootfile": "OPS/main.opf"}
    write_epub_meta(book, entry)
    assert read_epub_meta(book, "OPS/main.opf")["title"] == ["Atlas: Europe: Maps"]
    assert read_epub_meta(book, "OPS/alternate.opf")["title"] == ["Another Rendition"]
    assert verify_file(original, book, entry)["ok"]


@pytest.mark.parametrize("entry, message", [
    ({"title": "Travel: Italy: Florence"}, "ambiguous EPUB title division"),
    ({"title": "Travel: Italy", "main_title": "Travel: Italy", "subtitle": ""}, "orphan"),
])
def test_r09_unsafe_title_edits_stop(tmp_path, entry, message):
    book = make_epub(tmp_path, titled_opf("Travel: Italy", "Rome"))
    before = book.read_bytes()
    with pytest.raises(ValueError, match=message):
        write_epub_meta(book, entry)
    assert book.read_bytes() == before


def test_r09_subtitle_needs_an_element_and_legacy_display_is_kept(tmp_path):
    book = make_epub(tmp_path)
    with pytest.raises(ValueError, match="no subtitle element"):
        write_epub_meta(book, {"title": "Old Title: More", "main_title": "Old Title", "subtitle": "More"})
    (tmp_path / "titled").mkdir()
    titled = make_epub(tmp_path / "titled", titled_opf("Travel: Italy", "Rome"))
    write_epub_meta(titled, {"title": "Travel: Italy: Rome"})
    meta = read_epub_meta(titled)
    assert (meta["main_title"], meta["subtitle"]) == ("Travel: Italy", "Rome")
    write_epub_meta(titled, {"title": "Guide: Rome"})
    assert read_epub_meta(titled)["title"] == ["Guide", "Rome"]


def test_r09_proposal_validates_components():
    from proposal import prepare_row
    good = {"src": "b.epub", "title": "Travel: Italy: Rome", "main_title": "Travel: Italy", "subtitle": "Rome"}
    prepare_row(dict(good), {})
    for change, message in ((dict(title="Travel: Italy: Florence"), "synchronize"),
                            (dict(main_title=""), "nonempty"), (dict(subtitle=None), "string")):
        with pytest.raises(ValueError, match=message):
            prepare_row(dict(good, **change), {})
    with pytest.raises(ValueError, match="nonempty"):
        prepare_row({"src": "b.epub", "title": "T", "subtitle": "S"}, {})
    with pytest.raises(ValueError, match="EPUB only"):
        prepare_row(dict(good, src="b.pdf"), {})


def test_r09_report_keeps_display_and_components():
    from report import metadata_diffs
    before = {"full_title": "Travel: Italy: Rome", "title": "Travel: Italy", "subtitle": "Rome"}
    after = {"full_title": "Travel: Italy: Rome", "title": "Travel", "subtitle": "Italy: Rome"}
    row = {"observed_before": before, "observed_after": after, "field_status": {"title": "failed"},
           "proposed": {"title": "Travel: Italy: Rome", "main_title": "Travel: Italy", "subtitle": "Rome"}}
    (field, old, new, planned, status), = [d for d in metadata_diffs(row) if d[0] == "title"]
    assert old == planned != new
    assert '"main_title": "Travel"' in new and '"subtitle": "Italy: Rome"' in new


def test_an_epub_trial_write_reports_current_values_and_leaves_the_file_alone(tmp_path):
    book = make_epub(tmp_path)
    before = book.read_bytes()
    entry = {"title": "New", "author": "Ann Lee", "publisher": "Pub", "date": "2016", "isbn": "9783945749401"}
    empty = dict.fromkeys(("title", "subtitle", "author", "publisher", "subject", "keywords", "date", "isbn"), [])
    old = {**empty, "title": ["Old Title"], "author": ["Old Author"]}
    new = {**empty, "title": ["New"], "author": ["Ann Lee"], "publisher": ["Pub"], "date": ["2016"],
           "isbn": ["9783945749401"]}
    assert trial_write(book, entry) == {"before": old, "after": new}
    assert book.read_bytes() == before and [p.name for p in tmp_path.iterdir()] == [book.name]
    write_epub_meta(book, entry)
    assert trial_write(book, {}) == {"before": new, "after": new}


def test_an_epub_trial_write_raises_what_the_writer_raises_and_closes_the_file(tmp_path):
    book = make_epub(tmp_path, OPF.replace(
        "<dc:creator>Old Author</dc:creator>",
        '<dc:creator id="a">Old Author</dc:creator><dc:creator id="b">Co Author</dc:creator>'))
    before = book.read_bytes()
    with pytest.raises(ValueError, match="ambiguous EPUB creator remapping"):
        trial_write(book, {"title": "T", "authors": ["Jon A", "Ann B"], "author": "Jon A; Ann B"})
    assert book.read_bytes() == before
    book.rename(tmp_path / "moved.epub")


def test_an_epub_trial_write_finds_a_damaged_member_that_the_writer_would_copy(tmp_path):
    book = make_epub(tmp_path)
    book.write_bytes(book.read_bytes().replace(b"image data", b"other data"))         # art.png is not in the spine
    for write in (trial_write, write_epub_meta):
        with pytest.raises(zipfile.BadZipFile, match="CRC"):
            write(book, {"title": "New"})
    book.rename(tmp_path / "moved.epub")
