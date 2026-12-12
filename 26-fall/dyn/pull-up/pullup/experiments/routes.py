"""Route policies for selecting parent motions on the common solve/replay pipeline."""

from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np

from pullup.model.protocol import settings
from pullup.records import PhaseGuess, SolveMode
from pullup.storage import data
from pullup.verification.hip_windows import measured_peak

from .config import ExperimentConfig
from .seeds import controlled_descent, expand, from_single, single_start
from .stages import Pass, Stage, execute


def best(candidates: list[Stage], mode: str) -> Stage | None:
    """Ties within a route preserve the order of the search."""
    return min((s for s in candidates if s.eligible), key=lambda s: s.cost(mode), default=None)


def continuation_parent(attempts: list[Stage], origin: str, band: float = 2.0) -> Stage | None:
    """Prefer compliant low-burden starts, then the smallest measured hip excursion."""
    eligible = [s for s in attempts if s.eligible]
    if origin == "free":
        return best(eligible, "torque")
    peaks = [(s, measured_peak(s.hip(), origin)) for s in eligible]
    complete = [(s, peak) for s, peak in peaks if peak is not None]
    compliant = [s for s, peak in complete if peak <= band]
    if compliant:
        return best(compliant, "torque")
    return min(complete, key=lambda pair: pair[1])[0] if complete else None


def resized_counts(mesh: list[int], old_spacing: float, spacing: float) -> list[int]:
    ratio = old_spacing / spacing
    return [max(1, int(np.ceil(k * ratio))) for k in mesh]


@dataclass
class Route:
    root: Path
    config: ExperimentConfig
    profile: bool
    stages: list[Stage] = field(default_factory=list)

    def attempt(
        self,
        name: str,
        spec: Pass,
        guess: PhaseGuess | None,
        parent: Stage | None,
        *,
        mesh: list[int] | None = None,
        matched: bool = False,
    ) -> Stage:
        result = execute(
            self.root / name,
            spec,
            guess,
            parent,
            mesh=mesh,
            profile=self.profile,
            matched=matched,
        )
        self.stages.append(result)
        return result

    def single(self, start: str, parent: Stage | None) -> Stage | None:
        cfg = self.config
        work = start == "work"
        if work:
            guess = None
            passes = [
                (
                    "feasible",
                    Pass(
                        1,
                        "feasible",
                        cfg.coarse_s,
                        cfg.feasibility_iterations,
                        seed=cfg.work_seed,
                        preparation=True,
                    ),
                ),
                ("work", Pass(1, "work", cfg.coarse_s, cfg.optimization_iterations, seed=cfg.work_seed)),
            ]
        else:
            guess = parent.guess() if parent else single_start(start)
            coarse = Pass(1, "torque", cfg.coarse_s, cfg.optimization_iterations, seed=0)
            fine = replace(coarse, spacing=cfg.fine_s)
            passes = [
                ("prepare", replace(coarse, reversal=start == "original", preparation=True)),
                ("coarse", coarse),
            ]
            if cfg.profile != "smoke":
                passes.extend([("fine", fine), ("polish", replace(fine, polish=True))])
        mode = "work" if work else "torque"
        retained = float("inf")
        for name, spec in passes:
            result = self.attempt(name, spec, guess, parent)
            if result.row["screen_ok"] and result.cost(mode, screen=True) < retained:
                guess, parent, retained = result.guess(), result, result.cost(mode, screen=True)
            if retained == float("inf"):
                break
        return best(self.stages, mode)

    def adaptive(self, name: str, spec: Pass, guess: PhaseGuess, parent: Stage | None) -> Stage | None:
        """Spend 80% first, reserving remaining iterations for actual width failures."""
        first = self.attempt(name, replace(spec, budget=int(0.8 * spec.budget)), guess, parent)
        if first.row["screen_ok"]:
            return first
        if "widths_s" not in first.row or first.row["mesh_ok"]:
            return None
        remaining = spec.budget - first.row["iterations"]
        if remaining <= 0:
            return None
        protocol, _ = settings(spec.reps)
        fitted = first.guess()
        mesh = protocol.grow(
            fitted.durations, first.row["mesh"], np.array(first.row["widths_s"]), spec.spacing
        )
        retry = self.attempt(
            name + "_remesh", replace(spec, guard_mesh=True, budget=remaining), fitted, first, mesh=mesh
        )
        return retry if retry.row["screen_ok"] else None

    def double(self, parent: Stage | None) -> Stage | None:
        cfg = self.config
        mode = "work" if parent else "torque"
        guess = from_single(parent.curve()) if parent else controlled_descent()
        prepare = Pass(2, "feasible", cfg.coarse_s, cfg.feasibility_iterations)
        initial = self.adaptive("prepare", prepare, guess, parent)
        if initial is None and parent:
            # An oversize or failed coarse projection can initialize feasibility only.
            coarse = self.stages[0]
            if "projected_sha256" in coarse.row:
                parent, guess = coarse, coarse.guess()
            initial = self.adaptive("prepare_fine", replace(prepare, spacing=cfg.fine_s), guess, parent)
        if initial is None:
            return None
        verified = [initial]
        spacings = [cfg.coarse_s, cfg.fine_s]
        if mode == "torque":
            spacings.append(cfg.fine_s)
        for index, spacing in enumerate(spacings):
            parent = min(verified, key=lambda s: s.cost(mode, screen=True))
            spec = Pass(2, mode, spacing, cfg.optimization_iterations)
            result = self.adaptive(f"{mode}_{index}", spec, parent.guess(), parent)
            if result is not None:
                verified.append(result)
        return best(verified, mode)

    def ten_seed(self, parent: Stage, mode: SolveMode, nominal: bool = False) -> Stage | None:
        cfg = self.config
        budget = cfg.feasibility_iterations if mode == "feasible" else cfg.optimization_iterations
        spec = Pass(10, mode, cfg.coarse_s, budget, preparation=True, nominal_seed=nominal)
        return self.adaptive(mode, spec, expand(parent.guess()), parent)

    def matched_seed(self, parent: Stage) -> Stage | None:
        spec = Pass(10, parent.row["mode"], parent.row["spacing"], 0)
        seed = self.attempt("matched", spec, parent.guess(), parent, matched=True)
        return seed if seed.eligible else None

    def ten_work(self, parent: Stage, spacing: float, smoothing: float) -> Stage:
        """Use original projected torque states. Only torque branches use reconstructed knots."""
        cfg = self.config
        protocol, _ = settings(10)
        if not parent.eligible:
            raise ValueError("torque seed failed nominal verification")
        start = parent.guess()
        base = protocol.mesh(start.durations, parent.row["spacing"])
        counts = resized_counts(base, parent.row["spacing"], spacing)
        spec = Pass(
            10,
            "work",
            spacing,
            cfg.ten_work_iterations,
            guard_mesh=True,
            continuation=True,
            smoothing_W=smoothing,
            guard_spacing=cfg.coarse_s,
        )
        return self.attempt("work", spec, start, parent, mesh=counts)

    def ten_torque(self, seed: Stage, origin: str) -> Stage | None:
        cfg = self.config
        attempts = [seed]

        def trial(
            name: str, parent: Stage, arm: str, budget: int, spacing: float, band: float = 2.0
        ) -> Stage:
            counts = resized_counts(parent.row["mesh"], parent.row["spacing"], spacing)
            spec = Pass(
                10,
                "torque",
                spacing,
                budget,
                guard_mesh=True,
                continuation=True,
                origin=arm,
                band_deg=band,
            )
            result = self.attempt(name, spec, parent.guess(), parent, mesh=counts)
            if arm == origin:
                attempts.append(result)
            return result

        for i, budget in enumerate(cfg.tier_iterations):
            start = continuation_parent(attempts, origin)
            if start is None:
                return None
            trial(f"tier_{i}", start, origin, budget, cfg.coarse_s if i < 2 else cfg.fine_s)

        if origin != "free" and cfg.paired_iterations:
            # Same unrestrained solve from a repeated parent has no band parameter.
            free: dict[Path, Stage] = {}
            for band in (6.0, 3.0, 2.0, 2.0):
                start = continuation_parent(attempts, origin)
                if start is None:
                    break
                peak = measured_peak(start.hip(), origin)
                certified = peak is not None and peak <= 2.0
                target = 2.0 if certified else band
                phase = "release" if certified else f"repair_{target:g}"
                if (self.root / (phase + "_" + origin)).exists():
                    continue
                start = continuation_parent(attempts, origin, target)
                if start is None:
                    break
                trial(
                    phase + "_" + origin,
                    start,
                    origin,
                    cfg.paired_iterations,
                    start.row["spacing"],
                    target,
                )
                if start.path in free:
                    data(self.root / (phase + "_free.json"), {"reused": free[start.path].row["stage"]})
                else:
                    free[start.path] = trial(
                        phase + "_free",
                        start,
                        "free",
                        cfg.paired_iterations,
                        start.row["spacing"],
                        target,
                    )
                if certified:
                    break
        return best(self.stages, "torque")
