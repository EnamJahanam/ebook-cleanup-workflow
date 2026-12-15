# PDF Cleanup recovery, installation and metadata implementation plan

> **For agentic workers** — Use superpowers:executing-plans or superpowers:subagent-driven-development for implementation. Check off each step as it passes.

**Goal** — Fix all 13 findings from the review of [8b29e5d](https://github.com/EnamJahanam/pdf-cleanup-workflow/commit/8b29e5d12b7cceb1a664b05a8919c900d2dc5738), including recovery of existing archives, preservation of local edits and accurate approval and readback.

**Architecture** — Keep the current CLIs and portable skill. Use ordered events to prove historical operations, require evidence of ownership before deleting or replacing a file, and journal changes that span multiple directories. Carry structured metadata from the proposal to independent readback.

**Tech stack** — Python 3.10–3.14, pytest, PyMuPDF, pikepdf, lxml, OpenCode V1 and V2, Windows and Linux.

---

## Order and release criteria

| Phase | Findings | Required result |
| --- | --- | --- |
| A · File safety and recovery | R2, R3, R1 | A repeat operation preserves unrelated files and a second publication leaves the original restorable. |
| B · Installation | R4, R5, R6 | A failed or interrupted activation preserves every edit and can recover the prior set. OpenCode identifies the intended active agents. |
| C · Identification and metadata | R7, R8, R9, R12 | Conflicting publications go to review. Creator and title boundaries survive readback. Every newly accepted ISBN has supporting evidence or a recorded decision. |
| D · Approval and reporting | R10, R13, R11 | Cited pages survive incremental rendering. Approval shows the full path choices. Failed checks preserve the evidence needed to explain the failure. |

R1–R5 are high priority. R6–R10, R12 and R13 are medium. R11 is low. Each phase can be reviewed separately. Land R2 before R1 because both touch recovery. R5 builds on R4. Finish R3 before changing the preview writer again in R13. Until A passes, keep originals with `retain` during real use. Exercise archive mode on generated libraries throughout development.

## Task index

- [R1 · Keep archive proof tied to the original publication](#r1)
- [R2 · Limit cleanup to owned staging files](#r2)
- [R3 · Guard previews, logs and alternate reports](#r3)
- [R4 · Preserve edits made during discovery](#r4)
- [R5 · Recover interrupted installer transactions](#r5)
- [R6 · Verify which agents OpenCode selected](#r6)
- [R7 · Route contradictory magazine clues to review](#r7)
- [R8 · Keep PDF organizations as individual creators](#r8)
- [R9 · Preserve EPUB main title and subtitle separately](#r9)
- [R10 · Accumulate cited pages across incremental renders](#r10)
- [R11 · Distinguish expected hashes from current observations](#r11)
- [R12 · Require evidence for manual ISBN choices](#r12)
- [R13 · Show the complete approved library paths](#r13)

## File map and preparation

All paths are relative to the repository root. The steps below name the exact edit set and test file for each commit. Keep workflow launchers forwarding to the canonical scripts.

- `skill/scripts/` owns run operations, evidence, publication, rendering and metadata. Keep portable runtime dependencies inside the skill.
- `tools/` owns packaging, copied installation and OpenCode discovery. Create `tools/activation.py` in R5 for the installation journal and recovery logic. Keep shared agent locking in the portable code.
- Extend existing test modules under `skill/tests/` and `tools/`. The release inventory in `tools/package_skill.py` must match all portable scripts and tests. A new checkout-only tool belongs outside that inventory.
- Update `skill/SKILL.md`, `skill/references/conventions.md`, `SETUP-PROMPT.md`, `UPDATE-PROMPT.md` and `README.md` with the tasks that change their instructions.

- [ ] Check the checkout and preserve local work. The original project folder was at `5d972ea` with an untracked plan when reviewed. Use a clean branch based on the merged revision or a reviewed descendant. If the original plan collides with a tracked path, retain both versions outside the checkout before integrating. Run from a checkout containing the merged files.

```powershell
git status --short --branch
git fetch origin main
git merge-base --is-ancestor 8b29e5d HEAD
git diff --stat 8b29e5d HEAD
```

- [ ] Confirm the ancestry command exits 0. Use a fresh Python environment outside the source and run folders. Run the following in that environment. Record baseline counts and skip reasons. [Merged CI](https://github.com/EnamJahanam/pdf-cleanup-workflow/actions/runs/49278186425) passed four jobs before these regressions were added.

```powershell
python -m pip install -r skill/requirements.txt
python -m pip check
python -B -m pytest -q -rs -p no:cacheprovider
```

- [ ] Preserve existing run contracts. Create an archived schema 2 fixture with the baseline code before changing it. Keep the fixture at its original absolute roots. Record the original bytes of `approved.json`, events and verification snapshots. Retain the schema 1 fixture in `skill/tests/test_recovery_history.py`. New checks on proposals must never re-sign a historical payload or block recovery of a previously valid archive.

Each task contains a failing example and the implementation rules. Use the existing `Run` fixture from `skill/tests/test_review_regressions.py` for synthetic books. Its `call` helper expects exit 0 by default. Use `expect=None` when asserting a failure. The outside review probes print observations, so use the assertions below as the regression criteria. Run each task's focused test before and after the fix, then the affected suites before committing. Review the staged diff for each commit.

## Phase A · Protect files and historical evidence

<a id="r2"></a>

### R2 · Limit cleanup to owned staging files

**Edit** `skill/scripts/publish.py`, `skill/scripts/apply.py`, `skill/scripts/archive_done.py`, `skill/scripts/recover.py`, `skill/SKILL.md`, `skill/tests/test_recovery_history.py`

- [ ] Add the regression to `skill/tests/test_recovery_history.py`.

```python
def test_r02_reused_stage_is_private_to_its_new_owner(tmp_path):
    r = Run(tmp_path, "reuse")
    r.archive()
    assert r.recover("restore", "--execute")[0] == 0
    records = [load_json(p) for p in sorted((r.run / "events").glob("*.json"))]
    stage = Path(next(e["stage"] for e in records if e["operation"] == "restore_stage"))
    assert stage.is_relative_to(tmp_path.resolve()) and not stage.exists()
    stage.mkdir()
    note = stage / "notes.txt"
    note.write_bytes(b"local edit")
    assert r.recover("restore", "--execute")[0] == 0
    assert note.read_bytes() == b"local edit"
    assert r.done.read_bytes() == r.src.read_bytes() == r.orig
```

- [ ] Run `python -B -m pytest -q -p no:cacheprovider skill/tests/test_recovery_history.py -k test_r02_`. On the baseline, repeat restore removes the note.

- [ ] Change `publish.staged_copy` to use an explicitly managed `mkdtemp` directory. Replace both implicit temporary-directory cleanup and `discard_staging` recursion with one ownership-checked cleanup routine. Create a random stage ID, an exclusive marker, and a single expected staged leaf. Record stage ID, run ID, operation, path, directory identity and expected leaf in the stage event. Preserve `stage` for old readers.

- [ ] Before touching leftovers, validate the recorded parent, path components, marker, directory identity and exact leaf set. Compare the staged file's recorded identity or verified hash before removal. Tagging may replace the staged inode, so register the final identity after tagging. A crash before ownership can be proven leaves the folder available for inspection. Unlink only proven files, then remove the empty directory with `rmdir`. Report and preserve anything unexpected.

- [ ] Record closure only after successful cleanup. On replay, ignore closed stages and missing paths. A completed operation with an old unmarked folder gives no authority to delete it. For unfinished legacy stages preserve ambiguous files and report exact paths. Apply the same logic in apply, archive, resumed restore and repeated explicit restore. Keep retirement of an original separate from scratch cleanup.

- [ ] Extend the same case to apply and archive. Interrupt after linking and before completion, add an unrelated child, replace the marker, and try a directory link. Preserve sentinels and both original copies. Replace the existing test that patches `publish.TemporaryDirectory` with a subprocess exit or a fault at the new cleanup boundary. A genuine interrupted stage with an intact marker must still recover.

- [ ] Run both commands below. Require passing focused cases and affected suites, then commit the reviewed changes.

```powershell
python -B -m pytest -q -p no:cacheprovider skill/tests/test_recovery_history.py -k test_r02_
python -B -m pytest -q -p no:cacheprovider skill/tests/test_recovery_history.py skill/tests/test_apply.py skill/tests/test_archive_metadata.py skill/tests/test_cli.py
git add -- skill/scripts/publish.py skill/scripts/apply.py skill/scripts/archive_done.py skill/scripts/recover.py skill/SKILL.md skill/tests/test_recovery_history.py
git diff --cached --check
git commit -m "Protect unrelated files during staging cleanup"
```

<a id="r3"></a>

### R3 · Guard previews, logs and alternate reports

**Edit** `skill/scripts/run_state.py`, `skill/scripts/report_output.py`, `skill/scripts/preview.py`, `skill/scripts/apply.py`, `skill/scripts/archive_done.py`, `skill/scripts/audit_done.py`, `skill/scripts/verify.py`, `skill/SKILL.md`, `skill/tests/test_report_output.py`

- [ ] Add the regression to `skill/tests/test_report_output.py`.

```python
def test_r03_dry_run_preserves_other_approval(tmp_path):
    from test_review_regressions import Run, call, apply
    a, b = Run(tmp_path, "first"), Run(tmp_path, "second")
    b.approve()
    approval = b.run / "approved.json"
    before = approval.read_bytes()
    code, _ = call(apply, a.man, "--dry-run", "--log", approval, expect=None)
    assert code != 0
    assert approval.read_bytes() == before
```

- [ ] Run `python -B -m pytest -q -p no:cacheprovider skill/tests/test_report_output.py -k test_r03_`. On the baseline, the dry run returns success and replaces the other run's approval.

- [ ] Factor destination validation and publication out of `report_output.report_destination` so preview can use the same component, identity, input, suffix and receipt checks without fabricating verify or audit inputs. Check components before resolution and again immediately before publishing. Use the original lexical path when checking junctions and symlinks.

- [ ] Call the shared guard before writing `preview.json` or changing library files. Keep canonical run outputs restricted to their own producer and run. Reserve `reports/preview.html` for preview. Refresh only an unchanged receipt owned by this run and producer. Treat older receipt-free previews as unowned and provide a documented explicit review or rename path. If HTML publication fails, prevent approval of the new JSON until its matching HTML and receipt are present.

- [ ] Limit optional logs to `.log` and alternate verification or audit output to `.json`. Check aliases to every input, library roots and ancestor run markers including other runs. Keep fresh external destinations usable. Publish fresh files exclusively. Use ownership checks for repeat writes or require a fresh path. Preserve the existing explicit replacement option for reviewed reports within its current scope. Apply checks to standalone and dry-run branches too.

- [ ] Add a Windows junction and a Linux symlink from `reports` into the library, a pre-existing `preview.html`, a note under reports, an external fresh log, an input hard link, and a last-moment target swap. Assert refusal before mutation, byte equality of each protected file, normal repeated preview and valid canonical re-verification.

- [ ] Run both commands below. Require passing focused cases and affected suites, then commit the reviewed changes.

```powershell
python -B -m pytest -q -p no:cacheprovider skill/tests/test_report_output.py -k test_r03_
python -B -m pytest -q -p no:cacheprovider skill/tests/test_report_output.py skill/tests/test_report.py skill/tests/test_make_audit_html.py skill/tests/test_cli.py
git add -- skill/scripts/run_state.py skill/scripts/report_output.py skill/scripts/preview.py skill/scripts/apply.py skill/scripts/archive_done.py skill/scripts/audit_done.py skill/scripts/verify.py skill/SKILL.md skill/tests/test_report_output.py
git diff --cached --check
git commit -m "Protect preview, log and report destinations across runs"
```

<a id="r1"></a>

### R1 · Keep archive proof tied to the original publication

**Edit** `skill/scripts/run_state.py`, `skill/scripts/verification_history.py`, `skill/scripts/verification_run.py`, `skill/scripts/archive_done.py`, `skill/scripts/apply.py`, `skill/scripts/recover.py`, `skill/scripts/audit_done.py`, `skill/references/conventions.md`, `skill/tests/test_recovery_history.py`

- [ ] Add the regression to `skill/tests/test_recovery_history.py`.

```python
def test_r01_restore_after_republication(tmp_path, monkeypatch):
    import apply
    import pikepdf
    r = Run(tmp_path, "republish")
    r.archive()
    original_output = load_json(r.rep)[0]["output_sha256"]
    r.dst.unlink()
    assert r.recover("restore", "--execute")[0] == 0
    writer = apply.write_pdf_meta

    def reserialize(path, entry):
        writer(path, entry)
        with pikepdf.open(path, allow_overwriting_input=True) as doc:
            doc.save(path, linearize=True)

    monkeypatch.setattr(apply, "write_pdf_meta", reserialize)
    call(apply, r.man)
    call(verify, r.man)
    assert load_json(r.rep)[0]["output_sha256"] != original_output
    call(audit_done, r.man, r.rep)
    assert r.recover("restore", "--execute")[0] == 0
    assert r.src.read_bytes() == r.done.read_bytes() == r.orig
```

- [ ] Run `python -B -m pytest -q -p no:cacheprovider skill/tests/test_recovery_history.py -k test_r01_`. On the baseline, audit reports an archive change even though the archived bytes match.

- [ ] Keep `Events.get(src, 'published')` for current-output checks. During replay and append, also index ordered `(sequence, event)` publications per source and the sequence for each `verification_completed` attempt. Keep indexes separate from hashed event dictionaries. Use the existing sequence counter to avoid changing historical JSON.

- [ ] Add the publication sequence to new successful verification rows before hashing the snapshot. In `archive_proof`, load the committed snapshot for the archive event, resolve that row's exact earlier publication and require the same source, destination, source and output digests, run and plan. For older schema 2 rows, select the last publication for that source strictly before the referenced verification. Reject mismatches and missing or forward references. Never search backwards past a mismatching publication just to find a match.

- [ ] Use the historical check for archive intent, completion and restore. Keep the newest publication mandatory for current file verification and audit of the output. Reject a new publication while a move is unresolved. Preserve existing schema 1 behavior. Document the difference between archive proof and current output health.

- [ ] Exercise the pre-change schema 2 fixture, an interrupted archive, a later failed verification, two distinct publications, a corrupt prior snapshot and a wrong earlier publication. Require unchanged historical bytes, repeatable restoration, and refusal of unverifiable evidence. Keep the current snapshot cache and avoid rescanning all events for each book.

- [ ] Run both commands below. Require passing focused cases and affected suites, then commit the reviewed changes.

```powershell
python -B -m pytest -q -p no:cacheprovider skill/tests/test_recovery_history.py -k test_r01_
python -B -m pytest -q -p no:cacheprovider skill/tests/test_recovery_history.py skill/tests/test_run_state.py skill/tests/test_review_regressions.py skill/tests/test_audit_done.py
git add -- skill/scripts/run_state.py skill/scripts/verification_history.py skill/scripts/verification_run.py skill/scripts/archive_done.py skill/scripts/apply.py skill/scripts/recover.py skill/scripts/audit_done.py skill/references/conventions.md skill/tests/test_recovery_history.py
git diff --cached --check
git commit -m "Resolve original archive evidence by publication order"
```

## Phase B · Make installation recoverable

<a id="r4"></a>

### R4 · Preserve edits made during discovery

**Edit** `tools/update_skill.py`, `skill/scripts/install_agents.py`, `UPDATE-PROMPT.md`, `tools/test_release.py`

- [ ] Add the regression to `tools/test_release.py`.

```python
def test_r04_keep_changes_during_discovery(tmp_path):
    old, new = (provide_release(tmp_path, name) for name in ("old", "new"))
    dest = tmp_path / "project/skills/pdf-cleanup"
    agents = tmp_path / "project/agents"
    history = tmp_path / "history"
    shutil.copytree(old, dest)
    shutil.copytree(old / "agents", agents)

    def fail():
        (dest / "notes.md").write_bytes(b"new content")
        raise OSError("discovery failed")

    with pytest.raises(OSError):
        update_skill(new, dest, agents, history, revision="new", previous=old,
                     previous_revision="old", version_output="2.5.1",
                     verify=lambda *_: None, discover=fail)
    record = json.loads(next(history.glob("*/update.json")).read_bytes())
    assert (dest / "SKILL.md").read_bytes() == (old / "SKILL.md").read_bytes()
    assert (Path(record["preserved_candidate"]) / "notes.md").read_bytes() == b"new content"
```

- [ ] Run `python -B -m pytest -q -p no:cacheprovider tools/test_release.py -k test_r04_`. On the baseline, the rolled-back candidate and the late edit disappear.

- [ ] Snapshot the existing and staged trees, including unmanaged files, before activation. Use relative paths, type and SHA-256 for regular files. Capture link targets without following them and fail closed on unknown reparse points. Recheck the active tree immediately before the first rename and the prior tree after the rename. Keep the previous skill, both prior agents and prior environment recoverable.

- [ ] Have `confirm_activation` run discovery and compare the live tree and both managed agents to the expected identities before committing `active`. Recheck agents inside the standalone agent installer after its callback too. Keep checks that may trigger rollback inside the scope that still owns both agent backups. An agent modified in place is a conflict. Record its actual path, preserve that edit and retain the original agent backup.

- [ ] On failure keep the displaced candidate under a unique recovery path outside OpenCode's discovery roots. Preserve the original directory on the same volume if relocation across volumes cannot be verified. Save `preserved_candidate` and changed paths in the update record. Avoid recursively discarding a candidate once exposed. Distinguish a complete rollback with preserved edits from `rollback_incomplete`. Document where the operator can find each version.

- [ ] Inject additions, deletions, managed edits, and edits to either agent during successful and failed discovery. Require an explicit conflict for a modified candidate, the exact prior bytes where restoration is safe, and recovery paths containing every edit. Also exercise an unchanged success and an unchanged failed installation.

- [ ] Run both commands below. Require passing focused cases and affected suites, then commit the reviewed changes.

```powershell
python -B -m pytest -q -p no:cacheprovider tools/test_release.py -k test_r04_
python -B -m pytest -q -p no:cacheprovider tools/test_release.py skill/tests/test_install_agents.py
git add -- tools/update_skill.py skill/scripts/install_agents.py UPDATE-PROMPT.md tools/test_release.py
git diff --cached --check
git commit -m "Preserve candidate and agent edits across activation rollback"
```

<a id="r5"></a>

### R5 · Recover interrupted installer transactions

**Edit** `tools/update_skill.py`, `tools/activation.py`, `skill/scripts/install_agents.py`, `UPDATE-PROMPT.md`, `SETUP-PROMPT.md`, `tools/test_release.py`

- [ ] Add the regression to `tools/test_release.py`.

```python
def test_r05_recover_interrupted_swap(tmp_path):
    old, new = (provide_release(tmp_path, name) for name in ("old", "new"))
    dest = tmp_path / "project/skills/pdf-cleanup"
    agents = tmp_path / "project/agents"
    history = tmp_path / "history"
    shutil.copytree(old, dest)
    shutil.copytree(old / "agents", agents)
    driver = """
import os, sys
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'tools'))
from update_skill import update_skill
old, new, dest, agents, history = map(Path, sys.argv[1:])
rename = Path.rename
def stop_after_backup(path, target):
    result = rename(path, target)
    if path == dest:
        os._exit(77)
    return result
Path.rename = stop_after_backup
update_skill(new, dest, agents, history, revision='new', previous=old,
             previous_revision='old', version_output='2.5.1',
             verify=lambda *_: None, discover=lambda: None)
"""
    result = subprocess.run([sys.executable, "-B", "-c", driver, old, new, dest,
                             agents, history], cwd=SKILL_SOURCE.parent, timeout=30)
    assert result.returncode == 77
    from activation import recover_install
    record = next(history.glob("*/update.json"))
    for _ in range(2):
        recover_install(record, dest, agents, execute=True)
        assert (dest / "SKILL.md").read_bytes() == (old / "SKILL.md").read_bytes()
```

- [ ] Run `python -B -m pytest -q -p no:cacheprovider tools/test_release.py -k test_r05_`. On the baseline, the child leaves the skill missing, a stale directory lock and no recovery entry point.

- [ ] Create `tools/activation.py` with `recover_install(record: Path, destination: Path, agents: Path, *, execute: bool = False) -> dict`. Return the phase, planned actions and conflicts. In `tools/update_skill.py` add a mutually exclusive `--recover-record` path, requiring `--skill` and `--agents`. Default to inspection. Require `--execute` for recovery writes. Preserve the existing installation invocation and validate its required arguments separately.

- [ ] Implement a shared file-lock context manager in `install_agents.py` using the platform locking pattern in `run_state.run_lock`. Hold the skill lock before the agent lock through reconciliation. Pass held ownership into nested agent installation to avoid reacquisition. Keep lock files at stable locations. On finding an old directory lock inspect the matching record and require operator reconciliation before clearing it. Never break a live process's lock.

- [ ] Before the first rename, durably save an operation ID, absolute roots, expected hashes, original presence flags, backup and staging paths including agent backups, and an active transaction pointer next to the skill lock. Validate all recorded paths against the supplied roots and transaction ID. Write intent before and completion after each rename, each agent replacement and discovery. Use atomic record replacement and directory sync where available. Persist the final decision while rollback resources still exist.

- [ ] Reconcile by matching real files against the saved old and new identities even when a rename succeeded before the next record write. Restore the prior complete set for an interrupted, uncommitted operation. Preserve a committed set. Treat an originally absent file explicitly. Stop and report both paths for unexpected contents, missing proof, or unsafe links. Make a second execution harmless. Require any new update to resolve an outstanding transaction before claiming success. Publish the inspection and recovery commands in the prompts.

- [ ] Move the crash hook with the swap if it changes implementation. Inject process exits after both renames, each agent write, discovery and the final commit. Test first install, upgrade, overlapping updater processes, a changed backup, a wrong-root record and recovery interrupted twice. Confirm neither agent nor prior history disappears. Exercise lock release on Windows and Linux.

- [ ] Run both commands below. Require passing focused cases and affected suites, then commit the reviewed changes.

```powershell
python -B -m pytest -q -p no:cacheprovider tools/test_release.py -k test_r05_
python -B -m pytest -q -p no:cacheprovider tools/test_release.py skill/tests/test_install_agents.py
git add -- tools/update_skill.py tools/activation.py skill/scripts/install_agents.py UPDATE-PROMPT.md SETUP-PROMPT.md tools/test_release.py
git diff --cached --check
git commit -m "Journal installation swaps and recover after process termination"
```

<a id="r6"></a>

### R6 · Verify which agents OpenCode selected

**Edit** `tools/check_discovery.py`, `tools/update_skill.py`, `README.md`, `SETUP-PROMPT.md`, `UPDATE-PROMPT.md`, `tools/test_discovery.py`

- [ ] Add the regression to `tools/test_discovery.py`.

```python
@pytest.mark.parametrize("index", [0, 1])
def test_r06_detect_project_override(server, monkeypatch, index):
    server.agents[index].update(description="Project override",
                                system="Respond only with ORANGE.")
    monkeypatch.setattr(discovery, "time",
                        SimpleNamespace(monotonic=Mock(side_effect=[0, 16])))
    with pytest.raises(OSError, match=server.agents[index]["id"]):
        server.check()
    assert server.proc.stdin.closed
```

- [ ] Run `python -B -m pytest -q -p no:cacheprovider tools/test_discovery.py -k test_r06_`. On the baseline, a different agent with the expected ID and subagent mode passes.

- [ ] First capture the stable structure of `system`, `description` and `permissions` from a real clean 2.5.1 catalog in an isolated project. Add representative sanitized values for both agents to the `server` fixture. Put the actual bundled Markdown files in the fixture's `target / 'agents'` directory. Ensure only the selected index differs in the failure cases. Retain the prior delayed-start tests.

- [ ] Use the expected skill directory's bundled `agents/*.md` as the source of expected behavior for copied and linked installs. Compare normalized effective system instructions and description and the relevant ordered permission rules. Normalize line endings and documented API wrappers only. Retain checks for unique ID, mode, project and resolved skill file. If the API lacks enough evidence, report which property could not be verified. Keep profile bodies, credentials and unrelated agents out of logs.

- [ ] Allow the existing private server to finish loading inside the existing timeout. Report an override distinctly from an absent agent. An explicit project override must survive a failed global activation. Keep V1 discovery on its existing skill-only path. Update setup and verification guidance to describe how overrides affect discovery.

- [ ] Repeat live checks with a clean project, global and linked setup. Shadow each global agent independently and both together. Include matching descriptions with changed instructions, altered permissions and an unrelated agent. Require correct identification, rollback of the attempted activation and unchanged project overrides. Preserve timeout and shutdown checks.

- [ ] Run both commands below. Require passing focused cases and affected suites, then commit the reviewed changes.

```powershell
python -B -m pytest -q -p no:cacheprovider tools/test_discovery.py -k test_r06_
python -B -m pytest -q -p no:cacheprovider tools/test_discovery.py tools/test_release.py skill/tests/test_install_agents.py
git add -- tools/check_discovery.py tools/update_skill.py README.md SETUP-PROMPT.md UPDATE-PROMPT.md tools/test_discovery.py
git diff --cached --check
git commit -m "Verify effective OpenCode agent instructions and permissions"
```

## Phase C · Preserve identity and metadata

<a id="r7"></a>

### R7 · Route contradictory magazine clues to review

**Edit** `skill/scripts/build_manifest.py`, `skill/references/conventions.md`, `skill/tests/test_build_manifest.py`

- [ ] Add the regression to `skill/tests/test_build_manifest.py`.

```python
@pytest.mark.parametrize("filename, cover", [
    ("T3 - October 2016 UK", "CHIP - October 2016 UK"),
    ("Computeractive - October 1, 2016 UK", "Computeractive - October 15, 2016 UK"),
])
def test_r07_conflicting_publication(filename, cover):
    item = inventoried(filename + ".pdf", meta={"title": cover},
                       first_text=cover, first_text_page=1)
    row, = build_entries([item])
    assert row["action"] == "review"
    assert row["dst"].startswith("_REVIEW/")
    assert {filename, cover} <= {e.get("value") for e in row["evidence"]}
```

- [ ] Run `python -B -m pytest -q -p no:cacheprovider skill/tests/test_build_manifest.py -k test_r07_`. On the baseline, both rows are proposed as clean.

- [ ] Parse each raw issue clue into publication, issue number, year, month, optional day and region before converting to a display name. Support both `October 1, 2016` and `1 October 2016`. Normalize known masthead aliases through `NAME_FIX` and the existing text normalization. Preserve the unmodified clue, source and page for display.

- [ ] Compare distinct known values per field across filename, embedded title and page evidence. Missing data contributes no disagreement. Flag different mastheads, same-month day disagreements and contradictory years alongside the existing number, month and region checks. Keep the review path and include the disputed fields in the reason. Prefer the most specific consistent clue only after checking conflicts.

- [ ] Keep the regional edition regression and add controls for `T3 Magazine` versus `T3`, equivalent date order, missing day and an issue number without a masthead. Run both conflicting examples through approval, copy, verification and archive. Require byte-identical review copies and retained originals.

- [ ] Run both commands below. Require passing focused cases and affected suites, then commit the reviewed changes.

```powershell
python -B -m pytest -q -p no:cacheprovider skill/tests/test_build_manifest.py -k test_r07_
python -B -m pytest -q -p no:cacheprovider skill/tests/test_build_manifest.py skill/tests/test_review_regressions.py skill/tests/test_end_to_end.py
git add -- skill/scripts/build_manifest.py skill/references/conventions.md skill/tests/test_build_manifest.py
git diff --cached --check
git commit -m "Review conflicting magazine publications and full issue dates"
```

<a id="r8"></a>

### R8 · Keep PDF organizations as individual creators

**Edit** `skill/scripts/metadata.py`, `skill/scripts/build_manifest.py`, `skill/scripts/proposal.py`, `skill/scripts/dedupe.py`, `skill/scripts/preview.py`, `skill/scripts/verify.py`, `skill/scripts/report.py`, `skill/SKILL.md`, `skill/references/conventions.md`, `skill/tests/test_metadata_pdf.py`

- [ ] Add the regression to `skill/tests/test_metadata_pdf.py`.

```python
def test_r08_preserve_single_pdf_creator(tmp_path):
    import pikepdf
    from test_review_regressions import pdf, inventory, build_manifest, apply
    from metadata import read_pdf_stores
    source = tmp_path / "source"
    source.mkdir()
    pdf(tmp_path / "base.pdf")
    book = source / "org.pdf"
    with pikepdf.open(tmp_path / "base.pdf") as doc:
        doc.docinfo["/Author"] = "Smith & Sons"
        with doc.open_metadata(set_pikepdf_as_editor=False, update_docinfo=False) as xmp:
            xmp["dc:creator"] = ["Smith & Sons"]
        doc.save(book)
    row, = build_manifest.build_entries(inventory.inventory_dir(source))
    output = tmp_path / "out"
    assert apply.apply_manifest([row], source, output, None)[0].startswith("OK")
    assert read_pdf_stores(output / row["dst"])[1]["author"] == ["Smith & Sons"]
```

- [ ] Run `python -B -m pytest -q -p no:cacheprovider skill/tests/test_metadata_pdf.py -k test_r08_`. On the baseline, the XMP list contains two creators.

- [ ] Read the ordered XMP creator list during PDF inventory. Keep the Info display value separately. Where it agrees with the structured list, use that list for the generated proposal, filename and deduplication. When the stores conflict, display both and request review. Do not convert a formerly readable PDF into an unhandled error if XMP cannot be decoded.

- [ ] Extend the existing `authors` array to PDF proposals. Validate list elements and synchronized display with `checked_authors`. For old inventory without explicit structure, preserve an unchanged known XMP list. Surface ambiguous edited delimiters for an explicit decision. Keep the fallback for unambiguous legacy strings. Keep already approved payloads byte-compatible during historical replay.

- [ ] Write the approved list directly to XMP and the approved display to Info. Compare the observed ordered XMP array to the approved array and Info to its own string. Update `_pdf_observed`, reports and the approval view so they show actual creator boundaries. Avoid using the same delimiter split as both writer and verifier.

- [ ] Exercise a literal semicolon, two actual people, an organization plus a person, international names, an intentional edit and a deliberately split output. The wrong split must fail independent readback. Retain all existing EPUB structured-author cases.

- [ ] Run both commands below. Require passing focused cases and affected suites, then commit the reviewed changes.

```powershell
python -B -m pytest -q -p no:cacheprovider skill/tests/test_metadata_pdf.py -k test_r08_
python -B -m pytest -q -p no:cacheprovider skill/tests/test_metadata_pdf.py skill/tests/test_build_manifest.py skill/tests/test_dedupe.py skill/tests/test_verify.py skill/tests/test_report.py
git add -- skill/scripts/metadata.py skill/scripts/build_manifest.py skill/scripts/proposal.py skill/scripts/dedupe.py skill/scripts/preview.py skill/scripts/verify.py skill/scripts/report.py skill/SKILL.md skill/references/conventions.md skill/tests/test_metadata_pdf.py
git diff --cached --check
git commit -m "Preserve and independently verify structured PDF creators"
```

<a id="r9"></a>

### R9 · Preserve EPUB main title and subtitle separately

**Edit** `skill/scripts/metadata.py`, `skill/scripts/build_manifest.py`, `skill/scripts/proposal.py`, `skill/scripts/preview.py`, `skill/scripts/verify.py`, `skill/scripts/report.py`, `skill/references/conventions.md`, `skill/tests/test_metadata_epub.py`

- [ ] Add the regression to `skill/tests/test_metadata_epub.py`.

```python
def test_r09_colon_in_main_title(tmp_path):
    from inventory import inventory_dir
    from build_manifest import build_entries
    opf = OPF.replace('version="2.0"', 'version="3.0"').replace(
        "<dc:title>Old Title</dc:title>",
        '<dc:title id="main">Travel: Italy</dc:title>'
        '<dc:title id="sub">Rome</dc:title>'
        '<meta refines="#main" property="title-type">main</meta>'
        '<meta refines="#sub" property="title-type">subtitle</meta>')
    book = make_epub(tmp_path, opf)
    row, = build_entries(inventory_dir(tmp_path))
    write_epub_meta(book, row)
    assert read_epub_meta(book)["title"] == ["Travel: Italy", "Rome"]
```

- [ ] Run `python -B -m pytest -q -p no:cacheprovider skill/tests/test_metadata_epub.py -k test_r09_`. On the baseline, the title becomes `Travel` and the subtitle becomes `Italy: Rome`.

- [ ] Expose `main_title` and `subtitle` from `observe_epub` through `read_epub_meta` alongside `primary_title`. Keep joined `title` for display and filenames. Carry explicit component values for newly generated proposals and validate their joined display before approval. Show the boundaries and preserve existing element IDs, refinements and unrelated titles.

- [ ] Skip rewriting title nodes when the joined display and requested components already match. For legacy edited titles preserve existing single-separator behavior where unambiguous. Require explicit components when several divisions are possible. Handle an absent subtitle distinctly from an intentional removal. Stop for review if an edit would orphan a refinement.

- [ ] Have `_verify_epub` compare each observed component against the approved value or the original preserved node. Where a title change is requested, retain the original display plus each component in the report. For a legacy unchanged title compare original and output components directly.

- [ ] Add an output fixture with shifted boundaries and the same combined display. Require a failed verification. Exercise a single title containing colons, an edited subtitle, additional titles, language-specific variants and an explicitly selected rendition. Check all unrelated ZIP member hashes.

- [ ] Run both commands below. Require passing focused cases and affected suites, then commit the reviewed changes.

```powershell
python -B -m pytest -q -p no:cacheprovider skill/tests/test_metadata_epub.py -k test_r09_
python -B -m pytest -q -p no:cacheprovider skill/tests/test_metadata_epub.py skill/tests/test_build_manifest.py skill/tests/test_verify.py skill/tests/test_report.py
git add -- skill/scripts/metadata.py skill/scripts/build_manifest.py skill/scripts/proposal.py skill/scripts/preview.py skill/scripts/verify.py skill/scripts/report.py skill/references/conventions.md skill/tests/test_metadata_epub.py
git diff --cached --check
git commit -m "Verify EPUB title and subtitle boundaries independently"
```

<a id="r12"></a>

### R12 · Require evidence for manual ISBN choices

**Edit** `skill/scripts/proposal.py`, `skill/scripts/run_state.py`, `skill/scripts/apply.py`, `skill/scripts/preview.py`, `skill/SKILL.md`, `skill/references/conventions.md`, `skill/tests/test_build_manifest.py`

- [ ] Add the regression to `skill/tests/test_build_manifest.py`.

```python
def test_r12_isbn_without_candidates_needs_decision():
    from proposal import prepare_row
    row = {"src": "scan.pdf", "action": "clean", "isbn": "9780306406157",
           "evidence": [{"source": "filename", "value": "scan"}]}
    with pytest.raises(ValueError, match="isbn_reason"):
        prepare_row(row, {})
    row["isbn_reason"] = "Title and author match the printed imprint on page 2."
    prepare_row(row, {})
```

- [ ] Run `python -B -m pytest -q -p no:cacheprovider skill/tests/test_build_manifest.py -k test_r12_`. On the baseline, the first call accepts the ISBN without a supporting record.

- [ ] Move the manual decision condition outside `if candidates` in `prepare_row`. For a new ISBN assignment accept a uniquely supported normalized match with no contradiction, or require a nonblank `isbn_reason`. Preserve checksum validation and existing restrictions on incidental identifiers. Keep blank ISBN and non-writing actions usable.

- [ ] Separate validation of new decisions from reconstruction of existing approvals. Pass an explicit keyword-only validation flag through `prepare` and `prepare_row` with strict defaults. Only `approved_plan` reconstructing an already digest-bound payload may use the historical path. Continue validating the exact approval digest, source hashes and visual citations. Prevent an unexecuted unsupported decision from silently writing a new tag by checking evidence before first publication and explaining how to re-propose it.

- [ ] Cover empty evidence, whitespace, unrelated lookup, contradictory edition, one supported ISBN, an explicit reason with rendered-page evidence and a blank ISBN. Confirm old archive status and restore still work, and a missing cited page still blocks a fresh approval.

- [ ] Run both commands below. Require passing focused cases and affected suites, then commit the reviewed changes.

```powershell
python -B -m pytest -q -p no:cacheprovider skill/tests/test_build_manifest.py -k test_r12_
python -B -m pytest -q -p no:cacheprovider skill/tests/test_build_manifest.py skill/tests/test_review_regressions.py skill/tests/test_recovery_history.py skill/tests/test_cli.py
git add -- skill/scripts/proposal.py skill/scripts/run_state.py skill/scripts/apply.py skill/scripts/preview.py skill/SKILL.md skill/references/conventions.md skill/tests/test_build_manifest.py
git diff --cached --check
git commit -m "Require documented manual ISBN decisions when evidence is absent"
```

## Phase D · Make approval and verification evidence complete

<a id="r10"></a>

### R10 · Accumulate cited pages across incremental renders

**Edit** `skill/scripts/render_pages.py`, `skill/scripts/preview.py`, `skill/SKILL.md`, `skill/tests/test_render_pages.py`

- [ ] Add the regression to `skill/tests/test_render_pages.py`.

```python
def test_r10_incremental_pages_survive(tmp_path):
    from common import load_json
    from render_pages import render_pages, render_record_path
    src, root = make_pdf(tmp_path), tmp_path / "pages"
    for request in ("1", "2", "2"):
        render_pages(src, request, root, source_path="scan.pdf", dpi=50)
    rows = load_json(render_record_path(root, "scan.pdf"))["pages"]
    assert [item["page"] for item in rows] == [1, 2]
```

- [ ] Run `python -B -m pytest -q -p no:cacheprovider skill/tests/test_render_pages.py -k test_r10_`. On the baseline, only the final page remains in the descriptor.

- [ ] Update the existing explicit-after-auto expectation in `test_render_auto_records_scan_limit_and_explicit_pages_are_respected` from `[3]` to `[1, 3]` for compatible settings. Keep `pages_inspected`, `truncated` and the command's returned paths specific to the latest request. Document the difference between these diagnostics and the cumulative evidence list.

- [ ] Use source-relative identity, source hash and every render setting as the merge boundary. Check prior descriptor structure, safe path, PNG header and digest before reuse. Merge by integer page number and write sorted, unique entries. Render missing requested files. Fail visibly on altered cited evidence and allow deliberate regeneration. Never silently carry an old page across changes to source or settings.

- [ ] Serialize updates to a single source's descriptor and recheck the source identity before atomic publication. Keep explicit and auto requests within their size and inspection limits. Keep approval-bound descriptors immutable. Re-rendering after publication must leave historical evidence usable.

- [ ] Render page 1, cite it, render page 2 separately and approve both. Cover overlaps, two simultaneous requests, changed DPI, changed bytes, missing or damaged PNGs and separate books with the same stem. Ensure a previous citation cannot bind to the wrong revision.

- [ ] Run both commands below. Require passing focused cases and affected suites, then commit the reviewed changes.

```powershell
python -B -m pytest -q -p no:cacheprovider skill/tests/test_render_pages.py -k test_r10_
python -B -m pytest -q -p no:cacheprovider skill/tests/test_render_pages.py skill/tests/test_review_regressions.py skill/tests/test_cli.py
git add -- skill/scripts/render_pages.py skill/scripts/preview.py skill/SKILL.md skill/tests/test_render_pages.py
git diff --cached --check
git commit -m "Preserve compatible rendered evidence across page requests"
```

<a id="r13"></a>

### R13 · Show the complete approved library paths

**Edit** `skill/scripts/preview.py`, `skill/SKILL.md`, `skill/tests/test_review_regressions.py`

- [ ] Add the regression to `skill/tests/test_review_regressions.py`.

```python
def test_r13_preview_shows_resolved_roots(tmp_path):
    import html
    r = Run(tmp_path, "A & B")
    call(preview, "--run-dir", r.run)
    page = (r.run / "reports/preview.html").read_text(encoding="utf-8")
    config = read(r.run / "run.json")
    for key in ("source", "output", "done", "archive_mode"):
        assert html.escape(config[key], quote=True) in page
    assert read(r.run / "preview.json")["digest"] in page
```

- [ ] Run `python -B -m pytest -q -p no:cacheprovider skill/tests/test_review_regressions.py -k test_r13_`. On the baseline, the operator cannot see the full input and output roots.

- [ ] Read `record['payload']['config']` in `html_preview`. Show source, output, archive mode and archive root in a labeled block beside the plan digest. Escape all values using the existing helper, mark archive inactive for retain mode and render long paths with wrapping. Retain row-relative destinations and original-after-cleanup paths.

- [ ] Render only from the digest-bound configuration. Verify that changing the output root changes the display and digest together. Keep R3 ownership checks on preview refresh. Add the root and mode comparison to the operator's approval instructions.

- [ ] Use two otherwise identical generated previews with different output paths. Exercise retain with a null archive, archive with a named root, Unicode, ampersands and long directory names. Confirm the previous digest cannot authorize the changed root.

- [ ] Run both commands below. Require passing focused cases and affected suites, then commit the reviewed changes.

```powershell
python -B -m pytest -q -p no:cacheprovider skill/tests/test_review_regressions.py -k test_r13_
python -B -m pytest -q -p no:cacheprovider skill/tests/test_review_regressions.py skill/tests/test_render_pages.py skill/tests/test_report_output.py
git add -- skill/scripts/preview.py skill/SKILL.md skill/tests/test_review_regressions.py
git diff --cached --check
git commit -m "Display resolved library roots and archive mode beside approval"
```

<a id="r11"></a>

### R11 · Distinguish expected hashes from current observations

**Edit** `skill/scripts/verification_run.py`, `skill/scripts/verify.py`, `skill/scripts/verification_history.py`, `skill/scripts/report.py`, `skill/scripts/make_audit_html.py`, `skill/references/conventions.md`, `skill/tests/test_recovery_history.py`

- [ ] Add the regression to `skill/tests/test_recovery_history.py`.

```python
def test_r11_failed_check_records_both_hashes(tmp_path):
    from common import sha256_file
    r = Run(tmp_path, "changed")
    r.publish()
    expected = load_json(r.rep)[0]["output_sha256"]
    r.dst.write_bytes(b"unexpected content")
    call(verify, r.man, expect=1)
    row, = load_json(r.rep)
    assert row["output_sha256"] == expected
    assert row["observed_output_sha256"] == sha256_file(r.dst) != expected
    assert row["observed_source_sha256"] == row["source_sha256"]
    assert not row["ok"]
    call(archive_done, r.man, r.rep, expect=1)
    assert r.src.read_bytes() == r.orig
```

- [ ] Run `python -B -m pytest -q -p no:cacheprovider skill/tests/test_recovery_history.py -k test_r11_`. On the baseline, only the expected publication hash is retained.

- [ ] Preserve the semantics of `source_sha256` and `output_sha256`. Capture `observed_source_sha256` and `observed_output_sha256` independently during the existing comparisons. Avoid short-circuiting the second read when the first differs. For a missing or inaccessible file use a null observation and record a path-specific `observation_errors` entry. Keep invalid containment and link errors blocking.

- [ ] Retain the before and after observations when a file changes during readback. Reuse computed hashes within each comparison and preserve the existing post-read check. Commit the failed row and observations in one immutable attempt. Use optional fields for older snapshots and report missing historical observations as unavailable. Keep `archive_proof` and the archive eligibility checks bound to successful, committed evidence.

- [ ] Show expected and actual values for failed rows in both report formats, including missing files and read errors. Escape messages, include the affected side, and keep the existing failure state and stale-audit behavior.

- [ ] Test changed source and output together, removal, a simulated permission failure, a change during readback and an earlier successful archive followed by a failed recheck. Rebuild the view and require identical evidence. Compare Markdown and HTML details and ensure no new archive event occurs.

- [ ] Run both commands below. Require passing focused cases and affected suites, then commit the reviewed changes.

```powershell
python -B -m pytest -q -p no:cacheprovider skill/tests/test_recovery_history.py -k test_r11_
python -B -m pytest -q -p no:cacheprovider skill/tests/test_recovery_history.py skill/tests/test_verify.py skill/tests/test_report.py skill/tests/test_make_audit_html.py
git add -- skill/scripts/verification_run.py skill/scripts/verify.py skill/scripts/verification_history.py skill/scripts/report.py skill/scripts/make_audit_html.py skill/references/conventions.md skill/tests/test_recovery_history.py
git diff --cached --check
git commit -m "Record observed hashes and read errors on failed verification"
```

## Final qualification and handoff

- [ ] In clean Windows and Linux environments with Python 3.10 and 3.14, run the existing CI sequence from `.github/workflows/tests.yml`. Record the commit, interpreter, suite totals and skip reasons. Require successful dependency checks, nonempty collection, complete frozen inventory and passing checkout and portable suites. Use a fresh directory for every packaging attempt.

```powershell
python -m pip check
python -B -m pytest -q tools/test_release.py -k release_inventory
python -B -m pytest --collect-only -q
python -B -m pytest -q -rs
$release = Join-Path ([IO.Path]::GetTempPath()) ("pdf-review-" + [guid]::NewGuid())
python -B tools/package_skill.py --output $release
python -B tools/qualify_release.py (Join-Path $release "pdf-cleanup")
git diff --check 8b29e5d HEAD
```

- [ ] Rehearse one mixed library in both modes with a PDF, EPUB, Kindle copy-only row, review copy and duplicate. Use a separate held-file case that must block archival. Compare source, archive, output and restored hashes, required timestamps, receipts, named stream protection on Windows and both generated reports. Include a blocked path, an unowned report and a changed file after preview. Stop if any unapproved write occurs.
- [ ] Rehearse historical schema 1 and pre-fix schema 2 runs. Require status, historical reporting and explicit proven restore to work without changing any prior approval or committed snapshot. Repeat resume, reverify, audit and restore where supported. Confirm no duplicate moves, deleted notes, revived stale audits or extra full-file reads from R11.
- [ ] In isolated OpenCode profiles, repeat fresh install, copied upgrade, linked checkout and global discovery with project overrides. Use OpenCode 2.5.1 and verify both agents' effective behavior. Cover V1 skill-only compatibility and distinguish simulated from live results. Include two prior histories, a customized agent, a failed discovery and child-process interruption. Confirm restored paths and hashes. Preserve recovery records.
- [ ] Compare the result for each R1–R13 against the review observations. Preserve the original baseline results. Record the outcome, command, environment and any unresolved limitation in a new qualification note in `docs/` named for the actual execution date. Require a clean scoped diff and all four hosted jobs on the proposed commit before recommending release.
