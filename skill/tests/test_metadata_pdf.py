import pymupdf as fitz
import pytest

from metadata import read_pdf_meta, trial_write, write_pdf_meta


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


def test_r08_preserve_single_pdf_creator(tmp_path):
    import pikepdf
    from test_review_regressions import pdf, inventory, build_manifest, apply
    from metadata import read_pdf_stores
    source = tmp_path / "source"
    source.mkdir()
    pdf(tmp_path / "base.pdf")
    book = source / "org.pdf"
    with pikepdf.open(tmp_path / "base.pdf") as doc:
        doc.docinfo["/Author"] = "Smith & Sons"
        with doc.open_metadata(set_pikepdf_as_editor=False, update_docinfo=False) as xmp:
            xmp["dc:creator"] = ["Smith & Sons"]
        doc.save(book)
    row, = build_manifest.build_entries(inventory.inventory_dir(source))
    output = tmp_path / "out"
    assert apply.apply_manifest([row], source, output, None)[0].startswith("OK")
    assert read_pdf_stores(output / row["dst"])[1]["author"] == ["Smith & Sons"]


def structured_pdf(path, info, creators):
    import pikepdf
    from test_review_regressions import pdf
    pdf(path.with_suffix(".base.pdf"))
    with pikepdf.open(path.with_suffix(".base.pdf")) as doc:
        doc.docinfo["/Author"] = info
        with doc.open_metadata(set_pikepdf_as_editor=False, update_docinfo=False) as xmp:
            xmp["dc:creator"] = creators
        doc.save(path)
    path.with_suffix(".base.pdf").unlink()
    return path


CREATORS = [
    ("Smith & Sons", ["Smith & Sons"]),
    ("Research; Development Unit", ["Research; Development Unit"]),
    ("Lee & Rivera", ["Lee", "Rivera"]),
    ("Smith & Sons; Ana Lee", ["Smith & Sons", "Ana Lee"]),
    ("José Crès; Zoë Ōta", ["José Crès", "Zoë Ōta"]),
]


@pytest.mark.parametrize("info, creators", CREATORS)
def test_r08_structured_creators_survive_proposal_writing_and_readback(tmp_path, info, creators):
    from test_review_regressions import inventory, build_manifest, apply
    from metadata import read_pdf_stores
    from verify import verify_file
    source = tmp_path / "source"
    source.mkdir()
    structured_pdf(source / "book.pdf", info, creators)
    item, = inventory.inventory_dir(source)
    assert item["meta"]["author"] == info and item["meta"]["authors"] == creators
    row, = build_manifest.build_entries([item])
    assert row["authors"] == creators and row["author"] == "; ".join(creators)
    assert row["dst"] == f"Books/{' & '.join(creators)} - Title.pdf"
    output = tmp_path / "out"
    assert apply.apply_manifest([row], source, output, None)[0].startswith("OK")
    stored_info, stored_xmp, _ = read_pdf_stores(output / row["dst"])
    assert stored_xmp["author"] == creators and stored_info["author"] == "; ".join(creators)
    result = verify_file(source / "book.pdf", output / row["dst"], row)
    assert result["ok"] and result["field_status"]["author"] == "confirmed", result["problems"]
    assert result["observed_after"]["author"] == creators


def test_r08_disagreeing_stores_are_shown_and_reviewed(tmp_path):
    from test_review_regressions import inventory, build_manifest
    source = tmp_path / "source"
    source.mkdir()
    structured_pdf(source / "book.pdf", "Someone Else", ["Smith & Sons"])
    row, = build_manifest.build_entries(inventory.inventory_dir(source))
    assert row["action"] == "review" and row["reason"] == "PDF Info and XMP name different creators"
    assert {"source": "embedded_metadata", "kind": "creators", "status": "contradiction",
            "info_author": "Someone Else", "xmp_authors": ["Smith & Sons"]} in row["evidence"]
    assert "authors" not in row


def test_r08_deliberately_split_output_fails_independent_readback(tmp_path):
    from verify import verify_file
    source = structured_pdf(tmp_path / "source.pdf", "Smith & Sons", ["Smith & Sons"])
    wrong = structured_pdf(tmp_path / "wrong.pdf", "Smith & Sons", ["Smith", "Sons"])
    entry = {"src": "source.pdf", "dst": "wrong.pdf", "action": "clean",
             "authors": ["Smith & Sons"], "author": "Smith & Sons"}
    result = verify_file(source, wrong, entry)
    assert not result["ok"] and "PDF XMP author mismatch" in result["problems"]
    assert "PDF Info author mismatch" not in result["problems"]


def test_r08_intentional_edit_is_written_as_approved(tmp_path):
    from metadata import read_pdf_stores
    from verify import verify_file
    source = structured_pdf(tmp_path / "source.pdf", "Smith & Sons", ["Smith & Sons"])
    target = tmp_path / "target.pdf"
    target.write_bytes(source.read_bytes())
    entry = {"src": "source.pdf", "dst": "target.pdf", "action": "clean",
             "authors": ["Smith", "Sons"], "author": "Smith; Sons"}
    write_pdf_meta(target, entry)
    assert read_pdf_stores(target)[1]["author"] == ["Smith", "Sons"]
    assert verify_file(source, target, entry)["ok"]


def test_r08_proposal_keeps_known_list_and_replays_old_payloads():
    from proposal import prepare_row
    known = {"meta": {"author": "Smith & Sons", "authors": ["Smith & Sons"]}}
    unchanged = {"src": "org.pdf", "author": "Smith & Sons"}
    prepare_row(unchanged, known)
    assert unchanged == {"src": "org.pdf", "author": "Smith & Sons", "authors": ["Smith & Sons"]}
    edited = {"src": "org.pdf", "author": "Smith & Daughters"}
    prepare_row(edited, known)
    assert edited == {"src": "org.pdf", "author": "Smith & Daughters"}
    historical = {"src": "org.pdf", "author": "Smith & Sons"}
    prepare_row(historical, {"meta": {"author": "Smith & Sons"}})
    assert historical == {"src": "org.pdf", "author": "Smith & Sons"}
    for authors in (["Smith & Sons", ""], "Smith & Sons", [3]):
        with pytest.raises(ValueError, match="authors"):
            prepare_row({"src": "org.pdf", "authors": authors}, known)
    with pytest.raises(ValueError, match="synchronize"):
        prepare_row({"src": "org.pdf", "authors": ["Smith & Sons"], "author": "Smith"}, known)
    with pytest.raises(ValueError, match="EPUB, PDF and comic archives only"):
        prepare_row({"src": "org.mobi", "authors": ["Smith & Sons"]}, {})


def test_r08_unreadable_xmp_keeps_the_pdf_readable(tmp_path):
    import pikepdf
    path = structured_pdf(tmp_path / "book.pdf", "Smith & Sons", ["Smith & Sons"])
    with pikepdf.open(path, allow_overwriting_input=True) as doc:
        doc.Root.Metadata.write(b"<?xml version='1.0'?><a><b></a>")
        doc.save(path, fix_metadata_version=False)
    result = read_pdf_meta(path)
    assert result["meta"]["author"] == "Smith & Sons" and "authors" not in result["meta"]
    assert result["meta"]["xmp_error"].startswith("XMP metadata unreadable")


def test_r08_report_shows_creator_boundaries():
    from report import metadata_diffs
    row = {"observed_before": {"author": ["Smith, John"]}, "observed_after": {"author": ["Smith", "John"]},
           "proposed": {"author": ["Smith, John"]}, "field_status": {"author": "failed"}}
    assert list(metadata_diffs(row)) == [("author", '["Smith, John"]', '["Smith", "John"]',
                                          '["Smith, John"]', "failed")]


def test_r08_preview_flags_edited_separators_without_changing_the_plan(tmp_path):
    import json
    from test_review_regressions import Run, call, read
    import preview
    r = Run(tmp_path, "edited", "retain")
    rows = read(r.man)
    rows[0]["author"] = "Smith & Sons"
    rows[0]["title_reason"] = "fixture"
    rows[0].pop("authors", None)
    r.man.write_text(json.dumps(rows), encoding="utf-8")
    call(preview, "--run-dir", r.run)
    record = read(r.run / "preview.json")
    assert "Separators will split" in record["rows"][0]["proposed"]["author_warning"]
    assert "author_warning" not in record["payload"]["entries"][0]


def test_a_trial_write_reports_current_values_and_leaves_the_file_alone(tmp_path):
    path = make_pdf(tmp_path, author="Old")
    before = path.read_bytes()
    current = trial_write(path, {"title": "New", "author": "Ann Lee", "keywords": "k", "isbn": "9780486248981"})
    empty = dict.fromkeys(("title", "subtitle", "author", "publisher", "subject", "keywords", "date", "isbn"), [])
    assert current == {"before": {**empty, "title": ["Old"], "author": ["Old"]},
                       "after": {**empty, "title": ["New"], "author": ["Ann Lee"], "keywords": ["k"],
                                 "isbn": ["9780486248981"]}}
    assert path.read_bytes() == before and [p.name for p in tmp_path.iterdir()] == [path.name]
    path.rename(tmp_path / "moved.pdf")                       # no handle is left open


def test_a_trial_write_reads_both_pdf_stores(tmp_path):
    path = make_pdf(tmp_path)
    write_pdf_meta(path, {"title": "T", "author": "Smith & Sons; Lee", "authors": ["Smith & Sons", "Lee"],
                          "publisher": "Pub", "subject": "Sub", "keywords": "k", "isbn": "9780486248981"})
    held = {"title": ["T"], "subtitle": [], "author": ["Smith & Sons", "Lee"], "publisher": ["Pub"],
            "subject": ["Sub"], "keywords": ["k"], "date": [], "isbn": ["9780486248981"]}
    assert trial_write(path, {}) == {"before": held, "after": held}
    differs = structured_pdf(tmp_path / "differs.pdf", "Someone Else", ["Smith & Sons"])
    assert trial_write(differs, {})["after"]["author"] == ["Smith & Sons", "Someone Else"]     # the file holds both
    council = structured_pdf(tmp_path / "council.pdf", "Research & Development Council", [])
    assert trial_write(council, {})["after"]["author"] == ["Research & Development Council"]     # as stored


def test_a_trial_write_raises_on_a_damaged_xmp_packet_and_closes_the_file(tmp_path):
    import pikepdf
    path = make_pdf(tmp_path)
    write_pdf_meta(path, {"title": "T"})
    with pikepdf.open(path, allow_overwriting_input=True) as doc:
        doc.Root.Metadata.write(b"<?xml version='1.0'?><a><b></a>")
        doc.save(path, fix_metadata_version=False)
    before = path.read_bytes()
    with pytest.raises(Exception, match="mismatch"):
        trial_write(path, {"title": "New"})
    assert path.read_bytes() == before
    path.rename(tmp_path / "moved.pdf")


def test_a_trial_write_closes_the_file_when_the_edit_itself_fails(tmp_path):
    path = make_pdf(tmp_path)
    before = path.read_bytes()
    with pytest.raises(ValueError, match="synchronize author"):
        trial_write(path, {"author": "Ann Lee", "authors": ["Someone Else"]})
    assert path.read_bytes() == before
    path.rename(tmp_path / "moved.pdf")


def test_an_approved_removal_empties_both_stores_and_a_leftover_fails(tmp_path):
    from verify import verify_file

    source = structured_pdf(tmp_path / "in.pdf", "Smith; Lee", ["Smith", "Lee"])
    row = {"src": "in.pdf", "dst": "out.pdf", "action": "clean", "author": "", "remove": ["author"]}
    out = tmp_path / "out.pdf"
    for info, creators in (("Smith", []), ("", ["Smith"])):
        structured_pdf(out, info, creators)
        result = verify_file(source, out, row)
        assert not result["ok"] and result["field_status"]["author"] == "failed"
    out.write_bytes(source.read_bytes())
    for _ in range(2):                                        # a file with no author left is no error
        write_pdf_meta(out, row)
        result = verify_file(source, out, row)
        assert result["ok"], result["problems"]
        assert result["field_status"]["author"] == "confirmed" and result["observed_after"]["author"] == []
