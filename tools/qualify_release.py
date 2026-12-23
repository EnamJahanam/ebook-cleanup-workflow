"""Qualify a release from a separate working directory before activation."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from package_skill import REQUIRED_FILES, package_files, package_skill


ENTRYPOINTS = (
    "inventory", "dedupe", "scan_ids", "lookup_isbn", "build_manifest", "render_pages",
    "preview", "apply", "verify", "archive_done", "audit_done", "recover", "report",
    "make_audit_html", "install_agents",
)


def _check_workflow(candidate: Path, working: Path, env: dict[str, str]) -> None:
    """Exercise a real retain-mode run independently of the bundled tests."""
    import io
    import zipfile

    from lxml import etree
    import pymupdf
    from PIL import Image

    def cli(name: str, *args) -> bytes:
        command = [sys.executable, "-B", str(candidate / "scripts" / (name + ".py")), *map(str, args)]
        result = subprocess.run(command, cwd=working, env=env, check=True,
                                capture_output=True, timeout=30)
        return result.stdout

    for name in ENTRYPOINTS:
        if b"--help" not in cli(name, "--help"):
            raise OSError(f"Missing CLI help for {name}")

    source, output, done, run = (working / name for name in ("Input Δ", "Clean", "Done", "Run"))
    source.mkdir()
    original = source / "book.pdf"
    cleaned = output / "Books/Author - Qualified.pdf"
    with pymupdf.open() as document:
        # The page prints the proposed title and author, so the preview's title check passes.
        document.new_page().insert_text((30, 40), "Qualified\nby Author")
        document.save(original)
    before = sha256(original.read_bytes()).hexdigest()
    comic, picture = source / "comic.cbz", io.BytesIO()
    Image.new("RGB", (60, 80), (200, 40, 40)).save(picture, "PNG")
    page = picture.getvalue()
    with zipfile.ZipFile(comic, "w") as archive:
        archive.writestr("page1.png", page)
    cli("inventory", source, "--run-dir", run, "--output-root", output,
        "--done", done, "--archive-mode", "retain")
    manifest, report = run / "manifest.json", run / "verify_report.json"
    row = {"src": original.name, "dst": "Books/Author - Qualified.pdf", "action": "clean",
           "title": "Qualified", "author": "Author"}
    comic_row = {"src": comic.name, "dst": "Comics/Qualified Comic - Issue 001 (2016).cbz", "action": "clean",
                 "type": "comic", "title": "Qualified Comic - Issue 001 (2016)",
                 "evidence": [{"source": "rendered_page", "page": 1, "text": "QUALIFIED COMIC\n#1\n2016"}]}
    manifest.write_text(json.dumps([row, comic_row]), encoding="utf-8")
    cli("render_pages", "--inventory", run / "inventory.json", "--source", source, "-o", run / "pages")
    cli("preview", "--run-dir", run)
    digest = json.loads((run / "preview.json").read_text(encoding="utf-8")).get("digest")
    if not digest:
        raise OSError("Retain-mode qualification failed: preview missing approval digest")
    cli("preview", "--run-dir", run, "--approve", digest)
    cli("apply", manifest, "--run-dir", run)
    cli("verify", manifest, "--run-dir", run)
    cli("archive_done", manifest, report, "--run-dir", run)
    cli("audit_done", manifest, report, "--run-dir", run)

    audit = json.loads((run / "audit.json").read_text(encoding="utf-8"))
    rows = json.loads(report.read_text(encoding="utf-8"))
    book = next((r for r in rows if r.get("src") == original.name), {})
    after = sha256(cleaned.read_bytes()).hexdigest()
    with pymupdf.open(cleaned) as document:
        title = document.metadata["title"]
    if (audit.get("problems") != [] or done.exists() or sha256(original.read_bytes()).hexdigest() != before
            or after == before or title != "Qualified"
            or book.get("ok") is not True or book.get("outcome") != "verified"
            or book.get("source_sha256") != before or book.get("output_sha256") != after):
        raise OSError("Retain-mode qualification failed: audit, metadata or hashes did not match")
    try:
        with zipfile.ZipFile(output / comic_row["dst"]) as archive:
            same_page = archive.read("page1.png") == page
            tag = etree.fromstring(archive.read("ComicInfo.xml"))
    except (OSError, KeyError, zipfile.BadZipFile, etree.XMLSyntaxError):
        same_page, tag = False, None
    tags = {name: tag.findtext(name) for name in ("Series", "Number", "Year")} if tag is not None else {}
    if (len(rows) != 2 or any(r.get("ok") is not True or r.get("outcome") != "verified" for r in rows)
            or not same_page or tags != {"Series": "Qualified Comic", "Number": "1", "Year": "2016"}):
        raise OSError("Retain-mode qualification failed: the comic archive was not cleaned as approved")


def verify_release(candidate: Path, working: Path) -> None:
    from importlib.metadata import PackageNotFoundError, version
    from packaging.requirements import Requirement

    candidate, working = candidate.resolve(), working.resolve()
    if working.is_relative_to(candidate):
        raise OSError("Use a working directory outside the candidate")
    package_files(candidate)
    env = {k: v for k, v in os.environ.items() if k.upper() not in {"PYTHONPATH", "PYTEST_ADDOPTS"}}
    for line in (candidate / "constraints.txt").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        requirement = Requirement(line)
        if requirement.marker and not requirement.marker.evaluate():
            continue
        try:
            installed = version(requirement.name)
        except PackageNotFoundError as exc:
            raise OSError(f"Candidate needs {requirement}, which is missing") from exc
        if installed not in requirement.specifier:
            raise OSError(f"Candidate needs {requirement}; installed {installed}")

    python = [sys.executable, "-B", "-m"]
    subprocess.run([*python, "pip", "check"], cwd=working, env=env, check=True, timeout=60)
    _check_workflow(candidate, working, env)
    tests = [*python, "pytest", "-q", "-p", "no:cacheprovider", str(candidate / "tests")]
    collected = subprocess.run([*tests, "--collect-only"], cwd=working, env=env, check=True,
                               stdout=subprocess.PIPE, timeout=180)
    modules = {line.partition(b"::")[0].replace(b"\\", b"/").split(b"/")[-1]
               for line in collected.stdout.splitlines() if b"::" in line}
    for name in REQUIRED_FILES:
        if name.startswith("tests/test_") and Path(name).name.encode() not in modules:
            raise OSError(f"No tests collected from {name}")
    subprocess.run(tests, cwd=working, env=env, check=True, timeout=600)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    args = parser.parse_args(argv)
    try:
        with TemporaryDirectory(prefix="pdf-cleanup-qualify-") as directory:
            working = Path(directory)
            verify_release(package_skill(working, args.candidate), working)
    except (OSError, ValueError, ImportError, subprocess.SubprocessError) as exc:
        print(f"Qualification failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.stderr.reconfigure(errors="backslashreplace")
    raise SystemExit(main())
