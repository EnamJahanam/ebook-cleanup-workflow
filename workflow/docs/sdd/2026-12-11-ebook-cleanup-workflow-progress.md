# SDD ledger - plan: PDF workflow/docs/superpowers/plans/2026-12-11-ebook-cleanup-workflow.md

Ruling: no git repository exists in this workspace, so no worktree/branch isolation
and no commit steps. Work happens directly in `PDF workflow/`; tasks are done when
their tests pass. Cost if wrong: none - files are new and self-contained.

## Tasks
- Task 1: complete (7 passed)
- Task 2: complete (3 passed)
- Task 3: complete (2 passed)
- Task 4: complete (3 passed)
- Task 5: complete (3 passed)
- Task 6: complete (5 passed)
- Task 7: complete (3 passed)
- Task 8: complete (4 passed)
- Task 9: complete (1 passed)
- Task 10: complete (full suite: 32 passed)

## Final review (fresh reviewer)
Critical: 1 (duplicate dst overwrite) | Important: 7 | Minor: 16
Fix pass started for Critical+Important; minors recorded for the user.

## Fix pass (Critical + Important) - complete
- Critical 1: duplicate dst detection in apply -> fixed. test_apply_rejects_duplicate_dst
- Important 2: Info/XMP policy (empty = preserve both) -> fixed. test_write_pdf_meta_empty_preserves_both_stores
- Important 3: atomic PDF metadata write (temp copy + replace, partial output removed) -> fixed. test_write_pdf_meta_failure_leaves_original_and_no_temp, test_apply_removes_partial_output_on_metadata_failure
- Important 4: verify normalizes ISBN via isbn13, rejects invalid -> fixed. test_verify_normalizes_isbn10, test_verify_invalid_isbn_fails
- Important 5: verify EPUB title via parsed OPF -> fixed (read_epub_meta now lxml). test_verify_epub_title_with_ampersand
- Important 6: EPUB replaces all creators, updates id=isbn identifier -> fixed. test_epub_replaces_all_creators, test_epub_single_isbn_identifier_after_rewrite
- Important 7: apply refuses output inside source -> fixed. test_apply_refuses_output_inside_source
- Important 8: ISSN written to PDF keywords/XMP and verified -> fixed. test_issn_written_to_keywords
Full suite after fixes: 43 passed.

## Minors (recorded, not fixed)
- isbn13: X accepted in non-final position can raise ValueError; "ISBN-13:" label not stripped
- inventory: stat/md5 outside the per-file try (unreadable file aborts run)
- verify: malformed manifest entries (missing src / dst None) can abort the batch
- encrypted PDFs: confusing AttributeError and leaked fitz handle
- _verify_pdf leaks the source handle if the output cannot be opened
- EPUB rewrite: mimetype not forced first if missing; zip comment/extra attrs dropped
- Kindle log lines: SKIP line followed by OK line; reason wording
- apply: extension mismatch (src.pdf -> dst.epub) not rejected before copy
- verify: Kindle outputs marked verified with no "metadata unverified" note; EPUB mimetype validity unchecked
- build_manifest: _fix_date can drop trailing text; country list narrow; .replace('  ',' ') leaves triples
- report: EPUB before-values always '-'; subject/keywords diffs hidden; '|' not escaped
- XMP dc:identifier written as plain string instead of a Bag
- write_kindle_meta: no timeout; non-str values can raise
- tests: a few assertions are weaker than their names claim

## Integration
Ruling: no git repository exists, so there is no branch to finish/merge; the work is already in place under 'PDF workflow'. Cost if wrong: none.
