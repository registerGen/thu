# Research from saved controls

The [research goals](../docs/research-goals.md) define the eight questions
the report addresses. Run `python -m benchmarks` from a checkout or an
unpacked [source archive](../docs/interfaces.md#distribution) after
[installing the project](../README.md#install-and-try-it) with `plots`.
The benchmark commands use the physical model and independent verifier.
Only the separate `pullup run` examples launch an optimization.

| Goal | Input |
|---|---|
| Check the [course report](#chinese-course-report) | v3, 58 controls |
| Rebuild the [published pool](#original-frozen-pool) | v2, 34 controls |
| [Replay six selections](#verify-the-published-controls) | Wheel or source |

Both snapshots include the controls and provenance needed for replay.
No previous `runs/` directory is required. Choose fresh output paths.

## Code by research question

Each question has a package under [research/](research/). Start with the
calculation modules below. The same package holds its findings and Markdown
in `report.py`, its figures in `plots.py` and its course manuscript data in
`manuscript.py` where applicable.

| Question | Package | Calculations |
|---|---|---|
| Coverage | [coverage](research/coverage/) | Candidate aliases and exclusions |
| Strategy | [strategy](research/strategy/) | Timing, swing speed and tilt |
| Mechanics | [mechanics](research/mechanics/) | Joint power and energy flows |
| Objectives | [objectives](research/objectives/) | Ranking and paired trials |
| Repetition | [repetition](research/repetition/) | Events and ascent changes |
| Sensitivity | [sensitivity](research/sensitivity/) | Probes and margins |
| Credibility | [credibility](research/credibility/) | Replay agreement |
| Optimization | [optimization](research/optimization/) | Search diagnostics |

[Analysis](research/analysis.py) reads a frozen archive, runs independent
[replays](research/replay.py) and measures each grid. It uses the finest
grid for detailed tables, then compares verified laws. The goal packages
share [row definitions and comparison helpers](research/records.py).
Add new evidence tables to `TABLES` in [evidence.py](research/evidence.py)
so both renderers check their digests.

The [Markdown report](research/report.py) and the
[course manuscript](research/latex.py) read the same checked evidence.
Keep cross-question layout and formatting in the shared presentation
modules. The [figure renderer](research/figures.py) draws the three time
histories together so they use the same cases and event markers.
[PGFPlots helpers](research/pgfplots.py) embed coordinates and poses in
the manuscript.

## Research workflow

### Chinese course report

The [manuscript](../report.tex) includes all data for its TikZ and
PGFPlots figures. Compile it with XeLaTeX and the fonts from TeX Live.
The student, ID and course fields at the top are optional.

The [version 3 archive](results/research/v3/manifest.json) combines the
unchanged version 2 records with 24 matched searches and their iteration
traces. It contains 58 eligible distinct laws. From a checkout with the
plotting dependencies installed, replay the archive and check the
embedded measurements without invoking the optimizer.

```sh
python -m benchmarks research analyze --source benchmarks/results/research/v3 \
  --out runs/course --jobs 4
python -m benchmarks research latex --source runs/course --check
python -m benchmarks research report \
  --source runs/course --out runs/course-report
python -m benchmarks research latex --source runs/course \
  --template report.tex --out runs/course-draft.tex
latexmk -xelatex -outdir=runs/tex-build report.tex
```

The LaTeX command is specific to this manuscript. It checks the analysis
index, frozen inputs and matched comparisons. Only the region between
the generated study data markers in the preamble changes. Review the
diff against the manuscript before replacing it. Figures retain event
times, control knots and extrema within plotting bins. Tables use
unthinned measurements. The check covers generated data only. Review
the surrounding prose whenever the evidence changes.

The double baseline uses the finest replay for the posture strips,
shoulder height, whole-body centre of mass and hip flexion. The strips
combine event-aligned poses with two common clock readings. Hip flexion
is trunk angle minus leg angle, so its derivative has the opposite sign
to the relative velocity used for power. The ten-repetition example
checks the sixth entry's centre of mass against the ascent energy change.
The joint table checks its column sums against the whole-task comparison.
Only the braking plot restricts those absorption differences to descents.

Use `latex --check` with a fresh analysis of the archived v3 manifest.
For a new optimization, compare trials by repetition count, source,
objective and experimental setting, then check costs and event times.
The default `python -m pullup replay` reads the six packaged v2 selections.

### Evidence behind the course comparisons

The 72 stage records include 8 preparation stages and 5 rejected for mesh
width before physical replay. Combine 57 candidate and 2 reconstructed
records, then deduplicate by repetition count and control SHA-256. The
resulting 18, 17 and 23 controls pass all three grids. Solver termination
is a separate field. The 12 objective pairs and the six pool selections
answer different questions.

The following tables are available as JSON and CSV in the analysis
directory and in the rendered report's `evidence/` directory.

- `trial_changes` compares every planned solve with its source control,
  including missing or unverifiable arms. Changes are result minus source.
  The primary metric names the units of the discrete and replayed costs.
  Both are in physical units. The smoothing surplus uses the same replayed
  power and measured time window. The projected controls and maximum
  correction survive in v3. Raw pre-projection knots are unavailable.
- `margins` records extrema on the measured prefix of each selection and
  each completion deadline relative to launch or the preceding hold end.
  Holds include both endpoints. A bottom belongs to the preceding descent.
  A small positive margin alone cannot establish an active constraint.
- `mesh_exclusions` replays distinct width exclusions outside the pool.
  `expanded_rankings` adds only the independently verified exclusions for
  a sensitivity check using the same disjoint-range rule. The supplement
  never changes `scores`, `comparisons` or published references.

### Original frozen pool

Use a new output directory for each step. To reproduce the study from
the [frozen snapshot](results/research/v2/manifest.json), run

```sh
python -m benchmarks research analyze --source benchmarks/results/research/v2 \
  --out runs/research --jobs 4
python -m benchmarks research report --source runs/research --out runs/report
```

Open `runs/report/report.md`. The plots link to their SVG versions.
The report includes checked JSON and CSV evidence. Keep `runs/research`
for full histories. Rendering verifies the analysis index and all file
digests before reading measurements. It does no integration.

### Matched study

To repeat the 24 solves, run the
[matched profile](../docs/architecture.md#matched-objective-searches)
and freeze its outputs with the original archive. Each command writes to
a new directory.

```sh
python -m pullup run --profile matched --jobs 4 --out runs/matched-study
python -m benchmarks research freeze --source runs/matched-study \
  --include-snapshot benchmarks/results/research/v2 --out runs/matched-snapshot
python -m benchmarks research analyze --source runs/matched-snapshot \
  --out runs/matched-analysis --jobs 4
python -m benchmarks research report --source runs/matched-analysis \
  --out runs/matched-report
```

The matched profile requires both objectives. Use `--study single`,
`--study double` or `--study ten` to limit it to eight solves. Each
baseline pair starts from the same reconstructed control, phase durations
and state history. The budget and mesh checks independently restart from
the published work selection. A failed arm leaves a gap. Verified arms
remain eligible in the separate pool ranking.

- `trials` includes the planned cells, ancestry, termination status,
  projection and exclusion reasons. `iterations` reports the raw IPOPT
  objective and residuals, starting at iteration zero. The work objective
  uses smoothed power divided by 100. Squared torque is divided by 10,000.
  See `grids` for physical scores with the measured completion time.
- `matched_pairs` identifies both arms of each planned comparison, even
  when their output digests coincide. `decomposition` gives the changes in
  positive work and integrated squared torque, with the minimum and maximum
  of the differences on corresponding grids. `stability` checks whether
  the direction recurs across starts and refinements.
- `joint_changes` and `ascent_changes` compare corresponding phases of
  both motions. `event_states` uses distal minus proximal angles and rates
  in degrees and degrees per second. `ascents` gives signed contributions
  relative to ascent one of the same motion. Entry terms are negative
  when the new entry has more energy.
- The combined snapshot and exported references live under `runs/`.
  The version 2 snapshot and the packaged references remain unchanged.
  To render reports with the extra tables, analyze a snapshot again.

### What the snapshot contains

Version 2 captures a four-worker default search.
All 38 recorded package source hashes match Git commit
`44d6993`. The manifest preserves the resolved profile, tasks, package and
source identities, stage outcomes and parentage. The control files are
named by SHA-256. Every law uses the same
[damping coefficients](../docs/architecture.md#damping-coefficients).
After each hold except the last, the shoulder must pass
within 20 mm of full hang with elbow flexion at most 5° at the same instant.
The body can move through that position. Trunk and leg tilts are measured.

Of 48 stage records, eight are preparation only and five failed the mesh
width screen before physical verification. The 35 eligible records include
two reconstructions and one duplicate law.
Eligibility follows the recorded stage flags, including mesh and planned
timing checks. The stage named `double_torque/prepare` was eligible and
provided the lowest observed squared torque for two repetitions.

| Reps | Verified laws | Lowest W⁺ (J) | Lowest I₂ ((N m)² s) |
|---|---:|---:|---:|
| 1 | 10 | 358.72 | 8,252.52 |
| 2 | 9 | 669.07 | 26,479.35 |
| 10 | 15 | 2,800.51 | 132,409.41 |

Each minimum is the lowest observed score over the verified pool for
that repetition count, regardless of the search objective. The two
columns select different controls in every row. All six selected solves
reached their iteration limits. The different search histories preclude
attributing the differences solely to the objective.

### Inspect the evidence

- `attempts` retains successful, preparatory, failed, excluded and
  interrupted stages. `scores` counts a control once per repetition count.
  Case IDs combine that count and the control digest. Leg swing speed
  is the magnitude of leg angular velocity relative to the trunk. Its
  peak includes interior extrema of the derivative of the cubic Hermite
  hip angle. RMS weights squared speed by elapsed time through completion.
  Absolute tilt describes posture separately.
- `grids` gives both costs, finish times and energy checks on each replay.
  The finest grid must reproduce each saved alias's costs and event times.
  `replays/<case>/audit.json` contains every event and margin.
- `bottoms` reports segment angles and relative swing speed at each bottom.
  `phases` gives signed work, passive losses, joint reaction work, segment
  energy and balance errors. Positive reaction work enters the distal
  segment. `replays/<case>/energy.npz` contains the power histories.
- `comparisons` ranks both costs on the finest grid with digest order for
  exact ties. It records effect sizes, ranges and reversed rankings.
  `refinements` links distinct verified parents and children.
- `endpoints` joins each eligible stage to its verified law, with both
  costs expressed relative to the observed minima. IPOPT's final
  `inf_pr` and `inf_du` describe the discretized solve before projection.
  A reconstruction supplies no new residuals. The v2 archive has no
  iteration histories or complete first-order optimality checks.
- `optimization_pairs` compares distinct verified laws within a run.
  Match repetition count, objective, origin, seed and continuation,
  polish and reversal flags. Vary one of iteration budget, mesh schedule
  (spacing and phase counts) or initial guess (digests of times, states,
  controls and durations). Skip missing inputs. Order by increasing
  budget, then interval count, decreasing spacing and stage name.
  Repeated pairs count once per objective and factor. Guard margins can
  change with the mesh. Other unrecorded settings can differ.
- `omissions` removes each distinct winner in turn and selects both
  minima again. This measures sensitivity to pool membership. Shared
  ancestors preclude treating the comparisons as independent trials.
- `sensitivity` tests first holds under a raised target, smaller torques
  and increased leg inertia. Reduced torque caps apply over the full
  command. `findings` links observations and claim limits to the tables.

If all three pools have verified laws, analysis exports a complete
`references/` tree inside its output. Compare it to the packaged files
with `diff -qr references runs/research/references` on the recorded stack.
Partial studies identify missing cases and omit this export.

### Optimization quality in version 2

Only torque searches supplied matched pairs. Nine compare starts, two
compare mesh schedules and one compares budgets. For ten repetitions,
320 to 500 iterations reduced the reported dual residual from 91.9 to
0.0105. Replayed squared torque fell by 0.071% while peak swing speed
rose by 15.45°/s. Both laws missed the additional hip target. They
passed the nominal task. The two mesh comparisons disagree in direction
for squared torque. These endpoints leave the optimization error open.

The torque selection retained higher peak and RMS swing speeds in five
of six repeat selections. Removing the one-repetition work winner
reversed the peak comparison and reduced the RMS difference to 0.05°/s.
That result depends on the available alternatives.

### Freeze another study

Use `pullup run` separately to obtain saved stages. For example,

```sh
python -m pullup run --profile default --out runs/search
python -m benchmarks research freeze --source runs/search --out runs/snapshot
```

Repeat `--source` for multiple runs with distinct directory names and
the same physical task. Each run needs `config.json`, `environment.json`
and a `stages/` tree. Freeze validates the tasks and control identities,
keeps launch records for interrupted stages and refuses to overwrite a
snapshot. Analyze and render as above using the new paths.

## Verify the published controls

To check the six published laws directly, use the installed package.
Use new or empty output directories.

```sh
python -m pullup replay --out runs/published --data-only
python -m pullup replay --source runs/published --out runs/recreated --data-only
python -m pullup compare --baseline runs/published \
  --candidate runs/recreated --gate strict --out runs/acceptance
```

For a subset, give the same `--study` and `--objective` filters to all
three commands. Both runs must match the physical protocol.

### How to interpret the checks

1. **Physical verification** integrates from rest using only the torque CSV
   and the model. DOP853 stops at control knots and limits steps to 2, 1 and
   0.5 ms in separate runs. Every grid must meet the motion, actuator and
   ordered-event requirements. Between grids, event endpoints must agree
   within 2 ms and each cost within 0.5%.
2. **Strict comparison** checks two verified runs. On matching grids both
   costs must agree within 0.1% and event endpoints within 2 ms. Every rod
   angle must agree within 0.5° over common measured time. The check includes
   interior extrema of the difference between Hermite interpolants. Both
   relative agreement tests use the smaller cost and an absolute tolerance
   floor of 10⁻⁶ in the corresponding units.
3. **Quality comparison** accepts a different verified trajectory when its
   minimized cost on the finest grid is at most 1.005 times the baseline.
   For work cases this tests positive work. For torque cases it tests
   integrated squared torque. The secondary cost can change.

The CLI checks the saved control and pose digests before comparing.
`comparison.json` contains both verdicts, cost differences, event shifts and
per-rod angle errors. The selected gate determines the exit code. The
`exact_controls` field separately reports byte identity. None of these tests
establishes IPOPT convergence. Check each solver status separately.
