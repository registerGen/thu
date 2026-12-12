"""Small, standalone PGFPlots and TikZ fragments from measured trajectories."""

from collections.abc import Iterable, Sequence
from math import isfinite
from textwrap import fill

import numpy as np

from pullup.model import Array, BodyParameters, PullUpModel

from .mechanics.motion import centre_of_mass


def plot(style: str, points: Iterable[tuple[float, float]]) -> str:
    """Emit numerical coordinates only. Formatting never enters the calculations."""
    coords = []
    for x, y in points:
        if not (isfinite(x) and isfinite(y)):
            raise ValueError("Nonfinite plot coordinate")
        coords.append(f"({x:.8g},{y:.8g})")
    if not coords:
        raise ValueError("Empty plot")
    data = fill(" ".join(coords), 92, break_long_words=False, break_on_hyphens=False)
    return rf"\addplot[{style}] coordinates {{" + "\n" + data + "\n};"


def trace(style: str, t: Array, y: Array, anchors: Array, bins: int = 64) -> str:
    """Keep each bin's low and high and both ends, plus all event times and knots."""
    if t.ndim != 1 or t.shape != y.shape or t.size < 2 or np.any(np.diff(t) <= 0):
        raise ValueError("Expected an increasing time series")
    indices = np.searchsorted(t, anchors)
    if np.any(indices == len(t)) or not np.array_equal(t[indices], anchors):
        raise ValueError("Missing knot or event in power history")
    keep = {0, len(t) - 1, *indices.tolist()}
    for part in np.array_split(np.arange(len(t)), min(bins, len(t))):
        keep.add(int(part[np.argmin(y[part])]))
        keep.add(int(part[np.argmax(y[part])]))
    return plot(style, ((float(t[i]), float(y[i])) for i in sorted(keep)))


def coordinates(body: BodyParameters, angles: Array) -> str:
    """Use one coordinate frame for the body diagram, posture strips and entry comparison."""
    r_joint = PullUpModel(body).joint_positions(angles)
    points = (*r_joint, centre_of_mass(angles, body))
    if not np.isfinite(points).all():
        raise ValueError("Nonfinite posture")
    return "\n".join(
        rf"\coordinate ({name}) at ({x:.7f},{y:.7f});"
        for name, (x, y) in zip("OABCDEG", points, strict=True)
    )


def poses(body: BodyParameters, examples: Sequence[tuple[str, Sequence[tuple[float, Array]]]]) -> str:
    """Show arm and trunk geometry at the same scale for every event and law."""
    lines = [r"\begin{tikzpicture}[x=1.08cm,y=1.08cm,font=\footnotesize]"]
    for row, (name, samples) in enumerate(examples):
        y = -row * 2.95
        style = ("ink", "rust,densely dashed")[row]
        lines.append(rf"\node at (-1.15,{y - 0.75}) {{{name}}};")
        for col, (time, angles) in enumerate(samples):
            lines.extend(
                [
                    rf"\begin{{scope}}[shift={{({col * 2.04:.2f},{y})}}]",
                    coordinates(body, angles),
                    r"\draw[gray] (-.41,0)--(.41,0);",
                    rf"\draw[{style},very thick,line join=round] (O)--(A)--(B) (C)--(D)--(E);",
                    r"\foreach \p in {O,A,B,D} \draw[fill=white] (\p) circle (1.15pt);",
                    r"\fill (G) circle (1.7pt);",
                    rf"\node at (0,-2.15) {{\qty{{{time:.2f}}}{{\second}}}};",
                    r"\end{scope}",
                ]
            )
    return "\n".join([*lines, r"\end{tikzpicture}"])


def entry_comparison(body: BodyParameters, start: Array, entry: Array) -> str:
    """Compare the two starts with a common grip height and undistorted geometry."""
    lines = [r"\begin{tikzpicture}[x=2.43cm,y=2.43cm,font=\small]"]
    for i, (title, q) in enumerate((("初始悬垂", start), ("第六次上拉起点", entry))):
        lines.extend(
            [
                rf"\begin{{scope}}[xshift={i * 6.2}cm]",
                coordinates(body, q),
                rf"\node at (0,.29) {{{title}}};",
                r"\draw[gray,thick] (-.4,0)--(.4,0);",
                r"\draw[ink,very thick,line join=round] (O)--(A)--(B) (C)--(D)--(E);",
                r"\foreach \p in {A,D} \draw[fill=white] (\p) circle (1.4pt);",
                r"\foreach \p in {O,B} \draw[fill=white] (\p) circle (2pt) node[right=2pt] {$\p$};",
                r"\fill (G) circle (2.5pt) node[below right] {$G$};",
                rf"\coordinate (mass{i}) at (G);",
                rf"\coordinate (shoulder{i}) at (B);",
                r"\end{scope}",
            ]
        )
    lines.extend(
        [
            r"\draw[gray,densely dashed] (shoulder0)--(shoulder0 -| shoulder1);",
            r"\coordinate (scale) at (3.06,0);",
            r"\draw[gray,dotted] (mass0)--(scale |- mass0) (mass1)--(scale |- mass1);",
            r"\draw[<->] (scale |- mass0)--(scale |- mass1) node[midway,right] "
            r"{$\Delta y_G=\qty{\StudyComRise}{\centi\metre}$};",
            r"\end{tikzpicture}",
        ]
    )
    return "\n".join(lines)
