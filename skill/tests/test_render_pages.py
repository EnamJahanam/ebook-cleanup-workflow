import PIL
import pymupdf as fitz
import pytest
import rarfile
from PIL import Image

import render_pages
import render_pages as renderer
from common import load_json, sha256_file
from inventory import inventory_dir
from render_pages import parse_page_spec, pages_needing_attention, render_record_path
from test_comic_archive import cbz, no_tool, picture, stored_rar
from test_scan_ids import null_page_pdf


def make_pdf(tmp_path):
    p = tmp_path / "scan.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "This page has a proper text layer with plenty of words.")
    doc.new_page()  # image-only / blank page
    page = doc.new_page()
    page.insert_text((72, 72), "\u0001\u0002\u0003\u0001\u0002\u0003 garbage \u0001\u0002\u0003")
    doc.save(p)
    doc.close()
    return p


def test_parse_page_spec():
    assert parse_page_spec("1-3,7") == [1, 2, 3, 7]
    assert parse_page_spec("5") == [5]
    assert parse_page_spec("") == []


def test_pages_needing_attention_flags_blank_and_garbage(tmp_path):
    p = make_pdf(tmp_path)
    doc = fitz.open(p)
    pages = pages_needing_attention(doc)
    doc.close()
    assert pages == [2, 3]


def test_render_pages_writes_pngs(tmp_path):
    p = make_pdf(tmp_path)
    out = tmp_path / "pages"
    written = render_pages.render_pages(p, [1, 2], out, dpi=50)
    assert [w.name for w in written] == ["scan - page 001.png", "scan - page 002.png"]
    assert written[0].read_bytes().startswith(b"\x89PNG")


def test_render_pages_auto_and_range_guard(tmp_path):
    p = make_pdf(tmp_path)
    out = tmp_path / "pages"
    written = render_pages.render_pages(p, None, out, dpi=50, auto=True)
    assert len(written) == 2                       # only pages 2 and 3
    with pytest.raises(ValueError, match="page numbers"):
        render_pages.render_pages(p, [99], out, dpi=50)


def test_auto_respects_limit(tmp_path):
    p = tmp_path / "many.pdf"
    doc = fitz.open()
    for _ in range(5):
        doc.new_page()
    doc.save(p)
    doc.close()
    written = render_pages.render_pages(p, None, tmp_path / "out", dpi=50, auto=True, limit=2)
    assert len(written) == 2                       # never renders the whole document


def test_auto_selection_stops_after_two_blank_pages():
    class Pages:
        page_count = 2000
        reads = 0

        def __getitem__(self, index):
            self.reads += 1
            return self

        def get_text(self):
            return ""

    doc = Pages()
    assert pages_needing_attention(doc, limit=2) == [1, 2]
    assert doc.reads == 2


def test_render_auto_records_scan_limit_and_explicit_pages_are_respected(tmp_path):
    p = make_pdf(tmp_path)
    root = tmp_path / "pages"
    source_path = "sub/scan.pdf"
    written = render_pages.render_pages(p, None, root, source_path=source_path, scan_limit=1, dpi=50)
    assert [path.name for path in written] == ["scan - page 001.png"]
    record_path = render_record_path(root, source_path)
    auto = load_json(record_path)
    assert auto["truncated"] and auto["pages_inspected"] == 1
    assert auto["settings"]["dpi"] == 50
    render_pages.render_pages(p, "3", root, source_path=source_path, scan_limit=1, dpi=50)
    explicit = load_json(record_path)
    assert not explicit["truncated"] and explicit["pages_inspected"] == 0 and explicit["scan_limit"] is None
    # Compatible settings keep the auto page; the diagnostics describe only the latest request.
    assert [row["page"] for row in explicit["pages"]] == [1, 3]


def test_equal_basenames_in_different_folders_keep_their_images(tmp_path):
    root = tmp_path / "pages"
    paths = []
    for sub in ("a", "b"):
        folder = tmp_path / sub
        folder.mkdir()
        p = make_pdf(folder)
        with fitz.open(p) as doc:
            doc[0].insert_text((72, 120), f"Document {sub}")
            doc.saveIncr()
        source_path = f"{sub}/scan.pdf"
        paths.extend(render_pages.render_pages(p, [1], root, source_path=source_path, dpi=50))
        index = render_record_path(root, source_path)
        record = load_json(index)
        assert record["src"] == source_path
        assert record["source_sha256"] == sha256_file(p)
        assert index.parent / record["pages"][0]["file"] == paths[-1]
    assert paths[0] != paths[1] and all(path.is_file() for path in paths)
    assert paths[0].name == paths[1].name and sha256_file(paths[0]) != sha256_file(paths[1])


def test_preview_reuse_checks_pdf_digest_page_and_dpi(tmp_path, monkeypatch):
    p = make_pdf(tmp_path)
    root = tmp_path / "pages"
    calls = []
    save = renderer._save_preview

    def record_call(page, path, dpi):
        calls.append((page.number + 1, dpi))
        return save(page, path, dpi)

    monkeypatch.setattr(renderer, "_save_preview", record_call)
    first = render_pages.render_pages(p, [1], root, dpi=50)
    assert render_pages.render_pages(p, [1], root, dpi=50) == first
    render_pages.render_pages(p, [1, 2], root, dpi=50)
    changed_dpi = render_pages.render_pages(p, [1], root, dpi=75)
    assert changed_dpi != first
    with fitz.open(p) as doc:
        doc[0].insert_text((72, 120), "New document revision")
        doc.saveIncr()
    assert render_pages.render_pages(p, [1], root, dpi=50) != first
    assert calls == [(1, 50), (2, 50), (1, 75), (1, 50)]


@pytest.mark.parametrize("spec", ["-1", "0", "3-1", "2,", "1--2", "1-1000000000"])
def test_invalid_page_requests_are_rejected(spec):
    with pytest.raises(ValueError, match="page range"):
        parse_page_spec(spec, max_page=10)


@pytest.mark.parametrize("option", ["dpi", "limit", "scan_limit"])
def test_renderer_requires_positive_parameters(tmp_path, option):
    with pytest.raises(ValueError, match="positive integers"):
        render_pages.render_pages(make_pdf(tmp_path), None, tmp_path / "pages", **{option: 0})


@pytest.mark.parametrize("change", ["missing", "both", "dpi", "duplicate", "traversal", "added", "removed"])
def test_rendered_evidence_must_match_approval_at_publication(tmp_path, change):
    import apply
    from common import save_json
    from test_review_regressions import Run, call, read

    run = Run(tmp_path, "image", "retain")
    root = run.run / "pages"
    src = run.src.name
    def render(dpi):
        return render_pages.render_pages(run.src, [1], root, dpi=dpi, source_path=src)[0]

    if change != "added":
        image = render(50)
    run.approve()
    sidecar = render_record_path(root, src)
    if change == "added":
        render(50)
    elif change == "removed":
        sidecar.unlink()
    elif change == "dpi":
        render(70)
    elif change == "missing":
        image.unlink()
    else:
        data = read(sidecar)
        page = data["pages"][0]
        if change == "duplicate":
            data["pages"].append(page)
        elif change == "traversal":
            page["file"] = "../outside.png"
        else:
            image.write_bytes(image.read_bytes() + b"changed")
            page["sha256"] = sha256_file(image)
        save_json(data, sidecar)
    assert call(apply, run.man, expect=None)[0] != 0
    assert not run.dst.exists()


def test_missing_cited_image_prevents_preview_and_omits_link(tmp_path):
    import preview
    from common import save_json
    from test_review_regressions import Run, call, read

    run = Run(tmp_path, "citation", "retain", render=False)
    run.row["evidence"].append({"source": "rendered_page", "page": 1})
    save_json([run.row], run.man)
    call(preview, "--run-dir", run.run, expect=1)
    assert read(run.run / "preview.json")["conflicts"]
    html = run.run / "reports" / "preview.html"
    assert "<img src=" not in html.read_text(encoding="utf-8")
    render_pages.render_pages(run.src, [1], run.run / "pages", dpi=50, source_path=run.src.name)
    run.approve()
    assert '<img src="../pages/' in html.read_text(encoding="utf-8")


def test_restore_uses_frozen_evidence_without_cache(tmp_path):
    import shutil
    from test_review_regressions import Run

    run = Run(tmp_path, "frozen")
    root = run.run / "pages"
    render_pages.render_pages(run.src, [1], root, dpi=50, source_path=run.src.name)
    run.archive()
    shutil.rmtree(root)
    assert run.recover("restore", "--execute", "--src", run.src.name)[0] == 0
    assert run.src.read_bytes() == run.orig


def test_r10_incremental_pages_survive(tmp_path):
    from common import load_json
    from render_pages import render_record_path
    src, root = make_pdf(tmp_path), tmp_path / "pages"
    for request in ("1", "2", "2"):
        render_pages.render_pages(src, request, root, source_path="scan.pdf", dpi=50)
    rows = load_json(render_record_path(root, "scan.pdf"))["pages"]
    assert [item["page"] for item in rows] == [1, 2]


def r10_pages(root, source="scan.pdf"):
    return [item["page"] for item in load_json(render_record_path(root, source))["pages"]]


def test_r10_overlap_returns_requested_paths_and_reuses_images(tmp_path, monkeypatch):
    p, root = make_pdf(tmp_path), tmp_path / "pages"
    calls = []
    save = renderer._save_preview
    monkeypatch.setattr(renderer, "_save_preview", lambda page, path, dpi: (calls.append(page.number + 1),
                                                                             save(page, path, dpi)))
    render_pages.render_pages(p, "1-2", root, source_path="scan.pdf", dpi=50)
    written = render_pages.render_pages(p, "2-3", root, source_path="scan.pdf", dpi=50)
    assert [path.name for path in written] == ["scan - page 002.png", "scan - page 003.png"]
    assert r10_pages(root) == [1, 2, 3] and calls == [1, 2, 3]


@pytest.mark.parametrize("change", ["dpi", "bytes"])
def test_r10_changed_settings_or_source_start_a_new_record(tmp_path, change):
    p, root = make_pdf(tmp_path), tmp_path / "pages"
    old, = render_pages.render_pages(p, "1", root, source_path="scan.pdf", dpi=50)
    if change == "bytes":
        with fitz.open(p) as doc:
            doc[0].insert_text((72, 120), "New revision")
            doc.saveIncr()
    render_pages.render_pages(p, "2", root, source_path="scan.pdf", dpi=75 if change == "dpi" else 50)
    record = load_json(render_record_path(root, "scan.pdf"))
    assert [item["page"] for item in record["pages"]] == [2]
    assert record["source_sha256"] == sha256_file(p) and old.is_file()


@pytest.mark.parametrize("damage", ["missing", "bytes", "header"])
def test_r10_damaged_carried_page_fails_until_requested_again(tmp_path, damage):
    p, root = make_pdf(tmp_path), tmp_path / "pages"
    image, = render_pages.render_pages(p, "1", root, source_path="scan.pdf", dpi=50)
    before = render_record_path(root, "scan.pdf").read_bytes()
    if damage == "missing":
        image.unlink()
    elif damage == "bytes":
        image.write_bytes(image.read_bytes() + b"changed")
    else:
        image.write_bytes(b"GIF89a" + image.read_bytes()[6:])
    with pytest.raises(ValueError, match="Request page 1 again"):
        render_pages.render_pages(p, "2", root, source_path="scan.pdf", dpi=50)
    assert render_record_path(root, "scan.pdf").read_bytes() == before
    render_pages.render_pages(p, "1-2", root, source_path="scan.pdf", dpi=50)
    assert r10_pages(root) == [1, 2] and image.read_bytes().startswith(b"\x89PNG")


@pytest.mark.parametrize("edit", ["json", "src", "path", "duplicate", "range"])
def test_r10_damaged_record_is_never_merged(tmp_path, edit):
    from common import save_json
    p, root = make_pdf(tmp_path), tmp_path / "pages"
    render_pages.render_pages(p, "1", root, source_path="scan.pdf", dpi=50)
    record_path = render_record_path(root, "scan.pdf")
    record = load_json(record_path)
    page = record["pages"][0]
    if edit == "json":
        record_path.write_text("{", encoding="utf-8")
    else:
        if edit == "src":
            record["src"] = "other.pdf"
        elif edit == "path":
            page["file"] = "../outside.png"
        elif edit == "duplicate":
            record["pages"].append(dict(page))
        else:
            page["page"] = 99
        save_json(record, record_path)
    with pytest.raises(ValueError, match="damaged render record"):
        render_pages.render_pages(p, "2", root, source_path="scan.pdf", dpi=50)


def test_r10_simultaneous_requests_keep_both_pages(tmp_path, monkeypatch):
    import threading
    p, root = make_pdf(tmp_path), tmp_path / "pages"
    started, release = threading.Event(), threading.Event()
    save = renderer._save_preview

    def slow(page, path, dpi):
        if page.number == 0:
            started.set()
            assert release.wait(10)
        return save(page, path, dpi)

    monkeypatch.setattr(renderer, "_save_preview", slow)
    errors = []
    def request(spec):
        try:
            render_pages.render_pages(p, spec, root, source_path="scan.pdf", dpi=50)
        except Exception as exc:  # reported below
            errors.append(exc)
    first = threading.Thread(target=request, args=("1",))
    first.start()
    assert started.wait(10)
    second = threading.Thread(target=request, args=("2",))
    second.start()
    second.join(0.5)
    assert second.is_alive()          # waits for the first request instead of overwriting it
    release.set()
    first.join(10)
    second.join(20)
    assert not errors and r10_pages(root) == [1, 2]


def test_r10_same_stem_in_two_folders_accumulates_separately(tmp_path):
    root = tmp_path / "pages"
    for sub, spec in (("a", "1"), ("b", "2"), ("a", "3")):
        folder = tmp_path / sub
        folder.mkdir(exist_ok=True)
        p = folder / "scan.pdf"
        if not p.exists():
            make_pdf(folder)
        render_pages.render_pages(p, spec, root, source_path=f"{sub}/scan.pdf", dpi=50)
    assert r10_pages(root, "a/scan.pdf") == [1, 3] and r10_pages(root, "b/scan.pdf") == [2]


def test_r10_pages_rendered_separately_are_cited_and_approved(tmp_path, monkeypatch):
    import preview
    import test_review_regressions as fixture
    from common import save_json
    from test_review_regressions import Run, call, read

    single = fixture.pdf

    def two_pages(path, *args):
        single(path, *args)
        with fitz.open(path) as doc:
            doc.new_page()
            doc.saveIncr()

    monkeypatch.setattr(fixture, "pdf", two_pages)
    run = Run(tmp_path, "both", "retain")
    monkeypatch.setattr(fixture, "pdf", single)
    run.row["evidence"] += [{"source": "rendered_page", "page": 1}, {"source": "rendered_page", "page": 2}]
    save_json([run.row], run.man)
    root = run.run / "pages"
    render_pages.render_pages(run.src, "1", root, dpi=50, source_path=run.src.name)
    call(preview, "--run-dir", run.run, expect=1)
    render_pages.render_pages(run.src, "2", root, dpi=50, source_path=run.src.name)
    run.approve()
    frozen, = read(run.run / "approved.json")["payload"]["visual_evidence"]
    assert [page["page"] for page in frozen["pages"]] == [1, 2]
    run.publish()
    assert run.dst.is_file()
    # A later render with other settings replaces the cache but not the frozen approval.
    render_pages.render_pages(run.src, "1", root, dpi=75, source_path=run.src.name)
    assert run.recover("status")[0] == 0


def library(tmp_path, pdfs=(), others=(), broken=(), pages=1):
    """A source folder with real PDFs of the given page count, other ebooks and damaged PDFs."""
    source, out = tmp_path / "library", tmp_path / "pages"
    for name in pdfs:
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with fitz.open() as doc:
            for number in range(1, pages + 1):
                doc.new_page().insert_text((72, 72), f"{path.stem} page {number}")
            doc.save(path)
    for name in (*others, *broken):
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"not a real ebook")
    return source, out


def saved_inventory(tmp_path, source):
    from common import save_json
    from inventory import inventory_dir
    path = tmp_path / "inventory.json"
    save_json(inventory_dir(source), path)
    return path


def test_batch_renders_page_one_of_every_pdf(tmp_path):
    from inventory import inventory_dir
    from render_pages import render_inventory
    source, out = library(tmp_path, pdfs=["a.pdf", "sub/b.pdf"], others=["c.epub"])
    written, failures = render_inventory(inventory_dir(source), source, out)
    assert sorted(p.name for p in written) == ["a - page 001.png", "b - page 001.png"] and failures == []
    assert load_json(render_record_path(out, "sub/b.pdf"))["pages"][0]["page"] == 1


def test_batch_reports_a_bad_pdf_and_renders_the_rest(tmp_path):
    from test_review_regressions import call
    source, out = library(tmp_path, pdfs=["a.pdf"], broken=["bad.pdf"])
    code, text = call(renderer, "--inventory", saved_inventory(tmp_path, source), "--source", source, "-o", out,
                      expect=1)
    assert "FAIL bad.pdf:" in text and (render_record_path(out, "a.pdf")).is_file()


def test_batch_page_merges_with_a_later_request(tmp_path):
    from inventory import inventory_dir
    from render_pages import render_inventory
    source, out = library(tmp_path, pdfs=["a.pdf"], pages=3)
    render_inventory(inventory_dir(source), source, out)
    render_pages.render_pages(source / "a.pdf", "2-3", out, source_path="a.pdf")
    assert [p["page"] for p in load_json(render_record_path(out, "a.pdf"))["pages"]] == [1, 2, 3]


def test_a_pdf_page_over_the_pixel_limit_is_drawn_at_the_highest_dpi_that_fits(tmp_path, monkeypatch, capsys):
    from inventory import inventory_dir
    from render_pages import render_inventory
    monkeypatch.setattr(render_pages, "MAX_PIXELS", 5000)
    source, out = library(tmp_path, pdfs=["a.pdf"], pages=2)
    written, failures = render_inventory(inventory_dir(source), source, out)
    assert failures == []
    (width, height), _ = png_size(written[0])
    assert width * height <= 5000
    with Image.open(written[0]) as image, fitz.open(source / "a.pdf") as doc:
        dpi = round(image.info["dpi"][0])               # the picture itself says how it was drawn
        larger = doc[0].get_pixmap(dpi=dpi + 1)
    assert dpi == 7 and (larger.width + 1) * (larger.height + 1) > 5000
    assert capsys.readouterr().out == f"{written[0]}: drawn at 7 DPI, 150 DPI is over the picture limit\n"
    # It stays in the batch's record, so a later page of the same book joins it. That one fits and needs no note.
    monkeypatch.setattr(render_pages, "MAX_PIXELS", 10_000_000)
    render_pages.render_pages(source / "a.pdf", "2", out, source_path="a.pdf")
    assert [p["page"] for p in load_json(render_record_path(out, "a.pdf"))["pages"]] == [1, 2]
    assert capsys.readouterr().out == ""


def test_a_pdf_page_over_the_limit_at_any_dpi_fails_by_name(tmp_path, monkeypatch):
    monkeypatch.setattr(render_pages, "MAX_PIXELS", 1)
    source, out = library(tmp_path, pdfs=["a.pdf"])
    with pytest.raises(ValueError, match="page 1 exceeds the preview pixel limit at any DPI"):
        render_pages.render_pages(source / "a.pdf", "1", out)


def test_batch_refuses_single_file_options(tmp_path):
    from test_review_regressions import call
    assert call(renderer, "--inventory", "i.json", "--source", tmp_path, "--pages", "1", "-o", tmp_path, expect=2)


def test_batch_does_not_render_a_pdf_inventory_could_not_read(tmp_path):
    from inventory import inventory_dir
    from render_pages import render_inventory
    source, out = library(tmp_path, pdfs=["a.pdf"])
    items = inventory_dir(source)
    items[0].update(pages=None, metadata_error="damaged")       # openable after repair, but not inventoried
    written, failures = render_inventory(items, source, out)
    assert written == [] and failures == ["FAIL a.pdf: inventory could not read this PDF"]
    assert not render_record_path(out, "a.pdf").exists()


def png_size(path):
    with Image.open(path) as image:
        return image.size, image.mode

def test_a_comic_page_picture_is_the_page_itself(tmp_path):
    src = cbz(tmp_path / "Saga.cbz", [("p2.webp", picture((1, 2, 3), (30, 40), "WEBP")), ("p1.jpg", picture(kind="JPEG"))])
    first, second = render_pages.render_pages(src, [1, 2], tmp_path / "pages", source_path="in/Saga.cbz")
    assert (first.name, second.name) == ("Saga - page 001.png", "Saga - page 002.png")
    assert png_size(first) == ((8, 12), "RGB") and png_size(second) == ((30, 40), "RGB")
    record = load_json(render_pages.render_record_path(tmp_path / "pages", "in/Saga.cbz"))
    assert record["settings"] == {"image": "page", "max_pixels": render_pages.MAX_PIXELS, "colorspace": "RGB",
                                  "alpha": False, "pillow": PIL.__version__}
    assert [page["page"] for page in record["pages"]] == [1, 2]

def test_a_comic_page_defaults_to_the_cover_and_a_later_request_merges(tmp_path):
    src = cbz(tmp_path / "a.cbz", [(f"p{n}.png", picture((n, n, n))) for n in range(1, 6)])
    render_pages.render_pages(src, None, tmp_path / "pages", source_path="a.cbz")
    render_pages.render_pages(src, "4-5", tmp_path / "pages", source_path="a.cbz")
    record = load_json(render_pages.render_record_path(tmp_path / "pages", "a.cbz"))
    assert [page["page"] for page in record["pages"]] == [1, 4, 5]

def test_a_large_comic_page_is_scaled_down_and_keeps_its_shape(tmp_path, monkeypatch):
    monkeypatch.setattr(render_pages, "MAX_PIXELS", 5000)
    src = cbz(tmp_path / "a.cbz", [("p1.png", picture(size=(200, 100)))])
    path, = render_pages.render_pages(src, [1], tmp_path / "pages", source_path="a.cbz")
    (width, height), _ = png_size(path)
    assert width * height <= 5000 and width == 2 * height

def test_comic_page_failures_name_the_page(tmp_path, monkeypatch):
    src = cbz(tmp_path / "a.cbz", [("p1.png", b"not a picture"), ("p2.png", picture())])
    with pytest.raises(ValueError, match="page 1 cannot be decoded"):
        render_pages.render_pages(src, [1], tmp_path / "pages", source_path="a.cbz")
    with pytest.raises(ValueError, match="page numbers must be between 1 and 2"):
        render_pages.render_pages(src, [3], tmp_path / "pages", source_path="a.cbz")
    with pytest.raises(ValueError, match="--auto is for PDFs"):
        render_pages.render_pages(src, None, tmp_path / "pages", auto=True, source_path="a.cbz")
    monkeypatch.setattr(render_pages, "MAX_PAGE_BYTES", 10)
    with pytest.raises(ValueError, match="page 2 is larger than 10 bytes"):
        render_pages.render_pages(src, [2], tmp_path / "pages", source_path="a.cbz")

def test_batch_renders_the_cover_and_the_last_three_pages_of_a_comic(tmp_path, monkeypatch):
    monkeypatch.setattr(rarfile, "tool_setup", no_tool)
    source = tmp_path / "in"; source.mkdir()
    cbz(source / "a.cbz", [(f"p{n}.png", picture((n, n, n))) for n in range(1, 9)])
    (source / "b.cbr").write_bytes(stored_rar([("p1.png", picture()), ("p2.png", picture())]))
    (source / "c.cbr").write_bytes(stored_rar([("p1.png", picture())], method=0x33))
    written, failures = render_pages.render_inventory(inventory_dir(source), source, tmp_path / "pages")
    assert [path.name for path in written] == ["a - page 001.png", "a - page 006.png", "a - page 007.png",
                                               "a - page 008.png", "b - page 001.png", "b - page 002.png"]
    assert failures == ["FAIL c.cbr: inventory could not read this comic archive"]

def test_descriptors_keep_pdf_and_comic_settings_apart(tmp_path):
    src = cbz(tmp_path / "a.cbz", [("p1.png", picture())])
    render_pages.render_pages(src, [1], tmp_path / "pages", source_path="a.cbz")
    record = load_json(render_pages.render_record_path(tmp_path / "pages", "a.cbz"))
    record = {key: record[key] for key in ("src", "source_sha256", "settings", "pages")}
    rows = [{"src": "a.cbz", "source_sha256": record["source_sha256"]}]
    inventory = [{"path": "a.cbz", "pages": 1}]
    render_pages.validate_descriptors([record], rows, inventory)
    pdf_settings = {"dpi": 150, "colorspace": "RGB", "alpha": False, "annotations": True, "pymupdf": "1.28.2"}
    with pytest.raises(ValueError, match="invalid render settings"):
        render_pages.validate_descriptors([dict(record, settings=pdf_settings)], rows, inventory)


def test_a_page_that_cannot_be_loaded_is_one_failure_line(tmp_path, capsys):
    null_page_pdf(tmp_path / "bad.pdf")
    assert render_pages.main([str(tmp_path / "bad.pdf"), "-o", str(tmp_path / "pages"), "--pages", "5"]) == 2
    lines = capsys.readouterr().err.splitlines()
    assert len(lines) == 1 and lines[0].startswith("FAIL")


def test_batch_records_a_pymupdf_error_for_its_file(tmp_path, monkeypatch):
    source = tmp_path / "in"; source.mkdir()
    null_page_pdf(source / "bad.pdf")

    def damaged(*args, **kwargs):
        raise fitz.mupdf.FzErrorFormat("cycle in page tree")

    monkeypatch.setattr(render_pages, "render_pages", damaged)
    written, failures = render_pages.render_inventory([{"path": "bad.pdf", "ext": ".pdf", "pages": 5}],
                                                      source, tmp_path / "pages")
    assert written == [] and len(failures) == 1 and failures[0].startswith("FAIL bad.pdf:")
