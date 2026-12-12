# API and data formats

## Public entry points

| Operation | Entry point |
|---|---|
| Optimization | `python -m pullup run --study single` |
| Published controls | `python -m pullup replay` |
| Per-study settings | `pullup.model.protocol.settings(n)` |
| Collocation graph | `pullup.ocp.build_problem` |
| Solve and project | `pullup.solver.solve`, `pullup.solver.project` |
| Replay | `pullup.verification.verify` |
| Measurement | `pullup.analysis.results.measure` |
| Phase costs | `pullup.model.metrics.phase_rows` |
| Winner comparisons | `pullup.analysis.compare.compare_runs` |

Choose `single`, `double`, `ten` or `all` for the study.

The control interchange is a UTF-8 CSV with header
`time_s,elbow_Nm,shoulder_Nm,hip_Nm`. Keep every knot, including the
slew-limited release through the horizon. Use `replay --source DIR`
with a measured run. Each selected case needs `controls.csv` and
`measurement.json` under `<study>/<objective>/`. Use `--study` and
`--objective` for subsets. Animation also requires `pose.npz`.

Between holds, the shoulder and elbow must enter their bottom limits
simultaneously. A passage at nonzero velocity counts. The angles of
the trunk and locked legs help describe the strategy.

## Custom inputs

Set `TaskSpec.height` in metres relative to the bar and
`MotionBounds.initial_tau_act` in N m in elbow, shoulder, hip order.
Use the same immutable bounds for `build_problem`, `solve`, `project`,
`screen_single(curve, bounds)` for a single repetition and
`verify(curve, reps, motion_bounds=bounds)`. The saved control must start
at those exact moments. A CSV alone carries no task metadata. The CLI
replay command checks the saved task against the protocol. The top test
is strictly above the target. The additional transcription clearance
is a numerical guard.

A custom `ModelSpec.horizon` caps total duration. Rebuild the curve to
cover exactly that interval. The first hold still has 3 s from launch,
and later holds each have 3 s from the previous completion. A 5.5 s
double task therefore keeps a 3 s first deadline. The NLP enforces the
shorter total separately. The default 6 s graph is unchanged.

## Typed Python API

A minimal inspection and replay can be run from the project root.

```python
from pullup.model.protocol import settings
from pullup.ocp import build_problem
from pullup.storage import REFERENCE_ROOT, read_control
from pullup.verification import verify

protocol, bounds = settings(1)
problem = build_problem("feasible", None, 0.05, bounds, protocol)
print(problem.opt.nx, problem.opt.ng)
csv = REFERENCE_ROOT / "single/work/controls.csv"
curve, sha = read_control(csv)
audit, motion = verify(curve, 1)
assert audit.verified and motion is not None
print(sha, audit.grids[-1].measured)
```

For programmatic searches, set BLAS and OpenMP thread counts to one before
importing numerical libraries. Use the main guard with more than one process.

```python
from pathlib import Path
from pullup.experiments import ExperimentResult, load_config, run
from pullup.analysis.results import measure

if __name__ == "__main__":
    out = Path("runs/api")
    winners: ExperimentResult = run(
        load_config("smoke"), studies=("single",), objectives=("torque",),
        out=out, jobs=1,
    )
    source = winners["single"]["torque"] / "controls.csv"
    result = measure(source, 1, out / "single/torque")
    assert result["physical"]
```

`run` returns paths to winning stages. The CLI also records the resolved
environment, checks the selected control digest, replays the winner and writes a
run-level report. Prefer the CLI for complete experiments. A `Trajectory` holds
the simulated motion. A `PhaseGuess` holds durations, knot times, states and
torques in SI units. A solver `Solution` contains the unprojected result and
backend diagnostics. Do not interpret its transcription cost as a measured
score.

## Physical identity

`settings(n)` builds the protocol and bounds for `n` repetitions using
the [fixed damped body](architecture.md#joint-damping-and-model-identity).
Run configurations record the
coefficients in `tasks.<study>.problem.body.joint_damping_Nms_rad`.

`measurement.json` saves the control digest and a `task_sha256` digest of
the resolved bounds. Source replay, comparison and animation verify them
and check the run configuration when present. Each verified `pose.npz`
includes `passive_Nm`, `net_Nm` and cumulative `dissipated_J` with one
column per joint. The columns of `u` remain commanded torques. Comparison
and animation verify the pose digest before interpolation.

## Published controls

`pullup.storage.load_references()` checks the reference manifest against
the packaged `references.sha256`. An external `--references` directory
must match that same digest. Replay checks each selected control digest
and measures both costs and event times. Use `--source` for measured runs.

## Distribution

[pyproject.toml](../pyproject.toml) defines the setuptools build, the
`pullup` console command and the dependency versions. Use Python 3.14 or
later. The recorded run used CPython 3.14.4 on Linux.

| Contents | Wheel | Source archive |
|---|---|---|
| Typed solver, CLI, built-in profiles and published controls | Yes | Yes |
| Editable JSON examples, tests and documentation | No | Yes |
| Benchmarks, v2 and v3 controls and v3 iteration histories | No | Yes |
| Course manuscript (`report.tex`) and compiled PDF | No | Yes |
| Python environment and full run directories | No | No |

Run the [research workflow](../benchmarks/README.md#research-workflow)
from the unpacked source directory. Installing a source archive builds
the same solver wheel. Keep the extracted files to run the benchmarks.

### Build from source

[MANIFEST.in](../MANIFEST.in) lists additional source archive contents.
The `dev` extra supplies the build frontend. Build from a clean checkout
into an empty directory. By default the build creates the source archive
first and uses its contents to build the wheel.

```sh
python -m pip install -e '.[dev,plots]'
python -m build --outdir dist/local
(cd dist/local && sha256sum *.whl *.tar.gz > SHA256SUMS)
(cd dist/local && sha256sum -c SHA256SUMS)
```

The checksum file identifies those specific artifacts. A rebuild can change
archive timestamps and hashes.

To check the installed controls, use a fresh environment outside the
checkout. Run these commands from the project root on Linux.

```sh
check_dir=$(mktemp -d)
python3.14 -m venv "$check_dir/env"
"$check_dir/env/bin/python" -m pip install dist/local/*.whl
(cd "$check_dir" && env/bin/pullup replay --out published --data-only)
```

The [verification guide](../benchmarks/README.md#verify-the-published-controls)
explains the cost and event-time tolerances.
