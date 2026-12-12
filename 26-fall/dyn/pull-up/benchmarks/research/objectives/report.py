"""Findings and Markdown for objectives."""

from ..optimization.report import search_setting_changes
from ..presentation import changes, format_value, label, plot, pool_label, primary, span, table
from ..records import SWING_METRICS, Row, Tables, verified_scores
from .matched import SIGNALS


def selection_finding(g: Row, cases: list[str]) -> Row:
    shared = g["work"] == g["torque"]
    return dict(
        topic="objectives",
        reps=g["reps"],
        cases=cases,
        evidence=["comparisons", "scores", "grids", "attempts"],
        observation=(
            "One candidate attained both observed minima."
            if shared
            else "Different candidates attained the two observed minima."
        ),
        limit="The routes and budgets vary. These extremes cannot isolate the effect of changing the objective.",
    )


def stability_finding(row: Row) -> Row:
    return dict(
        topic="matched stability",
        reps=row["reps"],
        run=row["run"],
        metric=row["metric"],
        observation=row["verdict"],
        evidence=["matched_pairs", "decomposition", "stability"],
        limit="These are directions within recorded starts and settings. The starts have related histories.",
    )


def has_cost_tradeoff(row: Row) -> bool:
    return row["min_delta_positive_J"] > 0 and row["max_delta_squared_Nm2s"] < 0


def has_faster_swing(row: Row) -> bool:
    return all(row["min_delta_" + metric] > 0 for metric in SWING_METRICS)


def conclusions(balances: list[Row]) -> list[str]:
    """Summarize verified contrasts, counting each setting once across grids."""
    rows = [r for r in balances if r["kind"] == "objective"]
    if not rows:
        return []
    tradeoff = sum(has_cost_tradeoff(r) and has_faster_swing(r) for r in rows)
    # Compare bounds conservatively, even if the extremes occur on different grids.
    intensity = sum(
        -r["max_intensity_Nm2s"] > max(abs(r["min_duration_Nm2s"]), abs(r["max_duration_Nm2s"]))
        for r in rows
    )
    return [
        f"**Matched comparisons.** In {tradeoff} of {len(rows)} complete pairs across "
        "starts and refinements, the torque solve reduced integrated squared torque "
        "while increasing positive work and both peak and RMS relative leg speed on "
        f"every grid. In {intensity} of {len(rows)}, the smallest reduction from lower "
        "mean squared torque exceeded the largest absolute duration contribution across "
        "grids. These pairs share starting controls and search histories."
    ]


def objective_pair_rows(
    tests: list[Row], scores: dict[str, Row], observed: dict[str, Row]
) -> list[list[str]]:
    summary = []
    for pair in sorted((p for p in tests if p["kind"] == "objective"), key=lambda p: not primary(p)):
        row = [pair["run"], label(pair)]
        if pair["complete"]:
            a, b = scores[pair["a_case"]], scores[pair["b_case"]]
            row.extend([f"{a[k]:.2f} → {b[k]:.2f}" for k in ("positive_J", "squared_Nm2s", "finish_s")])
            row.extend(
                changes(observed[pair["pair"]], "delta_peak_swing_deg_s", "delta_rms_swing_deg_s")
            )
            row.append("same law" if a == b else "verified")
        else:
            row.extend(["—"] * 5 + [pair["reason"]])
        summary.append(row)
    return summary


def matched_study(index: Row, tables: Tables) -> list[str]:
    if not tables["trials"]:
        return []
    observed = {p["pair"]: p for p in tables["decomposition"]}
    tests = tables["matched_pairs"]
    scores = verified_scores(tables["scores"])
    baseline = [p for p in tests if primary(p)]
    done = [observed[p["pair"]] for p in baseline if p["complete"]]
    verified = len(done)
    tradeoff = sum(map(has_cost_tradeoff, done))
    lower_intensity = sum(r["max_intensity_Nm2s"] < 0 for r in done)
    shorter = sum(r["max_delta_finish_s"] < 0 for r in done)
    faster = sum(map(has_faster_swing, done))
    runs = [r for r in index["runs"] if r["profile"] == "matched"]
    return [
        "## Does changing the objective change the strategy?",
        f"{verified} of {len(baseline)} baseline pairs have two verified outcomes and matched "
        "inputs. Each row compares work → squared torque searches from one reconstructed "
        "start. W and T identify the published work and torque selections used to initialize "
        "both solves. A start may itself come from a feasibility search. Ancestry is shared.",
        (
            f"In {tradeoff} of {verified} complete baseline pairs, the torque solve reduced "
            f"squared torque and increased positive work on all replay grids. RMS torque "
            f"fell in {lower_intensity} of {verified} and duration fell in {shorter} of "
            f"{verified}. In {faster} of "
            f"{verified}, both peak and RMS relative leg speed increased. These comparisons "
            "describe these starts and budgets. They do not isolate the effect of swing."
            if verified
            else "No complete baseline pair is available."
        ),
        *[
            f"{r['name']} used {r['jobs']} workers. "
            + (
                f"The run took {r['elapsed_s']:,.2f} seconds."
                if r["elapsed_s"] is not None
                else "Elapsed time was unavailable."
            )
            for r in runs
        ],
        "Each initialization below comes from the named published stage. The source "
        "objective describes that stage, independently of the selection criterion.",
        table(
            "Run|Reps|Start|Published stage|Source objective|Control SHA",
            (
                [
                    r["run"],
                    str(r["reps"]),
                    r["start"],
                    r.get("parent", "—"),
                    r.get("source_mode", "—"),
                    r.get("parent_control_sha256", "—")[:10],
                ]
                for r in tables["trials"]
                if r["trial"] == "baseline" and r["mode"] == "work"
            ),
        ),
        "Budget doubles the allowed iterations. Mesh doubles the interval counts. Both "
        "start again from W with numerical margins and work smoothing held fixed. The "
        "differences in relative swing speed are torque minus work. A dash indicates "
        "missing evidence. No substitute is used for a failed arm.",
        table(
            "Run|Reps × start · test|Work (J)|Squared torque (N² m² s)|Time (s)|Δpeak (°/s)|ΔRMS (°/s)|Pair",
            objective_pair_rows(tests, scores, observed),
        ),
        *stability_summary(tables["stability"]),
        *search_setting_changes(tests, observed),
    ]


def stability_summary(rows: list[Row]) -> list[str]:
    return [
        "### Which directions recur?",
        "Each cell gives the torque solve minus the work solve. Higher or lower requires "
        "the same sign on all three matched replay grids in every setting. A reversal "
        "compares a setting with the W baseline. Missing or zero-crossing evidence leaves "
        "a direction unresolved. Span is the largest within-setting range of the paired "
        "difference across replay grids, in the same units. Duration and intensity "
        "partition the squared torque difference as described below.",
        table(
            "Run|Reps|Measure|W start|T start|Budget|Mesh|Span|Direction",
            (
                [
                    r["run"],
                    str(r["reps"]),
                    SIGNALS[r["metric"]],
                    *changes(r, "baseline-work", "baseline-torque", "budget-work", "mesh-work"),
                    format_value(r["max_span"]),
                    r["verdict"],
                ]
                for r in rows
            ),
        ),
    ]


def cost_differences(groups: list[Row]) -> list[str]:
    faster = sum(all(g["delta_" + metric] > 0 for metric in SWING_METRICS) for g in groups)
    return [
        "## 4. Do the two scores favour the same motions?",
        "W sums positive actuator power integrated separately at each joint. T integrates "
        "the sum of squared bilateral torques. Differences are T-selected minus W-selected "
        "with percentages relative to the W selection. ΔE compares terminal energy.",
        table(
            "Pool|ΔW (J)|ΔW (%)|ΔT (N² m² s)|ΔT (%)|Δtime (s)|ΔE (J)|Δpeak swing (°/s)|ΔRMS swing (°/s)",
            (
                [
                    pool_label(g),
                    *changes(
                        g,
                        "delta_positive_J",
                        "percent_positive_J",
                        "delta_squared_Nm2s",
                        "percent_squared_Nm2s",
                        "delta_finish_s",
                        "delta_terminal_energy_J",
                        "delta_peak_swing_deg_s",
                        "delta_rms_swing_deg_s",
                    ),
                ]
                for g in groups
            ),
        ),
        plot("costs", "All distinct verified laws by pool"),
        "Among unordered pairs, an overlap means that the replay ranges touch or overlap "
        "for either metric. A conflict requires disjoint ranges with reversed rankings. "
        "Axes vary by panel. These counts describe related candidates from unequal searches.",
        table(
            "Pool|Work range (J)|Torque range (N² m² s)|Pairs|Conflicts|Overlaps",
            (
                [
                    pool_label(g),
                    span(g["range_positive_J"]),
                    span(g["range_squared_Nm2s"]),
                    str(g["pairs"]),
                    str(g["conflicts"]),
                    str(g["overlap"]),
                ]
                for g in groups
            ),
        ),
        f"The T selection had higher peak and RMS leg swing speeds in {faster} of "
        f"{len(groups)} pools. The selections also differ in timing, terminal state and "
        "search history. This comparison cannot isolate the effect of swing on either cost.",
    ]
