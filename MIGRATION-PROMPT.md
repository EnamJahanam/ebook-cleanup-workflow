# Migration prompt

Paste this into an AI or terminal assistant on a device whose `pdf-cleanup`
installation came from the old private repository
`EnamJahanam/pdf-cleanup-workflow`. Use it once, instead of the
[update prompt](UPDATE-PROMPT.md), for the first update from the new repository.

---

Update my `pdf-cleanup` skill on this machine. The project moved to a new public
GitHub repository, EnamJahanam/ebook-cleanup-workflow. The old private
repository, EnamJahanam/pdf-cleanup-workflow, is retired, and the new repository's
history was rewritten, so its commit hashes don't match the old ones. Work step
by step and stop if something fails.

1. Clone the new repository fresh into a staging directory:
   `gh repo clone EnamJahanam/ebook-cleanup-workflow` (it is public, so
   `git clone https://github.com/EnamJahanam/ebook-cleanup-workflow.git` also
   works). Record the new commit with `git rev-parse HEAD`.
2. Never `git pull`, merge, rebase or cherry-pick from the old checkout into the
   new one, and never push from the old checkout. The histories are unrelated on
   purpose, and mixing them would bring back removed data.
3. Find the current installation and the revision it came from (from its update
   record, the linked checkout's `git rev-parse HEAD`, or by asking me). That
   revision exists only in the old private repository. Use the existing old
   checkout as the pristine previous checkout if it is clean. Otherwise clone the
   old repository (this needs `gh auth status` to show access to
   EnamJahanam/pdf-cleanup-workflow) and check out that revision. If neither
   works, stop and tell me.
4. Then follow `UPDATE-PROMPT.md` from the new checkout, with these changes:
   - Use the fresh clone from step 1 as the candidate checkout. Skip the
     `git pull --ff-only` path in step 2.
   - For `--previous` and `--previous-revision`, use the old checkout and old
     commit from step 3.
   - For a linked install, point the new `pdf-cleanup` link at the new
     checkout's `skill` folder, and keep the old checkout and its Python
     environment until discovery passes.
5. If the old checkout had local changes or unpushed commits, list them and
   don't copy them anywhere.
6. When everything passes, report what UPDATE-PROMPT.md asks for, plus the old
   and new repository URLs and both revisions. Don't delete the old checkout. I
   will decide that later.
