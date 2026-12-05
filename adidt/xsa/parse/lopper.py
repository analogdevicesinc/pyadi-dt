"""Wrapper for lopper: turn sdtgen's system device tree into a Linux devicetree.

sdtgen describes the whole device (every processor, the PL, the platform firmware) as a
*system* device tree. Linux needs the view of one processor domain: its CPUs, its interrupt
controller (interrupts routed through sdtgen's ``imux`` resolved to the APU GIC), only the
peripherals that domain owns. lopper's ``gen_domain_dts`` assist produces that view; it is
the tool AMD's flow (and PetaLinux/Yocto) uses for this step.

pyadi-dt's own regex normalisation of sdtgen output (see ``sdtgen.py``) covers ZynqMP; on
Versal the result does not boot (missing CPU nodes, GIC dependency cycle, hang in early boot),
so Versal goes through lopper.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess  # nosec B404
from pathlib import Path

from ..exceptions import LopperError, LopperNotFoundError

# Linux processor domain and lop file (interrupt mapping) per platform family
_VERSAL_A72 = ("psv_cortexa72_0", "lop-a72-imux.dts")
_ZYNQMP_A53 = ("psu_cortexa53_0", "lop-a53-imux.dts")
_DOMAINS = {
    "vpk180": _VERSAL_A72,
    "vck190": _VERSAL_A72,
    "zcu102": _ZYNQMP_A53,
}


class LopperRunner:
    """Runs ``lopper ... -- gen_domain_dts <domain> linux_dt`` on an sdtgen output."""

    def __init__(self, binary: str | None = None, lops_dir: Path | None = None):
        self.binary = binary or os.environ.get("LOPPER", "lopper")
        self._lops_dir = Path(lops_dir) if lops_dir else None

    @staticmethod
    def is_available(binary: str | None = None) -> bool:
        return shutil.which(binary or os.environ.get("LOPPER", "lopper")) is not None

    @staticmethod
    def domain_for(platform: str) -> tuple[str, str]:
        """``(domain, lop file)`` for ``platform`` (e.g. ``"vpk180"``)."""
        try:
            return _DOMAINS[platform]
        except KeyError:
            raise LopperError(f"no Linux domain known for platform {platform!r}") from None

    def lops_dir(self) -> Path:
        """Directory of lopper's bundled lop files (``LOPPER_LOPS`` overrides)."""
        if self._lops_dir:
            return self._lops_dir
        env = os.environ.get("LOPPER_LOPS")
        if env:
            return Path(env)
        spec = importlib.util.find_spec("lopper")
        if spec and spec.origin:
            return Path(spec.origin).parent / "lops"
        raise LopperNotFoundError(
            "lopper's lop files not found: install lopper (pip install lopper) in this Python "
            "environment or set LOPPER_LOPS"
        )

    def run(
        self,
        system_top: Path,
        output_dir: Path,
        platform: str,
        output_name: str = "linux.dts",
        timeout: int = 300,
    ) -> Path:
        """Write the Linux devicetree of ``platform``'s APU domain; return its path.

        Args:
            system_top: ``system-top.dts`` of an sdtgen output, without pyadi-dt's
                normalisation (lopper resolves ``imux`` and the CPU clusters itself).
            output_dir: Where the Linux devicetree is written (created if missing).
            platform: Platform name, e.g. ``"vpk180"`` (selects the processor domain).

        Raises:
            LopperNotFoundError: lopper is not installed.
            LopperError: lopper failed or wrote no output.
        """
        if not self.is_available(self.binary):
            raise LopperNotFoundError(
                f"{self.binary!r} not found on PATH: lopper is needed to build a Linux "
                f"devicetree for {platform} (pip install lopper)"
            )
        domain, lop = self.domain_for(platform)
        lop_path = self.lops_dir() / lop
        if not lop_path.exists():
            raise LopperNotFoundError(f"lop file not found: {lop_path}")
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        out = output_dir / output_name
        # --symbols: gen_domain_dts needs /__symbols__; -f: overwrite
        cmd = [self.binary, "-f", "--enhanced", "--symbols", "-O", str(output_dir),
               "-i", str(lop_path), str(system_top), str(out),
               "--", "gen_domain_dts", domain, "linux_dt"]
        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,  # nosec B603
                                    cwd=str(Path(system_top).parent))
        except subprocess.TimeoutExpired:
            raise LopperError(f"lopper timed out after {timeout}s") from None
        log = f"{result.stdout}\n{result.stderr}"
        # lopper exits 0 even when an assist fails; its warnings are the only signal
        failed = [line for line in log.splitlines() if "assist" in line and "failed" in line]
        # "[ERROR]: could not load assist: ...: No module named 'ruamel'" is the
        # cause of an exit with no output; name it rather than "no output".
        failed += [line.strip() for line in log.splitlines()
                   if line.lstrip().startswith("[ERROR]") and line.strip() not in failed]
        if result.returncode != 0 or failed or not out.exists():
            raise LopperError(
                f"lopper failed (exit {result.returncode}) for domain {domain}: "
                + ("; ".join(failed) if failed else "no output"),
                stderr=log,
            )
        return out
