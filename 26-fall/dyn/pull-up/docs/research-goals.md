# Research goals for finite pull-ups

We use optimal control to discover and compare ways a four-link body can
perform pull-ups. The main result should be a mechanical account of the
motions and the tradeoffs between effort measures. A small improvement in
the last digits of a score has little value for this simplified task.

The [research workflow](../benchmarks/README.md#research-workflow) builds
the [course report](../report.pdf) from frozen controls for one damped
body and task. The
[code guide](../benchmarks/README.md#code-by-research-question)
maps the questions below to their calculations and evidence.

## What is the experiment?

Start at rest in a straight hang with zero commanded torque. The shoulder
must stay above the bar for 0.10 s. Each hold must finish within 3 s of
launch or the previous hold completion. Between consecutive holds there
must be an instant when the shoulder is at most 20 mm above full hang
and elbow flexion is at most 5°.

A bottom permits nonzero speed. No dwell is required. A single repetition
has no intermediate bottom. The last hold ends the measurement with a free
terminal state. The three control inputs are aggregate elbow, shoulder and
hip torques. All trials use the same
[damping coefficients](architecture.md#damping-coefficients).

## Questions the report should answer

1. **Coverage.** Which controls replay successfully for one, two and ten
   consecutive repetitions? What failed, remains unfinished or was
   reconstructed? Which comparisons lack evidence?
2. **Strategy.** How do hip and elbow timing and leg swing vary? Define
   swing speed as |ω_legs − ω_trunk|. Compare the peak and time-weighted
   RMS over the motion and the speed at each bottom. Absolute tilt
   describes posture. Testing whether swing helps would require matched
   feasible motions with and without a limit on relative angular speed.
3. **Mechanical interpretation.** How do the elbow, shoulder and hip
   coordinate to lift, lower and redirect the body? Which joints supply
   or absorb work in each phase? How do joint reactions transfer energy
   between segments? How does this coordination account for differences
   in positive work and squared torque across the selected motions?
4. **Objectives.** Which motions use the least observed positive work or
   integrated squared torque? What does selecting one cost over the other
   change in work, torque, timing, swing speed and terminal energy? Do
   rankings disagree elsewhere in the pool?
5. **Repetition.** How does the first ascent from rest differ from later
   ascents? Examine individual descents and the free ending before
   interpreting a per-repetition average. Periodicity would also require
   state closure at equivalent events and compatible repeated controls.
6. **Sensitivity.** Which named changes break a first hold or violate a
   torque limit under the same command? Distinguish this limited test
   from the ability to adapt the motion.
7. **Numerical credibility.** How large are differences relative to replay
   variation? Do event times, costs and energy balances agree as the
   integration step decreases?
8. **Optimization quality.** What evidence of first-order stationarity do
   we have for the selected motions? How do solver residuals, both costs
   and leg swing change with iteration budget, starting guess and mesh
   refinement? Which conclusions depend on a single successful search?

## Mechanical interpretation

Use the following comparisons to explain the observed strategies.

- **Torque and motion.** Compare commanded torque with relative angular
  velocity and signed power at each joint. Identify when a joint exerts
  substantial torque with little relative motion. Trace how moments and
  reaction forces change the energy of adjacent segments through each
  reversal.
- **Cost tradeoff.** Locate the joints and phases responsible for the
  difference in squared torque. Account for the difference in positive
  work through energy absorbed by the actuators, damping losses and
  the difference in terminal mechanical energy.
- **Moving bottoms.** The bottom rule constrains the shoulder and elbow
  while allowing different whole-body postures and speeds. At each
  bottom, compare centre-of-mass height, potential energy and kinetic
  energy with the initial hang. Relate these starting conditions to the
  work and energy change of the next ascent. Check whether the ascents
  also end at different heights or speeds.

An energy balance can explain where the work went. To establish that a
particular strategy saves work, compare feasible motions under matched
conditions with and without that strategy.

## Accounting conventions

In the bar-fixed inertial frame, joint power is the commanded moment times
distal minus proximal angular velocity. Integrate the positive and negative
parts separately at each joint through measured completion. Sum over
joints to obtain W⁺ and signed W⁻ in joules. Squared torque I₂ integrates
the sum of squared commanded moments in (N m)² s. It is independent of
instantaneous joint speed. Neither cost estimates metabolic expenditure.

For each segment, add translational and rotational kinetic energy and
gravitational potential energy. Recover the reaction on the distal chain
by summing mass times centre-of-mass acceleration minus gravitational
force over that chain. The scalar product of reaction and joint velocity
enters the distal segment and leaves the proximal segment. Its units are
watts. The fixed bar transfers zero power.

A moment τ supplies −τω on the proximal side and +τω on the distal side,
using the respective absolute angular rates. Account separately for
actuation and passive damping. Check the integral of all incoming powers
against each segment's energy change and check the whole-body identity

    W⁺ + W⁻ = ΔK + ΔU + dissipated energy.

Reaction work cancels internally. A large transfer alone establishes no
saving in actuator work. The [segment energy calculation][energy] uses the
model's shoulder offset, leg centre of mass and inertia.

[energy]: ../benchmarks/research/mechanics/energy.py

## What counts as evidence?

Start with physically credible, replayable candidates. Rank both costs
across **all eligible distinct controls** for each repetition
count, irrespective of the objective used to find them. Include qualified
parents and reconstructions and identify their origins. Retain failed and
preparatory routes for context. A resumed copy adds provenance without
adding an independent observation.

Report effect sizes, ranges across the pool and spread across replay grids.
Check whether direction and scale persist across available routes. Explain
overlapping ranges, contradictory refinements and missing cases. There is
no universal percentage for an interesting effect. The physical replay
requirements still apply to every candidate. Spend additional search
effort where it could change the interpretation or fill a gap.

Use the solver's final primal and dual residuals to assess constraint
violation and stationarity for the objective and discretization it solved.
Check whether the selected law even came from a solve for that objective.
Compare endpoints with matched recorded inputs where available, and
repeat the selection after omitting each winner in turn. A small change
in cost can accompany a change in strategy. Neither a small residual nor
a stable score bounds the distance to a local minimum. We want enough
optimization evidence to judge the mechanical conclusions, without
requiring high precision or a universal stopping threshold.

Separate three levels of claim in the report.

- **Observation.** Name the control, task, measurement and comparison.
  A verified feasible score supplies an observed upper bound. Preserve
  the solver status separately, including iteration limits.
- **Mechanical explanation.** Show how timing, energy changes and signed
  powers account for the observation. Check residuals and competing
  explanations such as unequal finish times or terminal energies.
- **Hypothesis.** State which matched intervention, additional start or
  model change could test a proposed cause. Fixed-law failures leave open
  the effects of feedback and reoptimization.

Unequal searches cannot isolate the objective's causal effect. Selected
extremes establish neither a Pareto front nor local or global optimality.
The model cannot establish human technique, fatigue, comfort, grip safety
or muscle recruitment. Keep these limits visible beside the findings.
