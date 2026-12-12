# Update prompt

Paste this into an AI agent on the device where the skill is already installed.

---

You are updating my `pdf-cleanup` skill on this machine from my private GitHub repo `EnamJahanam/pdf-cleanup-workflow`. Work step by step and stop if something fails.

1. Check prerequisites: `gh auth status` must show me logged in, `python --version` must be 3.10+, `git --version` must work. Stop and ask me if `gh` is not authenticated.
2. Find the existing clone: search common locations for a folder named `pdf-cleanup-workflow` that contains a `.git` directory. If none exists, clone it: `gh repo clone EnamJahanam/pdf-cleanup-workflow` into a temporary folder.
3. Update the clone: `git pull` in it. If it has local changes, stop and show them to me instead of discarding anything. Report the new HEAD commit hash.
4. Locate the installed skill:
   - Linux/Unraid/macOS: `~/.config/opencode/skills/pdf-cleanup/` (or a project's `.opencode/skills/pdf-cleanup/`)
   - Windows: `%USERPROFILE%\.config\opencode\skills\pdf-cleanup\`
   - If an `opencode.jsonc` has a `skills` entry pointing into the clone, there is nothing to copy - continue.
5. Back up the installed copy ONCE to `pdf-cleanup.bak` (a single fixed name, overwritten each time - never create dated backups). Then replace its contents with the clone's `skill/` folder. Discard any local patches in the installed copy - the repo version is canonical (the Linux `safe_join` fix is already merged).
6. Refresh dependencies: `pip install -r <skill-dir>/requirements.txt` and tell me if any package changed.
6b. If OpenCode V2 is in use, install the bundled subagents: `python <skill-dir>/scripts/install_agents.py --target <agents dir>` (project `.opencode/agents` or global `~/.config/opencode/agents`). The script checks the version itself and skips on V1.
7. Verify: run `python -m pytest tests/ -q` inside the skill directory. Expect **80 passed**. If it fails, stop, restore `pdf-cleanup.bak` and report. If it passes, delete `pdf-cleanup.bak` so no stale backup remains (the git history is the long-term backup).
8. Reload OpenCode (`/reload`, or restart it) and confirm `pdf-cleanup` is listed as available.
9. Report back: old -> new commit, what was replaced (or that only `git pull` was needed), the test result, and anything skipped. Do not modify anything else on this machine.

---

Notes: the repo is private, so the device must be logged in to GitHub as me. If the skill is installed via a `skills` config entry pointing at the clone, steps 4-5 disappear and an update is just `git pull` + steps 6-7.
