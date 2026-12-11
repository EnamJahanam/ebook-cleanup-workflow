import zipfile

from metadata import read_epub_meta, write_epub_meta, write_kindle_meta

OPF = '''<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" unique-identifier="uuid_id" version="2.0">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:opf="http://www.idpf.org/2007/opf">
<dc:title>Old Title</dc:title><dc:creator>Old Author</dc:creator>
<dc:identifier id="uuid_id">abc-123</dc:identifier><dc:language>en</dc:language>
</metadata><manifest/><spine/></package>'''


def make_epub(tmp_path):
    p = tmp_path / "in.epub"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", "<container/>")
        z.writestr("content.opf", OPF)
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


def test_kindle_meta_missing_tool_copies_nothing(tmp_path):
    p = tmp_path / "x.azw3"
    p.write_bytes(b"not really azw3")
    before = p.read_bytes()
    assert write_kindle_meta(p, {"title": "T", "author": "A"}, None) is False
    assert p.read_bytes() == before                    # untouched, no crash


def test_epub_replaces_all_creators(tmp_path):
    p = tmp_path / "in.epub"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("content.opf", OPF.replace(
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
