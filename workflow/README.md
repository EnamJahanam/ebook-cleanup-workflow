# Workflow development

The [portable skill](../skill/SKILL.md) owns the runner instructions. Its
[conventions](../skill/references/conventions.md) describe the run records,
manifest and action policy.

Run `python -B -m pytest -q` at the repository root. The portable suite lives in
`skill/tests/`. Commands previously invoked through `workflow/scripts/` forward
to the matching canonical scripts under `skill/scripts/`.

See the [design summary](DESIGN.md) and [original implementation notes](docs/superpowers/plans/2026-12-11-ebook-cleanup-workflow.md).
