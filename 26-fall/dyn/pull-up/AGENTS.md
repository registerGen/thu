# Repository Guidelines

## Project structure

- `pullup/model/` defines the four-bar mechanics, constraints and metrics.
  Keep commanded joint torques as controls. Define damping once with the
  body parameters in `pullup/model/protocol.py`.
  Document any proposed correction with before-and-after evidence.
- `pullup/ocp/` builds the Radau problem. `pullup/solver/` runs IPOPT.
  Keep repetition-specific search settings in `pullup/experiments/` and
  the example JSON profiles in `configs/`.
- `pullup/verification/` independently replays controls. `pullup/analysis/`
  and `pullup/storage/` handle reports and files. Start at `pullup/cli.py`
  for command routing.
- `benchmarks/research/` replays frozen controls independently of the
  optimizer. Follow [research goals](docs/research-goals.md).
- `references/` holds published controls. Keep generated output in `runs/`.
  See [architecture](docs/architecture.md) for the full workflow.

## Development and build commands

From the repository root, create a Python 3.14 environment and install the
editable package, development tools and plotting dependencies.

```sh
python3.14 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[dev,plots]'
```

- `python -m pullup smoke` solves and verifies one single-repetition case.
- `python -m pullup run --study double` searches both objectives for two
  repetitions. Omit `--out` to get a fresh output directory.
- `python -m build --outdir dist/local` builds a wheel and source archive.

## Coding style and checks

Use four spaces, `snake_case` for functions and variables, and `PascalCase`
for classes. Annotate parameters and return types. Ruff targets 105 columns
for Python. Wrap Markdown at 80 columns.

```sh
ruff check pullup benchmarks tests
ruff format --check pullup benchmarks tests
basedpyright
```

## Testing and numerical verification

Run `python -m pytest -q` for the suite, including the CLI smoke test.
Follow the existing `unittest.TestCase` pattern in `tests/test_*.py` and
name methods `test_*`. Add regression tests for changed behavior. There is
no configured coverage percentage.

For numerical changes, follow the [verification guide](benchmarks/README.md).
Report physical feasibility separately from IPOPT convergence. Compare
both costs and event times against the saved controls.

## Commits and pull requests

Use short imperative subjects such as “Verify replayed controls against
published results”. Keep each commit focused. In a pull request, describe
the change, link relevant issues and list checks run. For performance claims,
include the profile, worker count, elapsed time and comparison baseline.
