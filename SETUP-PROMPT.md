# Setup prompt

Paste this into an AI agent (or terminal assistant) on the new device.

---

You are setting up my `pdf-cleanup` skill from my private GitHub repo `EnamJahanam/pdf-cleanup-workflow` on this machine. Do this step by step and stop if something fails.

1. Check prerequisites: `git --version`, `gh auth status` (GitHub CLI must be logged in), `python --version` (3.10+). If `gh` is not authenticated, stop and ask me to run `gh auth login` first.
2. Clone the repo somewhere temporary: `gh repo clone EnamJahanam/pdf-cleanup-workflow`
3. Ask me whether to install the skill globally or for one project, then copy the `skill/` folder to:
   - global: `~/.config/opencode/skills/pdf-cleanup/` (Windows: `%USERPROFILE%\.config\opencode\skills\pdf-cleanup\`)
   - project: `<project>/.opencode/skills/pdf-cleanup/`
   Keep the folder name `pdf-cleanup`.
   If OpenCode V2 is in use, also install the bundled subagents:
   `python <skill-dir>/scripts/install_agents.py --target <agents dir>` (project `.opencode/agents` or global `~/.config/opencode/agents`). The script checks `opencode --version` itself and skips on V1.
4. Install the Python dependencies: `pip install -r <skill-dir>/requirements.txt` (pymupdf, pikepdf, ebooklib, lxml, pytest).
5. Optional, only if I want MOBI/AZW3 metadata support: install Calibre (`winget install calibre.calibre` on Windows, or the official installer for my OS) and confirm `ebook-meta --version` works.
6. Verify the install: run `python -m pytest tests/ -q` inside the skill directory and confirm 80 tests pass. Then confirm OpenCode lists the `pdf-cleanup` skill (reload or restart OpenCode if needed).
7. Report back: where the skill was installed, whether the tests passed, whether Calibre/ebook-meta was found. Do not install or modify anything else on this machine.

---

Notes: the repo is private, so the other device must be logged in to GitHub as the same account. Alternatively, copy the `skill/` folder manually (USB/cloud) and skip the clone.

