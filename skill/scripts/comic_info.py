"""Read, plan and write the ComicInfo.xml tag file of a comic archive. Knows nothing about archives."""

import io

from lxml import etree

from common import COMIC_FORMATS
from epub_package import parse_xml
from metadata import split_creators
from title_check import comic_parts

CONVERTED = "Converted from RAR to zip. Pages are copied unchanged."
MISNAMED = "Named .cbr but is a zip. The copy is named .cbz."
TAG_REPLACED = "ComicInfo.xml is not valid XML and is replaced by a new one."
FIELDS = ("Series", "Number", "Volume", "Year", "Writer", "Publisher")
SCHEMA_ORDER = (
    "Title", "Series", "Number", "Count", "Volume", "AlternateSeries", "AlternateNumber", "AlternateCount",
    "Summary", "Notes", "Year", "Month", "Day", "Writer", "Penciller", "Inker", "Colorist", "Letterer",
    "CoverArtist", "Editor", "Publisher", "Imprint", "Genre", "Web", "PageCount", "LanguageISO", "Format",
    "BlackAndWhite", "Manga", "Characters", "Teams", "Locations", "ScanInformation", "StoryArc", "SeriesGroup",
    "AgeRating", "Pages", "CommunityRating", "MainCharacterOrTeam", "Review",
)


def _root(data: bytes):
    """The root element and an empty error, or None and why the tag file cannot be used."""
    try:
        root = parse_xml(io.BytesIO(data))
    except (etree.XMLSyntaxError, ValueError):
        return None, "not valid XML"
    if root.tag != "ComicInfo":
        return None, "root element is not ComicInfo"
    return root, ""


def read_tag(data: bytes | None) -> tuple[dict[str, str], str]:
    if data is None:
        return {}, ""
    root, error = _root(data)
    if root is None:
        return {}, error
    fields = {}
    for child in root.iterchildren(etree.Element):
        if len(child) == 0 and child.tag not in fields:
            fields[child.tag] = (child.text or "").strip()
    return fields, ""


def planned_tags(row: dict) -> dict[str, str]:
    parts = comic_parts(row.get("title", ""))
    number = str(parts["number"]) if parts["number"] is not None else ""
    names = row["authors"] if "authors" in row else split_creators(row.get("author", ""))
    values = {
        "Series": parts["series"],
        "Number": number if parts["kind"] == "issue" else "",
        "Volume": number if parts["kind"] == "volume" else "",
        "Year": str(parts["year"]) if parts["year"] is not None else "",
        "Writer": ", ".join(names),
        "Publisher": row.get("publisher") or "",
    }
    return {name: values[name] for name in FIELDS if values[name]}


def comic_archives(entries: list[dict], items: dict[str, dict]) -> list[dict]:
    """The comic part of the preview payload: what each usable comic archive row will become."""
    records = []
    for row in entries:
        src = row["src"]
        item = items.get(src) or {}
        if not src.lower().endswith(tuple(COMIC_FORMATS)) or not item.get("container"):
            continue
        tags, notes = {}, []
        if row["action"] == "clean":
            tags = planned_tags(row)
            if item["container"] == "rar":
                notes.append(CONVERTED)
            if src.lower().endswith(".cbr") and item["container"] == "zip":
                notes.append(MISNAMED)
            if item.get("comic_info_error"):
                notes.append(TAG_REPLACED)
        records.append({"src": src, "pages": item.get("pages"), "container": item["container"],
                        "tags": tags, "notes": notes})
    return records


def write_tag(data: bytes | None, tags: dict[str, str]) -> bytes:
    root = _root(data)[0] if data is not None else None
    if root is None:
        root = etree.Element("ComicInfo", nsmap={"xsi": "http://www.w3.org/2001/XMLSchema-instance",
                                                 "xsd": "http://www.w3.org/2001/XMLSchema"})
        for name in SCHEMA_ORDER:
            if name in tags:
                etree.SubElement(root, name).text = tags[name]
        etree.indent(root)
    else:
        for name, text in tags.items():
            existing = root.find(name)
            if existing is not None:
                existing.text = text
                continue
            rank = SCHEMA_ORDER.index(name)
            anchor = None
            for child in root.iterchildren(etree.Element):
                if child.tag in SCHEMA_ORDER and SCHEMA_ORDER.index(child.tag) < rank:
                    anchor = child
            element = etree.Element(name)
            element.text = text
            if anchor is None:
                element.tail = root.text
                root.insert(0, element)
            else:
                element.tail = anchor.tail
                anchor.addnext(element)
    return etree.tostring(root.getroottree(), xml_declaration=True, encoding="utf-8")


def kept_part(data: bytes | None, tags) -> list[bytes]:
    root = _root(data)[0] if data is not None else None
    if root is None:
        return []
    # write_tag sets only the first element of each planned name, so every later copy is kept.
    kept, seen = [], set()
    for child in root.iterchildren(etree.Element):
        if child.tag in tags and child.tag not in seen:
            seen.add(child.tag)
            continue
        kept.append(etree.tostring(child, method="c14n", with_tail=False))
    return kept
