import os

import pytest

from build_manifest import _file_name, build_entries, issue_fields, normalize_magazine
from preflight import control_field, name_too_long
from proposal import prepare_row


def inventoried(path, **details):
    return dict({"path": path, "ext": "." + path.rsplit(".", 1)[1], "sha256": "b" * 64}, **details)


def test_normalize_country_and_spacing():
    assert normalize_magazine("T3 Magazine - October 2016  UK") == "T3 - October 2016 (UK)"


def test_normalize_chip_casing():
    assert normalize_magazine("Chip - August 2016  MY") == "CHIP - August 2016 (MY)"


def test_normalize_issue_number():
    assert normalize_magazine("3D Artist 97 - 2016  UK") == "3D Artist - Issue 97 (2016, UK)"


def test_normalize_date_order():
    assert normalize_magazine("Computeractive - August 31, 2016  UK") == "Computeractive - 31 August 2016 (UK)"


def test_edition_label_survives_date_conversion():
    name = normalize_magazine("Weekly - August 31, 2016 Special Edition UK")
    assert name == "Weekly - 31 August 2016 Special Edition (UK)"


def test_build_entries_classifies_using_document_evidence():
    inv = [
        inventoried("x/T3 - September 2016  UK.pdf"),
        inventoried("y/book.epub"),
        inventoried("z/book.pdf", meta={"title": "A Manual", "author": "Renée Martin"}),
        inventoried("z/scan.pdf", meta={"author": "Existing Author"}),
    ]
    entries = build_entries(inv)
    assert entries[0]["dst"] == "Magazines/T3 - September 2016 (UK).pdf"
    assert entries[0]["type"] == "magazine"
    assert entries[1]["dst"] == "Books/book.epub"
    assert entries[2]["type"] == "book" and entries[2]["action"] == "clean"
    assert entries[2]["dst"] == "Books/Renée Martin - A Manual.pdf"
    assert entries[2]["source_sha256"] == inv[2]["sha256"]
    assert entries[3]["type"] == "unknown" and entries[3]["action"] == "review"
    assert entries[3]["author"] == "Existing Author"
    assert entries[3]["dst"] == "_REVIEW/z/scan.pdf"


def test_unreadable_files_are_held_and_parse_failures_preserve_relative_folders():
    inventory = [inventoried("a/scan.pdf", metadata_error="PDF header damaged"),
                 inventoried("b/scan.pdf", metadata_error="PDF header damaged"),
                 inventoried("c/scan.epub", sha256=None, read_error="Permission denied")]
    a, b, c = build_entries(inventory)
    assert a["action"] == b["action"] == "review"
    assert (a["dst"], b["dst"]) == ("_REVIEW/a/scan.pdf", "_REVIEW/b/scan.pdf")
    assert c["action"] == "hold" and c["dst"] == "" and c["reason"] == "Permission denied"


def test_portable_collisions_are_routed_to_distinct_review_paths():
    inventory = [inventoried("a/a.pdf", meta={"title": "Guide: Section", "author": "Pat"}),
                 inventoried("b/b.pdf", meta={"title": "Guide? Section", "author": "Pat"}),
                 inventoried("a/Scan.pdf"), inventoried("a/scan.pdf")]
    entries = build_entries(inventory)
    assert {row["action"] for row in entries} == {"review"}
    assert len({row["dst"].casefold() for row in entries}) == 4
    assert all("collides" in row["reason"] for row in entries[:2])


def test_printed_identifier_and_contradictory_lookup_are_both_shown():
    inventory = [inventoried("castles.pdf", first_text="ISBN 9780486248981", first_text_page=2,
                             meta={"title": "Castles", "author": "Sidney Toy"})]
    provider = {"9780486248981": {"title": "Castles", "authors": ["Someone Else"],
                                 "identifiers": ["0486248984"], "source": "openlibrary"}}
    row = build_entries(inventory, lookups=provider)[0]
    assert row["action"] == "review"
    assert any(entry.get("page") == 2 and entry.get("value") == "9780486248981"
               for entry in row["evidence"])
    assert any(entry.get("status") == "contradiction" for entry in row["evidence"])
    assert build_entries(inventory)[0]["isbn"] == ""
    provider["9780486248981"]["authors"] = ["Sidney Toy"]
    assert build_entries(inventory, lookups=provider)[0]["isbn"] == "9780486248981"
    blank = dict(inventory[0], first_text="")
    assert build_entries([blank], lookups=provider)[0]["isbn"] == ""


@pytest.mark.parametrize("stored, reason", [
    ({"meta": {"title": "UNIX", "author": "Ann Lee", "authors": ["www.example.com"]}},
     "PDF Info and XMP name different creators"),
    ({"meta": {"title": "UNIX", "author": "Ann Lee", "xmp_error": "XMP metadata unreadable"}},
     "Metadata cannot be written to this PDF: XMP metadata unreadable"),
    ({"metadata_error": "PDF is malformed"}, "Unable to read document metadata: PDF is malformed"),
])
def test_a_pdf_sent_to_review_for_its_stored_metadata_still_shows_its_scanned_isbn(stored, reason):
    item = inventoried("unix.pdf", **stored)
    found = {"kind": "isbn", "value": "9780486248981", "page": 8, "line": 2, "label": "ISBN",
             "printed": "978-0-486-24898-1", "context": "Copyright 2013 ISBN 978-0-486-24898-1"}
    row, = build_entries([item], {"unix.pdf": {"source_sha256": item["sha256"], "evidence": [found]}})
    assert row["action"] == "review" and row["reason"] == reason
    # The stored metadata says nothing about the ISBN, so it is judged as in any other book.
    assert [(e["value"], e["page"], e["status"]) for e in row["evidence"] if e.get("kind") == "isbn"] == [
        ("9780486248981", 8, "supported")]
    assert row["isbn"] == "9780486248981"


def test_conflicting_identifiers_are_not_proposed_when_the_stored_authors_disagree_too():
    item = inventoried("unix.pdf", meta={"title": "UNIX", "author": "Ann Lee", "authors": ["www.example.com"]})
    found = [{"kind": kind, "value": value, "page": 2, "line": line, "label": kind.upper(), "printed": value,
              "context": f"Copyright 2013 {kind.upper()} {value}"}
             for line, (kind, value) in enumerate((("isbn", "9780486248981"), ("isbn", "9780306406157"),
                                                   ("issn", "0317-8471")))]
    row, = build_entries([item], {"unix.pdf": {"source_sha256": item["sha256"], "evidence": found}})
    assert row["reason"] == "PDF Info and XMP name different creators"
    assert {e["value"] for e in row["evidence"] if "line" in e} == {"9780486248981", "9780306406157", "0317-8471"}
    assert (row["isbn"], row["issn"]) == ("", [])


def test_author_display_names_match_across_formats():
    pdf = inventoried("a.pdf", meta={"title": "Guide", "author": "Lee & Rivera"})
    epub = inventoried("b.epub", epub_meta={"title": ["Guide"], "creator": ["Lee", "Rivera"]})
    rows = build_entries([pdf, epub])
    assert [row["dst"] for row in rows] == ["Books/Lee & Rivera - Guide.pdf", "Books/Lee & Rivera - Guide.epub"]
    assert rows[1]["author"] == "Lee; Rivera"


def test_primary_epub_title_and_selected_author_roles_drive_proposals():
    epub = inventoried("b.epub", epub_meta={"title": ["Short", "Primary"], "primary_title": "Primary: The Story",
                                            "creator": ["Translator", "Author"], "authors": ["Author"]})
    row, = build_entries([epub])
    assert row["title"] == "Primary: The Story" and row["author"] == "Author"
    assert row["dst"] == "Books/Author - Primary_ The Story.epub"


def test_printed_magazine_issue_details_have_page_provenance():
    known = inventoried("scan.pdf", meta={"title": "T3"}, first_text_page=2,
                        first_text="T3 - October 2016  UK\nISSN 0737-8939")
    unknown = inventoried("other.pdf", meta={"title": "T3"}, first_text_page=1,
                          first_text="ISSN 0737-8939")
    a, b = build_entries([known, unknown])
    assert a["dst"] == "Magazines/T3 - October 2016 (UK).pdf"
    assert {"source": "page_text", "kind": "issue_pattern", "value": "T3 - October 2016  UK", "page": 2} in a["evidence"]
    assert b["type"] == "magazine" and b["action"] == "review"


def test_conflicting_regional_editions_stay_in_review():
    item = inventoried("T3 - October 2016 UK.pdf", first_text_page=1,
                       first_text="T3 - October 2016 MY")
    row, = build_entries([item])
    assert row["action"] == "review" and row["reason"] == "Conflicting region evidence"
    assert [record["value"] for record in row["evidence"] if record.get("kind") == "issue_pattern"] == [
        "T3 - October 2016 UK", "T3 - October 2016 MY",
    ]


@pytest.mark.parametrize("context,kind", [
    ("You may also like", "recommendation"), ("Bibliography", "bibliography"),
    ("Order now", "advertisement"), ("", "unknown"),
])
def test_incidental_id_cannot_supply_book_identity(context, kind):
    item = inventoried("scan.pdf", first_text=f"{context}\nISBN 0486248984", first_text_page=2)
    row, = build_entries([item])
    assert row["action"] == "review" and not row["isbn"]
    finding = next(e for e in row["evidence"] if e.get("kind") == "isbn")
    assert finding["context_kind"] == kind and finding["source_sha256"] == item["sha256"]
    row["isbn"] = "0486248984"
    with pytest.raises(ValueError, match="isbn_reason"):
        prepare_row(row, item)
    row["isbn_reason"] = "Checked the scanned copyright page offline"
    prepare_row(row, item)


def test_positive_imprint_and_conflicting_edition():
    item = inventoried("scan.pdf", first_text="Published by Dover\nISBN 0486248984", first_text_page=1,
                       meta={"title": "Castles", "author": "Sidney Toy", "edition": "2nd Edition"})
    row, = build_entries([item])
    assert row["isbn"] == "9780486248981"
    prepare_row(row, item)
    record = {"identifiers": ["0486248984"], "title": "Castles", "authors": ["Sidney Toy"], "edition": "3rd"}
    row, = build_entries([item], lookups={"0486248984": record})
    assert row["action"] == "review" and not row["isbn"]
    assert any(e.get("checks", {}).get("edition") == "contradiction" for e in row["evidence"])


def test_structured_authors_and_legacy_boundary_handling():
    company = "A & B; Inc"
    item = inventoried("scan.epub", epub_meta={"authors": [company, "Lee"]})
    row, = build_entries([item])
    assert row["authors"] == [company, "Lee"] and row["author"] == "A & B; Inc; Lee"
    legacy = {"src": "scan.epub", "author": row["author"]}
    prepare_row(legacy, item)
    assert legacy["authors"] == row["authors"] and "author_warning" not in legacy
    changed = {"src": "scan.epub", "author": "Smith & Jones"}
    prepare_row(changed, item)
    assert changed["authors"] == ["Smith", "Jones"] and "author_warning" in changed
    for authors in ("Lee", [""], ["Lee"], [1]):
        with pytest.raises(ValueError, match="authors"):
            prepare_row(dict(row, authors=authors), item)


def test_managed_keywords_default_to_merge_and_refuse_unknown_mode():
    row = {"src": "book.pdf", "keywords": "science"}
    prepare_row(row, {})
    assert row["keyword_mode"] == "merge"
    with pytest.raises(ValueError, match="keyword_mode"):
        prepare_row(dict(row, keyword_mode="overwrite"), {})


def test_provider_must_agree_with_edition_printed_near_the_isbn():
    item = inventoried("scan.pdf", first_text="Second Edition\nISBN 0486248984", first_text_page=1,
                       meta={"title": "Castles", "author": "Sidney Toy"})
    record = {"identifiers": ["0486248984"], "title": "Castles", "authors": ["Sidney Toy"]}
    row, = build_entries([item], lookups={"0486248984": record})
    assert row["isbn"] == ""
    record["edition"] = "3rd"
    row, = build_entries([item], lookups={"0486248984": record})
    assert row["action"] == "review" and row["isbn"] == ""
    record["edition"] = "2nd"
    row, = build_entries([item], lookups={"0486248984": record})
    assert row["isbn"] == "9780486248981"


@pytest.mark.parametrize("filename, cover", [
    ("T3 - October 2016 UK", "CHIP - October 2016 UK"),
    ("Computeractive - October 1, 2016 UK", "Computeractive - October 15, 2016 UK"),
])
def test_r07_conflicting_publication(filename, cover):
    item = inventoried(filename + ".pdf", meta={"title": cover},
                       first_text=cover, first_text_page=1)
    row, = build_entries([item])
    assert row["action"] == "review"
    assert row["dst"].startswith("_REVIEW/")
    assert {filename, cover} <= {e.get("value") for e in row["evidence"]}


@pytest.mark.parametrize("filename, cover, reason", [
    ("T3 - October 2016 UK", "CHIP - October 2016 UK", "masthead"),
    ("Computeractive - October 1, 2016 UK", "Computeractive - October 15, 2016 UK", "day"),
    ("Computeractive - October 1, 2016 UK", "Computeractive - 1 October 2017 UK", "year"),
    ("T3 - October 2016 UK", "T3 - November 2016 UK", "month"),
    ("RasPi Issue 25 - 2016 UK", "RasPi Issue 26 - 2016 UK", "issue number"),
])
def test_r07_reason_names_disputed_field(filename, cover, reason):
    item = inventoried(filename + ".pdf", meta={"title": cover}, first_text=cover, first_text_page=1)
    row, = build_entries([item])
    assert row["action"] == "review" and row["reason"] == f"Conflicting {reason} evidence"
    assert {"source": "page_text", "kind": "issue_pattern", "value": cover, "page": 1} in row["evidence"]
    assert {"source": "embedded_title", "kind": "issue_pattern", "value": cover} in row["evidence"]


@pytest.mark.parametrize("filename, title, cover, name", [
    ("T3 Magazine - October 2016 UK", "T3 - October 2016 UK", "", "T3 - October 2016 (UK)"),
    ("Computeractive - October 1, 2016 UK", "Computeractive - 1 October 2016 UK", "",
     "Computeractive - 1 October 2016 (UK)"),
    ("Computeractive - October 2016 UK", "", "Computeractive - October 15, 2016 UK",
     "Computeractive - 15 October 2016 (UK)"),
    ("scan", "RasPi", "Issue 25", "RasPi - Issue 25"),
])
def test_r07_consistent_clues_still_name_the_issue(filename, title, cover, name):
    item = inventoried(filename + ".pdf", meta={"title": title}, first_text=cover, first_text_page=1)
    row, = build_entries([item])
    assert row["action"] == "clean", row["reason"]
    assert row["dst"] == f"Magazines/{name}.pdf"


@pytest.mark.parametrize("filename, cover", [
    ("T3 - October 2016 UK", "CHIP - October 2016 UK"),
    ("Computeractive - October 1, 2016 UK", "Computeractive - October 15, 2016 UK"),
])
def test_r07_conflicting_issue_keeps_review_copy_and_original(tmp_path, filename, cover):
    from test_review_regressions import Run, call, read
    import archive_done, audit_done
    r = Run(tmp_path, "conflict", file=filename + ".pdf", title=cover, body=cover)
    assert r.row["action"] == "review" and r.row["dst"].startswith("_REVIEW/")
    r.publish()
    call(archive_done, r.man, r.rep)
    call(audit_done, r.man, r.rep)
    assert r.dst.read_bytes() == r.orig
    assert r.src.read_bytes() == r.orig and not r.done.exists()
    row, = read(r.rep)
    assert row["ok"] and row["outcome"] == "review" and not row["problems"]


def test_r12_isbn_without_candidates_needs_decision():
    from proposal import prepare_row
    row = {"src": "scan.pdf", "action": "clean", "isbn": "9780306406157",
           "evidence": [{"source": "filename", "value": "scan"}]}
    with pytest.raises(ValueError, match="isbn_reason"):
        prepare_row(row, {})
    row["isbn_reason"] = "Title and author match the printed imprint on page 2."
    prepare_row(row, {})


ISBN = "9780306406157"
SUPPORTED = {"kind": "isbn", "value": ISBN, "status": "supported"}


@pytest.mark.parametrize("change, allowed", [
    ({"evidence": []}, False),
    ({"evidence": [], "isbn_reason": "   "}, False),
    ({"evidence": [{"kind": "isbn_lookup", "value": "9780486248981", "status": "supported"}]}, False),
    ({"evidence": [SUPPORTED, {"kind": "isbn", "status": "contradiction", "reason": "Conflicting edition"}]}, False),
    ({"evidence": [SUPPORTED]}, True),
    ({"evidence": [{"source": "rendered_page", "page": 1}],
      "isbn_reason": "Copyright page in the rendered page 1 shows this ISBN."}, True),
    ({"isbn": "", "evidence": []}, True),
])
def test_r12_isbn_decisions(change, allowed):
    row = dict({"src": "scan.pdf", "action": "clean", "isbn": ISBN}, **change)
    if allowed:
        prepare_row(row, {})
    else:
        with pytest.raises(ValueError, match="isbn_reason"):
            prepare_row(row, {})


def old_rule(monkeypatch):
    # Reproduce the rule that bound approvals made before R12.
    import proposal
    original = proposal.isbn_decision_problem
    monkeypatch.setattr(proposal, "isbn_decision_problem", lambda row, **_: original(row, historical=True))
    return lambda: monkeypatch.setattr(proposal, "isbn_decision_problem", original)


def unsupported_isbn_run(tmp_path, mode):
    import json
    from test_review_regressions import Run, read
    r = Run(tmp_path, "isbn", mode)
    rows = read(r.man)
    rows[0].update(action="clean", isbn=ISBN)
    rows[0].pop("isbn_reason", None)
    r.man.write_text(json.dumps(rows), encoding="utf-8")
    return r


def test_r12_old_approval_cannot_publish_an_unsupported_isbn(tmp_path, monkeypatch):
    import apply
    from test_review_regressions import call
    r = unsupported_isbn_run(tmp_path, "retain")
    restore = old_rule(monkeypatch)
    r.approve()
    restore()
    code, output = call(apply, r.man, expect=None)
    assert code != 0 and "isbn_reason" in output and "Start a new run" in output
    assert not r.dst.exists() and not list((r.run / "events").glob("*.json"))


def test_r12_runs_published_under_the_old_rule_still_archive_and_restore(tmp_path, monkeypatch):
    import recover
    from test_review_regressions import call
    r = unsupported_isbn_run(tmp_path, "archive")
    restore = old_rule(monkeypatch)
    r.archive()
    restore()
    assert call(recover, "status", "--run-dir", r.run, expect=None)[0] == 0
    assert r.recover("restore", "--src", r.src.name, "--execute")[0] == 0
    assert r.src.read_bytes() == r.orig


def test_r12_reasoned_isbn_still_needs_its_cited_page(tmp_path):
    import json
    import preview
    from render_pages import render_pages
    from test_review_regressions import Run, call, read
    r = Run(tmp_path, "cited", "retain", render=False)
    rows = read(r.man)
    rows[0].update(isbn=ISBN, isbn_reason="Copyright page shows this ISBN.")
    rows[0]["evidence"].append({"source": "rendered_page", "page": 1})
    r.man.write_text(json.dumps(rows), encoding="utf-8")
    assert call(preview, "--run-dir", r.run, expect=None)[0] != 0
    render_pages(r.src, [1], r.run / "pages", dpi=50, source_path=r.src.name)
    r.approve()


def comic_item(path, **more):
    return {"path": path, "ext": path[-4:].lower(), "sha256": "a" * 64, "pages": 3, "container": "zip",
            "comic_info": {}, "comic_info_error": "", "meta": {}, "epub_meta": {}, "first_text": "",
            "error": "", "read_error": "", "metadata_error": "", **more}


def test_first_draft_of_a_comic_archive():
    row, = build_entries([comic_item("in/Saga 012 (2016).cbr", comic_info={"Series": "Saga"})])
    assert (row["type"], row["action"], row["title"], row["dst"]) == (
        "comic", "clean", "Saga 012 (2016)", "Comics/Saga 012 (2016).cbz")
    assert row["reason"] == "Comic archive. Confirm the series, number and year from the cover."
    assert {"source": "comic_info", "fields": {"Series": "Saga"}} in row["evidence"]
    assert (row["author"], row["subject"], row["keywords"], row["date"], row["isbn"], row["issn"]) == ("", "", "", "", "", [])


def test_a_not_usable_comic_archive_goes_to_review():
    row, = build_entries([comic_item("a.cbr", pages=None, metadata_error="has no pages", error="has no pages")])
    assert (row["action"], row["dst"], row["reason"]) == (
        "review", "_REVIEW/a.cbr", "Comic archive is not usable: has no pages")


def test_two_archives_with_one_name_collide_into_review():
    rows = build_entries([comic_item("a.cbr"), comic_item("a.cbz")])
    assert [row["action"] for row in rows] == ["review", "review"]
    assert sorted(row["dst"] for row in rows) == ["_REVIEW/a.cbr", "_REVIEW/a.cbz"]


def test_a_second_draft_keeps_the_curated_manifest_unless_replaced(tmp_path):
    import json
    import build_manifest
    from test_review_regressions import call

    inventory, manifest = tmp_path / "inventory.json", tmp_path / "manifest.json"
    inventory.write_text(json.dumps([comic_item("a.cbz")]), encoding="utf-8")
    call(build_manifest, inventory, "-o", manifest)
    draft = manifest.read_bytes()
    curated = b'[{"src": "a.cbz", "title": "Curated"}]'
    manifest.write_bytes(curated)
    code, printed = call(build_manifest, inventory, "-o", manifest, expect=None)
    assert code == 2
    assert any("already exists" in line and "--replace" in line for line in printed.splitlines())
    assert manifest.read_bytes() == curated
    call(build_manifest, inventory, "-o", manifest, "--replace")
    assert manifest.read_bytes() == draft


def test_a_long_title_is_drafted_with_a_name_the_system_allows():
    title = "word " * 60 + "end"                              # 303 characters
    row, = build_entries([inventoried("a.pdf", meta={"title": title, "author": "Pat Lee"})])
    name = row["dst"].removeprefix("Books/")
    assert row["action"] == "clean" and row["title"] == title
    assert not name_too_long(name) and name.endswith("word.pdf") and len(name) > 240


def test_a_long_subtitle_is_left_out_of_the_drafted_name():
    title = "Main: " + "x" * 300
    row, = build_entries([inventoried("a.pdf", meta={"title": title, "author": "Pat Lee"})])
    assert row["dst"] == "Books/Pat Lee - Main.pdf" and row["title"] == title
    epub = {"title": [title], "authors": ["Pat Lee"], "primary_title": f"Rome: {title}",
            "main_title": "Rome: Main", "subtitle": "x" * 300}
    row, = build_entries([inventoried("a.epub", epub_meta=epub)])
    assert row["dst"] == "Books/Pat Lee - Rome_ Main.epub"
    many = [f"Author Number {n}" for n in range(30)]
    row, = build_entries([inventoried("a.epub", epub_meta=dict(epub, authors=many))])
    assert row["dst"] == "Books/Rome_ Main.epub"                # the authors alone are too long


@pytest.mark.parametrize("name, file", [
    ("b" * 251, "b" * 251 + ".pdf"),                          # exactly as long as allowed
    ("b" * 252, "b" * 251 + ".pdf"),                          # no space to cut at
    ("b" * 251 + " c", "b" * 251 + ".pdf"),                   # the space is the first character that does not fit
    ("b" * 200 + ", - " + "c" * 300, "b" * 200 + ".pdf"),
    ("A " + "b" * 300, "A " + "b" * 249 + ".pdf"),            # a space in the first half is no place to cut
])
def test_a_name_is_cut_at_a_word(name, file):
    assert _file_name(".pdf", name) == file


def test_long_magazine_and_comic_names_are_cut():
    long = "Special " * 40
    magazine, = build_entries([inventoried("a.pdf", meta={"title": long + "Magazine"}, first_text="Issue 25",
                                           first_text_page=1)])
    assert magazine["type"] == "magazine" and magazine["action"] == "clean"
    assert not name_too_long(magazine["dst"].removeprefix("Magazines/")) and magazine["dst"].endswith("Special.pdf")
    comic, = build_entries([comic_item(long + "9.cbr")])
    assert not name_too_long(comic["dst"].removeprefix("Comics/")) and comic["dst"].endswith("Special.cbz")


def test_a_pdf_with_damaged_xmp_is_drafted_for_review():
    error = "XMP metadata unreadable: mismatched tag"
    row, = build_entries([inventoried("a.pdf", meta={"title": "Dune", "author": "Pat", "xmp_error": error})])
    assert (row["action"], row["dst"]) == ("review", "_REVIEW/a.pdf") and error in row["reason"]


def test_names_and_fields_a_system_cannot_store():
    assert name_too_long("a" * 256) and not name_too_long("a" * 255)
    assert name_too_long("\u672c" * 100) is (os.name != "nt")       # Windows counts characters, Linux bytes
    assert name_too_long("\U0001f600" * 128) and not name_too_long("\U0001f600" * 60)    # two units, four bytes each
    assert control_field({"publisher": "Pub\x0bX"}) == "publisher"
    assert control_field({"authors": ["A\x00"]}) == "authors"
    assert control_field({"main_title": "A\x85"}) == "main_title"
    for bad in ("\x7f", "\ufffe", "\uffff", "\ud800"):
        assert control_field({"keywords": f"a{bad}"}) == "keywords"
    assert control_field({"title": "\ufffd \U0001f600"}) is None
    assert control_field({"subject": "one\r\n\ttwo"}) is None
    assert control_field({"title_reason": "a\x0b", "title": "T"}) is None                 # never written to the file


def test_a_long_name_in_a_script_without_spaces_keeps_as_much_as_fits():
    name = _file_name(".pdf", "A " + "\u672c" * 300)
    fits = 249 if os.name == "nt" else 83                     # 251 characters, or 251 bytes at three bytes each
    assert name == "A " + "\u672c" * fits + ".pdf" and not name_too_long(name)


def test_an_issue_number_is_no_day_and_may_have_a_comma():
    fields = issue_fields("RasPi ISSUE 25 MAY 2016")
    assert (fields["issue number"], fields["day"], fields["month"], fields["year"]) == (25, None, "may", 2016)
    assert issue_fields("RasPi Issue 25 14 May 2016")["day"] == 14
    assert issue_fields("RasPi $5.25 May 2016")["day"] is None
    assert issue_fields("RasPi Issue 1,412")["issue number"] == 1412
    assert issue_fields("Top 1,000 Games - October 2016")["masthead"] == "top 1 000 games"
    assert issue_fields("SPECIAL ISSUE\n14 May 2016")["day"] == 14
    assert issue_fields("RasPi\nISSUE\n25 May 2016")["day"] is None
