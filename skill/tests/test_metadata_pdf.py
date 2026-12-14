import pymupdf as fitz
import pytest

from metadata import read_pdf_meta, write_pdf_meta


def make_pdf(tmp_path, text="Hello world", title="Old", author="Old Author"):
    p = tmp_path / "in.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    doc.set_metadata({"title": title, "author": author, "creator": "Keynote", "producer": "test"})
    doc.save(p)
    doc.close()
    return p


def test_read_pdf_meta(tmp_path):
    p = make_pdf(tmp_path)
    info = read_pdf_meta(p)
    assert info["pages"] == 1
    assert info["meta"]["title"] == "Old"
    assert "Hello world" in info["first_text"]


def test_write_pdf_meta_roundtrip_ascii(tmp_path):
    p = make_pdf(tmp_path)
    write_pdf_meta(p, {"title": "A: B", "author": "A & B", "subject": "Sub",
                       "keywords": "k1; k2", "isbn": "9780486248981",
                       "publisher": "Dover"})
    info = read_pdf_meta(p)
    assert info["meta"]["title"] == "A: B"
    assert info["meta"]["author"] == "A & B"
    assert info["meta"]["creator"] == "Keynote"          # preserved
    raw = p.read_bytes()
    assert b"9780486248981" in raw                        # ISBN in Info and/or XMP


def test_write_pdf_meta_non_ascii(tmp_path):
    p = make_pdf(tmp_path)
    write_pdf_meta(p, {"title": "Café 日本語", "author": "Zoë", "subject": "", "keywords": "",
                       "isbn": "", "publisher": ""})
    info = read_pdf_meta(p)
    assert info["meta"]["title"] == "Café 日本語"
    assert info["meta"]["author"] == "Zoë"


def test_write_pdf_meta_empty_preserves_both_stores(tmp_path):
    import pikepdf
    p = make_pdf(tmp_path)
    write_pdf_meta(p, {"title": "T", "author": "A", "subject": "First", "keywords": "k1",
                       "isbn": "", "publisher": ""})
    write_pdf_meta(p, {"title": "T", "author": "A", "subject": "", "keywords": "",
                       "isbn": "", "publisher": ""})
    assert read_pdf_meta(p)["meta"]["subject"] == "First"
    assert read_pdf_meta(p)["meta"]["keywords"] == "k1"
    with pikepdf.open(p) as q, q.open_metadata() as x:
        assert str(x.get("dc:description", "")) == "First"
        assert str(x.get("pdf:Keywords", "")) == "k1"


def test_write_pdf_meta_failure_leaves_original_and_no_temp(tmp_path, monkeypatch):
    import metadata
    p = make_pdf(tmp_path)
    before = p.read_bytes()

    def boom(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(metadata.pikepdf, "open", boom)
    with pytest.raises(RuntimeError):
        write_pdf_meta(p, {"title": "New", "author": "", "subject": "", "keywords": "",
                           "isbn": "", "publisher": ""})
    assert p.read_bytes() == before
    assert sorted(x.name for x in tmp_path.iterdir()) == ["in.pdf"]


def test_issn_written_to_keywords(tmp_path):
    p = make_pdf(tmp_path)
    write_pdf_meta(p, {"title": "X", "author": "", "subject": "", "keywords": "PC World",
                       "isbn": "", "publisher": "", "issn": ["0737-8939"]})
    assert "ISSN 0737-8939" in read_pdf_meta(p)["meta"]["keywords"]


def test_issn_preserves_each_store_and_deduplicates(tmp_path):
    import pikepdf

    path = make_pdf(tmp_path)
    write_pdf_meta(path, {"keywords": "architecture"})
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        with pdf.open_metadata(update_docinfo=False) as xmp:
            xmp["pdf:Keywords"] = "buildings; ISSN 0737-8939; issn 0737-8939"
        pdf.save(path)
    for _ in range(2):
        write_pdf_meta(path, {"keywords": "", "issn": ["0737-8939"]})
    assert read_pdf_meta(path)["meta"]["keywords"] == "architecture; ISSN 0737-8939"
    with pikepdf.open(path) as pdf, pdf.open_metadata() as xmp:
        assert xmp["pdf:Keywords"] == "buildings; ISSN 0737-8939"


def test_pdf_preserves_unrelated_identifiers(tmp_path):
    import pikepdf

    path = make_pdf(tmp_path)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        with pdf.open_metadata(update_docinfo=False) as xmp:
            xmp["dc:identifier"] = "urn:uuid:local-id"
        pdf.save(path)
    write_pdf_meta(path, {"isbn": "9780486248981"})
    with pikepdf.open(path) as pdf, pdf.open_metadata() as xmp:
        assert xmp["dc:identifier"] == "urn:uuid:local-id"
        assert "urn:isbn:9780486248981" in xmp["xmp:Identifier"]


def test_pdf_preserves_qualified_identifier(tmp_path):
    import pikepdf
    from lxml import etree

    path = make_pdf(tmp_path)
    packet = b'''<x:xmpmeta xmlns:x="adobe:ns:meta/">
    <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
      <rdf:Description rdf:about="" xmlns:xmp="http://ns.adobe.com/xap/1.0/"
        xmlns:xmpidq="http://ns.adobe.com/xmp/Identifier/qual/1.0/">
        <xmp:Identifier><rdf:Bag><rdf:li rdf:parseType="Resource">
          <rdf:value>Box 42</rdf:value><xmpidq:Scheme>Archive shelf mark</xmpidq:Scheme>
        </rdf:li></rdf:Bag></xmp:Identifier>
      </rdf:Description>
    </rdf:RDF></x:xmpmeta>'''
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        pdf.Root.Metadata = pdf.make_stream(packet, Type=pikepdf.Name.Metadata, Subtype=pikepdf.Name.XML)
        pdf.save(path)
    write_pdf_meta(path, {"isbn": "9780486248981"})
    with pikepdf.open(path) as pdf:
        root = etree.fromstring(pdf.Root.Metadata.read_bytes())
    ns = {"rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
          "q": "http://ns.adobe.com/xmp/Identifier/qual/1.0/"}
    assert root.xpath(".//rdf:li/rdf:value/text()", namespaces=ns) == ["Box 42"]
    assert root.xpath(".//rdf:li/q:Scheme/text()", namespaces=ns) == ["Archive shelf mark"]
    assert root.xpath(".//rdf:li/text()[contains(.,'urn:isbn:')]", namespaces=ns) == ["urn:isbn:9780486248981"]


def test_explicit_keyword_modes_preserve_independent_stores_and_allow_removal(tmp_path):
    import pikepdf

    path = make_pdf(tmp_path)
    write_pdf_meta(path, {"keywords": "Science; ISSN 0317-8471; private"})
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        with pdf.open_metadata(update_docinfo=False) as xmp:
            xmp["pdf:Keywords"] = "archive; ISSN 0737-8939"
        pdf.save(path)
    for _ in range(2):
        write_pdf_meta(path, {"keyword_mode": "merge", "keywords": "science; T3; t3"})
    with pikepdf.open(path) as pdf, pdf.open_metadata() as xmp:
        assert str(pdf.docinfo["/Keywords"]) == "Science; ISSN 0317-8471; private; T3"
        assert xmp["pdf:Keywords"] == "archive; ISSN 0737-8939; science; T3"
    write_pdf_meta(path, {"keyword_mode": "replace", "keywords": "T3"})
    with pikepdf.open(path) as pdf, pdf.open_metadata() as xmp:
        assert str(pdf.docinfo["/Keywords"]) == xmp["pdf:Keywords"] == "T3"


def test_managed_preview_lists_explicit_removals_for_each_store(tmp_path):
    import preview
    from common import save_json
    from test_review_regressions import Run, call, read

    run = Run(tmp_path, "tags", "retain", tags="private; ISSN 0317-8471")
    run.row.update(keyword_mode="replace", keywords="T3")
    save_json([run.row], run.man)
    call(preview, "--run-dir", run.run)
    effects = read(run.run / "preview.json")["rows"][0]["proposed"]["keyword_changes"]
    assert effects["Info"]["removed"] == ["private", "ISSN 0317-8471"]
    assert effects["Info"]["issn_removed"] == ["0317-8471"]
    assert effects["XMP"]["removed"] == []
    assert effects["Info"]["after"] == effects["XMP"]["after"] == ["T3"]
