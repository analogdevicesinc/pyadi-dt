"""AD9084 + VPK180 board fixups, applied to lopper's Linux DTS."""

from adidt.xsa.build.board_fixups import apply_board_fixups

LINUX_DTS = """/ {
\tamba_pl: amba_pl {
\t\trx_apollo_tpl_core_adc_tpl_core: ad_ip_jesd204_tpl_adc@a4a10000 { };
\t\ttx_apollo_tpl_core_dac_tpl_core: ad_ip_jesd204_tpl_dac@a4b10000 { };
\t};
};
"""


def test_tpl_cores_take_the_kernel_tree_names(tmp_path):
    """cf_axi_adc/dds name the IIO device after the node (pyadi-iio uses it)."""
    linux_dts = tmp_path / "linux.dts"
    linux_dts.write_text(LINUX_DTS)
    apply_board_fixups("ad9084_vpk180", tmp_path, linux_dts)
    text = linux_dts.read_text()
    assert "rx_apollo_tpl_core_adc_tpl_core: axi-ad9084-rx-hpc@a4a10000" in text
    assert "tx_apollo_tpl_core_dac_tpl_core: axi-ad9084-tx-hpc@a4b10000" in text
    assert "ad_ip_jesd204_tpl" not in text


def test_without_a_dts_the_sdtgen_pl_dtsi_is_fixed(tmp_path):
    (tmp_path / "pl.dtsi").write_text(LINUX_DTS)
    apply_board_fixups("ad9084_vpk180", tmp_path)
    assert "axi-ad9084-rx-hpc@a4a10000" in (tmp_path / "pl.dtsi").read_text()
