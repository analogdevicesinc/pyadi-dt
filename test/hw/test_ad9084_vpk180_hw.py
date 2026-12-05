"""AD9084 + VPK180 hardware test (Versal, SD boot, system-controller reset).

The VPK180 has no SD mux, so this test does **not** boot a generated DTB:
overwriting the card's verified ``system.dtb`` with an untested tree could
leave the board without Linux, and nothing automated could restore it.
Instead the board boots its own ADI 2026.1 boot set
(``versal_apollo/versal-vpk180-reva-ad9084``) and the test:

1. generates the device tree from the HDL 2026.1.0 XSA with
   :class:`~adidt.xsa.pipeline.XsaPipeline` (``ad9084_vpk180`` profile,
   ``linux_dt="lopper"``, the path verified on this rig in PR #144);
2. reads the tree the kernel booted (``/sys/firmware/fdt``) and requires
   every ADI device node in it to exist in the generated tree at the same
   address with the same ``adi,*`` properties (:mod:`test.hw._dt_compare`);
3. checks the running system: clean dmesg, the AD9084 IIO devices, both
   JESD204 links in DATA, HMC7044 PLL1 and PLL2 locked, and a real RX
   capture.

``BootVPK180`` owns power: Board 4 (card) before Board 3 (carrier), the
Versal restarted through the system controller, never power-cycled.
"""

from __future__ import annotations

import base64
import os
import subprocess
from pathlib import Path

import pytest

if not (os.environ.get("LG_COORDINATOR") or os.environ.get("LG_ENV")):
    pytest.skip(
        "set LG_COORDINATOR or LG_ENV for the AD9084 + VPK180 hardware test"
        " (see .env.example)",
        allow_module_level=True,
    )

from test.hw._dt_compare import adi_differences  # noqa: E402
from test.hw.hw_helpers import (  # noqa: E402
    DEFAULT_OUT_DIR,
    assert_jesd_links_data,
    assert_no_kernel_faults,
    assert_no_probe_errors,
    assert_rx_capture_valid,
    collect_dmesg,
    kuiper_release_override,
    open_iio_context,
    shell_out,
)

# Coordinator place tags (daughter-board, carrier), in that order.
LG_FEATURES = ("ad9084", "vpk180")

XSA = Path(__file__).parent / "xsa" / "ref_data" / "system_top_ad9084_vpk180.xsa"
PROFILE = "ad9084_vpk180"

# IIO devices of the booted 2026.1 design (HOSTS.md, verified 2026-11-30).
IIO_REQUIRED = ("axi-ad9084-rx-hpc", "axi-ad9084-tx-hpc", "hmc7044")

# Differences from the booted tree that are deliberate:
TOLERATED = (
    # Exports AD9084 GPIOs to sysfs; optional, not needed by the drivers.
    "adi,ad9084@0:adi,gpio-exports",
    # Legacy DMAC channel description; axi-dmac reads it from the IP's
    # own configuration registers.
    "adi,axi-dmac-1.00.a@bc420000/adi,channels",
    "adi,axi-dmac-1.00.a@bc430000/adi,channels",
)


def _dtb_to_dts(dtb: Path) -> str:
    return subprocess.run(
        ["dtc", "-q", "-I", "dtb", "-O", "dts", str(dtb)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def _generated_dtb(out_dir: Path) -> Path:
    from adidt.xsa.pipeline import XsaPipeline

    assert XSA.is_file(), f"XSA fixture missing: {XSA}"
    result = XsaPipeline().run(
        XSA,
        {},
        out_dir,
        profile=PROFILE,
        linux_dt="lopper",
        sdtgen_timeout=600,
        emit_report=False,
        emit_clock_graphs=False,
        emit_wiring_graph=False,
    )
    dtb = Path(result["merged"]).with_suffix(".dtb")
    assert dtb.is_file(), f"pipeline did not compile the merged tree: {dtb}"
    return dtb


def _booted_dtb(shell, path: Path) -> Path:
    """Copy the flattened tree the kernel booted with off the board."""
    encoded = shell_out(shell, "base64 /sys/firmware/fdt", timeout=120)
    path.write_bytes(base64.b64decode("".join(encoded.split())))
    assert path.read_bytes()[:4] == b"\xd0\x0d\xfe\xed", "not a flattened device tree"
    return path


def _hmc7044_status(shell) -> str:
    return shell_out(
        shell,
        "for d in /sys/bus/iio/devices/iio:device*; do "
        '[ "$(cat $d/name)" = hmc7044 ] && '
        'cat "/sys/kernel/debug/iio/${d##*/}/status"; done; true',
    )


@pytest.mark.lg_feature(list(LG_FEATURES))
def test_ad9084_vpk180_hw(board, tmp_path):
    """Boot the card's own tree; hold the generated tree and the system to it."""
    if kuiper_release_override():
        pytest.skip("no Kuiper release flow for this design (PDI-only boot files)")
    out_dir = DEFAULT_OUT_DIR / "ad9084_vpk180"
    out_dir.mkdir(parents=True, exist_ok=True)

    # Generate before booting so a pipeline failure never holds the board.
    generated = _dtb_to_dts(_generated_dtb(tmp_path / "generated"))
    (out_dir / "generated.dts").write_text(generated)

    board.transition("shell")
    shell = board.target_shell
    print(shell_out(shell, "uname -a; cat /proc/device-tree/model; echo"))

    booted = _dtb_to_dts(_booted_dtb(shell, tmp_path / "booted.dtb"))
    (out_dir / "booted.dts").write_text(booted)
    differences = adi_differences(booted, generated, TOLERATED)
    assert not differences, "generated tree differs from the booted one:\n" + "\n".join(
        differences
    )

    dmesg_txt = collect_dmesg(
        shell,
        out_dir,
        label="ad9084_vpk180",
        grep_pattern="ad9084|hmc7044|adf4030|adf4382|jesd|axi-dmac|probe|fail|error",
    )
    assert_no_kernel_faults(dmesg_txt)
    assert_no_probe_errors(dmesg_txt)

    names = set(shell_out(shell, "cat /sys/bus/iio/devices/iio:device*/name").split())
    missing = [name for name in IIO_REQUIRED if name not in names]
    assert not missing, f"IIO devices missing: {missing}; found {sorted(names)}"

    assert_jesd_links_data(shell, context="ad9084_vpk180")

    status = _hmc7044_status(shell)
    print(status)
    assert "PLL1 & PLL2 Locked" in status, f"HMC7044 not locked:\n{status}"

    ctx, _ = open_iio_context(shell)
    assert_rx_capture_valid(ctx, ("axi-ad9084-rx-hpc",), context="ad9084_vpk180")
