# Update prompt

Paste this into an AI agent on the device where the skill is already installed.

---

You are updating my `pdf-cleanup` skill on this machine from my private GitHub repo `EnamJahanam/pdf-cleanup-workflow`. Work step by step and stop if something fails.

1. Check prerequisites: `gh auth status` must show me logged in, `python --version` must be 3.10+, `git --version` must work. Stop and ask me if `gh` is not authenticated.
2. Find the existing clone: search common locations for a folder named `pdf-cleanup-workflow` that contains a `.git` directory. If none exists, clone it: `gh repo clone EnamJahanam/pdf-cleanup-workflow` into a temporary folder.
3. Update the clone: `git pull` in it (if it has local changes, stop and show them to me instead of discarding anything). Report the new HEAD commit hash.
4. Determine how the skill is installed:
   - If an `opencode.jsonc` config (global at `~/.config/opencode/` or project-local) has a `skills` entry pointing into the clone, there is nothing to copy - continue.
   - Otherwise locate the installed copy, either `~/.config/opencode/skills/pdf-cleanup/` or `<project>/.opencode/skills/pdf-cleanup/`. Back it up by copying it to `pdf-cleanup.bak-<today's date>`, then replace its contents with the clone's `skill/` folder.
5. Refresh dependencies: `pip install -r <skill-dir>/requirements.txt` and tell me if any package changed.
6. Verify: run `python -m pytest tests/ -q` inside the skill directory. Expect **55 passed**. If it fails, stop and restore the backup.
7. Reload OpenCode (`/reload`, or restart it) and confirm `pdf-cleanup` is listed as available.
8. Report back: old -> new commit, what was replaced (or that only `git pull` was needed), the test result, and anything skipped. Do not modify anything else on this machine.

---

Notes: on Windows the global path is `%USERPROFILE%\.config\opencode\skills\pdf-cleanup\`. If you use the `skills` config trick, steps 4's copy disappears and updates are just `git pull` + step 5-6.

