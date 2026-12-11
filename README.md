# pdf-cleanup-workflow

AI-executed workflow for cleaning a folder of PDF/EPUB/MOBI/AZW3 ebooks: accurate renaming from content, accurate metadata (including ISBN/ISSN), written to copies, with mandatory verification.

## Contents

- `skill/` - the portable OpenCode skill (`pdf-cleanup`). Install by copying it into
  `.opencode/skills/` (per project) or `~/.config/opencode/skills/` (global), then
  `pip install -r skill/requirements.txt`.
- `workflow/` - the development project: design (`DESIGN.md`), the playbook
  (`WORKFLOW.md`), conventions (`README.md`), scripts, tests and the implementation
  plan/ledger under `docs/`.

## Quick start

```powershell
cd skill
pip install -r requirements.txt
python -m pytest tests/ -q
```

Then point an AI agent at `skill/SKILL.md` (or just ask for a PDF cleanup) with a
folder of ebooks.

## Notes

- Kindle formats (MOBI/AZW3) need Calibre's `ebook-meta` on PATH; without it those
  files are copied and renamed but not retagged.
- Originals are never modified: everything is written to a new output folder.
