# Contributor checks

This suite targets Odoo 19 Community. Its tooling is derived from the OCA addon
repository template at `0c2edf1fd55ce731ab786a6ae39d172590c7c573`, rendered explicitly
for `19.0`. This is OCA-aligned tooling, not a claim of full OCA conformity. Existing
addon licenses and authorship remain unchanged.

Use a full Git clone with the prior revisions listed in `PRIOR_SOURCE_COMMITS` in
`scripts/verify` available locally. The populated-upgrade checks extract those
revisions; a shallow clone is insufficient. For an existing shallow clone, run
`git fetch --unshallow` before verification.

Use Python 3.12 and install the pinned entrypoint in an isolated environment:

```bash
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-lint.txt
pre-commit validate-config
pre-commit run --all-files --show-diff-on-failure
./scripts/verify
```

CI retains the required `lint` and `modules` jobs. Both must pass on the current PR
revision before merge. `modules` passes only when all four `verify` jobs pass, one for
each verification part listed below.

PR verification tests GitHub's merge of the PR into the current base branch. It compares
that merge commit against `PR_BASE` to select standalone unit suites for changed addons
and their transitive manifest and Python import dependents. Prerequisites are installed
independently of test selection. The combined installation always runs every supported
addon suite: addons can override the same ORM model without depending on one another. It
also selects the six native Project sharing UI cases and the timesheet sharing case, so
portal regressions fail normal verification and CI. A separate Solution and optional
native Sales registry exercises salesperson Project creation from plain templates when
the Solution unit suite is selected. It excludes Git automation, whose
[supported authority profile](git-policy-authority-profiles.md) does not include Sales
extensions. The independent Solution installation and lifecycle checks and the supported
all-addon combined registry remain Sales-free; Sales is not a production dependency of
Solution. Default-branch pushes and `./scripts/verify` without arguments also run every
standalone suite; ordinary topic pushes do not duplicate PR runs.

Use `./scripts/verify --pr BASE_SHA MERGE_SHA` with the merge commit checked out to
reproduce PR selection, or `./scripts/verify --addons project_scrum_analytics` to focus
standalone tests on those addons and affected dependents. Both commands keep the full
combined suite. `python3 scripts/ci_selection.py --pr BASE_SHA MERGE_SHA` prints the
standalone selection without starting Docker. Selector regression tests run with
`python3 -m unittest discover -s scripts/tests -v` and through the canonical verifier.
Commit source changes before using selection, which reads the checked-out Git revision.

Shared tooling, unknown paths, manifest changes, deletions, renames and failed
comparison analysis run every suite. An invalid supported dependency graph stops
verification with an error. A docs-only PR runs the selector tests, skips Odoo
verification and passes the job. Docs-only paths are Markdown and reStructuredText files
under `docs/`, root `README.md`, `LICENSE` and `COPYING`, addon-root
`addons/*/README.md` and `addons/*/README.rst`, and Markdown or reStructuredText
fragments under `addons/*/readme/`. A change to `AGENTS.md` or
`scripts/probes/README.md` runs the full suite. Generated
`addons/*/static/description/index.html` changes select the owning addon rather than
counting as docs-only.

The Community verifier excludes Document Page bridges while their optional backend is
unavailable. Native test failures fail the job.

Focused runs skip a standalone installation, with its lifecycle checks and probes, when
the selection does not include its main addon, because it would load only unchanged
source. The log names each skipped installation. The five populated upgrades, the
uninstall/reinstall checks and the combined suite with its concurrency probes run in
both full and focused modes. Full runs also run every standalone installation.

`./scripts/verify` runs four parts in this order, and CI runs each in its own job:

| Part                 | Checks                                                          |
| -------------------- | --------------------------------------------------------------- |
| `lifecycle`          | Script tests, five populated upgrades, uninstall/reinstall      |
| `standalone-core`    | Standalone Git automation and Solution installations            |
| `standalone-bridges` | Standalone Solution with Sales and Solution Scrum installations |
| `combined`           | Combined suite and its concurrency probes                       |

Set `VERIFY_PART` to run one part, for example
`VERIFY_PART=combined ./scripts/verify --addons project_agile_ui`. One part is not a
full verification. Each CI job uploads its log as `native-odoo-verification-<part>`.

Use local checks for focused development feedback and failure diagnosis. Until issue #7,
`prefer-env-translation` (`W8161`) remains advisory in the optional pylint hook, with
all other mandatory checks blocking. Issue #7 must assess language fallbacks and
multilingual compatibility before restoring mandatory gating.

External process/lifecycle checks, including the planning races run by
`./scripts/verify`, are documented in [the probe guide](../scripts/probes/README.md).
