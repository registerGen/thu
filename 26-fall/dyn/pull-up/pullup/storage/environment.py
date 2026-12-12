"""Record native solver identity, source hashes and execution limits."""

import ctypes
import os
import platform
import sys
from importlib.metadata import version
from pathlib import Path

from . import digest, fingerprint


def solver_version() -> str:
    import casadi

    native = Path(casadi.__file__).parent / "libipopt.so"
    if native.is_file():
        ipopt = ctypes.CDLL(str(native))
        fields = [ctypes.c_int() for _ in range(3)]
        ipopt.GetIpoptVersion.restype = None
        ipopt.GetIpoptVersion(*(ctypes.byref(x) for x in fields))
        return ".".join(str(x.value) for x in fields)
    return "unavailable"


def environment() -> dict[str, object]:
    package = Path(__file__).resolve().parents[1]
    sources = {str(p.relative_to(package)): digest(p) for p in sorted(package.rglob("*.py"))}
    return dict(
        python=sys.version,
        platform=platform.platform(),
        machine=platform.machine(),
        packages={k: version(k) for k in ("numpy", "scipy", "casadi")},
        ipopt=solver_version(),
        linear_solver="mumps",
        sources=sources,
        source_sha256=fingerprint(sources),
        cpu_count=os.process_cpu_count(),
        threads={k: v for k, v in os.environ.items() if k.endswith("_NUM_THREADS")},
    )


def worker_count(request: str | int) -> int:
    """Plan for the measured 3 GiB peak per worker with a 1 GiB margin."""
    if request != "auto":
        count = int(request)
        if count < 1:
            raise ValueError("jobs must be positive")
        return count
    try:
        memory = Path("/proc/meminfo").read_text().split("MemAvailable:")[1].split()[0]
        available = int(memory) * 1024
        cg = Path("/sys/fs/cgroup")
        if (cg / "memory.max").is_file():
            limit = (cg / "memory.max").read_text().strip()
            if limit != "max":
                available = min(available, int(limit) - int((cg / "memory.current").read_text()))
    except OSError, ValueError, IndexError:
        return 1
    return max(1, min(4, os.process_cpu_count() or 1, (available - 2 * 2**30) // (4 * 2**30)))
