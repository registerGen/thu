# Architecture

A run answers two independent questions. Which piecewise-linear joint torques
does the optimizer propose? What motion do those torques produce when applied
from a straight hang? The boundary between them is a timestamped torque CSV.
The verifier integrates that law from the physical initial state. It never
needs the collocation states or IPOPT multipliers.

The physical model is a planar open serial chain pinned at the bar.
Forearm, upper arm, trunk and leg are the four rods. Their fixed connections
are built into the coordinates. No loop-closure constraint is needed.

## Execution paths

```text
run / profile / smoke
  CLI → experiment configuration → job graph → route → stage
                                                       │
            phase guess → Radau problem → IPOPT → flow projection
                                                       │
                                                torque curve
                                                       ↓
                         selected stage ← ranking ← replay audit
                                │
                                ↓
replay → input controls ──→ controls.csv → verify → measure → report
                        (winner or supplied law)

compare → two measured runs → check digests → grid and pose comparison
```

[The CLI](../pullup/cli.py) sets native thread counts before loading the
numerical libraries. Solves and replays record the resolved configuration,
source hashes and software versions. A cold solve needs only the Python
package and its dependencies. Reference replay reads the
published controls. Comparison uses existing measured outputs and writes
`comparison.json` and `report.md`. The [benchmarks](../benchmarks/README.md)
also check stored launches and failed attempts.

## Module boundaries

| Owner | Inputs | Outputs |
|---|---|---|
| [Model](../pullup/model) | Body, state, torques | Dynamics, motion, work |
| [OCP](../pullup/ocp) | Bounds, protocol, mesh, guess | Radau problem |
| [Solver](../pullup/solver) | Graph, options, guess | Raw and fitted knots |
| [Experiments](../pullup/experiments) | Profile, cases | Winning stage paths |
| [Verification](../pullup/verification) | Torques, task | Audit, trajectory |
| [Analysis](../pullup/analysis) | Motion or runs | Scores, comparisons |
| [Storage](../pullup/storage) | Records, arrays, curves | Files and digests |

The model owns signs, SI units, constants, geometry and event definitions.
Both the symbolic dynamics and forward integrator use the same physical
coefficients. The numerical implementations are separate so a defect in
transcription can be detected by simulation. Verification depends on the
model and shared records. It has no dependency on the optimizer or experiment
scheduler.

[Shared records](../pullup/records.py) describe the arrays and measured output.
For N repetitions and K torque knots, the key data are

| Field | Shape | Meaning |
|---|---|---|
| `PhaseGuess.durations` | 3N−1 | Ordered phase lengths in seconds |
| `PhaseGuess.t` | K | Elapsed time at knots in seconds |
| `PhaseGuess.x` | K × 8 | Four absolute angles then four rates |
| `PhaseGuess.tau_act` | K × 3 | Elbow, shoulder and hip torques in N m |

The solver normalizes controls by their caps internally. Arrays passed between
layers use physical units. The columns of the measured trajectory have the
same ordering as the knots, but its times follow the replay grid and end at
measured completion. `Trajectory.cumulative_work` separates positive and
signed negative work for each joint.

## Joint damping and model identity

[The protocol](../pullup/model/protocol.py) defines `DAMPING` once in
`BODY`. The solver, verifier, research workflow and animation share this
body. The coefficients enter the graph and replay cache keys, the task
fingerprint and the resolved configuration in `config.json`.

### Damping coefficients

The bilateral estimates below use N·m·s/rad and lack pull-up calibration.
For the shoulder and hip we use the gait assumptions of
[Minetti et al.][limbs]. Assigning 7% of work to the upper limbs and 73%
to stance leaves 20% for unloaded leg swing.

| Joint | Coefficient | Basis |
|---|---:|---|
| Elbow | 0.146 | Twice the [measured 0.073 per arm][elbow] |
| Shoulder | 0.84 | 7% upper-limb share of 11.94 |
| Hip | 4.8 | Twice the 20% unloaded-leg share of 11.94 for both legs |

[elbow]: https://doi.org/10.1152/jn.2000.83.1.1
[limbs]: https://pmc.ncbi.nlm.nih.gov/articles/PMC7423663/

### Torque and energy balance

At each joint, $v_i$ is distal minus proximal angular velocity. Both
CasADi and NumPy apply $u_i-b_i v_i$. The jerk calculation differentiates
this net torque on each side of a control knot. CSVs, initial conditions,
torque and slew limits and both costs use commanded torque $u_i$.

Replay integrates each loss $E_{d,i}=\int_0^T b_i v_i^2\,dt$ through
measured completion $T$ without adding states to the optimization. At
each completion, positive work plus signed negative work must equal the
change in mechanical energy plus total dissipation within 0.0001 J.

## Scheduling and search

[The planner](../pullup/experiments/runner.py) turns an immutable
`ExperimentConfig` and requested studies and objectives into a directed
acyclic graph. A job executes one route. A route selects parents for a
sequence of stages. Each stage represents one solver attempt or an explicit
reconstruction from a verified control. This is the default dependency
structure when all six results are requested.

```text
single_work → single_work_derived ─┐
single_direct ─────────────────────┼→ double_work_best
single_original ───────────────────┘
       └→ double_work_original

double_torque → ten_prepare → ten_seed_torque
                               ├→ ten_work (spacing, smoothing)
                               ├→ ten_matched_torque → torque branches
                               └→ ten_seed_work → ten_matched_work
                                                      └→ torque branches
```

The [default profile](../configs/default.json) sets the iteration budgets and
mesh spacings below. The [routes](../pullup/experiments/routes.py) choose
which screened motion initializes each pass. Iteration counts are upper
limits. Spacings refer to motion phases. Holds use 20 ms intervals on the
50 ms mesh and 10 ms intervals on the 25 ms mesh.

### Single repetition — multiple starting motions

**Positive work.** An analytic guess with seed 2 initializes a feasibility
pass of up to 650 iterations. Its projected motion initializes a 500-iteration
work minimization. Both passes use the 50 ms mesh.

**Torque burden.** Three starts explore different motion patterns.

| Start | Initial motion |
|---|---|
| `original` | Early hip swing with a reversal required during preparation |
| `direct` | Direct ascent without an initial hip swing |
| `work_derived` | Projected single-repetition work solution |

Each start gets up to 500 iterations per pass. Preparation and the first
unrestricted solve use 50 ms spacing. Two more unrestricted solves use 25 ms
spacing, with smaller numerical safety margins on the last pass. Each route
uses its lowest-burden screened motion to initialize the next pass.

The smoke profile runs only the first two passes of `original`, capped at
80 iterations each. It checks the solve and replay pipeline. Assess solution
quality with the default profile.

### Double repetition — constructing a continuous turnaround

Both routes optimize five connected phases. The first ascent and hold lead
into a descent, a second ascent and a final hold. The moving bottom allows
nonzero velocity, so momentum can carry through the turnaround.

At the same instant, the shoulder must rise no more than 20 mm above
full hang and elbow flexion must be at most 5°. The NLP uses a 0.3 mm
shoulder guard and a 0.1° elbow guard at the descent endpoint. Replay
finds the earliest simultaneous contact of the two physical margins
on continuous Hermite interpolants. The optional entry-based hip
restriction uses the same margins on linear Radau subedges. The lowest
shoulder reference remains a separate quantity.

**Positive work.** The [seed builder](../pullup/experiments/seeds.py) uses
a measured single-repetition torque solution for both ascents and reverses
the ascent for the descent. It adjusts the return timing to fit the deadline
and joins the phases smoothly in pose, velocity and torque. The planner
tries the `original` torque winner and the best available single torque
winner, skipping the second route when their control hashes match.

**Torque burden.** An independent analytic guess starts with zero torques
and a controlled descent. Its five phases initially last 2.30, 0.10, 1.68,
1.11 and 0.10 s. The optimizer can change ascent and descent durations.

Both routes start with a 650-iteration feasibility budget at 50 ms. If that
fails, the work route can retry feasibility at 25 ms. Optimization passes
have 500 iterations each. Work uses 50 then 25 ms, while torque uses 50,
25 and 25 ms. Each pass starts from the lowest screened cost for its
objective among the verified stages so far. Consecutive passes can reuse
the same parent. The double torque winner seeds the ten-repetition search.

Double-repetition passes and the ten-repetition seed passes initially use
up to 80% of their budget. If optimized durations make intervals too wide,
the route increases the affected interval counts and spends the remaining
budget on a retry with explicit width bounds.

### Ten repetitions — continuation from a shorter motion

The double torque winner supplies the first two repetitions. The seed
builder repeats its final descent, ascent and hold eight more times, smoothing
the joins. A feasibility pass and a torque pass at 50 ms then let the full
29-phase motion evolve freely. Repetition is only a way to initialize the
search. There is no periodicity constraint or state reset.

**Positive work.** The work route starts directly from the projected
ten-repetition torque seed. It uses a 50 ms mesh, 4 W smoothing and a
400-iteration limit. Replay scores the actual positive part of joint power.

**Torque burden.** A separate work pass from the torque seed provides a
second starting motion. For each of these two seeds, a matched stage replays
the saved torque law to reconstruct the states at its knots. Each seed then
feeds two branches, giving four searches that can run independently.

- The free branch starts each pass from the eligible motion with the lowest
  measured torque burden.
- The restricted branch targets at most 2° of hip excursion over 0.30 s
  starting at the measured shoulder minimum. It prefers the lowest-burden
  eligible parent meeting that target across all repetitions and replay
  grids. If none meets it, the branch uses the parent with the smallest
  measured peak excursion among those with complete windows.

Each branch runs up to 320 and 500 iterations at 50 ms, then 320 at 25 ms.
The hip target guides the search. A candidate that misses it can still win
the free task if it passes nominal verification. Use the measured
`intervention_ok` flag to judge compliance with the hip target.

### Scheduling and winner selection

The double torque route can begin alongside independent single starts.
With multiple workers, ready jobs run in spawned processes, one solve at a
time per worker. Large arrays stay on disk. Workers exchange stage paths and
compact diagnostics. A missing parent blocks its dependent route, except
that `double_work_best` can use another eligible single torque start.

For each study, the scheduler pools eligible candidates from the requested
routes. It ranks that pool separately for each requested objective by
measured cost, breaking ties by stage name. A subset run adds the parents it
needs but can omit other candidates, so its winner may differ from a full
run. Inspect `stages/plan.json` for the graph and
`stages/<study>_selection.json` for the eligible pool and winners.

The CLI solves each objective separately. It has no work-budget constraint
or duration-matched sweep. Any further comparison must first check that
its endpoints use the same physical task.

## Anatomy of a stage

1. [Seeds](../pullup/experiments/seeds.py) provide analytic guesses or
   convert a parent to the new phase layout. The stage checks the parent
   digest before loading its projected arrays or controls. The first single
   work pass can generate a guess directly from its configured seed.
2. [Mesh selection](../pullup/ocp/mesh.py) resolves interval counts, guard
   margins and hold spacing. [Transcription](../pullup/ocp/transcription.py)
   creates free durations, torque knots, stage states, Radau defects, path
   inequalities and one objective. For example, the smoke mesh has 58 rise
   intervals and five hold intervals. Its 2,209 variables are one duration,
   64 × 3 controls and 63 × 4 × 8 stage values.
3. [The IPOPT adapter](../pullup/solver/ipopt.py) initializes the graph and
   returns a `Solution` with timings, iteration status, residuals, durations
   and unprojected knots. Raw solver values are retained in `primal.npz`.
4. [Projection](../pullup/solver/projection.py) propagates each interval with
   DOP853. A sparse minimum-norm update reduces discrepancies between the
   propagated endpoint and the next knot. The fitted values are written to
   `projected.npz`. The applied law extends to the horizon with a release
   limited by the allowed torque slew.
5. [Stage evaluation](../pullup/experiments/stages.py) checks actual mesh
   widths and planned clocks, screens possible warm starts and evaluates
   physical eligibility. Adaptive routes can spend their remaining iteration
   budget on a guarded remesh after an actual width failure.
6. [Verification](../pullup/verification/replay.py) integrates each grid,
   detects ordered top holds and intervening bottoms, and checks continuous
   extrema and agreement across grids. Torque and slew cover the saved law.
   Scores and motion constraints cover the measured prefix. The finest
   verified grid supplies the ranking costs.

### Cache and warm-start boundaries

A graph cache belongs to one worker. Its key includes the formulation and
solver options. Changing the mesh, guards, body, task or options can change
the graph. Tracking targets and arbitrary path callbacks can embed values
in symbolic expressions, so these graphs are rebuilt. A warm start supplies
new primal values even when the graph is reused. The cache retains up to
three ordinary small graphs or one large graph.

For applicable limited-memory hip solves, the
[Jacobian builder](../pullup/solver/jacobian.py) separates local and wide
constraint rows before sparse forward differentiation and restores the
original row order. Reuse requires matching the digest of the serialized
constraint function. Matching dimensions alone would allow stale derivatives
when a measured hip window changes.

## Reading a failed or successful run

For a completed solve, start at `summary.json`. Follow each selected stage
path to `stage.json` and the recorded parent. A replay instead points to the
input CSV. If a run stops before selection, inspect `failure.json`, the
route records and any `launch.json` without a completed stage record.
Use a fresh path for each run to preserve the audit trail.

| Signal | Question it answers |
|---|---|
| `status`, `converged` | How did IPOPT stop, if it ran? |
| `screen_ok` | May this attempt initialize a particular later solve? |
| `mesh_ok`, `planned_ok` | Do actual widths and scheduled times comply? |
| `physical` | Did the replay performed at this stage pass? |
| `eligible` | Can the stage enter the nominal ranking? |

A preparation can pass a two-grid screen and still be excluded. A limited
iterate can yield a physically verified upper bound. Selection requires
eligibility, three nominal grids, finite scores and compliant mesh and
schedule. The CLI rechecks the winning CSV digest and runs a fresh independent
measurement. The final `measurement.json` links the controls and pose by
SHA-256. [Comparison](../pullup/analysis/compare.py) checks those digests and
uses the common measured time interval for angle differences.

The [reference manifest](../references/references.json) links the six
damped control CSVs to their measured scores, event times and selected
stage records. Replay regenerates measured poses. Only a solver run
produces the projected knots used by `Stage.guess()`. The planned and
measured end times can differ.

## Matched objective searches

The [matched profile](../configs/matched.json) uses a separate set of
independent jobs. Reconstruct the published controls at their planned
knots once in the parent process. Save these arrays under `starts/` and
check their digests before each solve. The two initializations share the
larger interval count in each phase. This lets both objectives use the
same discretization even for motions with different durations.

For each repetition count, the scheduler runs both objectives from both
published starts. After these 12 baseline solves, it restarts each pair
from the published work selection for two independent checks. One doubles
the iteration budget. The other doubles the interval counts and halves the
width limit from 50 to 25 ms while keeping the original budget and guards.
The work surrogate uses 4 W smoothing. Only ten-repetition solves use a
limited-memory Hessian.

| Reps | Base iterations | Longer run | Base intervals | Finer mesh |
|---|---:|---:|---:|---:|
| 1 | 500 | 1,000 | 63 | 126 |
| 2 | 500 | 1,000 | 123 | 246 |
| 10 | 400 | 800 | 581 | 1,162 |

The solver records objective and residual histories before projection.
The [matched analysis](../benchmarks/README.md#matched-study) checks
paired inputs and measures the torque solution minus the work solution
on each replay grid. Missing outcomes leave a gap in the pair. Each
verified, eligible control can still enter the pooled ranking.

## Research from saved controls

The [research workflow](../benchmarks/README.md#research-workflow)
separates three steps. Freeze records the task, stage provenance and
content-addressed controls and any recorded iteration histories. It can
include an existing snapshot. Analysis replays each eligible law once
per repetition count on three grids. It compares matched trials by
recorded inputs and separately ranks both scores across all laws. A complete
pool also produces a reference manifest and the six selected CSVs.
Rendering reads the indexed measurements and histories. It has no reason
to integrate trajectories again.

The model and verification layers supply the physical equations, event
times and shared onset measurements. Research code derives segment
balances, phase totals, rankings and sensitivity from those outputs.
The workflow does not import the optimizer or call the solve commands.
The [research goals](research-goals.md) define the scope of its claims.
Each [question package](../benchmarks/README.md#code-by-research-question)
keeps its calculations and presentation together. Shared evidence tables
connect the analysis to both Markdown and LaTeX rendering.

## Making changes

- For a search experiment, start with a JSON profile. Add new fields in
  [config.py](../pullup/experiments/config.py) and corresponding configuration
  tests if existing options are insufficient. Keep physical limits in the
  model and numerical margins in the OCP.
- For a new initialization, change the seed and route modules. Exercise the
  planner in serial and concurrent modes and check which parents are eligible.
- For graph or solver changes, run the derivative and short-trace comparisons
  before long optimizations. For metric changes, check the joint-wise energy
  balance, phase totals and independent replay of frozen controls.

See the [API examples](interfaces.md), [benchmarks](../benchmarks/README.md)
and [run commands](../README.md).
