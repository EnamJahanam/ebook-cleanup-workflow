"""Extract ISSN/ISBN identifiers from document text (read-only)."""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import pymupdf as fitz

from common import (IDENTIFIER_DASHES, ISBN_LABEL, announce, edge_positions, isbn13, issn8, load_json,
                    save_json, sha256_file)
from preflight import library_path, require_record_path

DASHES = re.escape(IDENTIFIER_DASHES)
SPACE = r"[ \t\u00a0\u202f]"
ISSN_LABEL = (rf"(?:(?:print|online|electronic)[ \t]+|[ep][{DASHES}]?)?ISSN\b"
              r"(?:[ \t]+(?:print|online|electronic)\b|[ \t]*\((?:print|online|electronic)\))?")
ISSN_RE = re.compile(
    rf"(?<!\w)({ISSN_LABEL})\s*:?\s*([0-9]{{4}}{SPACE}*(?:[{DASHES}]{SPACE}*)?"
    rf"[0-9]{{3}}[0-9Xx])(?![\w{DASHES}])", re.I,
)
_LABEL_RE = re.compile(rf"(?<!\w){ISBN_LABEL}\s*:?\s*", re.I)
_RUN_RE = re.compile(rf"(?<!\w)[0-9Xx]+(?:[ \t\u00a0\u202f{DASHES}]+[0-9Xx]+)*(?!\w)")
_PIECE_RE = re.compile(rf"[0-9Xx]+(?:{SPACE}*[{DASHES}]{SPACE}*[0-9Xx]+)*")
_DIGIT_RE = re.compile(r"[0-9Xx]")
# The back cover and the pages just before it often carry the ISBN or ISSN.
LAST_PAGES = 3


def finding_context(lines, line, split=False):
    index = line - 1
    if not 0 <= index < len(lines):
        raise ValueError("identifier line outside extracted text")
    return " ".join(s.strip()[:240] for s in lines[max(0, index-1):index+2+int(split)])


def context_kind(context):
    for kind, warning in (
        ("bibliography", r"\b(?:bibliography|references|works cited|further reading)\b"),
        ("recommendation", r"\b(?:also like|also by|also available|recommend(?:ed|ations)?)\b"),
        ("advertisement", r"\b(?:advertisement|order (?:now|today)|buy now|special offer)\b"),
    ):
        if re.search(warning, context, re.I):
            return kind
    if re.search(r"(?:©|\bcopyright\b)\s*(?:©\s*)?\d{4}\b|\b(?:first published|published by|"
                 r"this edition|all rights reserved|imprint)\b", context, re.I):
        return "imprint"
    return "unknown"


def _finding(kind: str, value: str, page: int | None, line: int, label: str, printed: str) -> dict:
    return {"kind": kind, "value": value, "page": page, "line": line,
            "label": label, "printed": printed}


def _line_isbns(line: str, previous_label: str) -> list[tuple[str, str, str]]:
    labels = list(_LABEL_RE.finditer(line))
    # A label's 10/13 suffix is not part of the printed number.
    numbers = _LABEL_RE.sub(lambda match: ":" * len(match[0]), line)
    found = []
    for run in _RUN_RE.finditer(numbers):
        pieces = list(_PIECE_RE.finditer(run[0]))
        candidates = []
        for start, piece in enumerate(pieces):
            if value := isbn13(piece[0]):
                candidates.append((start, start, value))
                continue
            for end in range(start + 1, len(pieces)):
                if isbn13(pieces[end][0]):
                    break
                printed = run[0][piece.start():pieces[end].end()]
                if len(_DIGIT_RE.findall(printed)) > 13:
                    break
                if value := isbn13(printed):
                    candidates.append((start, end, value))
        covers = [0] * len(pieces)
        for start, end, _ in candidates:
            for index in range(start, end + 1):
                covers[index] += 1
        for start, end, value in candidates:
            if start != end and any(covers[index] > 1 for index in range(start, end + 1)):
                continue
            offset = run.start() + pieces[start].start()
            label = next((m[0].strip(" :\t") for m in labels if m.end() == offset), "")
            if not line[:offset].strip():
                label = label or previous_label
            printed = line[offset:run.start() + pieces[end].end()]
            found.append((value, label, printed))
    return found


def _split_isbn(line: str, following: str) -> tuple[str, str, str] | None:
    numbers = _LABEL_RE.sub(lambda match: ":" * len(match[0]), line)
    tails = list(_RUN_RE.finditer(numbers))
    right = following.lstrip()
    leading_dash = right[:1] if right and right[0] in IDENTIFIER_DASHES else ""
    if leading_dash:
        right = right[1:].lstrip()
    head = _RUN_RE.match(right)
    if not tails or not head:
        return None
    tail = tails[-1]
    suffix = line[tail.end():].strip()
    if suffix and suffix not in IDENTIFIER_DASHES:
        return None
    prefix = line[:tail.start()]
    if re.search(rf"(?<!\w){ISSN_LABEL}\s*:?\s*$", prefix, flags=re.I):
        return None
    label = next((m[0].strip(" :\t") for m in _LABEL_RE.finditer(prefix)
                  if m.end() == len(prefix)), "")
    if isbn13(tail[0]) or isbn13(head[0]):
        return None
    if not (label or suffix or leading_dash or any(c in IDENTIFIER_DASHES for c in tail[0] + head[0])
            or (not prefix.strip() and head.end() == len(right.rstrip()))):
        return None
    value = isbn13(f"{tail[0]} {head[0]}")
    return (value, label, f"{tail[0]}{suffix}\n{leading_dash}{head[0]}") if value else None


def _summarize(evidence: list[dict], with_evidence: bool) -> dict:
    result = {kind: sorted({record["value"] for record in evidence if record["kind"] == kind})
              for kind in ("issn", "isbn")}
    if with_evidence:
        result["conflicts"] = {kind: ids for kind, ids in result.items() if len(ids) > 1}
        result["evidence"] = evidence
    return result


def extract_ids(text: str, *, page: int | None = None, with_evidence: bool = False) -> dict:
    """Read whole printed candidates before attempting an adjacent-line join."""
    lines = (text or "").splitlines()
    evidence = []
    lines_with_isbn = set()
    previous_label = ""
    for index, line in enumerate(lines):
        for match in ISSN_RE.finditer(line):
            if value := issn8(match[2]):
                evidence.append(_finding("issn", value, page, index + 1, match[1], match[2]))
        for value, label, printed in _line_isbns(line, previous_label):
            lines_with_isbn.add(index)
            evidence.append(_finding("isbn", value, page, index + 1, label, printed))
        label_only = _LABEL_RE.fullmatch(line.strip())
        previous_label = label_only[0].strip(" :\t") if label_only else ""

    joins = {}
    for index, (line, following) in enumerate(zip(lines, lines[1:])):
        if index not in lines_with_isbn and index + 1 not in lines_with_isbn:
            if candidate := _split_isbn(line, following):
                joins[index] = candidate
    for index, (value, label, printed) in joins.items():
        if index - 1 not in joins and index + 1 not in joins:
            evidence.append(_finding("isbn", value, page, index + 1, label, printed))
    for finding in evidence:
        position = finding["line"]
        if not finding["label"] and position > 1 and finding["kind"] == "isbn":
            if label := _LABEL_RE.fullmatch(lines[position-2].strip()):
                finding["label"] = label[0].strip(" :\t")
        context = finding_context(lines, position, "\n" in finding["printed"])
        finding.update(context=context, context_kind=context_kind(context))
    evidence.sort(key=lambda item: item["line"])
    return _summarize(evidence, with_evidence)


def scan_pdf(path: Path, max_pages: int = 40, *, expected_sha256: str | None = None) -> dict:
    if type(max_pages) is not int or max_pages < 1:
        raise ValueError("max_pages must be a positive integer")
    path = Path(path)
    before = path.stat()
    digest = sha256_file(path)
    if expected_sha256 and digest != expected_sha256.lower():
        raise ValueError("PDF has changed since inventory")
    evidence = []
    with fitz.open(path) as doc:
        if doc.needs_pass:
            raise ValueError("PDF is password protected")
        positions = edge_positions(doc.page_count, max_pages, LAST_PAGES)
        for number in positions:
            result = extract_ids(doc[number - 1].get_text(), page=number, with_evidence=True)
            evidence.extend(dict(row, source_sha256=digest) for row in result["evidence"])
        inspected = len(positions)
        truncated = inspected < doc.page_count
    after = path.stat()
    if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) != (
        after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns
    ):
        raise OSError("PDF changed while scanning identifiers")
    return dict(_summarize(evidence, True), pages_inspected=inspected, truncated=truncated, source_sha256=digest)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("inventory", type=Path)
    ap.add_argument("-o", "--output", type=Path, required=True)
    ap.add_argument("--source", type=Path, help="directory the inventory paths are relative to (default: cwd)")
    ap.add_argument("--max-pages", type=int, default=40)
    args = ap.parse_args(argv)
    if args.max_pages < 1:
        ap.error("--max-pages must be positive")
    try:
        output = require_record_path(args.output, args.source)
        if output.suffix.lower() != ".json" or output == args.inventory.resolve():
            raise ValueError("choose a separate .json path for the scan report")
        results = {}
        for it in load_json(args.inventory):
            if it["ext"] != ".pdf":
                continue
            try:
                path = library_path(args.source or Path.cwd(), it["path"])
                results[it["path"]] = scan_pdf(path, args.max_pages, expected_sha256=it.get("sha256"))
            except Exception as exc:  # PyMuPDF errors derive from Exception, not RuntimeError.
                results[it["path"]] = {"error": str(exc)}
        save_json(results, output)
    except (KeyError, OSError, TypeError, ValueError) as exc:
        announce(f"FAIL: {exc}", stream=sys.stderr)
        return 2
    failed = sum("error" in entry for entry in results.values())
    announce(f"{len(results) - failed} PDFs scanned, {failed} failed -> {output}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
