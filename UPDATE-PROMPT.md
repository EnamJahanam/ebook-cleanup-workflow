# Update prompt

Paste this into an AI or terminal assistant on the device with the existing
`pdf-cleanup` installation. If that installation came from the old
`EnamJahanam/pdf-cleanup-workflow` repository, use the
[migration prompt](MIGRATION-PROMPT.md) once instead.

---

Update my `pdf-cleanup` skill from the GitHub repository
`EnamJahanam/ebook-cleanup-workflow`. Preserve my run history and local files.

1. Check `git --version`, `gh auth status`, `python --version` (3.10–3.14), and `opencode --version`. Find the installed skill, agent directory, previous release revision, its Python environment, and existing external run history. Check whether OpenCode discovers a copied installation or a checkout referenced by `skills` in its configuration.
   Use the same OpenCode executable for installation and verification. If it is named `opencode2`, pass `--opencode opencode2` to the installer and discovery commands.
2. Before pulling, run `git status --porcelain=v1` and `git rev-parse HEAD` in the checkout. If there are local changes, report their paths and prepare the candidate from a fresh clone or a separate checkout of the intended revision. For a clean checkout in use by OpenCode, use `git fetch` and qualify the new revision in a separate checkout first. For a clean development checkout outside the running installation, use `git pull --ff-only`. Record the target revision.
3. Run `python -B tools/package_skill.py --output <fresh-staging-dir>` from the candidate checkout. Use a new virtual environment outside the active installation. Install `<fresh-staging-dir>/pdf-cleanup/requirements.txt` there with `python -m pip install -r`. This installs `rarfile`, the new requirement for comic archives. If `requirements.txt` and `constraints.txt` have not changed since the prior revision, you can use the prior environment instead. Record both the candidate and prior Python paths. A compressed CBR needs a RAR program on the device: 7-Zip with RAR support, or `unrar`. `rarfile` uses the first of `unrar`, `unar`, `7z`, `7zz` and `bsdtar` that it finds, and this tool trusts it only after it has really read one entry of the archive. On Windows, 7-Zip in its usual Program Files folder is found without being on the PATH. On current Debian and Ubuntu the RAR part of 7-Zip is the separate `7zip-rar` package, in non-free on Debian and multiverse on Ubuntu. Older releases name it `p7zip-rar`. Without a program, compressed CBR files go to review with a reason that says so. CBZ files and stored CBR files need no program. Check whether a RAR program works: with the candidate Python, run `python -B -m pytest -q -rs <fresh-staging-dir>/pdf-cleanup/tests/test_comic_archive.py` from outside the skill. If every test passes, a RAR program was found and reads RAR files. A skip that says `no working RAR program` means none was found.
4. For a copied install, prepare a pristine checkout of the previous revision. Pass its `skill/` as `--previous`. Use the candidate environment's Python to run:

   ```text
   tools/update_skill.py --candidate <fresh-staging-dir>/pdf-cleanup --skill <installed-skill> --agents <agents-dir> --history <external-history-dir> --previous <previous-checkout>/skill --previous-revision <old-commit> --revision <new-commit> --project <open-code-working-dir>
   ```

   The tool checks the required files, dependencies, CLI imports, and an independent retain-mode run of one book and one CBZ before it collects and runs the packaged tests. Stop on any failure before activation. It copies and checks legacy `work/` and `reports/` in a unique external history directory, keeps unmanaged local files, and reports conflicts with modified managed files. Keep the paths and migration record. Resolve a conflict with me before replacing any modified managed path.

   The tool accepts only the files that discovery saw. If the installed skill or a managed agent changes during discovery, or discovery fails, it restores the previous skill and never deletes the new one. The update record (`update.json` in the history directory) shows where each version is:
   - `skill`: the restored previous installation.
   - `preserved_candidate`: the new release as discovery saw it, with any edits made during discovery, normally under the update's history directory. `candidate_changes` lists the edited paths.
   - `agent_conflicts`: managed agents that were edited during the update. They are left as found. `agent_backups` holds the original agents.
   - `status`: `rolled_back` when nothing was edited, `rolled_back_preserved_edits` when the skill was restored and the edits kept, and `rollback_incomplete` when an agent or the skill still needs manual restoration from these paths.

   Report each path to me and review any edits before running the update again.

   If the update process was stopped part-way (a crash, a closed terminal or a power loss), the next update refuses to start and names the unfinished record. Inspect it first. Inspection changes nothing:

   ```text
   tools/update_skill.py --recover-record <history-dir>/pdf-cleanup-update-<id>/update.json --skill <installed-skill> --agents <agents-dir>
   ```

   It prints the phase, the planned actions and any conflicts. Show them to me. Add `--execute` only after I agree. An unfinished update restores the previous skill and agents and moves the new skill into the update's history directory. A committed update keeps the new set. Running it again changes nothing. On a conflict, it changes nothing and names both paths; resolve those with me first. The update and agent locks (`.pdf-cleanup-update.lock` beside the skill and `.<agents-dir-name>.pdf-cleanup-agents.lock` beside the agent directory) are released by the operating system when a process ends. Leave them in place. A lock directory with either name comes from an earlier version: inspect that version's `update.json`, reconcile the installation with me, and only then remove the directory.
5. For a linked checkout, pin the prior revision and keep its checkout and Python environment available. Use the new environment to run `python -B tools/qualify_release.py <candidate-checkout>/skill`. This runs the same checks as the copied installer in a temporary directory. Stop on failure. Copy legacy `work/` and `reports/` to a unique external update-history directory and compare all relative paths and SHA-256 hashes. Save the current configuration bytes and the original agent files and hashes, including a record of any absent files. Prepare a separate pristine checkout of the previous revision. Run the candidate's `scripts/install_agents.py --target <agents-dir> --previous-source <previous-checkout>/skill/agents --dry-run`. Stop on `CONFLICT` and review a backup or merge with me before proceeding. Never supply the active agents as the pristine source. Stage the new configuration with only the linked `skills` path changed, and stage all three managed agents: `pdf-auditor`, `pdf-documenter` and `pdf-reader`. An installation from an earlier release has no `pdf-reader` yet, and the agent command installs it. On V2 create a new dedicated directory with a link named `pdf-cleanup` pointing to `<candidate-checkout>/skill`. Use a directory junction on Windows or a symbolic link on Linux. Point the `skills` entry at the parent of the link. OpenCode 2.5.1 derives the skill ID from the folder name. Retain unknown files and stop on a modification conflict. Activate the configuration and agent files together. Repeat the same agent command without `--dry-run` for activation. If activation or discovery fails, restore the saved configuration, previous agent set and previous Python path.
6. Restart OpenCode in the target project. From the candidate checkout run `python -B tools/check_discovery.py --project <open-code-working-dir> --skill <expected-skill-dir>`. Use the installed directory for a copy or `<candidate-checkout>/skill` for a link. Require the exact resolved `SKILL.md` path and, on V2, all three bundled subagents (`pdf-auditor`, `pdf-documenter` and `pdf-reader`) with the instructions, description and permissions of the skill's bundled agents. An override means a project agent with the same name is shadowing the installed one. Report the agent and property the check names, and keep that project agent unless I ask otherwise. Keep the backup and prior environment until verification finishes. If the new installation fails the recheck, restore the whole prior set and verify its discovery.
7. Report the old and new revisions, installed paths and environment, whether a RAR program was found, test and discovery results, any skipped agents, preserved history paths, and rollback result if applicable.

Keep each existing run together in its external data folder. Historical archive
reports are evidence for their own runs.
