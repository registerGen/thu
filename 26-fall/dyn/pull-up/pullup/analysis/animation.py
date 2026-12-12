"""Animate a verified prefix and its piecewise-linear actuator commands on one clock."""

from collections.abc import Callable
from pathlib import Path
from subprocess import CalledProcessError
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

import numpy as np

from pullup.model import Array, MomentCurve, PullUpModel
from pullup.model.protocol import BODY, CAPS, top_name
from pullup.storage import read_control

from .compare import read_motion

if TYPE_CHECKING:
    from matplotlib.figure import Figure

BACKGROUND = "#0b1422"
PANEL = "#121f31"
INK = "#edf5ff"
MUTED = "#a1b6cc"
GRID = "#31455d"
JOINTS = ("Elbow", "Shoulder", "Hip")
COLORS = ("#ffb85b", "#41dfd0", "#be9aff")


def frame_times(end: float, fps: int) -> Array:
    """Use real time, with the last frame at the exact measured hold endpoint."""
    if fps <= 0:
        raise ValueError("Expected a positive frame rate")
    times = np.arange(max(1, round(end * fps)) + 1) / fps
    times[-1] = end
    return times


def _mechanism(fig: Figure, r_joint: Array) -> Callable[[int], None]:
    ax = fig.add_axes((0.03, 0.055, 0.345, 0.77), facecolor=PANEL)
    # Fit every frame at one fixed scale, retaining the off-centre shoulder attachment.
    left, right = r_joint[:, :, 0].min(), r_joint[:, :, 0].max()
    middle = (left + right) / 2
    bottom, top = r_joint[:, :, 1].min(), r_joint[:, :, 1].max()
    center = (bottom + top) / 2
    aspect = (
        ax.get_position().width * fig.get_figwidth() / (ax.get_position().height * fig.get_figheight())
    )
    width = max(right - left + 0.3, (top - bottom + 0.38) * aspect)
    height = width / aspect
    ax.set(
        xlim=(middle - width / 2, middle + width / 2), ylim=(center - height / 2, center + height / 2)
    )
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])
    ax.spines[:].set_visible(False)
    ax.axvline(0, color=GRID, linestyle=(0, (3, 5)))
    ax.axhline(0, color=GRID)
    ax.plot([-0.16, 0.16], [0, 0], color=MUTED, lw=6, solid_capstyle="round")
    ax.plot(0, 0, "o", ms=11, color=BACKGROUND, mec=INK, mew=2, zorder=5)
    rods = [ax.plot([], [], color=INK, lw=lw, solid_capstyle="round")[0] for lw in (7, 8, 11, 9)]
    joints = [ax.plot([], [], "o", ms=14, color=c, mec=BACKGROUND, mew=2, zorder=4)[0] for c in COLORS]

    def draw(i: int) -> None:
        # O–A, A–B, C–D, D–E. B lies on the trunk, between C and D.
        for rod, start in zip(rods, (0, 1, 3, 4), strict=True):
            rod.set_data(*r_joint[i, start : start + 2].T)
        for joint, j in zip(joints, (1, 2, 4), strict=True):
            joint.set_data(*r_joint[i, j : j + 1].T)

    return draw


def _chart(fig: Figure, curve: MomentCurve, end: float, holds: Array) -> Callable[[float], None]:
    ax = fig.add_axes((0.446, 0.14, 0.515, 0.50), facecolor=BACKGROUND)
    ax.set(xlim=(0, end), ylim=(-max(CAPS) - 15, max(CAPS) + 15), yticks=np.arange(-150, 151, 50))
    ax.tick_params(colors=MUTED, labelsize=12, length=0, pad=10)
    ax.set_xlabel("Time (s)", color=MUTED, fontsize=13, labelpad=11)
    ax.spines[:].set_visible(False)
    ax.grid(axis="y", color=GRID, lw=0.7)
    ax.axhline(0, color=MUTED, lw=1)
    for lo, hi in holds:
        ax.axvspan(lo, hi, color=INK, alpha=0.055, lw=0)
    knots = np.r_[0.0, curve.times[(curve.times > 0) & (curve.times < end)], end]
    values = curve.at(knots)
    cursor = ax.axvline(0, color=INK, alpha=0.8, lw=1.2, clip_on=False)
    traces = []
    for j, (name, color) in enumerate(zip(JOINTS, COLORS, strict=True)):
        x = 0.445 + j * 0.178
        fig.text(x, 0.735, name, color=color, fontsize=14, weight="bold")
        value = fig.text(x + 0.135, 0.735, "", ha="right", color=INK, fontsize=14, family="monospace")
        ax.plot(knots, values[:, j], color=color, alpha=0.20, lw=1.6)
        line = ax.plot([], [], color=color, lw=2.2)[0]
        dot = ax.plot([], [], "o", ms=9, color=color, mec=BACKGROUND, mew=1.4, zorder=5, clip_on=False)[
            0
        ]
        traces.append((line, dot, value))

    def draw(t: float) -> None:
        cursor.set_xdata([t, t])
        stop = knots.searchsorted(t)
        history = np.r_[knots[:stop], t]
        for j, (tau_act, (line, dot, value)) in enumerate(zip(curve.at(t), traces, strict=True)):
            line.set_data(history, np.r_[values[:stop, j], tau_act])
            dot.set_data([t], [tau_act])
            value.set_text(f"{tau_act:+.1f}")

    return draw


def render(folder: Path, dest: Path, reps: int, objective: str, fps: int) -> None:
    """Encode an H.264 video without invoking the solver or changing the source run."""
    try:
        from matplotlib.animation import FFMpegWriter
        from matplotlib.figure import Figure
    except ImportError as exc:
        raise RuntimeError("Animation requires the plots extra and FFmpeg") from exc
    if not FFMpegWriter.isAvailable():
        raise RuntimeError("Install FFmpeg with libx264 to render animations")
    record, pose = read_motion(folder, reps)
    curve, _ = read_control(folder / "controls.csv")
    grid = record["grids"][-1]
    holds = np.array([grid["events"][top_name(i)] for i in range(1, reps + 1)])
    end = float(pose.x[-1])
    times = frame_times(end, fps)
    model = PullUpModel(BODY)
    r_joint = np.array([model.joint_positions(q) for q in pose(times)])
    fig = Figure(figsize=(16, 9), dpi=100, facecolor=BACKGROUND)
    title = "Positive work" if objective == "work" else "Torque burden"
    count = "1 repetition" if reps == 1 else f"{reps} repetitions"
    fig.text(
        0.032, 0.94, "PULL-UP MECHANICS     /     VISCOUS JOINTS", size=12, weight="bold", color=MUTED
    )
    fig.text(0.03, 0.87, f"{count}   ·   {title}", size=27, weight="bold", color=INK)
    clock = fig.text(0.966, 0.88, "", ha="right", size=22, family="monospace", color=INK)
    fig.text(0.445, 0.799, "Actuator torques (N·m)", size=18, weight="bold", color=INK)
    counter = fig.text(0.962, 0.799, "", ha="right", size=12, color=MUTED)
    body = _mechanism(fig, r_joint)
    chart = _chart(fig, curve, end, holds)
    writer = FFMpegWriter(
        fps=fps,
        codec="libx264",
        extra_args=[
            "-threads",
            "2",
            "-pix_fmt",
            "yuv420p",
            "-crf",
            "17",
            "-preset",
            "fast",
            "-movflags",
            "+faststart",
        ],
    )
    try:
        with TemporaryDirectory(dir=dest.parent) as tmp:
            video = Path(tmp) / dest.name
            with writer.saving(fig, str(video), dpi=100):
                for i, t in enumerate(times):
                    body(i)
                    chart(t)
                    completed = np.count_nonzero(holds[:, 1] <= t)
                    counter.set_text(f"Top holds (shaded)   {completed} / {reps}")
                    clock.set_text(f"{t:.3f} / {end:.3f} s")
                    writer.grab_frame(facecolor=BACKGROUND)
            video.replace(dest)
    except CalledProcessError as exc:
        raise RuntimeError(f"FFmpeg encoding failed: {exc.stderr}") from exc
