import zipfile

import pytest
from lxml import etree as ET

from metadata import read_epub_meta, write_epub_meta, write_kindle_meta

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
