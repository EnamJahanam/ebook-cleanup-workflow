"""Build an unpacked pdf-cleanup skill containing only release files."""
from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory


SKILL_SOURCE = Path(__file__).resolve().parents[1] / "skill"
REQUIRED_FILES = (
    "SKILL.md",
    "requirements.txt",
    "constraints.txt",
    "agents/pdf-auditor.md",
    "agents/pdf-documenter.md",
    "agents/pdf-reader.md",
    "references/conventions.md",
    "scripts/apply.py",
    "scripts/archive_done.py",
    "scripts/archive_metadata.py",
    "scripts/audit_done.py",
    "scripts/build_manifest.py",
    "scripts/comic_archive.py",
    "scripts/comic_info.py",
    "scripts/common.py",
    "scripts/dedupe.py",
    "scripts/epub_package.py",
    "scripts/install_agents.py",
    "scripts/inventory.py",
    "scripts/lookup_isbn.py",
    "scripts/make_audit_html.py",
    "scripts/metadata.py",
    "scripts/preflight.py",
    "scripts/preview.py",
    "scripts/proposal.py",
    "scripts/publish.py",
    "scripts/reconcile.py",
    "scripts/recover.py",
    "scripts/render_pages.py",
    "scripts/report.py",
    "scripts/report_output.py",
    "scripts/run_state.py",
    "scripts/scan_ids.py",
    "scripts/title_check.py",
    "scripts/verification_history.py",
    "scripts/verification_run.py",
    "scripts/verify.py",
    "tests/conftest.py",
    "tests/fixtures/ComicInfo-2.0.xsd",
    "tests/fixtures/README.md",
    "tests/fixtures/rar3-solid.rar",
    "tests/fixtures/rar5-quick-open.rar",
    "tests/test_apply.py",
    "tests/test_archive_done.py",
    "tests/test_archive_metadata.py",
    "tests/test_audit_done.py",
    "tests/test_build_manifest.py",
    "tests/test_cli.py",
    "tests/test_comic_archive.py",
    "tests/test_comic_info.py",
    "tests/test_comic_run.py",
    "tests/test_common.py",
    "tests/test_dedupe.py",
    "tests/test_end_to_end.py",
    "tests/test_install_agents.py",
    "tests/test_inventory.py",
    "tests/test_kindle.py",
    "tests/test_lookup_isbn.py",
    "tests/test_make_audit_html.py",
    "tests/test_metadata_epub.py",
    "tests/test_metadata_pdf.py",
    "tests/test_recovery_history.py",
    "tests/test_render_pages.py",
    "tests/test_report.py",
    "tests/test_report_output.py",
    "tests/test_review_regressions.py",
    "tests/test_run_state.py",
    "tests/test_scan_ids.py",
    "tests/test_title_check.py",
    "tests/test_verify.py",
)
RELEASE_PATTERNS = ("scripts/*.py", "tests/test_*.py")


def package_files(source: Path, *, require_complete: bool = True) -> list[Path]:
    """Return relative paths belonging to the package, with no linked content."""
    selected = {Path(name) for name in REQUIRED_FILES}
    for pattern in RELEASE_PATTERNS:
        selected.update(path.relative_to(source) for path in source.glob(pattern))

    release_files = []
    for relative in sorted(selected):
        path = source / relative
        paths = [path, *(source / parent for parent in relative.parents)]
        if any(part.is_symlink() or part.resolve() != part.absolute() for part in paths):
            raise OSError(f"Linked package entry: {path}")
        if path.is_file():
            release_files.append(relative)
        elif require_complete or path.exists():
            raise OSError(f"Missing or invalid package file: {path}")
    return release_files


def package_skill(output: Path, source: Path = SKILL_SOURCE) -> Path:
    source, output = source.resolve(), output.resolve()
    if output.is_relative_to(source):
        raise OSError("Choose a package output directory outside the source skill")
    target = output / "pdf-cleanup"
    if target.exists() or target.is_symlink():
        raise FileExistsError(f"Package already exists: {target}")
    files = package_files(source)
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".package-", dir=output) as scratch:
        stage = Path(scratch) / target.name
        for relative in files:
            destination = stage / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source / relative, destination)
        package_files(stage)
        stage.rename(target)
    return target


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path,
                        help="directory where a new pdf-cleanup/ package will be created")
    args = parser.parse_args(argv)
    try:
        destination = package_skill(args.output)
    except OSError as exc:
        print(f"Package failed: {exc}", file=sys.stderr)
        return 1
    print(destination)
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="backslashreplace")
    sys.stderr.reconfigure(errors="backslashreplace")
    raise SystemExit(main())
