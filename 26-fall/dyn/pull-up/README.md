# Joint Positive Work and Torque Burden in Pull-Ups

**Single-Repetition and Continuous-Motion Optimization with a Four-Bar Human
Model**

Read the [Chinese course report](report.pdf) or open its
[self-contained XeLaTeX source](report.tex). The [notation guide](docs/notation.md)
maps the equations to Python variables and archived data fields. The
[reproduction guide](benchmarks/README.md#chinese-course-report)
describes how to refresh the tables and native plots from frozen controls.

For one, two and ten repetitions, the solver searches separately for low
joint positive work and low integrated squared torque. It then integrates
each winning torque law from a straight hang and scores the measured motion.
Cold optimization needs no reference controls.

“Four-bar” means a planar open serial chain pinned at the bar. Its four body
rods represent the forearms, upper arms, trunk and legs. The knees are
locked. Finite consecutive repetitions have uninterrupted dynamics and a
free terminal state. They do not establish periodic steady state.

The [research goals](docs/research-goals.md) focus on how the body moves,
where energy goes and how the choice of cost changes the observed motions.
The [course report](benchmarks/README.md#chinese-course-report) uses the
v3 archive of 58 verified controls. It combines the 34 controls in the
[v2 reference pool](benchmarks/README.md#original-frozen-pool) with 24
matched searches. Rebuilding the report needs no optimizer. It compares
12 pairs, measures changes from the original controls and ranks both
costs over the full pool. All 24 searches reached their iteration limits.
Independent replay establishes physical feasibility under this model.
The search leaves optimality open.

## Play Pull-Up Lab

Tune the joint commands and hold the model's shoulder above the bar for
100 ms within three seconds. Compare positive work and integrated squared
torque against the best feasible single-repetition controls in the course
report’s v3 candidate pool. The static build ranks the archived verified
scores using the report’s selection rules, and does not run optimization.
The packaged CLI references still use the v2 pool.

With the Python environment below installed, build and serve the static demo:

```sh
python -m demo.build --out runs/demo-site
node demo/test.mjs runs/demo-site/data.json
python -m http.server --directory runs 8000
```

Open <http://localhost:8000/demo-site/>. The parent `thu` repository's
**Deploy web projects** workflow builds and tests the demo alongside the
other course projects. Open **Pull-Up Lab** from the published homepage.

## Install and try it

The wheel includes the solver, CLI and six published controls. For the
research commands, frozen studies, course report and tests, use a checkout
or unpack the source archive. Both include all inputs needed to reproduce
the report. Generated output goes under `runs/` by default.

Use 64-bit CPython 3.14 on Linux. The comparison stack uses NumPy 2.3.5,
SciPy 1.16.3 and CasADi 3.8.2 with IPOPT 3.14.19 and MUMPS. From the
source directory, run

```sh
python3.14 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[dev,plots]'
python -m pullup smoke
```

Smoke runs two 80-iteration single-repetition torque passes on the 50 ms mesh
and verifies the result. Open
`report.md` in the output directory printed by the command.

After installation, `pullup` and `python -m pullup` are equivalent. For the
solver alone use `python -m pip install .`. The `plots` extra enables
`--plots`. See [distribution and checksums](docs/interfaces.md#distribution)
for wheel installation, source builds and archive contents.

## Verify results without optimizing

The default replay uses the six v2 selections bundled with the package.
The verifier checks both costs and measured event times on three grids.
To reproduce the six selections in the course report, use the
[v3 analysis commands](benchmarks/README.md#chinese-course-report).

```sh
python -m pullup replay --out runs/published --data-only
```

Use `--source DIR` to replay your own controls. See the
[verification guide](benchmarks/README.md#verify-the-published-controls)
for comparison commands and tolerances.

## Animate verified results

Install the `plots` extra and FFmpeg with the `libx264` encoder. Use a
completed run or replay containing `pose.npz`. For the six published
cases, use `runs/published` from the replay above.

```sh
python -m pullup animate --source runs/published --fps 60 --out runs/videos
```

Add `--study double --objective torque` to render only `double_torque.mp4`.
The default is 30 fps. The four rods and torque cursor share the measured
clock through the final top hold. Joint colors identify the three bilateral
actuator commands in N·m. Faint lines show the
remaining commands and shaded intervals mark top holds.

## Run experiments

Use a new or empty output directory for each pullup command, including replay
and comparison. Omit `--out` for a unique folder under `runs/`.

```sh
python -m pullup run --study single --plots --out runs/one
python -m pullup run --study double --out runs/two
python -m pullup run --study ten --objective torque --out runs/ten
python -m pullup run --profile default --jobs auto --out runs/all
python -m pullup profile --profile smoke --out runs/timed
python -m pullup replay --source runs/all --out runs/check
python -m pullup compare --gate strict --baseline runs/all \
  --candidate runs/check --out runs/repeat
```

Omitting `--study` or `--objective` selects all studies or both objectives.
Repeat `--study` to combine studies. Use matching filters when replaying or
comparing partial runs. With the default and extended profiles, a single
objective may still need a different objective as a starting point.
Ten-repetition searches in these profiles solve double torque first.
The CLI sets native thread counts to one. Automatic scheduling allows up to
four worker processes based on CPUs and available memory. Set `--jobs 1`
for serial execution or a low memory budget.

Choose a [profile](configs) with `--profile` on either `run` or `profile`.
The `profile` command also enables detailed IPOPT timing.

| Profile | Search |
|---|---|
| `smoke` | Short single-repetition torque check |
| `default` | Cold search for the requested cases |
| `extended` | Additional seeds, meshes, smoothing and hip windows |
| `matched` | Both objectives from each published start, plus refinements |

The [matched study](benchmarks/README.md#matched-study) requires both
objectives. Omit `--objective` and use `--study` to select a repetition
count. A JSON file can override fields of any named profile. To repeat a
search, pass its `experiment.json` to `--profile` and reuse the studies,
objectives and worker count in `config.json`.

## How to read a run

Add `--data-only` to a solve, replay or comparison to skip Markdown output.
The summary keeps the selected stage, actual solve objective, intervention
outcome, projection changes and solver status when available.

- For a solve, `report.md` and `summary.json` give both costs, finish time,
  physical status and solver status for each winner. Replay measures an
  existing law and has no solver status. Comparison writes `report.md` and
  `comparison.json`. Failed verification or comparison returns nonzero.
- `config.json` and `environment.json` identify the resolved task, configuration
  digest, software, thread settings and source hashes.
- `stages/plan.json` gives the dependency order. Each route records its attempts
  and parentage, raw solver knots, projected knots, guards, mesh, residuals,
  timings and rejection reasons. `stages.csv` summarizes the attempts. Stage
  times can overlap and first-iteration time includes graph construction and
  backend startup.
- Each `<study>/<objective>/` contains `controls.csv` over the horizon,
  `audit.json`, `measurement.json`, and for verified motions `pose.npz` and
  `phases.csv`. The optional `joints.png` plots torque, power and cumulative
  positive work. In the NPZ, `t,q,w,u` are time, four angles, four angular
  velocities and three torques. `work[:,0,:]` is cumulative positive work and
  `work[:,1,:]` is signed negative work.
- `comparison.json` reports both the strict and quality verdicts per case.
  The selected gate determines the exit status. A quality pass allows a
  different motion if it verifies and its minimized cost rises by at most
  0.5% relative to the baseline.

## Mechanics and method

Four planar rods hang from a fixed pin. Their absolute angles and angular
velocities form eight states. The controls are three bilateral internal torques
at the elbow, shoulder and hip. The trunk extends above the shoulder attachment.
Gravity acts on every rod. The bar pin is frictionless. All profiles
share the [physical protocol](pullup/model/protocol.py). Joint damping
subtracts the [coefficient](docs/architecture.md#damping-coefficients)
times relative angular velocity from each commanded torque. Limits and
both objectives use commanded torque. Replay tracks dissipated energy
in the energy balance. There are no muscle dynamics.

Each case starts from rest in a straight hang with zero torque. A top requires
the shoulder above the bar for 0.10 s. Each later top requires an intervening
moving bottom. At one instant the shoulder must be within 2 cm of full hang
and elbow flexion at most 5°. No pause is required. Each hold must
finish within 3 s of the previous completion or the initial time. The terminal
state is free.

For each joint, multiply torque by distal minus proximal angular velocity.
Integrate the positive part of **each** power before adding across joints.
Torque burden is the sum of the integrals of squared torques, in (N m)² s. Both
include descents and holds and end at measured completion. The NLP uses
degree-four Radau collocation, linear torque interpolation and a smooth work
surrogate. DOP853 forward replay on 2, 1 and 0.5 ms grids uses the actual
positive part and exact piecewise-linear torque integral. A verified motion
gives an upper bound for the minimized cost. No global optimum is certified.

## Source guide and checks

| Directory | Responsibility |
|---|---|
| `pullup/model` | Geometry, dynamics, tasks, simulation and metrics |
| `pullup/ocp` | Mesh, initialization, Radau graph, bounds and objectives |
| `pullup/solver` | IPOPT, sparse derivatives, diagnostics and flow projection |
| `pullup/experiments` | Search profiles, dependencies, seeds and selection |
| `pullup/verification` | Replay, extrema and measured events |
| `pullup/analysis`, `pullup/storage`, `pullup/cli.py` | I/O, reports and CLI |
| `references` | Six published controls and their manifest |
| `benchmarks/results/research` | Frozen v2 and v3 studies |
| `benchmarks/research` | Independent replay, evidence and reports |
| `tests` | CLI, numerical and research regression tests |

```sh
python -m pytest -q
basedpyright
ruff check pullup benchmarks tests
ruff format --check pullup benchmarks tests
```

See the [architecture](docs/architecture.md), [API and data
formats](docs/interfaces.md) and [benchmark code by research
question](benchmarks/README.md#code-by-research-question).
