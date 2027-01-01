"""Exercise the same entry points used by the installed skill."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pymupdf
import pytest

from test_metadata_epub import make_epub

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def cli(cwd, command, *args, code=0):
    result = subprocess.run(
        [sys.executable, "-B", str(SCRIPTS / f"{command}.py"), *map(str, args)],
        cwd=cwd, env=dict(os.environ, PYTHONIOENCODING="cp1252"), capture_output=True,
        timeout=60,
    )
    assert result.returncode == code, (command, result.stdout, result.stderr)
    return result


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, content):
    path.write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")


def share(folder):
    """Let every account read folder. On Linux an ordinary new folder already does."""
    if os.name == "nt":
        subprocess.run(["icacls", str(folder), "/grant", "*S-1-1-0:(OI)(CI)R"], check=True, capture_output=True)


def closed_to_others(folder):
    """What lies in a shared folder without the access that an ordinary new file or folder gets there."""
    plain = folder / "plain"
    plain.mkdir()
    (plain / "file").touch()
    if os.name != "nt":
        modes = {True: plain.stat().st_mode, False: (plain / "file").stat().st_mode}
        return [str(path) for path in folder.rglob("*") if path.stat().st_mode != modes[path.is_dir()]]
    # icacls saves a name and its access list on alternating lines. WD is every account.
    subprocess.run(["icacls", str(folder), "/save", str(plain / "file"), "/t"], check=True, capture_output=True)
    lines = (plain / "file").read_text(encoding="utf-16-le").splitlines()
    assert len(lines) > 6       # more than folder, plain and its file
    return [name for name, rules in zip(lines[::2], lines[1::2]) if ";;;WD)" not in rules]


def pdf(path, label):
    with pymupdf.open() as doc:
        doc.new_page().insert_text((30, 40), label)
        doc.set_metadata({"title": label, "author": "Author"})
        doc.save(path)


def test_absent_source_fails_at_cli(tmp_path):
    result = cli(tmp_path, "inventory", "missing", "-o", "inventory.json", code=2)
    assert not (tmp_path / "inventory.json").exists()
    assert b"Traceback" not in result.stderr


@pytest.fixture
def batch(tmp_path, monkeypatch):
    path = tmp_path / "no-calibre"
    path.mkdir()
    monkeypatch.setenv("PATH", str(path))
    source, output, done, run = [tmp_path / name for name in ("Input", "Clean", "Done", "Run")]
    source.mkdir()
    pdf(source / "東京.pdf", "A useful PDF")
    shutil.copyfile(source / "東京.pdf", source / "duplicate.pdf")
    (source / "bad.pdf").write_bytes(b"broken scan")
    make_epub(source)
    # Recognizable Palm database ebook headers. The real writer is tested separately.
    for ext in ("mobi", "azw3"):
        (source / f"sample.{ext}").write_bytes(b"\0" * 60 + b"BOOKMOBI" + b"\0" * 128)
    original = {p.name: p.read_bytes() for p in source.iterdir()}
    return source, output, done, run, original


def approve(tmp_path, batch, mode="archive"):
    source, output, done, run, original = batch
    cli(tmp_path, "inventory", source, "--run-dir", run, "--output-root", output,
        "--done", done, "--archive-mode", mode)
    rows = []
    for name in original:
        row = {"src": name, "dst": f"Books/{name}", "action": "clean"}
        if name == "bad.pdf":
            row.update(action="review", dst=f"_REVIEW/{name}", reason="damaged")
        elif name == "duplicate.pdf":
            row.update(action="duplicate", dst=f"_DUPLICATES-for-review/{name}", keeper_src="東京.pdf")
        elif name == "東京.pdf":
            row.update(title="New Title", author="New Author", isbn="9780486248981",
                       isbn_reason="Fixture: manual ISBN decision without printed evidence",
                       title_reason="fixture")
        elif name == "in.epub":
            row.update(title_reason="fixture")
        rows.append(row)
    manifest = run / "manifest.json"
    write(manifest, rows)
    # bad.pdf is damaged on purpose and held for review, so the batch reports it and renders the rest.
    rendered = cli(tmp_path, "render_pages", "--inventory", run / "inventory.json", "--source", source,
                   "-o", run / "pages", code=1)
    assert b"FAIL bad.pdf:" in rendered.stderr
    cli(tmp_path, "preview", "--run-dir", run)
    digest = read(run / "preview.json")["digest"]
    assert not output.exists() and not done.exists()
    cli(tmp_path, "preview", "--run-dir", run, "--approve", digest)
    return manifest


@pytest.mark.parametrize("mode", ["archive", "retain"])
def test_mixed_batch_round_trip(tmp_path, batch, mode):
    source, output, done, run, original = batch
    share(tmp_path)
    manifest = approve(tmp_path, batch, mode)
    verification = run / "verify_report.json"
    cli(tmp_path, "apply", manifest, "--run-dir", run, "--dry-run")
    assert not output.exists()
    cli(tmp_path, "apply", manifest, "--run-dir", run, "--log", run / "apply.log")
    assert "東京.pdf" in (run / "apply.log").read_text(encoding="utf-8")
    cli(tmp_path, "verify", manifest, "--run-dir", run)
    assert sorted(row["outcome"] for row in read(verification)) == [
        "copied", "copied", "duplicate", "review", "verified", "verified"
    ]
    cli(tmp_path, "archive_done", manifest, verification, "--run-dir", run)
    if mode == "archive":
        assert {p.name for p in done.iterdir()} == {"in.epub", "東京.pdf"}
        assert (done / "東京.pdf").read_bytes() == original["東京.pdf"]
    else:
        assert not done.exists()
    assert (source / "bad.pdf").read_bytes() == (output / "_REVIEW/bad.pdf").read_bytes()
    assert sum(p.suffix.lower() in {".pdf", ".epub", ".mobi", ".azw3"}
               for p in output.rglob("*")) == len(original)
    cli(tmp_path, "audit_done", manifest, verification, "--run-dir", run)
    assert read(run / "audit.json")["problems"] == []
    cli(tmp_path, "report", manifest, run / "inventory.json", verification,
        "-o", run / "reports/cleanup-report.md")
    cli(tmp_path, "make_audit_html", manifest, run / "inventory.json", verification,
        run / "audit.json", "-o", run / "reports/audit-trail.html")
    assert "1 ISBNs added" in (run / "reports/cleanup-report.md").read_text(encoding="utf-8")
    if mode == "archive":
        for flags in ((), ("--execute",), ("--execute",)):
            cli(tmp_path, "recover", "restore", "--run-dir", run, "--src", "東京.pdf", *flags)
        assert (source / "東京.pdf").read_bytes() == original["東京.pdf"]
        assert (done / "東京.pdf").read_bytes() == original["東京.pdf"]
        cli(tmp_path, "audit_done", manifest, verification, "--run-dir", run)
    assert closed_to_others(tmp_path) == []     # with the restored book still in place
    if mode == "archive":
        pdf(source / "replacement.pdf", "a different book")
        (source / "replacement.pdf").replace(source / "東京.pdf")
        cli(tmp_path, "recover", "restore", "--run-dir", run, "--src", "東京.pdf", "--execute", code=1)


def test_stale_output_blocks_all_moves(tmp_path, batch):
    source, output, done, run, _ = batch
    manifest = approve(tmp_path, batch)
    verification = run / "verify_report.json"
    cli(tmp_path, "apply", manifest)
    cli(tmp_path, "verify", manifest)
    (output / "Books/東京.pdf").write_bytes(b"changed")
    cli(tmp_path, "archive_done", manifest, verification, code=1)
    assert {p.name for p in source.iterdir()} == set(batch[4])
    assert not done.exists()
    cli(tmp_path, "audit_done", manifest, verification, code=1)
    assert "Books/東京.pdf" in read(run / "audit.json")["output_changed"]


def test_resume_recognizes_published_bytes_and_completed_moves(tmp_path, batch):
    source, output, done, run, original = batch
    manifest = approve(tmp_path, batch)
    cli(tmp_path, "apply", manifest)

    def interrupt_before(*operations):
        # Drop the completion event and the stage closure recorded after it.
        events = sorted((run / "events").glob("*.json"))[-2:]
        assert [read(e)["operation"] for e in events] == list(operations)
        for event in events:
            event.unlink()

    interrupt_before("published", "apply_stage_closed")  # Between publish and its event.
    cli(tmp_path, "recover", "resume", "--run-dir", run)
    interrupt_before("archived", "archive_stage_closed")  # After retiring the source.
    cli(tmp_path, "recover", "resume", "--run-dir", run)
    cli(tmp_path, "recover", "resume", "--run-dir", run)
    assert (done / "東京.pdf").read_bytes() == original["東京.pdf"]
    assert not (source / "東京.pdf").exists()

def test_approval_drift_blocks_writes(tmp_path, batch):
    _, output, done, run, _ = batch
    manifest = approve(tmp_path, batch)
    rows = read(manifest)
    rows[0]["title"] = "changed after approval"
    write(manifest, rows)
    cli(tmp_path, "apply", manifest, code=2)
    assert not output.exists() and not done.exists()
    assert not (run / "events").exists()


def test_changed_source_blocks_archive(tmp_path, batch):
    source, _, done, run, original = batch
    manifest = approve(tmp_path, batch)
    verify = run / "verify_report.json"
    cli(tmp_path, "apply", manifest)
    cli(tmp_path, "verify", manifest)
    pdf(source / "replacement.pdf", "different edition")
    (source / "replacement.pdf").replace(source / "東京.pdf")
    cli(tmp_path, "archive_done", manifest, verify, code=1)
    assert {p.name for p in source.iterdir()} == set(original)
    assert not done.exists()

def test_resume_preserves_recreated_staging_directory(tmp_path, batch):
    _, output, _, run, _ = batch
    manifest = approve(tmp_path, batch, mode="retain")
    cli(tmp_path, "apply", manifest)
    events = sorted((run / "events").glob("*.json"))
    record = next(read(event) for event in reversed(events) if read(event)["operation"] == "apply_stage")
    staged = Path(record["stage"])
    assert output in staged.parents
    assert not staged.exists()
    # A closed stage gives no authority over a folder later created at its path.
    staged.mkdir()
    scratch = staged / "scratch.pdf"
    scratch.write_bytes(b"interrupted scratch")
    unrelated = staged.parent / ".pdf-cleanup-unrelated"
    unrelated.mkdir()
    marker = unrelated / "notes.txt"
    marker.write_text("keep", encoding="utf-8")
    result = cli(tmp_path, "recover", "resume", "--run-dir", run, code=1)
    assert b"unexpected_output" in result.stdout
    assert scratch.read_bytes() == b"interrupted scratch"
    assert marker.read_text(encoding="utf-8") == "keep"
