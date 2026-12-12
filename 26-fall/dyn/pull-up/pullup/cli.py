"""The CLI sets native thread limits before importing numerical packages."""

import argparse
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from tempfile import mkdtemp
from time import perf_counter
from typing import Any

from .analysis import METRICS, STUDIES


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(
        prog="pullup",
        description="Finite pull-ups on a planar open serial chain of four body rods pinned at the bar",
    )
    commands = root.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("run", "Optimize from freshly generated guesses"),
        ("profile", "Run with detailed IPOPT timing"),
        ("smoke", "Run two short single-rep torque solves and independently replay"),
        ("replay", "Replay saved laws on three independent grids"),
        ("animate", "Render synchronized rod motion and actuator torques from a verified run"),
        ("compare", "Compare two measured runs including trajectory extrema"),
    ):
        p = commands.add_parser(name, help=help_text)
        p.add_argument("--out", type=Path, help="New or empty directory (default runs/<unique id>)")
        if name != "animate":
            p.add_argument("--data-only", action="store_true", help="Skip Markdown summaries")
        if name != "smoke":
            p.add_argument(
                "--study",
                choices=(*STUDIES, "all"),
                action="append",
                help="Repeat to select studies (default all)",
            )
            p.add_argument("--objective", choices=tuple(METRICS), help="Default both")
        if name == "animate":
            p.add_argument("--source", type=Path, required=True, help="Run or replay with saved poses")
            p.add_argument("--fps", type=int, default=30, help="Video frames per second (default 30)")
            continue
        if name in ("run", "profile"):
            p.add_argument(
                "--profile", default="default", help="default, extended, matched, smoke or JSON path"
            )
            p.add_argument("--jobs", default="auto", help="Worker limit (default auto)")
        if name == "compare":
            p.add_argument("--baseline", type=Path, required=True)
            p.add_argument("--candidate", type=Path, required=True)
            p.add_argument("--gate", choices=("quality", "strict"), default="quality")
        else:
            p.add_argument(
                "--plots", action="store_true", help="Save joint torque, power and work plots"
            )
        if name == "replay":
            inputs = p.add_mutually_exclusive_group()
            inputs.add_argument(
                "--source", type=Path, help="Previous run directory (default frozen controls)"
            )
            inputs.add_argument(
                "--references", type=Path, help="Directory containing the published references"
            )
    return root


def _output(requested: Path | None) -> Path:
    if requested is None:
        Path("runs").mkdir(exist_ok=True)
        requested = Path(mkdtemp(prefix="pullup-", dir="runs"))
    out = requested.resolve()
    out.mkdir(exist_ok=True, parents=True)
    if any(out.iterdir()):
        raise ValueError(f"Output directory must be empty: {out}")
    print(f"Output directory: {out}", flush=True)
    return out


def _selection(args: argparse.Namespace) -> tuple[tuple[str, ...], tuple[str, ...]]:
    if args.command == "smoke":
        return ("single",), ("torque",)
    names = args.study or ("all",)
    studies = tuple(k for k in STUDIES if k in names or "all" in names)
    objectives = (args.objective,) if args.objective else tuple(METRICS)
    return studies, objectives


def _compare(
    args: argparse.Namespace, studies: Sequence[str], objectives: Sequence[str], out: Path
) -> int:
    from .analysis.compare import compare_runs
    from .storage import data

    result = compare_runs(args.baseline, args.candidate, studies, objectives, args.gate)
    data(out / "comparison.json", result)
    lines = [
        "| Case | Baseline | Candidate | Change | Strict | Quality |",
        "|---|---:|---:|---:|---|---|",
    ]
    for name, case in result["studies"].items():
        lines.append(
            f"|{name}|{case['baseline']:.6f}|{case['candidate']:.6f}|"
            f"{case['delta_pct']:+.4f}%|{case['strict']}|{case['quality']}|"
        )
    if not args.data_only:
        (out / "report.md").write_text("\n".join(lines) + "\n")
    print(*lines, sep="\n")
    return int(not result["passed"])


def execute(args: argparse.Namespace, out: Path, started: float) -> int:
    from .analysis.compare import read_measurement, validate_run
    from .analysis.results import measure, profile_stages, report, summarize
    from .model.protocol import GRIDS, settings
    from .storage import REFERENCE_ROOT, data, fingerprint, load_references
    from .storage.environment import environment, worker_count

    studies, objectives = _selection(args)
    if args.command == "animate":
        from .analysis.animation import render

        validate_run(args.source)
        for study in studies:
            for mode in objectives:
                dest = out / f"{study}_{mode}.mp4"
                print(f"Rendering {dest.name}", flush=True)
                render(args.source / study / mode, dest, STUDIES[study], mode, args.fps)
        return 0
    if args.command == "compare":
        return _compare(args, studies, objectives, out)
    replay = args.command == "replay"
    config = None
    jobs = 1
    references = REFERENCE_ROOT
    frozen = None
    if replay:
        if args.source:
            validate_run(args.source)
        else:
            references = args.references or REFERENCE_ROOT
            frozen = load_references(references)
    else:
        from .experiments import load_config

        config = load_config("smoke" if args.command == "smoke" else args.profile)
        if config.profile == "smoke":
            if args.command != "smoke" and (
                (args.study and studies != ("single",)) or args.objective == "work"
            ):
                raise ValueError("Smoke only supports single-rep torque")
            studies, objectives = ("single",), ("torque",)
        else:
            jobs = worker_count(args.jobs)
        data(out / "experiment.json", config)
    resolved = dict(
        command=args.command,
        studies=studies,
        objectives=objectives,
        jobs=jobs,
        replay_steps_s=GRIDS,
        experiment=config,
        radau_degree=4,
        tasks={k: settings(n)[1] for k, n in STUDIES.items()},
    )
    config_hash = fingerprint(resolved)
    data(out / "config.json", resolved)
    data(out / "environment.json", {**environment(), "config_sha256": config_hash})
    summary: dict[str, Any] = dict(studies={}, passed=False, config_sha256=config_hash)
    winners: dict[str, dict[str, Path]] = {}
    if config is not None:
        from .experiments import run

        winners = run(
            config,
            studies=studies,
            objectives=objectives,
            out=out,
            jobs=jobs,
            profile=args.command == "profile",
        )
        summary.update(profile_stages(out))
    for study in studies:
        for mode in objectives:
            dest = out / study / mode
            reference = expected = None
            meta: dict[str, Any] = {}
            if replay:
                if frozen is None:
                    assert args.source is not None
                    source = Path(args.source) / study / mode / "controls.csv"
                    expected = read_measurement(source.parent, STUDIES[study])["sha256"]
                else:
                    reference = frozen[study][mode]
                    source = references / reference["reference"]
                    expected = reference["sha256"]
                meta["stage"] = str(source)
            else:
                stage = winners[study][mode]
                source = stage / "controls.csv"
                record = json.loads((stage / "stage.json").read_bytes())
                expected = record["sha256"]
                meta.update(
                    stage=str(stage.relative_to(out)),
                    **{
                        k: record.get(k)
                        for k in (
                            "mode",
                            "origin",
                            "intervention_ok",
                            "projection_max_Nm",
                            "projection_residual",
                            "status",
                            "iterations",
                            "converged",
                            "mesh_ok",
                            "planned_ok",
                            "primal_residual",
                            "dual_residual",
                        )
                    },
                )
                if (
                    not all(record[k] for k in ("eligible", "physical", "mesh_ok", "planned_ok"))
                    or tuple(record["replay_steps_s"]) != GRIDS
                ):
                    raise ValueError(f"Ineligible stage selected: {stage}")
            print(f"Verifying {study} {mode}", flush=True)
            row = measure(
                source,
                STUDIES[study],
                dest,
                expected_hash=expected,
                plots=args.plots,
            )
            result = {**meta, **summarize(row, reference)}
            if result["physical"]:
                result["classification"] = (
                    "iteration-limited feasible candidate"
                    if result.get("status") == "Maximum_Iterations_Exceeded"
                    else "nominal feasible candidate"
                )
            else:
                result["classification"] = "failed replay"
            summary["studies"][f"{study}_{mode}"] = result
            data(out / "summary.json", summary)
    summary.update(
        passed=all(r["passed"] for r in summary["studies"].values()), elapsed_s=perf_counter() - started
    )
    data(out / "summary.json", summary)
    if not args.data_only:
        report(out, summary)
        print((out / "report.md").read_text())
    return int(not summary["passed"])


def main(argv: Sequence[str] | None = None) -> int:
    started = perf_counter()
    args = parser().parse_args(argv)
    for k in (
        "OPENBLAS_NUM_THREADS",
        "OMP_NUM_THREADS",
        "MKL_NUM_THREADS",
        "BLIS_NUM_THREADS",
        "NUMEXPR_NUM_THREADS",
        "VECLIB_MAXIMUM_THREADS",
    ):
        os.environ[k] = "1"
    out = None
    try:
        out = _output(args.out)
        return execute(args, out, started)
    except (ValueError, KeyError, RuntimeError, OSError, ArithmeticError, TypeError) as exc:
        print(f"pullup: {exc}", file=sys.stderr)
        if out is not None:
            from .storage import data

            data(
                out / "failure.json",
                dict(reason=str(exc), exception=type(exc).__name__, elapsed_s=perf_counter() - started),
            )
        return 1
