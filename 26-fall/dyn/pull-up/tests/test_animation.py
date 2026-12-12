"""Animation uses the verified motion and the original actuator law."""

import json
import shutil
import subprocess
import unittest
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from pullup.analysis.animation import _chart, _mechanism, frame_times
from pullup.analysis.results import measure
from pullup.cli import main
from pullup.model import MomentCurve, PullUpModel
from pullup.model.protocol import BODY
from pullup.storage import REFERENCE_ROOT, load_references


class Animation(unittest.TestCase):
    def test_frame_clock(self) -> None:
        for end in (0.002, 2.86, 3.0, 22.1626):
            t = frame_times(end, 30)
            self.assertEqual(t[0], 0)
            self.assertEqual(t[-1], end)
            self.assertTrue(np.all(np.diff(t) > 0))
            np.testing.assert_allclose(t[:-1], np.arange(len(t) - 1) / 30)
        with self.assertRaisesRegex(ValueError, "frame rate"):
            frame_times(1, 0)

    @unittest.skipUnless(find_spec("matplotlib"), "requires plots extra")
    def test_joint_coordinates_and_interpolated_commands(self) -> None:
        from matplotlib.figure import Figure

        fig = Figure(figsize=(16, 9))
        points = np.array([PullUpModel(BODY).joint_positions([0.2, -1.1, -1.4, -2.1])])
        curve = MomentCurve([0, 0.3, 1], [[0, 0, 0], [4, 5, 6], [-1, -2, -3]])
        _mechanism(fig, points)(0)
        _chart(fig, curve, 0.9, np.array([[0.8, 0.9]]))(0.55)
        body, chart = fig.axes
        rods = [line for line in body.lines if line.get_linewidth() >= 7]
        self.assertEqual(len(rods), 4)
        for rod, j in zip(rods, (0, 1, 3, 4), strict=True):
            np.testing.assert_allclose(np.asarray(rod.get_xydata(), dtype=float), points[0, j : j + 2])
        traces = [line for line in chart.lines if line.get_marker() == "o"]
        self.assertEqual(len(traces), 3)
        for marker, tau_act in zip(traces, curve.at(0.55), strict=True):
            np.testing.assert_allclose(np.asarray(marker.get_xydata(), dtype=float), [[0.55, tau_act]])

    @unittest.skipUnless(
        find_spec("matplotlib") and shutil.which("ffmpeg") and shutil.which("ffprobe"),
        "requires plots extra and FFmpeg",
    )
    def test_render_verified_case(self) -> None:
        with TemporaryDirectory() as tmp:
            src = Path(tmp) / "source"
            out = Path(tmp) / "movies"
            case = load_references()["single"]["work"]
            row = measure(REFERENCE_ROOT / case["reference"], 1, src / "single/work")
            status = main(
                [
                    "animate",
                    "--source",
                    str(src),
                    "--out",
                    str(out),
                    "--study",
                    "single",
                    "--objective",
                    "work",
                    "--fps",
                    "2",
                ]
            )
            self.assertEqual(status, 0)
            probe = subprocess.check_output(
                ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(out / "single_work.mp4")]
            )
            (stream,) = json.loads(probe)["streams"]
            end = row["grids"][-1]["events"]["first_top"][1]
            self.assertEqual(stream["codec_name"], "h264")
            self.assertEqual(int(stream["nb_frames"]), len(frame_times(end, 2)))
