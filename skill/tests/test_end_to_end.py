import pymupdf as fitz

from apply import apply_manifest
from build_manifest import build_entries
from inventory import inventory_dir
from report import build_report
from verify import verify_manifest


def test_pipeline_on_two_files(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    for name, title in [("T3 Magazine - October 2016  UK.pdf", "T3"),
                        ("Chip - August 2016  MY.pdf", "Chip")]:
        doc = fitz.open()
        doc.new_page()
        doc.set_metadata({"title": title})
        doc.save(src / name)
        doc.close()
    inv = inventory_dir(src)
    man = build_entries(inv)
    for e in man:
        e["title"] = e["title"] + " (verified)"
    out = tmp_path / "out"
    log = apply_manifest(man, src, out, ebook_meta=None)
    assert all(l.startswith("OK") for l in log), log
    rows = verify_manifest(man, src, out)
    assert all(r["ok"] for r in rows), rows
    md = build_report(man, inv, rows)
    assert "## Renames" in md and "## Verification" in md
