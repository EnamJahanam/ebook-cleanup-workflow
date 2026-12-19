"""Resolve EPUB packages and inspect their ZIP resources without extracting them."""
from __future__ import annotations

import hashlib
import posixpath
import re
import zipfile
from pathlib import PurePosixPath
from urllib.parse import unquote, urlsplit

from lxml import etree as ET

DC_NS = "http://purl.org/dc/elements/1.1/"
OPF_NS = "http://www.idpf.org/2007/opf"
OCF_NS = "urn:oasis:names:tc:opendocument:xmlns:container"
NS = {"opf": OPF_NS, "dc": DC_NS, "ocf": OCF_NS}
OPF_MEDIA_TYPE = "application/oebps-package+xml"
EPUB_MIMETYPE = b"application/epub+zip"
BLOCK_SIZE = 1024 * 1024


def parse_xml(stream):
    parser = ET.XMLParser(resolve_entities=False, no_network=True, remove_blank_text=False)
    parsed = ET.parse(stream, parser)
    if parsed.docinfo.doctype:
        raise ValueError("document type declarations are unsupported")
    return parsed.getroot()


def read_package_member(archive: zipfile.ZipFile, name: str):
    try:
        with archive.open(name) as stream:
            return parse_xml(stream)
    except (KeyError, ET.XMLSyntaxError, ValueError) as exc:
        raise ValueError(f"invalid EPUB XML in {name}: {exc}") from exc


def _check_member_name(name: str) -> None:
    parts = name.removesuffix("/").split("/")
    if re.search(r"[\\:\x00-\x1f\x7f]", name) or any(p in ("", ".", "..") for p in parts):
        raise ValueError(f"invalid EPUB archive path {name!r}")


def _resource_name(package_name: str, href: str) -> str | None:
    if not href or re.search(r"[\\\x00-\x1f\x7f]", href):
        raise ValueError(f"invalid EPUB manifest href {href!r}")
    url = urlsplit(href)
    if url.scheme.lower() in {"http", "https"} and url.netloc:
        return None
    if url.scheme or url.netloc or url.query or url.fragment:
        raise ValueError(f"invalid EPUB manifest href {href!r}")
    path = unquote(url.path, errors="strict")
    if path.startswith("/") or re.search(r"[\\:\x00-\x1f\x7f]", path):
        raise ValueError(f"invalid EPUB manifest href {href!r}")
    resolved = posixpath.normpath(posixpath.join(str(PurePosixPath(package_name).parent), path))
    _check_member_name(resolved)
    return resolved


def _element_signature(element) -> tuple:
    return (element.tag, tuple(sorted(element.attrib.items())), (element.text or "").strip(),
            tuple(_element_signature(child) for child in element if isinstance(child.tag, str)))


class EpubPackage:
    def __init__(self, archive: zipfile.ZipFile, rootfile: str | None = None):
        self.archive = archive
        self.members = {info.filename: info for info in archive.infolist()}
        if len(self.members) != len(archive.infolist()):
            raise ValueError("duplicate EPUB ZIP member names")
        for info in archive.infolist():
            _check_member_name(info.orig_filename)
            if info.filename != info.orig_filename:
                raise ValueError(f"invalid EPUB ZIP member name {info.orig_filename!r}")
        mimetype = self.members.get("mimetype")
        if (not mimetype or mimetype != archive.infolist()[0] or mimetype.header_offset != 0
                or mimetype.compress_type != zipfile.ZIP_STORED or mimetype.extra
                or mimetype.file_size != len(EPUB_MIMETYPE)
                or archive.read(mimetype) != EPUB_MIMETYPE):
            raise ValueError("EPUB mimetype must be the first member, stored without extra data")

        container = read_package_member(archive, "META-INF/container.xml")
        renditions = container.findall("ocf:rootfiles/ocf:rootfile", NS)
        if container.tag != f"{{{OCF_NS}}}container" or not renditions:
            raise ValueError("EPUB container does not declare a package")
        package_names = []
        for rendition in renditions:
            name = rendition.get("full-path", "")
            _check_member_name(name)
            if (rendition.get("media-type") != OPF_MEDIA_TYPE
                    or name not in self.members or self.members[name].is_dir()):
                raise ValueError(f"invalid EPUB container rootfile {name!r}")
            package_names.append(name)
        if len(set(package_names)) != len(package_names):
            raise ValueError("EPUB container repeats a package")
        if rootfile is not None:
            if rootfile not in package_names:
                raise ValueError(f"selected EPUB package {rootfile!r} is not declared in the container")
            self.name = rootfile
        elif len(package_names) == 1:
            self.name = package_names[0]
        else:
            raise ValueError("ambiguous EPUB container packages; select an epub_rootfile")

        self.root = read_package_member(archive, self.name)
        self.metadata = self.root.find("opf:metadata", NS)
        manifest = self.root.find("opf:manifest", NS)
        spine = self.root.find("opf:spine", NS)
        if (self.root.tag != f"{{{OPF_NS}}}package"
                or any(len(self.root.findall(f"opf:{tag}", NS)) != 1 for tag in ("metadata", "manifest", "spine"))):
            raise ValueError(f"EPUB package {self.name} needs one metadata, manifest and spine")
        self.version = self.root.get("version", "")
        if not self.version.startswith(("2.", "3.")):
            raise ValueError(f"unsupported EPUB package version {self.version!r}")

        resources = {}
        for item in manifest.findall("opf:item", NS):
            item_id = item.get("id")
            if not item_id or item_id in resources or not item.get("media-type"):
                raise ValueError(f"invalid EPUB manifest item {item_id!r}")
            filename = _resource_name(self.name, item.get("href", ""))
            if filename is not None and (filename not in self.members or self.members[filename].is_dir()):
                raise ValueError(f"EPUB manifest resource missing: {filename}")
            resources[item_id] = filename

        idrefs = [item.get("idref") for item in spine.findall("opf:itemref", NS)]
        if not idrefs or any(not resources.get(ref) for ref in idrefs):
            raise ValueError("EPUB spine is empty or references a missing or remote resource")
        self.spine = [resources[ref] for ref in idrefs]
        if spine.get("toc") and not resources.get(spine.get("toc")):
            raise ValueError("EPUB spine references a missing table of contents")

        ids = [el.get("id") for el in self.root.iter() if el.get("id") is not None]
        if not all(ids) or len(ids) != len(set(ids)):
            raise ValueError("EPUB package has empty or duplicate element IDs")
        self.ids = set(ids)
        self.unique_identifier = self.root.get("unique-identifier")
        if not self.unique_identifier or not any(
                el.get("id") == self.unique_identifier for el in self.metadata.findall("dc:identifier", NS)):
            raise ValueError("EPUB package has no resolvable unique identifier")
        self.refinements = {}
        for meta in self.metadata.findall("opf:meta", NS):
            ref = meta.get("refines", "")
            if ref.startswith("#"):
                ref_id = unquote(ref[1:])
                if ref_id not in self.ids:
                    raise ValueError(f"orphaned EPUB metadata refinement {ref!r}")
                self.refinements.setdefault(ref_id, []).append(meta)
        self.manifest_signature = _element_signature(manifest)
        self.spine_signature = _element_signature(spine)

    def elements(self, tag: str):
        return self.metadata.findall(f"dc:{tag}", NS)

    def refined_values(self, element, property_name):
        return [(ref.text or "").strip() for ref in self.refinements.get(element.get("id"), ())
                if ref.get("property") == property_name]

    def titles(self):
        titles = self.elements("title")
        sub = [el for el in titles if "subtitle" in self.refined_values(el, "title-type")]
        main = [el for el in titles if "main" in self.refined_values(el, "title-type")]
        if len(main) > 1 or len(sub) > 1 or any(el in sub for el in main):
            raise ValueError("ambiguous EPUB main title or subtitle")
        primary = next(iter(main or [el for el in titles if el not in sub]), None)
        return primary, (sub[0] if sub else None)

    def authors(self):
        authors = []
        for element in self.elements("creator"):
            if self.version.startswith("3."):
                roles = self.refined_values(element, "role")
                if not roles and element.get(f"{{{OPF_NS}}}role"):
                    roles = [element.get(f"{{{OPF_NS}}}role")]
            else:
                roles = [element.get(f"{{{OPF_NS}}}role", "aut")]
            author_roles = [role for role in roles if role.casefold().rsplit("/", 1)[-1] in {"aut", "marc:aut"}]
            if author_roles and len(author_roles) != len(roles):
                raise ValueError("EPUB creator has both author and non-author roles")
            if not roles or author_roles:
                authors.append(element)
        return authors

    def member_hashes(self) -> dict[str, str]:
        expected = {}
        for name in self.members:
            if name == self.name:
                continue
            digest = hashlib.sha256()
            with self.archive.open(name) as stream:
                for block in iter(lambda: stream.read(BLOCK_SIZE), b""):
                    digest.update(block)
            expected[name] = digest.hexdigest()
        return expected
