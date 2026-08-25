"""System pre-flight checks for ``tryn install``.

Spec §13.4 / §21.2. These mirror the "Checking system requirements"
section of the operator install flow. Every check returns a
``CheckResult`` so the caller can render a pass/fail table and decide
whether to abort.

The checks are intentionally dependency-light: we use ``psutil`` when it
is importable (it ships as a CLI dependency) and fall back to
platform-native probes (``ctypes`` on Windows, ``/proc/meminfo`` on
Linux, ``sysctl`` on macOS) so the command still works if psutil could
not be installed.
"""

from __future__ import annotations

import os
import platform
import shutil
import socket
import subprocess
from dataclasses import dataclass
from typing import Optional

# Minimum requirements — mirror the mockup / docs.
MIN_CPU_CORES = 4
MIN_RAM_GB = 8
MIN_DISK_GB = 20

# Host ports the stack binds (service -> friendly name). Kept in sync with
# infra/docker-compose.yml + the dev override. Only the ports that map to
# the host are listed — internal-only services aren't checked.
REQUIRED_PORTS: dict[int, str] = {
    3000: "Grafana",
    5601: "Kibana",
    8080: "Keycloak",
    8000: "Tryn-Gate API",
    8001: "Tryn-Heal API",
    3100: "Tryn UI",
}


@dataclass
class CheckResult:
    """One row in the requirements table."""

    name: str
    ok: bool
    detail: str
    fatal: bool = False  # if True and not ok, install must abort


# --------------------------------------------------------------------------- #
# Individual probes
# --------------------------------------------------------------------------- #
def check_os() -> CheckResult:
    system = platform.system()
    release = platform.release()
    supported = system in ("Linux", "Darwin", "Windows")
    label = {"Darwin": "macOS", "Linux": "Linux", "Windows": "Windows"}.get(system, system)
    return CheckResult(
        name="OS detected",
        ok=supported,
        detail=f"{label} {release}",
        fatal=False,
    )


def check_cpu() -> CheckResult:
    cores = os.cpu_count() or 0
    return CheckResult(
        name="CPU cores",
        ok=cores >= MIN_CPU_CORES,
        detail=f"{cores} (minimum {MIN_CPU_CORES} required)",
        fatal=False,
    )


def check_ram() -> CheckResult:
    gb = _total_ram_gb()
    if gb is None:
        return CheckResult("RAM", ok=True, detail="unknown (could not probe)", fatal=False)
    return CheckResult(
        name="RAM",
        ok=gb + 0.5 >= MIN_RAM_GB,  # +0.5 so a 7.7 GB box reporting "8 GB" passes
        detail=f"{gb:.0f} GB (minimum {MIN_RAM_GB} GB required)",
        fatal=False,
    )


def check_disk() -> CheckResult:
    try:
        free_gb = shutil.disk_usage(os.getcwd()).free / (1024**3)
    except OSError:
        return CheckResult("Disk space", ok=True, detail="unknown (could not probe)", fatal=False)
    return CheckResult(
        name="Disk space",
        ok=free_gb >= MIN_DISK_GB,
        detail=f"{free_gb:.0f} GB free (minimum {MIN_DISK_GB} GB required)",
        fatal=False,
    )


def check_docker() -> CheckResult:
    path = shutil.which("docker")
    if not path:
        return CheckResult("Docker", ok=False, detail="not found — install Docker Engine 24+", fatal=True)
    ver = _cmd_version(["docker", "--version"])
    return CheckResult("Docker", ok=True, detail=ver or "installed", fatal=True)


def check_docker_compose() -> CheckResult:
    try:
        out = subprocess.run(
            ["docker", "compose", "version", "--short"],
            capture_output=True,
            text=True,
            timeout=8,
        )
        if out.returncode == 0:
            ver = out.stdout.strip() or "v2"
            return CheckResult("Docker Compose", ok=True, detail=f"v{ver.lstrip('v')}", fatal=True)
    except (subprocess.SubprocessError, FileNotFoundError, OSError):
        pass
    return CheckResult("Docker Compose", ok=False, detail="v2 plugin not available", fatal=True)


def check_python() -> CheckResult:
    v = platform.python_version()
    major, minor = (int(x) for x in v.split(".")[:2])
    return CheckResult(
        name="Python",
        ok=(major, minor) >= (3, 12),
        detail=f"{v} (3.12+ required)",
        fatal=False,
    )


def check_pip() -> CheckResult:
    ver = _cmd_version([_python_exe(), "-m", "pip", "--version"])
    return CheckResult("pip", ok=ver is not None, detail=ver or "not found", fatal=False)


def check_ports() -> list[CheckResult]:
    results: list[CheckResult] = []
    for port, name in REQUIRED_PORTS.items():
        free = _port_free(port)
        results.append(
            CheckResult(
                name=f"Port {port}",
                ok=free,
                detail=f"{'free' if free else 'IN USE'} ({name})",
                fatal=False,
            )
        )
    return results


def run_all() -> list[CheckResult]:
    """Run every check and return the flat ordered list of results."""
    results = [
        check_os(),
        check_cpu(),
        check_ram(),
        check_disk(),
        check_docker(),
        check_docker_compose(),
        check_python(),
        check_pip(),
    ]
    results.extend(check_ports())
    return results


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _python_exe() -> str:
    import sys

    return sys.executable or "python"


def _cmd_version(cmd: list[str]) -> Optional[str]:
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=8)
        if out.returncode == 0:
            # Return the first non-empty token line, trimmed.
            line = (out.stdout or out.stderr).strip().splitlines()[0]
            return line.strip()
    except (subprocess.SubprocessError, FileNotFoundError, OSError, IndexError):
        return None
    return None


def _port_free(port: int, host: str = "127.0.0.1") -> bool:
    """True if nothing is listening on ``host:port``.

    Uses a connect probe rather than a bind probe. On Windows' dual-stack
    loopback, a bind to 127.0.0.1 can succeed even when Docker is already
    listening on 0.0.0.0/[::] for the same port, giving a false "free"
    result. A connect that succeeds proves something is listening; connection
    refused means the port is free.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        try:
            connected = s.connect_ex((host, port)) == 0
        except OSError:
            connected = False
    return not connected


def _total_ram_gb() -> Optional[float]:
    """Return total physical RAM in GB, or None if it can't be determined."""
    # 1. psutil (preferred, cross-platform).
    try:
        import psutil  # type: ignore

        return psutil.virtual_memory().total / (1024**3)
    except Exception:  # noqa: BLE001
        pass

    system = platform.system()
    # 2. Linux — /proc/meminfo.
    if system == "Linux":
        try:
            with open("/proc/meminfo", encoding="utf-8") as fh:
                for line in fh:
                    if line.startswith("MemTotal:"):
                        kb = int(line.split()[1])
                        return kb / (1024**2)
        except (OSError, ValueError):
            return None
    # 3. Windows — GlobalMemoryStatusEx via ctypes.
    if system == "Windows":
        try:
            import ctypes

            class _MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = _MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                return stat.ullTotalPhys / (1024**3)
        except Exception:  # noqa: BLE001
            return None
    # 4. macOS — sysctl hw.memsize.
    if system == "Darwin":
        try:
            out = subprocess.run(
                ["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=5
            )
            if out.returncode == 0:
                return int(out.stdout.strip()) / (1024**3)
        except (subprocess.SubprocessError, ValueError, OSError):
            return None
    return None
