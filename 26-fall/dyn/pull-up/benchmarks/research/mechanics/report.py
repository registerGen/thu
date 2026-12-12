"""Findings and Markdown for mechanics."""

from ..presentation import changes, examples, format_value, label, plot, table
from ..records import JOINTS, Row, Tables
from ..repetition.report import ascent_table
from .accounting import largest_loading


def energy_finding(key: str, reps: int, phases: list[Row]) -> Row:
    motion = [p for p in phases if p["case"] == key and p["phase"] != "whole_motion"]
    largest = max(motion, key=lambda p: abs(p["hip_reaction_J"]))
    transfer = largest["hip_reaction_J"]
    phase = largest["phase"].replace("_", " ")
    direction = "into" if transfer >= 0 else "out of"
    net = largest["hip_positive_J"] + largest["hip_negative_J"]
    return dict(
        topic="energy",
        reps=reps,
        cases=[key],
        evidence=["phases", "grids", "scores"],
        observation=(
            f"The largest transfer by hip reaction occurred during {phase} "
            f"({abs(transfer):.2f} J {direction} the legs)."
        ),
        explanation=(
            f"The hip force acts at a moving point. In this phase the hip actuator "
            f"did {net:+.2f} J of net work across the joint."
        ),
        limit="The signed transfer cancels across the two bodies. It is separate from the actuator's net work.",
    )


def mechanical_findings(tables: Tables) -> list[Row]:
    """Report quantities on each complete pair without assigning a causal effect."""
    results = []
    for pair in tables["decomposition"]:
        if pair["kind"] not in ("objective", "pool"):
            continue
        identifier = dict(pair=pair["pair"], reps=pair["reps"], cases=[pair["a_case"], pair["b_case"]])
        results.append(
            dict(
                topic="work balance",
                **identifier,
                evidence=["decomposition", "grids"],
                observation=f"Work changed by {pair['delta_positive_J']:+.2f} J, including "
                f"{pair['absorption_J']:+.2f} J from absorption and {pair['loss_J']:+.2f} J from damping.",
                limit="Terminal kinetic and potential energies can differ.",
            )
        )
        largest = largest_loading(pair, tables["joint_changes"])
        results.append(
            dict(
                topic="joint loading",
                **identifier,
                evidence=["phases", "joint_changes"],
                joint=largest["joint"],
                phase=largest["phase"],
                observation=f"The largest absolute change in squared torque occurred at the "
                f"{largest['joint']} during {largest['phase'].replace('_', ' ')} "
                f"({largest['delta_squared_Nm2s']:+.1f} N² m² s).",
                limit="Phase durations and angular speeds vary between motions.",
            )
        )
        if pair["reps"] > 1:
            results.append(
                dict(
                    topic="descent",
                    **identifier,
                    evidence=["decomposition", "joint_changes"],
                    observation=f"Elbow absorption across descents changed by {pair['elbow_descent_absorption_J']:+.2f} J.",
                    limit="Absorption alone cannot establish the cause of the work difference.",
                )
            )
    return results


def energy(names: dict[str, str], scores: dict[str, Row], findings: list[Row]) -> list[str]:
    largest = [f for f in findings if f["topic"] == "energy"]
    example = next((f for f in largest if f["reps"] == 2), largest[0])
    return [
        "## 3. Where does the work go?",
        "All entries are joules. Joint positive and negative work sum to the change in "
        "kinetic and potential energy plus passive losses. The fixed bar does zero work.",
        table(
            "Law|Positive|Negative|ΔK|ΔU|Loss",
            (
                [
                    name,
                    *[
                        f"{scores[k][field]:.2f}"
                        for field in (
                            "positive_J",
                            "negative_J",
                            "delta_K_J",
                            "delta_U_J",
                            "dissipated_J",
                        )
                    ],
                ]
                for k, name in names.items()
            ),
        ),
        plot("work", "Joint work divided by repetition count"),
        "A reaction delivers force times joint velocity (dot product) to the distal body "
        "and removes the same power from its neighbour. The hip moment acts at different "
        "angular rates on the trunk and legs. Its net power can therefore be nonzero.",
        f"For {names[example['cases'][0]]}, {example['observation'][0].lower() + example['observation'][1:]} "
        + example["explanation"],
        plot("energy", "Segment energy relative to launch"),
        plot("reaction", "Internal joint reaction power"),
        "The [phase ledger](evidence/phases.csv) separates reaction work, both sides of "
        "each moment, segment energy changes and balance errors.",
    ]


def braking(balances: list[Row]) -> list[str]:
    """Keep repetition counts separate when the direction of absorption changes."""
    groups: dict[int, list[Row]] = {}
    for row in balances:
        if row["kind"] == "objective" and row["reps"] > 1:
            groups.setdefault(row["reps"], []).append(row)
    result = []
    for reps, rows in sorted(groups.items()):
        effects = []
        for joint in JOINTS:
            key = joint + "_descent_absorption_J"
            lo = min(r["min_" + key] for r in rows)
            hi = max(r["max_" + key] for r in rows)
            effects.append(f"{lo:+.2f} to {hi:+.2f} J at the {joint}")
        count = f"{len(rows)} complete matched pairs" if len(rows) > 1 else "one complete matched pair"
        result.append(
            f"For {reps} repetitions, changes across {count} and all grids ranged "
            f"from {effects[0]}, {effects[1]}, and {effects[2]}."
        )
    return result


def loading_summary(pair: Row, joints: list[Row]) -> str:
    peak = largest_loading(pair, joints)
    return (
        f"The largest joint and phase difference in squared torque was at the "
        f"{peak['joint']} during {peak['phase'].replace('_', ' ')} "
        f"({peak['delta_squared_Nm2s']:+.1f} N² m² s). RMS moment changed from "
        f"{format_value(peak['a_rms_Nm'])} to {format_value(peak['b_rms_Nm'])} N m, and RMS relative "
        f"speed from {format_value(peak['a_rms_deg_s'])} to {format_value(peak['b_rms_deg_s'])}°/s. "
        f"Positive work changed by {peak['delta_positive_J']:+.2f} J and reaction work "
        f"into the distal segment by {peak['delta_reaction_J']:+.2f} J."
    )


def ledger(tables: Tables) -> list[str]:
    pairs = examples(tables)
    if not pairs:
        return []
    return [
        *cost_breakdown(pairs),
        *descent_absorption(pairs, tables["decomposition"]),
        *coordination_examples(pairs, tables),
    ]


def cost_breakdown(pairs: list[Row]) -> list[str]:
    return [
        "## What accounts for the differences?",
        "For each matched baseline the second solve minimizes squared torque. Pool "
        "rows compare the lowest observed scores across all distinct controls, regardless "
        "of search mode. Differences are second minus first. All work terms are joules.",
        "The work difference sums changes in terminal kinetic and potential energy, "
        "damping loss and the magnitude of negative actuator work. Internal reaction "
        "work transfers energy between segments and cancels over the whole body.",
        table(
            "Reps × start or pool|Δpositive|Δkinetic|Δpotential|Δloss|Δabsorbed|Residual",
            (
                [
                    label(r),
                    *changes(
                        r, "delta_positive_J", "kinetic_J", "potential_J", "loss_J", "absorption_J"
                    ),
                    format_value(r["work_residual_J"]),
                ]
                for r in pairs
            ),
        ),
        "For duration T and RMS torque τ_act,rms, the change in T × τ_act,rms² equals "
        "mean(τ_act,rms²) × δT + mean(T) × δ(τ_act,rms²). These contributions "
        "are in N² m² s. Each mean averages both solutions. Both clocks remain free.",
        table(
            "Reps × start or pool|RMS work → torque|Δintegral|Duration|Intensity|Residual",
            (
                [
                    label(r),
                    f"{r['a_rms_Nm']:.2f} → {r['b_rms_Nm']:.2f}",
                    *changes(r, "delta_squared_Nm2s", "duration_Nm2s", "intensity_Nm2s"),
                    format_value(r["torque_residual_Nm2s"]),
                ]
                for r in pairs
            ),
        ),
        plot("ledgers", "Contributions to work and torque differences"),
    ]


def descent_absorption(pairs: list[Row], balances: list[Row]) -> list[str]:
    multi = [p for p in pairs if p["reps"] > 1]
    if not multi:
        return []
    return [
        "### Where does braking change?",
        "Additional absorbed work during all descents in joules. A negative difference "
        "means the torque solution absorbs less at that joint. These entries exclude "
        "holds and ascents.",
        *braking(balances),
        table(
            "Reps × start or pool|Elbow|Shoulder|Hip",
            ([label(p), *changes(p, *(j + "_descent_absorption_J" for j in JOINTS))] for p in multi),
        ),
    ]


def coordination_examples(pairs: list[Row], tables: Tables) -> list[str]:
    parts = [
        "### Joint coordination and moving bottoms",
        "The two columns share a physical time axis. Shading marks holds and dashed lines "
        "mark measured bottoms. Signed power is commanded moment times distal minus "
        "proximal angular rate. A large moment can accumulate squared torque at nearly "
        "zero power when the segments rotate together.",
        "Ascent panels compare each ascent with the first in the same law. Entry energy "
        "is relative to the initial hang. Extra starting energy enters with a minus sign. "
        "Changes in ending energy, dissipation and absorption enter with plus signs. "
        "See [event states](evidence/event_states.csv) for centre-of-mass height and "
        "joint motion, and [ascents](evidence/ascents.csv) for the separate kinetic and "
        "potential terms, preceding descents, holds and balance errors. All entries "
        "in the ascent tables are signed contributions in joules relative to ascent 1. "
        "Interior means exclude the first and last ascents.",
    ]
    for i, p in enumerate(pairs, 1):
        parts.extend(
            [
                f"#### {p['pair']}",
                loading_summary(p, tables["joint_changes"]),
                plot(f"coordination-{i}", "Joint moments, relative rates and powers"),
            ]
        )
        if p["reps"] > 1:
            parts.append(ascent_table(p, tables["ascents"]))
            parts.append(plot(f"ascents-{i}", "Entry energy and ascent work differences"))
    return parts
