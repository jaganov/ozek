"""Host metrics for the dashboard (macOS-first, best-effort elsewhere)."""

from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Optional


def total_memory_bytes() -> int:
    try:
        if platform.system() == "Darwin":
            out = subprocess.run(
                ["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=2
            ).stdout.strip()
            return int(out)
        return int(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES"))
    except Exception:  # noqa: BLE001
        return 0


def _darwin_used_memory() -> Optional[int]:
    """Approximate Activity Monitor "Memory Used" (app + wired + compressed)."""
    try:
        out = subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=2).stdout
    except Exception:  # noqa: BLE001
        return None
    m = re.search(r"page size of (\d+) bytes", out)
    page = int(m.group(1)) if m else 16384
    pages: dict[str, int] = {}
    for line in out.splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        v = v.strip().rstrip(".")
        if v.isdigit():
            pages[k.strip()] = int(v)
    app = pages.get("Anonymous pages", 0) - pages.get("Pages purgeable", 0)
    wired = pages.get("Pages wired down", 0)
    compressed = pages.get("Pages occupied by compressor", 0)
    if not (app or wired):
        return None
    return max(0, (app + wired + compressed) * page)


def chip_name() -> str:
    try:
        if platform.system() == "Darwin":
            return subprocess.run(
                ["sysctl", "-n", "machdep.cpu.brand_string"],
                capture_output=True,
                text=True,
                timeout=2,
            ).stdout.strip()
    except Exception:  # noqa: BLE001
        pass
    return platform.processor() or platform.machine()


def disk_usage(path: Path) -> dict[str, int]:
    p = path
    while not p.exists() and p != p.parent:
        p = p.parent
    try:
        u = shutil.disk_usage(p)
        return {"total": u.total, "used": u.used, "free": u.free}
    except OSError:
        return {"total": 0, "used": 0, "free": 0}


def system_info(models_dir: Path) -> dict[str, Any]:
    total = total_memory_bytes()
    used = _darwin_used_memory() if platform.system() == "Darwin" else None
    return {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "chip": chip_name(),
        "python": platform.python_version(),
        "memory_total": total,
        "memory_used": used,
        "disk": disk_usage(models_dir),
        "models_dir": str(models_dir),
    }
