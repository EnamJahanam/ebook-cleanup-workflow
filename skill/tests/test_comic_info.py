from pathlib import Path

from lxml import etree

from comic_info import (CONVERTED, FIELDS, MISNAMED, SCHEMA_ORDER, TAG_REPLACED, comic_archives, kept_part,
                        planned_tags, read_tag, write_tag)

XSD = Path(__file__).parent / "fixtures" / "ComicInfo-2.0.xsd"
OLD = b"""<?xml version="1.0"?>
<ComicInfo xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <Title>Chapter One</Title>
  <Number>1</Number>
  <Summary>Kept.</Summary>
  <Vendor app="x">kept unknown</Vendor>
  <Publisher>Old</Publisher>
  <Pages><Page Image="0" Type="FrontCover"/></Pages>
</ComicInfo>"""


def names(data):
    return [child.tag for child in etree.fromstring(data)]


def test_schema_order_matches_the_official_schema():
    xs = "{http://www.w3.org/2001/XMLSchema}"
    sequence = etree.parse(str(XSD)).getroot().find(f"{xs}complexType[@name='ComicInfo']/{xs}sequence")
    assert list(SCHEMA_ORDER) == [element.get("name") for element in sequence]
    assert set(FIELDS) <= set(SCHEMA_ORDER)


def test_planned_tags_for_each_name_form():
    issue = {"title": "Saga - Issue 012 (2016)", "authors": ["Brian K. Vaughan", "Fiona Staples"], "publisher": "Image"}
    assert list(planned_tags(issue).items()) == [("Series", "Saga"), ("Number", "12"), ("Year", "2016"),
                                                ("Writer", "Brian K. Vaughan, Fiona Staples"), ("Publisher", "Image")]
    assert planned_tags({"title": "Saga - Volume 03 (2016)", "author": "A; B"}) == {
        "Series": "Saga", "Volume": "3", "Year": "2016", "Writer": "A, B"}
    assert planned_tags({"title": "One Shot", "author": "", "publisher": ""}) == {"Series": "One Shot"}


def test_a_new_tag_file_holds_only_the_planned_fields_and_validates():
    tags = planned_tags({"title": "Saga - Issue 012 (2016)", "author": "A", "publisher": "Image"})
    for start in (None, b"<ComicInfo><Series>broken</ComicInfo>"):
        data = write_tag(start, tags)
        assert names(data) == ["Series", "Number", "Year", "Writer", "Publisher"]
        assert etree.XMLSchema(etree.parse(str(XSD))).validate(etree.fromstring(data))
        assert read_tag(data) == (tags, "")


def test_an_existing_tag_file_keeps_everything_else_where_it_is():
    data = write_tag(OLD, {"Series": "Saga", "Volume": "3", "Year": "2016", "Publisher": "Image"})
    assert names(data) == ["Title", "Series", "Number", "Volume", "Summary", "Year", "Vendor", "Publisher", "Pages"]
    fields, error = read_tag(data)
    assert error == "" and fields["Publisher"] == "Image" and fields["Number"] == "1" and fields["Title"] == "Chapter One"
    assert kept_part(data, ("Series", "Volume", "Year", "Publisher")) == kept_part(OLD, ("Series", "Volume", "Year", "Publisher"))
    assert len(kept_part(OLD, ("Publisher",))) == 5 and b'app="x"' in kept_part(OLD, ())[3]


def test_later_copies_of_a_planned_name_are_in_the_kept_part():
    data = b"<ComicInfo><Writer>A</Writer><Summary>S</Summary><Writer>B</Writer><Writer>C</Writer></ComicInfo>"
    assert kept_part(data, ("Writer",)) == [b"<Summary>S</Summary>", b"<Writer>B</Writer>", b"<Writer>C</Writer>"]


def test_reading_a_tag_file():
    assert read_tag(None) == ({}, "")
    fields, error = read_tag(OLD)
    assert error == "" and fields == {"Title": "Chapter One", "Number": "1", "Summary": "Kept.",
                                     "Vendor": "kept unknown", "Publisher": "Old"}
    for bad in (b"", b"<ComicInfo><Series>x</ComicInfo>", b"<Other/>",
                b"<!DOCTYPE a [<!ENTITY x 'y'>]><ComicInfo>&x;</ComicInfo>"):
        fields, error = read_tag(bad)
        assert fields == {} and error
    assert kept_part(b"<Other/>", ()) == []


def test_the_preview_entry_of_each_kind_of_comic_row():
    rows = [{"src": "a.cbr", "action": "clean", "title": "Saga - Issue 012 (2016)", "publisher": "Image"},
            {"src": "b.cbr", "action": "clean", "title": "One Shot"},
            {"src": "c.cbz", "action": "copy_only", "title": "Kept"},
            {"src": "d.cbz", "action": "review", "title": "d"},
            {"src": "e.pdf", "action": "clean", "title": "A Book"}]
    items = {"a.cbr": {"pages": 24, "container": "rar", "comic_info_error": ""},
             "b.cbr": {"pages": 3, "container": "zip", "comic_info_error": "not valid XML"},
             "c.cbz": {"pages": 5, "container": "zip", "comic_info_error": ""},
             "d.cbz": {"pages": None, "metadata_error": "has no pages"}, "e.pdf": {"pages": 9}}
    assert comic_archives(rows, items) == [
        {"src": "a.cbr", "pages": 24, "container": "rar",
         "tags": {"Series": "Saga", "Number": "12", "Year": "2016", "Publisher": "Image"}, "notes": [CONVERTED]},
        {"src": "b.cbr", "pages": 3, "container": "zip", "tags": {"Series": "One Shot"}, "notes": [MISNAMED, TAG_REPLACED]},
        {"src": "c.cbz", "pages": 5, "container": "zip", "tags": {}, "notes": []}]
