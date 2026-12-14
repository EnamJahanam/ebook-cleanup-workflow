# Ebook cleanup design

The workflow separates identification, the user's approval, file operations, and
independent reconciliation. It turns a proposed library cleanup into a recorded
run with one decision and observed outcome per source path.

- The runner gathers book or issue evidence, preserves ambiguity for review, and
  proposes names and metadata. The user chooses the archive mode and approves the
  displayed digest.
- The scripts snapshot input identities, validate paths, stage and verify copies,
  then publish without replacement. Archive mode moves only verified clean
  originals after batch validation. Retain mode keeps every original.
- Recovery reconciles events and files before resuming. Restoration preserves the
  archive and cleaned copy. Both reports use the same observed result evidence.
- The portable package has one canonical source and no run data. Copied installs
  stage and test a release before activation, preserve legacy run history in an
  external directory, protect local changes, and roll back the skill and agents
  when discovery fails.
- Python 3.10–3.14 uses PyMuPDF for reading and page checks, pikepdf for PDF
  metadata, lxml for EPUB XML, and optional Calibre for Kindle metadata.

See the [canonical playbook](../skill/SKILL.md),
[run and manifest conventions](../skill/references/conventions.md), and
[original implementation notes](docs/sdd/2026-12-11-ebook-cleanup-workflow-progress.md).

## Evidence lifetime

Schema 2 distinguishes the approved plan, the latest verification attempt and the attempt that authorized an archive. Commit the attempt snapshot before its event and refresh the CLI view last. An orphan snapshot supplies no authority. Status reconciles the latest original location with the files. Resume serializes operations under one run lock. A later verification failure blocks new moves while restoration can still use the original archive proof. Audits apply to one attempt and event sequence.

The canonical conventions describe the scope of filesystem preservation, schema 1 compatibility, creator lists, identifier context and preview image hashes. The package inventory and the external smoke check live in tools/package_skill.py and tools/qualify_release.py.
