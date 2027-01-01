"""Format-specific metadata readers and writers for PDF, EPUB, MOBI and AZW3."""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import unicodedata
import zipfile
from copy import copy
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path

from lxml import etree as ET
import pikepdf
import pymupdf as fitz

from common import isbn13
from epub_package import BLOCK_SIZE, DC_NS, NS, OPF_NS, EpubPackage, parse_xml
from publish import temp_path

INFO_FIELDS = {
    "title": "/Title", "author": "/Author", "subject": "/Subject", "keywords": "/Keywords",
    "isbn": "/ISBN", "creator_tool": "/Creator", "producer": "/Producer",
    "created": "/CreationDate", "modified": "/ModDate",
}
XMP_FIELDS = {
    "title": "dc:title", "author": "dc:creator", "subject": "dc:description",
    "keywords": "pdf:Keywords", "publisher": "dc:publisher", "creator_tool": "xmp:CreatorTool",
    "producer": "pdf:Producer", "created": "xmp:CreateDate", "modified": "xmp:ModifyDate",
    "metadata_date": "xmp:MetadataDate", "date": "dc:date",
}
METADATA_FIELDS = ("title", "author", "publisher", "date", "subject", "keywords", "isbn", "issn")
ISSN_MARKER = re.compile(r"(?<![\w-])ISSN\s*:?\s*([0-9]{4}-[0-9]{3}[0-9X])(?![\w-])", re.I)
EBOOK_META_TIMEOUT = 60
RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
XMP_IDENTIFIERS = {
    "dc:identifier": f"{{{DC_NS}}}identifier",
    "xmp:Identifier": "{http://ns.adobe.com/xap/1.0/}Identifier",
}


def normalized(value: str | None) -> str:
    return " ".join(unicodedata.normalize("NFC", value or "").split())


def split_creators(value: str) -> list[str]:
    return [name.strip() for name in re.split(r"[;&]", value) if name.strip()]


def checked_authors(entry: dict) -> list[str]:
    names = entry["authors"]
    if not isinstance(names, list) or any(not isinstance(a, str) or not a.strip() for a in names):
        raise ValueError("authors must be a list of nonempty names")
    if "author" in entry and entry["author"] != "; ".join(names):
        raise ValueError("synchronize author with the semicolon-separated display of authors")
    return list(names)


def creators_agree(display: str, names: list[str]) -> bool:
    """Whether a PDF Info display names the same ordered creators as an XMP list."""
    if not normalized(display):
        return True
    wanted = [normalized(name) for name in names]
    joined = {normalized(sep.join(names)) for sep in ("; ", " & ", ", ", " and ")}
    return normalized(display) in joined or [normalized(n) for n in split_creators(display)] == wanted


def pdf_authors(entry: dict, meta: dict) -> list[str] | None:
    """The structured creators for a PDF row, or None for the legacy delimiter split.

    An explicit authors array wins. Otherwise an unchanged display keeps the known XMP list."""
    if "authors" in entry:
        return checked_authors(entry)
    known, display = meta.get("authors") or [], entry.get("author") or ""
    if known and (display == "; ".join(known) or (display == meta.get("author", "")
                                                   and creators_agree(display, known))):
        return list(known)
    return None


def epub_authors(entry: dict, existing: list[str]) -> list[str]:
    if "authors" in entry:
        return checked_authors(entry)
    display = entry.get("author", "")
    if display == "; ".join(existing):
        return existing
    return split_creators(display)


def metadata_values(value) -> list[str]:
    if isinstance(value, set):
        return sorted(str(item) for item in value)
    if isinstance(value, (tuple, list)):
        return [str(item) for item in value]
    return [str(value)] if value is not None and str(value) else []


def issn_markers(keywords: str) -> list[str]:
    return [match.upper() for match in ISSN_MARKER.findall(keywords)]


def has_exact_issn_markers(keywords: str, requested: list[str]) -> bool:
    markers = list(ISSN_MARKER.finditer(keywords))
    for number in {value.upper() for value in requested}:
        matches = [match.group() for match in markers if match.group(1).upper() == number]
        if matches != [f"ISSN {number}"]:
            return False
    return True


def keywords_with_issn(keywords: str, issns: list[str]) -> str:
    if not issns:
        return keywords
    requested = list(dict.fromkeys(number.upper() for number in issns))
    found = set()

    def replace_marker(match):
        number = match.group(1).upper()
        if number not in requested:
            return match.group()
        if number in found:
            return ""
        found.add(number)
        return f"ISSN {number}"

    tags = [part.strip(" ,") for part in ISSN_MARKER.sub(replace_marker, keywords).split(";")]
    tags.extend(f"ISSN {number}" for number in requested if number not in found)
    return "; ".join(tag for tag in tags if tag)


def keyword_tokens(text):
    return [tag.strip() for tag in text.split(";") if tag.strip()]


def proposed_keywords(existing, entry):
    mode, additions = entry.get("keyword_mode"), entry.get("keywords") or ""
    if mode == "merge":
        tags = {}
        for token in keyword_tokens(existing) + keyword_tokens(additions):
            tags.setdefault(token.casefold(), token)
        text = "; ".join(tags.values())
    elif mode == "replace":
        text = additions
    elif "keyword_mode" not in entry:
        text = additions or existing
    else:
        raise ValueError("keyword_mode must be merge or replace")
    return keywords_with_issn(text, entry.get("issn") or [])


def keyword_changes(before, after):
    def changes(old, new, prefix=""):
        remaining = list(new)
        preserved, removed = [], []
        for token in old:
            if token in remaining:
                preserved.append(token)
                remaining.remove(token)
            else:
                removed.append(token)
        return {prefix + "preserved": preserved, prefix + "removed": removed, prefix + "added": remaining}

    old, new = keyword_tokens(before), keyword_tokens(after)
    return {"before": old, "after": new, **changes(old, new),
            **changes(issn_markers(before), issn_markers(after), "issn_")}


def _sibling_temp(path: Path) -> Path:
    # The target name may already be as long as the system allows, so it is not part of this name.
    # Only the name: pikepdf writes through a private temporary file of its own when the file already exists.
    return temp_path(path.parent, ".tag-", ".tmp")


def _pdf_document(path: Path):
    doc = fitz.open(path)
    if not doc.is_pdf or doc.needs_pass or doc.is_repaired:
        doc.close()
        raise ValueError("PDF is malformed, unreadable or requires a password")
    return doc


def _xmp_creators(path: Path) -> list[str]:
    with pikepdf.open(path, attempt_recovery=False) as pdf:
        xmp = pdf.open_metadata(set_pikepdf_as_editor=False, update_docinfo=False, strict=True)
        return metadata_values(xmp.get("dc:creator"))


def read_pdf_meta(path: Path) -> dict:
    with _pdf_document(path) as doc:
        meta = {k: v for k, v in doc.metadata.items() if v}
        # Info /Author is one display string; XMP dc:creator keeps the ordered creator boundaries.
        try:
            if creators := _xmp_creators(path):
                meta["authors"] = creators
        except Exception as exc:  # A damaged XMP packet must not make a readable PDF unreadable.
            meta["xmp_error"] = f"XMP metadata unreadable: {exc}"
        for i in range(min(3, doc.page_count)):
            text = "\n".join(normalized(line) for line in doc[i].get_text().splitlines()).strip()
            if text:
                return {"pages": doc.page_count, "meta": meta, "first_text": text, "first_text_page": i + 1}
        return {"pages": doc.page_count, "meta": meta, "first_text": "", "first_text_page": None}


def _xmp_descriptions(root):
    return [description for rdf in root.iter(f"{RDF}RDF") for description in rdf.findall(f"{RDF}Description")]


def _identifier_locations(descriptions, tag):
    for description in descriptions:
        if tag in description.attrib:
            yield description, tag
        for prop in description.findall(tag):
            items = [item for collection in prop for item in collection.findall(f"{RDF}li")]
            for item in items or [prop]:
                qualified = item.find(f".//{RDF}value")
                value = qualified if qualified is not None else item
                resource = f"{RDF}resource"
                yield value, resource if resource in value.attrib else None


def _identifier_value(element, attr):
    return (element.get(attr) if attr else element.text or "").strip()


def _write_xmp_isbn(pdf, isbn):
    # Editing the RDF items in place preserves qualified identifiers such as shelf marks.
    stream = pdf.Root.Metadata
    root = parse_xml(BytesIO(stream.read_bytes()))
    descriptions = _xmp_descriptions(root)
    if not descriptions:
        rdf = next(root.iter(f"{RDF}RDF"), None)
        if rdf is None:
            raise ValueError("PDF XMP does not contain RDF metadata")
        descriptions = [ET.SubElement(rdf, f"{RDF}Description", {f"{RDF}about": ""})]
    urn = f"urn:isbn:{isbn}"
    for key, tag in XMP_IDENTIFIERS.items():
        locations = list(_identifier_locations(descriptions, tag))
        isbn_locations = [(el, attr) for el, attr in locations if isbn13(_identifier_value(el, attr))]
        if isbn_locations:
            for el, attr in isbn_locations:
                if attr:
                    el.set(attr, urn)
                else:
                    el.text = urn
            continue
        if key == "dc:identifier":
            if not locations:
                ET.SubElement(descriptions[0], tag).text = urn
            continue
        prop = next((el for desc in descriptions for el in desc.findall(tag)), None)
        collection = (next((child for child in prop if child.tag in {f"{RDF}Bag", f"{RDF}Seq"}), None)
                      if prop is not None else None)
        if collection is None and locations:
            if prop is None and len(locations) == 1 and locations[0][1] == tag:
                description, _ = locations[0]
                value = description.attrib.pop(tag)
                prop = ET.SubElement(description, tag)
                collection = ET.SubElement(prop, f"{RDF}Bag")
                ET.SubElement(collection, f"{RDF}li").text = value
            elif prop is not None and len(locations) == 1:
                wrapper = ET.Element(tag)
                prop.getparent().replace(prop, wrapper)
                prop.tag = f"{RDF}li"
                collection = ET.SubElement(wrapper, f"{RDF}Bag")
                collection.append(prop)
            else:
                raise ValueError("ambiguous PDF XMP identifier collection")
        elif collection is None:
            prop = ET.SubElement(descriptions[0], tag)
            collection = ET.SubElement(prop, f"{RDF}Bag")
        ET.SubElement(collection, f"{RDF}li").text = urn
    stream.write(ET.tostring(root.getroottree(), encoding="utf-8"))


def _pdf_stores(pdf) -> tuple[dict, dict]:
    info = {field: str(pdf.docinfo.get(key, "")) for field, key in INFO_FIELDS.items()}
    xmp = pdf.open_metadata(set_pikepdf_as_editor=False, update_docinfo=False, strict=True)
    properties = {}
    for field, key in XMP_FIELDS.items():
        values = metadata_values(xmp.get(key))
        properties[field] = values if field in {"author", "publisher", "date"} else next(iter(values), "")
    stream = pdf.Root.get("/Metadata")
    descriptions = _xmp_descriptions(parse_xml(BytesIO(stream.read_bytes()))) if stream is not None else []
    for key, tag in XMP_IDENTIFIERS.items():
        properties[key] = [_identifier_value(el, attr) for el, attr in _identifier_locations(descriptions, tag)]
    return info, properties


def read_pdf_stores(path: Path) -> tuple[dict, dict, bool]:
    with pikepdf.open(path, attempt_recovery=False) as pdf:
        return *_pdf_stores(pdf), pdf.is_encrypted


def _edit_pdf(pdf, entry: dict) -> None:
    xmp_isbn = isbn13(entry.get("isbn"))
    with pdf.open_metadata(set_pikepdf_as_editor=False, update_docinfo=False, strict=True) as xmp:
        for field in ("title", "author", "subject", "publisher"):
            if value := entry.get(field):
                if field in INFO_FIELDS:
                    pdf.docinfo[INFO_FIELDS[field]] = value
                if field == "author":
                    # The approved list goes to XMP as is; only legacy rows fall back to a split.
                    value = checked_authors(entry) if entry.get("authors") else split_creators(value)
                xmp[XMP_FIELDS[field]] = [value] if field == "publisher" else value
        if "author" in (entry.get("remove") or []):
            if "/Author" in pdf.docinfo:
                del pdf.docinfo["/Author"]
            xmp.pop("dc:creator", None)
        if entry.get("keywords") or entry.get("issn") or "keyword_mode" in entry:
            pdf.docinfo["/Keywords"] = proposed_keywords(str(pdf.docinfo.get("/Keywords", "")), entry)
            xmp["pdf:Keywords"] = proposed_keywords(str(xmp.get("pdf:Keywords", "")), entry)
    if xmp_isbn:
        pdf.docinfo["/ISBN"] = xmp_isbn
        _write_xmp_isbn(pdf, xmp_isbn)


def write_pdf_meta(path: Path, entry: dict) -> None:
    path = Path(path)
    tmp = _sibling_temp(path)
    try:
        with pikepdf.open(path, attempt_recovery=False) as pdf:
            _edit_pdf(pdf, entry)
            pdf.save(tmp, encryption=True if pdf.is_encrypted else None)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def _dc_text(element) -> str:
    return "".join(element.itertext()) if element is not None else ""


def _selected_isbns(identifiers) -> list[str]:
    numbers = [isbn13(_dc_text(el)) for el in identifiers]
    return list(dict.fromkeys(number for number in numbers if number))


def _published_date(elements):
    return next((el for el in elements if el.get(f"{{{OPF_NS}}}event", "").lower()
                 in {"publication", "published"}), next(
                     (el for el in elements if not el.get(f"{{{OPF_NS}}}event")), None))


def read_epub_meta(path: Path, rootfile: str | None = None) -> dict:
    with zipfile.ZipFile(path) as archive:
        package = EpubPackage(archive, rootfile)
        raw = {tag: [_dc_text(element) for element in package.elements(tag)]
               for tag in ("title", "creator", "identifier", "publisher", "date", "language", "subject")}
        observed = observe_epub(package)
        return dict(raw, primary_title=observed["full_title"], main_title=observed["title"],
                    subtitle=observed["subtitle"], authors=observed["author"])


def checked_title(entry: dict) -> tuple[str, str] | None:
    """The approved EPUB title components, or None for a row without them."""
    if "main_title" not in entry and "subtitle" not in entry:
        return None
    main, sub = entry.get("main_title"), entry.get("subtitle")
    if not isinstance(main, str) or not main.strip() or not isinstance(sub, str):
        raise ValueError("main_title must be a nonempty string and subtitle a string")
    if "title" in entry and normalized(entry["title"]) != normalized(f"{main}: {sub}" if sub else main):
        raise ValueError("synchronize title with main_title and subtitle")
    return main, sub


def observe_epub(package: EpubPackage) -> dict:
    title, subtitle = package.titles()
    observed = {
        "title": normalized(_dc_text(title)), "subtitle": normalized(_dc_text(subtitle)),
        "author": [normalized(_dc_text(el)) for el in package.authors()],
        "publisher": normalized(_dc_text(next(iter(package.elements("publisher")), None))),
        "date": normalized(_dc_text(_published_date(package.elements("date")))),
        "subject": normalized(_dc_text(next(iter(package.elements("subject")), None))),
        "isbn": _selected_isbns(package.elements("identifier")),
        "identifiers": [_dc_text(el) for el in package.elements("identifier")],
        "language": [_dc_text(el) for el in package.elements("language")],
    }
    if observed["subtitle"]:
        observed["full_title"] = f"{observed['title']}: {observed['subtitle']}"
    else:
        observed["full_title"] = observed["title"]
    return observed


def _set_dc(package: EpubPackage, tag: str, element, value: str):
    if element is None:
        element = ET.SubElement(package.metadata, f"{{{DC_NS}}}{tag}")
    element.text = value
    return element


def _update_epub_creators(package: EpubPackage, requested: list[str]) -> None:
    existing = package.authors()
    unused = list(existing)
    by_position = {}
    for idx, name in enumerate(requested):
        matches = [el for el in unused if normalized(_dc_text(el)) == normalized(name)]
        if len(matches) == 1:
            by_position[idx] = matches[0]
            unused.remove(matches[0])
    open_positions = [idx for idx in range(len(requested)) if idx not in by_position]
    if any(el.get("id") or set(el.attrib) - {f"{{{OPF_NS}}}role"} for el in unused):
        if len(unused) != 1 or len(open_positions) != 1:
            raise ValueError("ambiguous EPUB creator remapping would discard creator IDs or refinements")
    by_position.update(zip(open_positions, unused))
    if len(existing) == len(requested) and all(by_position.get(idx) is el for idx, el in enumerate(existing)):
        for creator, name in zip(existing, requested):
            creator.text = name
        return
    parent = package.metadata
    insert_at = parent.index(existing[0]) if existing else len(parent)
    for creator in existing:
        parent.remove(creator)
    for idx, name in enumerate(requested):
        creator = by_position.get(idx)
        if creator is None:
            creator = ET.Element(f"{{{DC_NS}}}creator")
            if package.version.startswith("2."):
                creator.set(f"{{{OPF_NS}}}role", "aut")
        creator.text = name
        parent.insert(insert_at + idx, creator)


def _update_epub_metadata(package: EpubPackage, entry: dict) -> None:
    title, subtitle = package.titles()
    parts = checked_title(entry)
    if parts is None and (value := entry.get("title")):
        # Legacy rows carry only the display. Keep matching nodes and split only where unambiguous.
        current = normalized(_dc_text(title))
        current = f"{current}: {normalized(_dc_text(subtitle))}" if normalized(_dc_text(subtitle)) else current
        if normalized(value) != current:
            if subtitle is not None and value.count(": ") > 1:
                raise ValueError("ambiguous EPUB title division. Record main_title and subtitle.")
            parts = tuple(value.split(": ", 1)) if subtitle is not None and ": " in value else (value, None)
    if parts:
        main, sub = parts
        if normalized(_dc_text(title)) != normalized(main):
            _set_dc(package, "title", title, main)
        if sub and subtitle is None:
            raise ValueError("this EPUB has no subtitle element. Put the whole title in main_title.")
        if sub == "" and normalized(_dc_text(subtitle)):
            raise ValueError("removing the EPUB subtitle would orphan its title-type refinement")
        if sub and normalized(_dc_text(subtitle)) != normalized(sub):
            subtitle.text = sub
    if "authors" in entry or entry.get("author"):
        existing = [normalized(_dc_text(el)) for el in package.authors()]
        if names := epub_authors(entry, existing):
            _update_epub_creators(package, names)
    for tag in ("publisher", "subject", "date"):
        if value := entry.get(tag):
            existing = package.elements(tag)
            element = _published_date(existing) if tag == "date" else next(iter(existing), None)
            _set_dc(package, tag, element, value)

    isbn = isbn13(entry.get("isbn"))
    identifiers = package.elements("identifier")
    if isbn and isbn not in _selected_isbns(identifiers):
        identifier = next((el for el in identifiers if el.get("id") == "isbn"
                           and el.get("id") != package.unique_identifier
                           and isbn13(_dc_text(el))), None)
        if identifier is None:
            identifier = ET.SubElement(package.metadata, f"{{{DC_NS}}}identifier")
            if "isbn" not in package.ids:
                identifier.set("id", "isbn")
        identifier.text = f"urn:isbn:{isbn}"
    if package.version.startswith("3."):
        values = [meta for meta in package.metadata.findall("opf:meta", NS)
                  if meta.get("property") == "dcterms:modified" and not meta.get("refines")]
        if len(values) > 1:
            raise ValueError("ambiguous EPUB modification timestamps")
        modified = values[0] if values else ET.SubElement(package.metadata, f"{{{OPF_NS}}}meta",
                                                           property="dcterms:modified")
        modified.text = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def write_epub_meta(path: Path, entry: dict) -> None:
    path = Path(path)
    tmp = _sibling_temp(path)
    try:
        with zipfile.ZipFile(path) as reader:
            package = EpubPackage(reader, entry.get("epub_rootfile"))
            _update_epub_metadata(package, entry)
            data = ET.tostring(package.root.getroottree(), xml_declaration=True, encoding="utf-8")
            with zipfile.ZipFile(tmp, "w") as writer:
                writer.comment = reader.comment
                for original in reader.infolist():
                    member = copy(original)
                    if member.filename == package.name:
                        writer.writestr(member, data)
                        continue
                    with reader.open(original) as src, writer.open(member, "w") as dst:
                        shutil.copyfileobj(src, dst, length=BLOCK_SIZE)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def _distinct(values) -> list[str]:
    """The nonblank values, each once."""
    found = {}
    for value in values:
        if value.strip():
            found.setdefault(normalized(value), value)
    return list(found.values())


def _pdf_values(pdf) -> dict:
    """Every value of each field in either store of an open PDF."""
    info, xmp = _pdf_stores(pdf)
    authors = xmp["author"]
    if split_creators(info["author"]) and not creators_agree(info["author"], authors):
        authors = [*authors, info["author"]]        # two stores that name different creators
    isbns = [isbn13(value) for value in (info["isbn"], *xmp["dc:identifier"], *xmp["xmp:Identifier"])]
    values = {**{field: [info[field], xmp[field]] for field in ("title", "subject")}, "subtitle": [],
              "author": authors, "publisher": xmp["publisher"], "date": xmp["date"],
              "keywords": keyword_tokens(info["keywords"]) + keyword_tokens(xmp["keywords"]),
              "isbn": [value for value in isbns if value]}
    return {field: _distinct(found) for field, found in values.items()}


def _epub_values(package: EpubPackage) -> dict:
    """Every value of each field in an EPUB package. The main title comes first."""
    main, subtitle = package.titles()
    titles = [main, *(el for el in package.elements("title") if el is not main and el is not subtitle)]
    elements = {"title": titles, "subtitle": [subtitle], "author": package.authors(),
                **{field: package.elements(field) for field in ("publisher", "subject", "date")}}
    values = {field: _distinct([normalized(_dc_text(el)) for el in found]) for field, found in elements.items()}
    return {**values, "keywords": [], "isbn": _selected_isbns(package.elements("identifier"))}


def trial_write(path: Path, entry: dict) -> dict:
    """Make the writer's edit of a PDF or EPUB in memory and save nothing.

    Returns every value of each field before and after the edit. Raises what the writer would raise."""
    path = Path(path)
    if path.suffix.lower() == ".pdf":
        with pikepdf.open(path, attempt_recovery=False) as pdf:
            before = _pdf_values(pdf)
            _edit_pdf(pdf, entry)
            return {"before": before, "after": _pdf_values(pdf)}
    with zipfile.ZipFile(path) as archive:
        package = EpubPackage(archive, entry.get("epub_rootfile"))
        before = _epub_values(package)
        _update_epub_metadata(package, entry)
        package.member_hashes()             # the writer copies every member, so a damaged one stops it
        return {"before": before, "after": _epub_values(package)}


def resolve_ebook_meta(explicit: str | None = None) -> str | None:
    path = shutil.which("ebook-meta" if explicit is None else str(explicit))
    if path:
        return str(Path(path).resolve())
    if explicit is not None:
        raise ValueError(f"ebook-meta executable is unavailable: {explicit}")
    return None


def _run_ebook_meta(executable: str, path: Path, options: list[str], operation: str) -> None:
    command = [executable, str(path.resolve()), *options]
    try:
        result = subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=EBOOK_META_TIMEOUT)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"ebook-meta {operation} timed out after {EBOOK_META_TIMEOUT} seconds") from exc
    except OSError as exc:
        raise RuntimeError(f"could not start ebook-meta for {operation}: {exc}") from exc
    if result.returncode:
        diagnostic = normalized(result.stderr or result.stdout)[:2000]
        detail = f": {diagnostic}" if diagnostic else ""
        raise RuntimeError(f"ebook-meta {operation} exited with status {result.returncode}{detail}")


def read_kindle_meta(path: Path, ebook_meta: str) -> dict:
    with path.open("rb") as stream:
        stream.seek(60)
        if stream.read(8) != b"BOOKMOBI":
            raise ValueError(f"invalid MOBI/AZW3 file header: {path.name}")
    with tempfile.TemporaryDirectory(prefix="ebook-meta-read-") as folder:
        opf = Path(folder) / "metadata.opf"
        _run_ebook_meta(ebook_meta, path, ["--to-opf", str(opf)], "readback")
        if not opf.is_file() or opf.stat().st_size == 0:
            raise ValueError("ebook-meta readback produced no OPF metadata")
        with opf.open("rb") as stream:
            package = parse_xml(stream)
    metadata = package.find("opf:metadata", NS)
    if metadata is None or metadata.find("dc:title", NS) is None:
        raise ValueError("ebook-meta readback OPF has no title")

    def values(tag: str):
        return metadata.findall(f"dc:{tag}", NS)

    return {
        "title": normalized(_dc_text(next(iter(values("title")), None))),
        "author": [normalized(_dc_text(el)) for el in values("creator")
                   if el.get(f"{{{OPF_NS}}}role", "aut").casefold() == "aut"],
        "publisher": normalized(_dc_text(next(iter(values("publisher")), None))),
        "date": normalized(_dc_text(_published_date(values("date")))),
        "subject": normalized(_dc_text(next(iter(values("description")), None))),
        "keywords": [normalized(_dc_text(el)) for el in values("subject")],
        "isbn": _selected_isbns(values("identifier")),
    }


def write_kindle_meta(path: Path, entry: dict, ebook_meta: str | None) -> bool:
    executable = resolve_ebook_meta(ebook_meta)
    if executable is None:
        return False
    options = []
    for name, value in (
        ("title", entry.get("title")),
        ("authors", " & ".join(split_creators(entry.get("author") or ""))),
        ("publisher", entry.get("publisher")),
        ("isbn", isbn13(entry.get("isbn"))),
        ("date", entry.get("date")),
        ("comments", entry.get("subject")),
        ("tags", entry.get("keywords", "").replace(";", ",") if entry.get("keywords") else ""),
    ):
        if value:
            options.extend((f"--{name}", value))
    if options:
        _run_ebook_meta(executable, path, options, "write")
    return True
