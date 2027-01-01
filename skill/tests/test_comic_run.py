import shutil
import zipfile

import pytest
import rarfile

import apply, archive_done, audit_done, build_manifest, inventory, preview, render_pages, verify
from comic_archive import open_archive
from comic_info import CONVERTED, read_tag
from run_state import approved_plan, load_config
from test_cli import closed_to_others, share
from test_comic_archive import cbz, no_tool, picture, stored_rar
from test_review_regressions import Run, call, read
from test_title_check import edit, previewed

READING = "SAGA\n#12\nImage Comics 2016\nBrian K. Vaughan"
PAGES = [(f"p{n}.png", picture((40 * n, 30, 200 - 30 * n))) for n in range(1, 6)]


class ComicRun:
    """A run over one comic archive, like Run in test_review_regressions: inventory, batch render, first draft."""

    def __init__(self, root, name, mode="archive", file="Saga 012.cbz", entries=None, data=None):
        self.base = root / name
        src, output, done, self.run = [self.base / i for i in ("Input", "Output", "Done", "Run")]
        src.mkdir(parents=True)
        self.src, self.done, self.output = src / file, done / file, output
        if data is None:
            cbz(self.src, PAGES if entries is None else entries)
        else:
            self.src.write_bytes(data)
        self.orig = self.src.read_bytes()
        self.man = self.run / "manifest.json"
        self.inv = self.run / "inventory.json"
        self.rep = self.run / "verify_report.json"
        self.audit = self.run / "audit.json"
        call(inventory, src, "--run-dir", self.run, "--output-root", output, "--done", done, "--archive-mode", mode)
        # An archive that is not usable is reported as a failure, so the exit code is not checked.
        call(render_pages, "--inventory", self.inv, "--source", src, "-o", self.run / "pages", expect=None)
        call(build_manifest, self.inv, "-o", self.man)
        self.row = read(self.man)[0]
        self.dst = output / self.row["dst"]

    def propose(self, **changes):
        """Rewrite the one manifest row as a proven Saga issue, then apply changes."""
        edit(self, **{"title": "Saga - Issue 012 (2016)", "dst": "Comics/Saga - Issue 012 (2016).cbz",
                      "evidence": [{"source": "rendered_page", "page": 1, "text": READING}], **changes})
        self.row = read(self.man)[0]
        self.dst = self.output / self.row["dst"]

    def approve(self):
        call(preview, "--run-dir", self.run)
        call(preview, "--run-dir", self.run, "--approve", read(self.run / "preview.json")["digest"])

    def publish(self):
        self.approve()
        call(apply, self.man)
        call(verify, self.man)

    def archive(self):
        self.publish()
        call(archive_done, self.man, self.rep)
        call(audit_done, self.man, self.rep)
        assert self.done.read_bytes() == self.orig and not self.src.exists()


def test_a_cleaned_comic_needs_a_page_picture_and_a_reading(tmp_path):
    run = ComicRun(tmp_path, "r")
    assert sorted(path.name for path in (run.run / "pages").rglob("*.png")) == [
        "Saga 012 - page 001.png", "Saga 012 - page 003.png", "Saga 012 - page 004.png", "Saga 012 - page 005.png"]
    run.propose(evidence=[])
    record, _ = previewed(run, expect=1)
    assert any(c.startswith("Title not proven: Saga 012.cbz: series, number, year") for c in record["conflicts"])
    run.propose()
    record, _ = previewed(run)
    check, = record["payload"]["title_checks"]
    assert check["kind"] == "comic" and {field["status"] for field in check["fields"]} == {"ai_reading", "matches"}


def test_a_comic_with_no_rendered_page_cannot_be_approved(tmp_path):
    run = ComicRun(tmp_path, "r")
    shutil.rmtree(run.run / "pages")
    run.propose(evidence=[], title_reason="Read from the cover by the owner")
    record, _ = previewed(run, expect=1)
    assert "No page picture: Saga 012.cbz. Render a page before approval." in record["conflicts"]


def test_the_preview_shows_and_binds_the_comic_data(tmp_path, monkeypatch):
    monkeypatch.setattr(rarfile, "tool_setup", no_tool)
    pages = [(f"p{n}.png", picture((n, n, n))) for n in range(1, 6)]
    run = ComicRun(tmp_path, "r", file="Saga 012.cbr", data=stored_rar(pages))
    run.propose(publisher="Image Comics")
    record, _ = previewed(run)
    assert record["payload"]["comic_archives"] == [{
        "src": "Saga 012.cbr", "pages": 5, "container": "rar", "notes": [CONVERTED],
        "tags": {"Series": "Saga", "Number": "12", "Year": "2016", "Publisher": "Image Comics"}}]
    page = (run.run / "reports" / "preview.html").read_text(encoding="utf-8")
    for text in ("Pages: 5", "ComicInfo tags: Series: Saga; Number: 12; Year: 2016; Publisher: Image Comics", CONVERTED):
        assert text in page
    run.approve()
    payload, digest = approved_plan(run.run, load_config(run.run), read(run.man))
    assert digest == record["digest"] and payload["comic_archives"] == record["payload"]["comic_archives"]
    run.propose(publisher="Someone Else")
    with pytest.raises(ValueError, match="plan changed"):
        approved_plan(run.run, load_config(run.run), read(run.man))


def test_a_run_with_no_comic_archive_has_no_comic_key(tmp_path):
    r = Run(tmp_path, "r", "retain", body="Title by Some Author")
    assert "comic_archives" not in previewed(r)[0]["payload"]


def published(run):
    return run.src.parent.parent / "Output" / "Comics" / "Saga - Issue 012 (2016).cbz"

def test_a_cbz_is_cleaned_tagged_archived_and_audited(tmp_path):
    share(tmp_path)
    pages = [(f"p{n}.png", picture((n, n, n))) for n in range(1, 6)]
    old = b"<ComicInfo><Series>Old</Series><Summary>Kept.</Summary></ComicInfo>"
    run = ComicRun(tmp_path, "r", entries=[*pages, ("art/ComicInfo.xml", b"inner"), ("ComicInfo.xml", old)])
    run.propose(authors=["Brian K. Vaughan"], author="Brian K. Vaughan", publisher="Image Comics")
    run.archive()
    with zipfile.ZipFile(published(run)) as output:
        assert output.namelist() == [*(name for name, _ in pages), "art/ComicInfo.xml", "ComicInfo.xml"]
        assert [output.read(name) for name, _ in pages] == [data for _, data in pages]
        assert output.read("art/ComicInfo.xml") == b"inner"
        fields, error = read_tag(output.read("ComicInfo.xml"))
    assert error == "" and fields == {"Series": "Saga", "Number": "12", "Summary": "Kept.", "Year": "2016",
                                     "Writer": "Brian K. Vaughan", "Publisher": "Image Comics"}
    assert read(run.audit)["problems"] == [] and read(run.rep)[0]["outcome"] == "verified"
    assert sorted(path.name for path in published(run).parent.iterdir()) == ["Saga - Issue 012 (2016).cbz"]
    assert closed_to_others(tmp_path) == []

def test_a_cbr_becomes_a_cbz_and_the_original_is_archived(tmp_path, monkeypatch):
    monkeypatch.setattr(rarfile, "tool_setup", no_tool)
    pages = [(f"p{n}.png", picture((n, n, n))) for n in range(1, 6)]
    run = ComicRun(tmp_path, "r", file="Saga 012.cbr", data=stored_rar([("art/", b""), *pages]))
    run.propose()
    run.archive()
    with open_archive(published(run)) as output:
        assert output.container == "zip" and output.names == ["art/", *(name for name, _ in pages), "ComicInfo.xml"]
        assert [output.read(name) for name, _ in pages] == [data for _, data in pages]
    assert run.done.read_bytes() == run.orig and run.done.suffix == ".cbr"

def test_a_tag_file_in_a_subfolder_only_gets_a_new_top_level_one(tmp_path):
    run = ComicRun(tmp_path, "r", "retain", entries=[("p1.png", picture()), ("art/ComicInfo.xml", b"inner")])
    run.propose()
    run.publish()
    with zipfile.ZipFile(published(run)) as output:
        assert output.namelist() == ["p1.png", "art/ComicInfo.xml", "ComicInfo.xml"]

def test_a_not_usable_archive_is_copied_unchanged_to_review(tmp_path):
    run = ComicRun(tmp_path, "r", "retain", file="Broken.cbz", entries=[("notes.txt", b"n")])
    assert (run.row["action"], run.row["dst"]) == ("review", "_REVIEW/Broken.cbz")
    run.publish()
    assert (run.src.parent.parent / "Output" / "_REVIEW" / "Broken.cbz").read_bytes() == run.orig

def test_a_failed_comic_write_publishes_nothing(tmp_path, monkeypatch):
    run = ComicRun(tmp_path, "r", "retain")
    run.propose()
    run.approve()
    monkeypatch.setattr(apply, "write_cbz", lambda *args: (_ for _ in ()).throw(OSError("disk full")))
    code, text = call(apply, run.man, expect=1)
    assert "FAIL Saga 012.cbz: disk full" in text and not published(run).exists()
    assert not any(published(run).parent.glob("*/*.cbz"))        # no staged file is left behind
