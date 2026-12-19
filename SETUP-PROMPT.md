# Setup prompt

Paste this into an AI or terminal assistant on the new device.

---

Set up my `pdf-cleanup` skill from the GitHub repository
`EnamJahanam/ebook-cleanup-workflow`.

1. Check `git --version`, `gh auth status`, `python --version` (3.10–3.14), and `opencode --version`. If GitHub sign-in is required, tell me the authentication step.
   Use the same OpenCode executable for installation and verification. If it is named `opencode2`, pass `--opencode opencode2` to the installer and discovery commands.
2. Clone with `gh repo clone EnamJahanam/ebook-cleanup-workflow` into a staging directory. Record the commit with `git rev-parse HEAD`.
3. Ask me which project or global installation to use and where to keep external run and update history. Project paths are `<project>/.opencode/skills/pdf-cleanup` and `<project>/.opencode/agents`. Global paths are `~/.config/opencode/skills/pdf-cleanup` and `~/.config/opencode/agents`. Use the [update prompt](UPDATE-PROMPT.md) if the installation already exists.
4. From the checkout, create a clean candidate with `python -B tools/package_skill.py --output <staging-dir>`. Create a new virtual environment outside the active skill and install `<staging-dir>/pdf-cleanup/requirements.txt` using that environment's Python with `-m pip install -r`. Keep its Python path for future runs.
5. Use that Python to run `tools/update_skill.py --candidate <staging-dir>/pdf-cleanup --skill <skill-dir> --agents <agents-dir> --history <external-history-dir> --revision <commit> --project <open-code-working-dir>`. It checks the required files and dependencies, exercises each CLI and a generated PDF in retain mode, then collects and runs the packaged tests before activation and OpenCode discovery. Stop on any failure. If any managed agent reports `CONFLICT`, preserve both files and review the edits with me. If the installer was stopped part-way, it names an unfinished record on the next run. Inspect it with `tools/update_skill.py --recover-record <record> --skill <skill-dir> --agents <agents-dir>`, show me the planned actions, and add `--execute` only after I agree. A first installation that is recovered is removed again, and the new skill is kept in the history directory. Restart OpenCode in the target project and run `python -B tools/check_discovery.py --project <open-code-working-dir> --skill <skill-dir>` from the checkout. Confirm the resolved file is the installed `SKILL.md`. On V2 require all three bundled subagents as well: `pdf-auditor`, `pdf-documenter` and `pdf-reader`. The check compares the instructions, description and permissions OpenCode selected with the skill's bundled agents. If it reports an override, a project agent with the same name is shadowing the installed one. Show me the agent and property it names. Keep that project agent unless I ask otherwise: a failed activation restores the global agents and never changes it.
6. Check `ebook-meta --version` if Calibre is already installed. Install Calibre only when I ask for Kindle tagging. Report the installed path, revision, Python and OpenCode versions, test and discovery results, whether agents were installed, and the run-data location.

Keep run records, previews, and reports in external per-run directories. The
[skill playbook](skill/SKILL.md) describes the workflow and the approval step.
