# PDF Cleanup

Plan, rename, and tag a folder of PDF, EPUB, MOBI, and AZW3 ebooks and CBZ and CBR comic archives. The skill writes changes to copies and checks the results before reporting them. The user approves the proposed actions and chooses whether to retain originals or archive independently verified clean entries.

Use the [setup prompt](SETUP-PROMPT.md) on a new device and the [update prompt](UPDATE-PROMPT.md) for an existing OpenCode installation. Use the [migration prompt](MIGRATION-PROMPT.md) once for an installation that came from the old `EnamJahanam/pdf-cleanup-workflow` repository. The [skill playbook](skill/SKILL.md) describes a run from inventory to audit. Choose an external data directory for run records, rendered pages and reports.

## Test and package

Use Python 3.10–3.14 and a fresh virtual environment. From the checkout root:

```powershell
python -m pip install -r skill/requirements.txt
python -m pip check
python -B -m pytest --collect-only -q
python -B -m pytest -q
python -B tools/package_skill.py --output build/rehearsal
python -B tools/qualify_release.py build/rehearsal/pdf-cleanup
```

Qualification runs in a temporary directory. It checks dependency versions, opens each CLI, cleans one generated PDF and one generated CBZ in retain mode, checks the audit and hashes, then collects and runs the packaged tests. A failed check blocks activation. The copied installer runs the same checks automatically.

The package includes the canonical scripts, tests, requirements, references and bundled agents. When adding or removing a Python module, update `REQUIRED_FILES` in [the packager](tools/package_skill.py). Add new commands to `ENTRYPOINTS` in [the qualifier](tools/qualify_release.py). The [CI matrix](.github/workflows/tests.yml) checks both lists against the checkout on Windows and Linux.

## Comic archives

`rarfile` is a requirement for CBZ and CBR comic archives. The `pip install -r` step above installs it. A compressed CBR needs a RAR program on the device: 7-Zip with RAR support, or `unrar`. `rarfile` uses the first of `unrar`, `unar`, `7z`, `7zz` and `bsdtar` that it finds, and this tool trusts it only after it has really read one entry of the archive. On Windows, 7-Zip in its usual Program Files folder is found without being on the PATH. On current Debian and Ubuntu the RAR part of 7-Zip is the separate `7zip-rar` package, in non-free on Debian and multiverse on Ubuntu. Older releases name it `p7zip-rar`. Without a program, compressed CBR files go to review with a reason that says so. CBZ files and stored CBR files need no program.

## Kindle and OpenCode

Calibre `ebook-meta` enables MOBI and AZW3 metadata writes and readback. Without Calibre, the preview can propose byte copies under the approved names, and their originals stay in the source. See [Calibre's command-line reference](https://manual.calibre-ebook.com/generated/en/ebook-meta.html).

A Linux rehearsal with Calibre 8.5.0 verified metadata writes, archival and independent readback for generated MOBI and AZW3 files.

OpenCode loads `pdf-cleanup` from a project or global [skills directory](https://opencode.ai/docs/skills/). The copied installer checks discovery before it commits the update. To check an existing project installation from this checkout, run the following with your project path.

```powershell
$project = "C:\path\to\project"
python -B tools/check_discovery.py --project $project --skill "$project/.opencode/skills/pdf-cleanup"
```

For a global installation, keep the project argument and pass the installed skill directory under `~/.config/opencode/skills/`. Use `--opencode opencode2` if that is your V2 command. The check prints the resolved `SKILL.md` path on success and exits nonzero on failure.

- V1 uses `--pure debug skill` and skips bundled agents.
- V2 starts a private loopback server, waits up to 15 seconds for discovery after startup, and checks the project, skill ID, resolved file and all three subagents: `pdf-auditor`, `pdf-documenter` and `pdf-reader`. A request waits for the server to finish loading within the same 15 seconds. For each subagent it compares the system instructions, description and ordered permission rules OpenCode reports with the skill's bundled `agents/*.md`. A project agent with the same name overrides a global one, and the check reports it as an override, naming the agent and the differing property, rather than as a missing agent. In Windows rehearsals a cold first start of OpenCode 2.5.1 took longer than 15 seconds and failed the check. Repeating the check passed. A [first read can return an empty catalog](https://github.com/anomalyco/opencode/blob/v2.5.1/packages/cli/src/services/plugin-startup.ts). Repeating `api --standalone skill.list` starts over each time.
- For a linked V2 checkout, put a directory link named `pdf-cleanup` to the checkout's `skill/` under a dedicated directory and add that parent directory to the project's `skills` list. Linking `skill/` directly can register the ID `skill`.

Windows rehearsals verified copied discovery on OpenCode 1.18.35 and project, global and linked discovery on 2.5.1. See the [qualification record](docs/2026-12-14-qualification.md).
