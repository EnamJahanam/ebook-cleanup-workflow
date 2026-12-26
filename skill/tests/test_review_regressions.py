import contextlib
import io
import json
import os
from pathlib import Path

import pytest
import pymupdf

import apply, archive_done, audit_done, build_manifest, inventory, make_audit_html
import preview, recover, render_pages, report, verify

def call(module, *args, expect=0):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        code = module.main([str(v) for v in args])
    value = buf.getvalue().strip()
    if expect is not None and code != expect:
        raise RuntimeError((module.__name__, code, value))
    return code, value


def read(file):
    return json.loads(file.read_text(encoding="utf-8"))


def pdf(path, title="Title", body=None, tags=""):
    # By default the page prints its title and author, as a real title page does, so the title check passes.
    body = f"{title}\nSome Author" if body is None else body
    with pymupdf.open() as doc:
        doc.new_page().insert_text((30, 40), body)
        doc.set_metadata({"title": title, "author": "Some Author", "keywords": tags})
        doc.save(path)


class Run:
    def __init__(self, root, name, mode="archive", file="a.pdf", title="Title", tags="", body=None, render=True,
                 others=()):
        self.base = root / name
        src, output, done, self.run = [self.base / i for i in ("Input", "Output", "Done", "Run")]
        src.mkdir(parents=True)
        self.src, self.done = src / file, done / file
        pdf(self.src, title, body, tags)
        for other in others:
            pdf(src / other, Path(other).stem)
        self.orig = self.src.read_bytes()
        self.man = self.run / "manifest.json"
        self.inv = self.run / "inventory.json"
        self.rep = self.run / "verify_report.json"
        self.audit = self.run / "audit.json"
        call(inventory, src, "--run-dir", self.run, "--output-root", output, "--done", done, "--archive-mode", mode)
        if render:
            # Every cleaned PDF needs a page picture before approval.
            call(render_pages, "--inventory", self.inv, "--source", src, "-o", self.run / "pages")
        call(build_manifest, self.inv, "-o", self.man)
        self.row = read(self.man)[0]
        self.dst = output / self.row["dst"]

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

    def recover(self, action, *args):
        return call(recover, action, "--run-dir", self.run, *args, expect=None)


@pytest.mark.parametrize("html", [False, True])
def test_f01_standalone(tmp_path, html):
    r = Run(tmp_path, "reports", "retain")
    r.publish()
    call(audit_done, r.man, r.rep)
    history = r.base / "historical.json"
    history.write_bytes(r.man.read_bytes())
    module = make_audit_html if html else report
    args = [history, r.inv, r.rep] + ([r.audit] if html else [])
    target = r.dst if html else r.src
    before = target.read_bytes()
    code, _ = call(module, *args, "-o", target, expect=None)
    assert target.read_bytes() == before
    assert code != 0


def test_f02_restore_after_recheck(tmp_path):
    r = Run(tmp_path, "restore")
    r.archive()
    r.dst.rename(r.base / "aside.pdf")
    call(verify, r.man, expect=1)
    for flags in [(), ("--execute",), ("--execute",)]:
        assert r.recover("restore", "--src", r.src.name, *flags)[0] == 0
        assert r.src.exists() == bool(flags)
    assert r.src.read_bytes() == r.done.read_bytes() == r.orig
    assert not r.dst.exists()


def test_f02_interrupted(tmp_path):
    r = Run(tmp_path, "intent")
    r.archive()
    last = sorted((r.run / "events").glob("*.json"))[-2:]
    assert [read(e)["operation"] for e in last] == ["archived", "archive_stage_closed"]
    for event in last:
        event.rename(r.base / f"withheld-{event.name}")
    call(verify, r.man)
    for _ in range(2):
        assert r.recover("resume")[0] == 0
    assert not r.src.exists() and r.done.read_bytes() == r.orig
    assert r.recover("restore", "--src", r.src.name, "--execute")[0] == 0


def test_f03_restored(tmp_path):
    r = Run(tmp_path, "restored")
    r.archive()
    assert r.recover("restore", "--src", r.src.name, "--execute")[0] == 0
    r.done.rename(r.base / "other.pdf")
    for op in ("status", "resume", "resume"):
        assert r.recover(op)[0] != 0
        assert r.src.read_bytes() == r.orig and not r.done.exists()
    assert call(archive_done, r.man, r.rep, expect=None)[0] != 0
    assert r.src.read_bytes() == r.orig


def test_f03_retained(tmp_path):
    r = Run(tmp_path, "retained", "retain")
    r.publish()
    r.src.rename(r.base / "elsewhere.pdf")
    assert r.recover("status")[0] != 0


@pytest.mark.parametrize("canonical", [False, True])
def test_f04_contradiction(tmp_path, canonical):
    r = Run(tmp_path, "audit")
    r.publish()
    rows = read(r.rep)
    rows[0]["outcome"] = "copied"
    path = r.rep if canonical else r.run / "other.json"
    path.write_text(json.dumps(rows), encoding="utf-8")
    assert call(audit_done, r.man, path, expect=None)[0] != 0
    assert not r.audit.exists()
    assert call(archive_done, r.man, path, expect=None)[0] != 0
    assert r.src.read_bytes() == r.orig


def test_f05_stale(tmp_path):
    r = Run(tmp_path, "stale")
    r.archive()
    r.dst.rename(r.base / "aside.pdf")
    call(verify, r.man, expect=1)
    for mod, suffix, extra in [(report, "md", []), (make_audit_html, "html", [r.audit])]:
        dst = r.run / "reports" / ("check." + suffix)
        call(mod, r.man, r.inv, r.rep, *extra, "-o", dst)
        text = dst.read_text(encoding="utf-8")
        assert "Re-audit required" in text and "Audit passed" not in text
        assert "0/1 outputs verified" in text


@pytest.mark.parametrize("late", [False, True])
def test_f06_archive_parent(tmp_path, late):
    src, out, done, run = [tmp_path / s for s in ("src", "out", "done", "run")]
    (src / "z").mkdir(parents=True)
    done.mkdir()
    pdf(src / "a.pdf", "One")
    pdf(src / "z/b.pdf", "Two")
    before = {p: p.read_bytes() for p in src.rglob("*.pdf")}
    man, rep = run / "manifest.json", run / "verify_report.json"
    call(inventory, src, "--run-dir", run, "--output-root", out, "--done", done)
    call(build_manifest, run / "inventory.json", "-o", man)
    call(render_pages, "--inventory", run / "inventory.json", "--source", src, "-o", run / "pages")
    if late:
        call(preview, "--run-dir", run)
        call(preview, "--run-dir", run, "--approve", read(run / "preview.json")["digest"])
        call(apply, man)
        call(verify, man)
    (done / "z").write_bytes(b"existing file")
    if late:
        codes = [call(archive_done, man, rep, *flags, expect=None)[0]
                 for flags in [("--dry-run",), ()]]
        assert all(codes)
    else:
        assert call(preview, "--run-dir", run, expect=None)[0] != 0
    assert before == {p: p.read_bytes() for p in src.rglob("*.pdf")}
    assert not (done / "a.pdf").exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows named streams")
def test_f07_stream(tmp_path):
    r = Run(tmp_path, "stream")
    stream = Path(str(r.src) + ":review-note")
    stream.write_bytes(b"annotation")
    assert call(preview, "--run-dir", r.run, expect=None)[0] != 0
    assert stream.read_bytes() == b"annotation"
    assert r.src.read_bytes() == r.orig


def test_f07_mtime(tmp_path):
    r = Run(tmp_path, "mtime")
    os.utime(r.src, (1000000000, 1000000000))
    stamp = r.src.stat().st_mtime_ns
    r.archive()
    assert r.done.stat().st_mtime_ns == stamp
    assert r.recover("restore", "--execute", "--src", r.src.name)[0] == 0
    assert r.src.stat().st_mtime_ns == stamp


def test_f08_recommendation(tmp_path):
    text = "Books you may also like: ISBN 9780486248981"
    r = Run(tmp_path, "isbn", body=text)
    assert r.row["isbn"] == ""
    assert any(e.get("value") == "9780486248981" and "also like" in e.get("context", "")
               for e in r.row["evidence"])


def test_f09_tags(tmp_path):
    r = Run(tmp_path, "issue", file="T3 - October 2016 UK.pdf",
            title="T3", tags="science; ISSN 0317-8471; personal", body="T3\nOctober 2016\nSome Author")
    r.publish()
    with pymupdf.open(r.dst) as doc:
        tags = [s.strip() for s in doc.metadata["keywords"].split(";")]
    assert {"science", "personal", "T3"} <= set(tags)
    assert tags.count("ISSN 0317-8471") == 1


def test_f10_epub_creator(tmp_path):
    import zipfile
    from lxml import etree
    from test_metadata_epub import OPF, make_epub

    src, out, run = [tmp_path / s for s in ("src", "out", "run")]
    src.mkdir()
    make_epub(src, OPF.replace("Old Author", "Research &amp; Development Council"))
    man = run / "manifest.json"
    call(inventory, src, "--run-dir", run, "--output-root", out, "--archive-mode", "retain")
    call(build_manifest, run / "inventory.json", "-o", man)
    man.write_text(json.dumps([dict(read(man)[0], title_reason="fixture")]), encoding="utf-8")
    call(preview, "--run-dir", run)
    call(preview, "--run-dir", run, "--approve", read(run / "preview.json")["digest"])
    call(apply, man)
    call(verify, man)
    with zipfile.ZipFile(out / read(man)[0]["dst"]) as book:
        opf = etree.fromstring(book.read("OPS/main.opf"))
    assert opf.xpath("//*[local-name()='creator']/text()") == ["Research & Development Council"]


def test_f11_preview_image(tmp_path):
    r = Run(tmp_path, "picture", "retain")
    pages = r.run / "pages"
    call(render_pages, r.src, "--source-path", r.src.name, "--pages", "1", "-o", pages)
    call(preview, "--run-dir", r.run)
    digest = read(r.run / "preview.json")["digest"]
    next(pages.rglob("*.png")).write_bytes(b"wrong picture")
    assert call(preview, "--run-dir", r.run, "--approve", digest, expect=None)[0] != 0
    assert not (r.run / "approved.json").exists()


def test_f12_custom_agent(tmp_path):
    from install_agents import install_agents
    from test_install_agents import make_agents

    bundled = make_agents(tmp_path)
    target = tmp_path / "installed"
    target.mkdir()
    custom = target / "pdf-auditor.md"
    custom.write_bytes(b"mine")
    with pytest.raises(OSError, match="local changes"):
        install_agents(bundled, target, "2.4.5")
    assert custom.read_bytes() == b"mine"
    assert not (target / "pdf-documenter.md").exists()


def test_r13_preview_shows_resolved_roots(tmp_path):
    import html
    r = Run(tmp_path, "A & B")
    call(preview, "--run-dir", r.run)
    page = (r.run / "reports/preview.html").read_text(encoding="utf-8")
    config = read(r.run / "run.json")
    for key in ("source", "output", "done", "archive_mode"):
        assert html.escape(config[key], quote=True) in page
    assert read(r.run / "preview.json")["digest"] in page


def r13_page(r):
    return (r.run / "reports/preview.html").read_text(encoding="utf-8")


def test_r13_retain_marks_archive_inactive(tmp_path):
    r = Run(tmp_path, "retain", "retain")
    call(preview, "--run-dir", r.run)
    config, page = read(r.run / "run.json"), r13_page(r)
    assert config["archive_mode"] == "retain"
    assert "<dt>Archive mode</dt><dd><code>retain</code>" in page
    assert "<dt>Archive root</dt><dd><code>inactive: sources stay in place</code>" in page


def test_r13_unicode_ampersand_and_long_roots_are_escaped_whole(tmp_path):
    import html
    r = Run(tmp_path, "東京 & 'Ü' " + "long-directory-name-" * 6)
    call(preview, "--run-dir", r.run)
    config, page = read(r.run / "run.json"), r13_page(r)
    for key in ("source", "output", "done"):
        assert f"<code>{html.escape(config[key], quote=True)}</code>" in page
    assert "'Ü'" not in page and "&#x27;Ü&#x27;" in page and "code{overflow-wrap:anywhere}" in page


def test_r13_changed_output_root_changes_display_and_digest(tmp_path):
    from common import save_json
    r = Run(tmp_path, "roots")
    call(preview, "--run-dir", r.run)
    old_digest, old_page = read(r.run / "preview.json")["digest"], r13_page(r)
    config = read(r.run / "run.json")
    moved = str(Path(config["output"]).with_name("Elsewhere"))
    save_json(dict(config, output=moved), r.run / "run.json")
    call(preview, "--run-dir", r.run)
    new_digest, new_page = read(r.run / "preview.json")["digest"], r13_page(r)
    assert new_digest != old_digest
    assert config["output"] in old_page and config["output"] not in new_page.replace(moved, "")
    assert moved in new_page and new_digest in new_page
    # Rows are identical, so only the roots block and the digest differ.
    # The space estimate reads live free space, so compare the roots block and the rows.
    strip = lambda page, digest, root: (page.split("<details>")[0].replace(digest, "D").replace(root, "R"),
                                        page.split("</details>")[1].replace(root, "R"))
    assert strip(old_page, old_digest, config["output"]) == strip(new_page, new_digest, moved)
    assert call(preview, "--run-dir", r.run, "--approve", old_digest, expect=None)[0] != 0
    assert not (r.run / "approved.json").exists()
    call(preview, "--run-dir", r.run, "--approve", new_digest)


def held_run(tmp_path, mode, unreadable=False):
    r = Run(tmp_path, "held", mode, others=("b.pdf",), render=not unreadable)
    rows = read(r.man)
    assert [row["src"] for row in rows] == ["a.pdf", "b.pdf"]
    rows[1].update(action="hold", dst="", reason="Cannot be read")
    if unreadable:
        # What inventory records for a file it could not read: no fingerprint, only the error.
        items = read(r.inv)
        next(item for item in items if item["path"] == "b.pdf").update(
            sha256=None, pages=None, read_error="Permission denied")
        rows[1]["source_sha256"] = None
        r.inv.write_text(json.dumps(items), encoding="utf-8")
        call(render_pages, "--inventory", r.inv, "--source", r.src.parent, "-o", r.run / "pages")
    r.man.write_text(json.dumps(rows), encoding="utf-8")
    r.approve()
    return r


@pytest.mark.parametrize("mode, held, note", [
    ("archive", 1, "NOTE: 1 held file blocks archiving of every original."),
    ("archive", 2, "NOTE: 2 held files block archiving of every original."),
    ("archive", 0, ""), ("retain", 1, "")])
def test_preview_warns_of_a_held_file_in_archive_mode(tmp_path, mode, held, note):
    r = Run(tmp_path, "held", mode, others=("b.pdf", "c.pdf"))
    rows = read(r.man)
    for row in rows[:held]:
        row.update(action="hold", dst="", reason="Cannot be read")
    r.man.write_text(json.dumps(rows), encoding="utf-8")
    lines = call(preview, "--run-dir", r.run)[1].splitlines()
    record = read(r.run / "preview.json")
    page = (r.run / "reports" / "preview.html").read_text(encoding="utf-8")
    assert [line for line in lines if line.startswith("NOTE")] == ([note] if note else [])
    assert (f"<p>{note}</p>" in page) if note else "NOTE:" not in page
    assert record["conflicts"] == [] and "held file" not in json.dumps(record["payload"])


@pytest.mark.parametrize("mode", ["retain", "archive"])
def test_s4_a_held_file_stops_only_an_archive_run(tmp_path, mode):
    r = held_run(tmp_path, mode)
    held = r.src.with_name("b.pdf")
    original = held.read_bytes()
    assert call(apply, r.man)[1].splitlines().count("HELD b.pdf") == 1
    text = call(verify, r.man)[1]
    assert "HELD b.pdf: Cannot be read" in text and "FAIL" not in text
    row = read(r.rep)[1]
    assert (row["src"], row["ok"], row["outcome"]) == ("b.pdf", False, "held")
    if mode == "retain":
        assert call(archive_done, r.man, r.rep)[1] == "No originals eligible for archive"
        lines = call(audit_done, r.man, r.rep)[1].splitlines()
        assert lines == ["held: b.pdf", "Audit passed"]
        audit = read(r.audit)
        assert audit["held"] == ["b.pdf"] and audit["unverified"] == [] and audit["problems"] == []
    else:
        text = call(archive_done, r.man, r.rep, expect=1)[1]
        assert "b.pdf is on hold, so no original can be archived" in text
        assert not r.done.exists()
        call(audit_done, r.man, r.rep, expect=1)
        audit = read(r.audit)
        assert audit["unverified"] == ["b.pdf"] and audit["held"] == []
    assert r.src.read_bytes() == r.orig and held.read_bytes() == original


def test_s4_resume_finishes_a_retain_run_with_a_held_file(tmp_path):
    r = held_run(tmp_path, "retain")
    code, text = r.recover("resume")
    assert code == 0, text
    assert "HELD b.pdf" in text.splitlines()
    row = read(r.rep)[0]
    assert (row["src"], row["ok"], row["outcome"]) == ("a.pdf", True, "verified")
    assert r.dst.is_file() and r.src.read_bytes() == r.orig


def test_s4_resume_of_an_archive_run_with_a_held_file_moves_nothing(tmp_path):
    r = held_run(tmp_path, "archive")
    code, text = r.recover("resume")
    assert code == 1 and "b.pdf is on hold, so no original can be archived" in text
    assert r.src.read_bytes() == r.orig and not r.done.exists()


def test_s4_the_audit_still_fails_when_a_held_original_changed(tmp_path):
    r = held_run(tmp_path, "retain")
    call(apply, r.man)
    call(verify, r.man)
    r.src.with_name("b.pdf").write_bytes(b"changed")
    text = call(archive_done, r.man, r.rep, expect=1)[1]
    assert "retained source changed: b.pdf" in text
    call(audit_done, r.man, r.rep, expect=1)
    audit = read(r.audit)
    assert audit["source_changed"] == audit["held"] == ["b.pdf"]
    section = report.build_report(read(r.man), read(r.inv), read(r.rep), audit).split("## Audit")[1]
    assert "Audit failed" in section and "- source changed" in section and "- held" not in section


@pytest.mark.parametrize("missing", [False, True])
def test_s4_a_held_file_without_a_fingerprint_must_still_be_there(tmp_path, missing):
    r = held_run(tmp_path, "retain", unreadable=True)
    if missing:
        r.src.with_name("b.pdf").unlink()
    call(apply, r.man)
    call(verify, r.man)
    assert read(r.rep)[1]["source_sha256"] is None
    text = call(audit_done, r.man, r.rep, expect=int(missing))[1]
    assert ("source_changed: b.pdf" in text) == missing
    assert read(r.audit)["source_changed"] == (["b.pdf"] if missing else [])
    code, text = r.recover("resume")
    assert code == int(missing), text
    assert ("source_changed: b.pdf" in text) == missing and ("Audit passed" in text) != missing


def test_s4_a_failed_row_relabelled_as_held_is_refused(tmp_path):
    r = Run(tmp_path, "relabelled", "retain")
    r.publish()
    r.dst.write_bytes(b"changed")
    call(verify, r.man, expect=1)
    rows = read(r.rep)
    assert rows[0]["outcome"] == "failed"
    rows[0]["outcome"] = "held"
    r.rep.write_text(json.dumps(rows), encoding="utf-8")
    for module in (archive_done, audit_done):
        assert "inconsistent verification result: a.pdf" in call(module, r.man, r.rep, expect=1)[1]
    assert not r.audit.exists()
