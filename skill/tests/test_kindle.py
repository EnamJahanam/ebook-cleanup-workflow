import subprocess
from pathlib import Path

import pytest

from metadata import write_kindle_meta
from verify import verify_manifest


def kindle_pair(tmp_path, extension="azw3"):
    source, output = tmp_path / "src", tmp_path / "out"
    source.mkdir()
    output.mkdir()
    row = {"src": f"a.{extension}", "dst": f"a.{extension}", "title": "Expected"}
    payload = bytes(60) + b"BOOKMOBI" + bytes(20)
    for path in (source / row["src"], output / row["dst"]):
        path.write_bytes(payload)
    return source, output, row


def test_empty_kindle_never_verifies(tmp_path):
    source, output, row = kindle_pair(tmp_path)
    (output / row["dst"]).write_bytes(b"")
    row["action"] = "copy_only"
    assert not verify_manifest([row], source, output)[0]["ok"]


def test_kindle_without_tool_is_an_observed_legacy_copy(tmp_path, monkeypatch):
    source, output, row = kindle_pair(tmp_path)
    monkeypatch.setattr("metadata.shutil.which", lambda executable: None)
    result = verify_manifest([row], source, output)[0]
    assert result["ok"] and result["outcome"] == "copied"
    assert result["field_status"]["title"] == "skipped"
    row["action"] = "clean"
    result = verify_manifest([row], source, output)[0]
    assert not result["ok"] and result["outcome"] == "failed"
    assert any("unavailable" in problem for problem in result["problems"])


def test_kindle_invalid_explicit_executable_is_a_configuration_error(tmp_path, monkeypatch):
    from metadata import resolve_ebook_meta

    monkeypatch.setattr("metadata.shutil.which", lambda executable: "ebook-meta" if executable == "ebook-meta" else None)
    with pytest.raises(ValueError, match="unavailable"):
        resolve_ebook_meta(str(tmp_path / "absent.exe"))


def test_kindle_zero_exit_without_opf_is_a_failure(tmp_path, monkeypatch):
    source, output, row = kindle_pair(tmp_path)
    monkeypatch.setattr("metadata.shutil.which", lambda executable: "ebook-meta")
    monkeypatch.setattr("metadata.subprocess.run", lambda args, **kwargs: subprocess.CompletedProcess(args, 0, "", ""))
    result = verify_manifest([row], source, output, ebook_meta="ebook-meta")[0]
    assert not result["ok"]
    assert any("no OPF metadata" in problem for problem in result["problems"])


@pytest.mark.parametrize("failure", ["exit", "timeout"])
def test_kindle_write_failure_reports_attempt(tmp_path, monkeypatch, failure):
    source, _, row = kindle_pair(tmp_path)
    monkeypatch.setattr("metadata.shutil.which", lambda executable: "ebook-meta")

    def run(command, **kwargs):
        assert kwargs["timeout"] > 0
        if failure == "timeout":
            raise subprocess.TimeoutExpired(command, kwargs["timeout"])
        return subprocess.CompletedProcess(command, 5, "", "conversion failed")

    monkeypatch.setattr("metadata.subprocess.run", run)
    with pytest.raises(RuntimeError, match="timed out" if failure == "timeout" else "5.*conversion failed"):
        write_kindle_meta(source / row["src"], row, "ebook-meta")


@pytest.mark.parametrize("extension", ["mobi", "azw3"])
@pytest.mark.parametrize("matches", [True, False])
def test_kindle_reads_metadata_back(tmp_path, monkeypatch, extension, matches):
    source, output, row = kindle_pair(tmp_path, extension)
    row.update(author="Zoë; Renée", publisher="House", isbn="9780486248981", date="2024-03",
               subject="A summary", keywords="history; atlases")
    monkeypatch.setattr("metadata.shutil.which", lambda executable: "ebook-meta")

    def run(command, **kwargs):
        if "--to-opf" in command:
            title = "Expected" if matches and Path(command[1]).parent == output else "Other"
            Path(command[-1]).write_text(
                '<package xmlns="http://www.idpf.org/2007/opf" xmlns:opf="http://www.idpf.org/2007/opf">'
                '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
                f'<dc:title>{title}</dc:title><dc:creator opf:role="aut">Zoë</dc:creator>'
                '<dc:creator opf:role="aut">Renée</dc:creator><dc:publisher>House</dc:publisher>'
                '<dc:identifier opf:scheme="ISBN">9780486248981</dc:identifier>'
                '<dc:date>2024-03-01T00:00:00+00:00</dc:date><dc:description>A summary</dc:description>'
                '<dc:subject>atlases</dc:subject><dc:subject>history</dc:subject></metadata></package>',
                encoding="utf-8")
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr("metadata.subprocess.run", run)
    assert write_kindle_meta(output / row["dst"], row, "ebook-meta")
    result = verify_manifest([row], source, output, ebook_meta="ebook-meta")[0]
    assert result["ok"] is matches
    assert result["field_status"]["title"] == ("confirmed" if matches else "failed")
    assert result["field_status"]["keywords"] == "confirmed"
