"""Check research command routing before loading numerical dependencies."""

import io
import subprocess
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from benchmarks.cli import main


class BenchmarkCLI(TestCase):
    def test_help_for_each_command(self) -> None:
        for command in ("freeze", "analyze", "report", "latex"):
            with self.subTest(command=command), redirect_stdout(io.StringIO()) as stream:
                with self.assertRaises(SystemExit) as exc:
                    main(["research", command, "--help"])
                self.assertEqual(exc.exception.code, 0)
                self.assertIn(f"benchmarks research {command}", stream.getvalue())

    def test_reject_invalid_arguments_before_creating_outputs(self) -> None:
        with TemporaryDirectory() as temp:
            out = Path(temp) / "output"
            for command in (
                "research analyze --source missing --jobs 0",
                "research freeze",
                "research report",
            ):
                with self.subTest(command=command), redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as exc:
                        main([*command.split(), "--out", str(out)])
                    self.assertEqual(exc.exception.code, 2)
                    self.assertFalse(out.exists())

    def test_lightweight_cli(self) -> None:
        script = "import sys, benchmarks.cli; assert 'numpy' not in sys.modules"
        subprocess.run([sys.executable, "-c", script], check=True)
