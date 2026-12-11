"""Format-specific metadata readers/writers (PDF, EPUB, MOBI/AZW3)."""
from __future__ import annotations

import re
import shutil
import subprocess
import zipfile
from pathlib import Path

import fitz  # PyMuPDF
import lxml.etree as ET
import pikepdf

from common import isbn13

DC_NS = "http://purl.org/dc/elements/1.1/"
OPF_NS = "http://www.idpf.org/2007/opf"
NS = {"opf": OPF_NS, "dc": DC_NS}


# ---------------- PDF ----------------
def read_pdf_meta(path: Path) -> dict:
    doc = fitz.open(path)
    meta = {k: v for k, v in doc.metadata.items() if v}
    first_text = ""
    for i in range(min(3, doc.page_count)):
        t = re.sub(r"\s+", " ", doc[i].get_text() or "").strip()
        if t:
            first_text = t
            break
    pages = doc.page_count
    doc.close()
    return {"pages": pages, "meta": meta, "first_text": first_text}


def _keywords_with_issn(entry: dict) -> str:
    kw = entry.get("keywords") or ""
    for issn in entry.get("issn") or []:
        marker = f"ISSN {issn}"
        if marker.lower() not in kw.lower():
            kw = f"{kw}; {marker}" if kw else marker
    return kw


def write_pdf_meta(path: Path, entry: dict) -> None:
    path = Path(path)
    work = path.with_name(path.name + ".work")
    tmp = path.with_name(path.name + ".tmp")
    shutil.copy2(path, work)
    try:
        doc = fitz.open(work)
        try:
            meta = {k: v for k, v in doc.metadata.items() if v}
            meta.update({
                "title": entry.get("title") or meta.get("title", ""),
                "author": entry.get("author") or meta.get("author", ""),
            })
            # empty manifest value = unknown -> preserve what both stores already have
            if entry.get("subject"):
                meta["subject"] = entry["subject"]
            keywords = _keywords_with_issn(entry)
            if keywords:
                meta["keywords"] = keywords
            doc.set_metadata(meta)
            doc.saveIncr()
        finally:
            doc.close()

        pdf = pikepdf.open(work, allow_overwriting_input=True)
        try:
            isbn = isbn13(entry.get("isbn"))
            if isbn:
                pdf.docinfo["/ISBN"] = isbn
            with pdf.open_metadata(set_pikepdf_as_editor=False, update_docinfo=False) as xmp:
                if entry.get("title"):
                    xmp["dc:title"] = entry["title"]
                if entry.get("author"):
                    xmp["dc:creator"] = [a.strip() for a in re.split(r"[;&]", entry["author"]) if a.strip()]
                if entry.get("subject"):
                    xmp["dc:description"] = entry["subject"]
                if keywords:
                    xmp["pdf:Keywords"] = keywords
                if isbn:
                    xmp["dc:identifier"] = f"urn:isbn:{isbn}"
                if entry.get("publisher"):
                    xmp["dc:publisher"] = [entry["publisher"]]
            pdf.save(str(tmp), compress_streams=False)
        finally:
            pdf.close()
        tmp.replace(work)
        work.replace(path)
    finally:
        work.unlink(missing_ok=True)
        tmp.unlink(missing_ok=True)


# ---------------- EPUB ----------------
def read_epub_meta(path: Path) -> dict:
    with zipfile.ZipFile(path) as z:
        opf = next(n for n in z.namelist() if n.endswith(".opf"))
        data = z.read(opf)
    root = ET.fromstring(data)
    out = {}
    for tag in ("title", "creator", "identifier", "publisher", "date", "language", "subject"):
        out[tag] = [el.text or "" for el in root.iter(f"{{{DC_NS}}}{tag}")]
    return out


def write_epub_meta(path: Path, entry: dict) -> None:
    path = Path(path)
    with zipfile.ZipFile(path) as zin:
        entries = [(info, zin.read(info.filename)) for info in zin.infolist()]
    idx = next(i for i, (info, _) in enumerate(entries) if info.filename.endswith(".opf"))
    info, data = entries[idx]
    root = ET.fromstring(data)
    meta_el = root.find("opf:metadata", NS)

    def set_dc(tag: str, value: str, attrs: dict | None = None):
        el = root.find(f".//dc:{tag}", NS)
        if el is None:
            el = ET.SubElement(meta_el, f"{{{DC_NS}}}{tag}")
        el.text = value
        for k, v in (attrs or {}).items():
            el.set(k, v)

    if entry.get("title"):
        set_dc("title", entry["title"])
    if entry.get("author"):
        for el in meta_el.findall("dc:creator", NS):
            meta_el.remove(el)
        for name in (a.strip() for a in entry["author"].split(";")):
            if name:
                creator = ET.SubElement(meta_el, f"{{{DC_NS}}}creator")
                creator.text = name
                creator.set(f"{{{OPF_NS}}}role", "aut")
    if entry.get("publisher"):
        set_dc("publisher", entry["publisher"])
    if entry.get("date"):
        set_dc("date", entry["date"])
    if entry.get("subject"):
        set_dc("subject", entry["subject"])
    isbn = isbn13(entry.get("isbn"))
    if isbn:
        existing = meta_el.findall("dc:identifier", NS)
        id_isbn = next((el for el in existing if el.get("id") == "isbn"), None)
        if id_isbn is not None:
            id_isbn.text = f"urn:isbn:{isbn}"
        elif not any(isbn in (el.text or "") for el in existing):
            ident = ET.SubElement(meta_el, f"{{{DC_NS}}}identifier")
            ident.text = f"urn:isbn:{isbn}"
            ident.set("id", "isbn")

    entries[idx] = (info, ET.tostring(root, xml_declaration=True, encoding="utf-8"))
    with zipfile.ZipFile(path, "w") as zout:
        for info, dat in entries:
            zi = zipfile.ZipInfo(info.filename, date_time=info.date_time)
            zi.compress_type = zipfile.ZIP_STORED if info.filename == "mimetype" else zipfile.ZIP_DEFLATED
            zout.writestr(zi, dat)


# ---------------- MOBI / AZW3 ----------------
def write_kindle_meta(path: Path, entry: dict, ebook_meta: str | None) -> bool:
    if not ebook_meta:
        return False
    cmd = [ebook_meta, str(path), "--title", entry.get("title", "")]
    if entry.get("author"):
        cmd += ["--authors", entry["author"].replace(";", " &")]
    if entry.get("publisher"):
        cmd += ["--publisher", entry["publisher"]]
    isbn = isbn13(entry.get("isbn"))
    if isbn:
        cmd += ["--isbn", isbn]
    if entry.get("date"):
        cmd += ["--date", entry["date"]]
    if entry.get("subject"):
        cmd += ["--comments", entry["subject"]]
    if entry.get("keywords"):
        cmd += ["--tags", entry["keywords"].replace(";", ",")]
    r = subprocess.run(cmd, capture_output=True, text=True)
    return r.returncode == 0
