"""Driver probe failures in dmesg fail a hardware test, in every kernel's wording."""

import pytest

from test.hw.hw_helpers import assert_no_probe_errors


@pytest.mark.parametrize(
    "line",
    [
        # Kernel 5.x/6.1
        "[    3.1] ad9081: probe of spi1.0 failed with error -22",
        # Kernel 6.12 (VPK180, 2026.1 boot set)
        "[    2.286961] adf4382 spi2.0: probe with driver adf4382 failed with error -22",
    ],
)
def test_probe_failure_is_reported(line):
    with pytest.raises(AssertionError, match="Driver probe errors"):
        assert_no_probe_errors(f"[    0.0] Booting Linux\n{line}\n")


def test_clean_dmesg_passes():
    assert_no_probe_errors("[    2.2] hmc7044 spi2.1: PLL1: Locked\n")
