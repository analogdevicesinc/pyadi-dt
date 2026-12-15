"""Board-level fixups for sdtgen-generated base DTS files.

sdtgen produces a base DTS from the XSA hardware description, but some
boards require post-generation corrections that cannot be derived from the
XSA alone (e.g. external PHY configuration, board-specific node naming).

Each fixup function operates on the ``pl.dtsi`` file inside the sdtgen
``base_dir`` and is keyed to a profile name so it only runs for the
matching hardware combination.
"""

from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger(__name__)

# Registry: profile name -> list of fixup callables
_FIXUP_REGISTRY: dict[str, list] = {}


def register_fixup(profile: str):
    """Decorator to register a fixup function for a given profile name."""

    def decorator(fn):
        _FIXUP_REGISTRY.setdefault(profile, []).append(fn)
        return fn

    return decorator


def apply_board_fixups(
    profile: str | None, base_dir: Path, dts: Path | None = None
) -> None:
    """Apply all registered board fixups for the given profile.

    Args:
        profile: The active profile name (e.g. ``"ad9084_vcu118"``).
            When ``None``, no fixups are applied.
        base_dir: The sdtgen output directory containing ``pl.dtsi``.
        dts: The file to fix instead of ``base_dir/pl.dtsi``. On the lopper
            path the base tree is lopper's single Linux DTS, which no longer
            reads ``pl.dtsi``.
    """
    if profile is None:
        return

    fixups = _FIXUP_REGISTRY.get(profile, [])
    if not fixups:
        return

    pl_dtsi = Path(dts) if dts is not None else base_dir / "pl.dtsi"
    if not pl_dtsi.exists():
        logger.warning("board_fixups: %s not found, skipping fixups", pl_dtsi)
        return

    content = pl_dtsi.read_text()

    for fn in fixups:
        content = fn(content, pl_dtsi)

    pl_dtsi.write_text(content)
    logger.info("Applied %d board fixup(s) for profile '%s'", len(fixups), profile)


# ---------------------------------------------------------------------------
# Platform board IO (what the carrier board defines, whatever the design)
# ---------------------------------------------------------------------------

# The XSA describes the PS but not how the carrier wires it. Taken from the kernel's
# board devicetree (arch/arm64/boot/dts/xilinx/versal-vpk180-revA.dts), which ADI's
# reference devicetrees include.  USB matters most: without dr_mode = "host" the
# controller comes up as OTG, Kuiper starts its USB gadget (ttyGS0, iio_ffs) and,
# with no USB host attached, the serial console getty and the network iiod break.
_PLATFORM_BOARD_IO: dict[str, str] = {
    "vpk180": r'''
&usb0 { status = "okay"; };
&dwc3_0 { /* USB 2.0 host */
	status = "okay";
	dr_mode = "host";
	maximum-speed = "high-speed";
	snps,dis_u2_susphy_quirk;
	snps,dis_u3_susphy_quirk;
	snps,usb3_lpm_capable;
};
&sdhci1 {
	status = "okay";
	xlnx,mio-bank = <1>;
	no-1-8-v;
	clk-phase-sd-hs = <111>, <48>;
	clk-phase-uhs-sdr25 = <114>, <48>;
	clk-phase-uhs-ddr50 = <126>, <36>;
};
&i2c1 {
	status = "okay";
	clock-frequency = <100000>;
	adidt_vpk180_eeprom: eeprom@54 { /* u34 - m24128 16kB */
		compatible = "st,24c128", "atmel,24c128";
		reg = <0x54>;
	};
};
&gem0 {
	status = "okay";
	phy-handle = <&adidt_vpk180_phy1>; /* u198 */
	phy-mode = "rgmii-id";
	mdio {
		#address-cells = <1>;
		#size-cells = <0>;
		adidt_vpk180_phy1: phy@1 {
			#phy-cells = <1>;
			compatible = "ethernet-phy-id2000.a231";
			reg = <1>;
			ti,rx-internal-delay = <0xb>;
			ti,tx-internal-delay = <0xa>;
			ti,fifo-depth = <1>;
			ti,dp83867-rxctrl-strap-quirk;
		};
	};
};
''',
}


def apply_platform_board_io(platform: str | None, dts_path: Path) -> bool:
    """Append the carrier board's IO settings for *platform* to the base DTS *dts_path*.

    Idempotent (marked by a comment). Returns whether the platform has board IO.
    """
    fragment = _PLATFORM_BOARD_IO.get(platform or "")
    if fragment is None:
        return False
    marker = f"/* pyadi-dt {platform} board IO */"
    text = dts_path.read_text()
    if marker not in text:
        dts_path.write_text(text.rstrip("\n") + "\n\n" + marker + fragment)
        logger.info("Applied %s board IO to %s", platform, dts_path)
    return True


# ---------------------------------------------------------------------------
# VCU118 Ethernet fixups
# ---------------------------------------------------------------------------


@register_fixup("ad9084_vcu118")
def _fix_vcu118_ethernet(content: str, pl_dtsi: Path) -> str:
    """Fix Ethernet bindings in sdtgen-generated pl.dtsi for VCU118.

    sdtgen generates several incorrect/incomplete properties for the AXI
    Ethernet node compared to the working vcu118.dtsi reference:

    1. PHY address: sdtgen reports internal PCS at MDIO addr 1 via
       pcs-handle; VCU118 has an external TI DP83867 at MDIO addr 3.
    2. Missing clocks property: AXI Ethernet requires
       ``clocks = <&clk_bus_0>`` for the AXI bus clock.
    3. ``managed = "in-band-status"``: sdtgen adds this but the reference
       DTS uses standard PHY polling.
    4. interrupt-names mismatch: sdtgen lists DMA interrupt names that
       belong to the DMA node, not the Ethernet node.
    """
    # 1. Fix pcs-handle -> phy-handle pointing to external PHY label
    content = content.replace(
        "pcs-handle = <&axi_ethernet_0phy1>;",
        "phy-handle = <&phy1>;",
    )

    # 2. Remove managed = "in-band-status" (standard PHY polling is correct)
    content = content.replace(
        '\t\t\tmanaged = "in-band-status";\n',
        "",
    )

    # 3. Fix interrupt-names: drop the DMA interrupt names (wrong node)
    content = content.replace(
        'interrupt-names = "interrupt" , "mm2s_introut" , "s2mm_introut";',
        'interrupt-names = "interrupt";',
    )

    # 4. Add missing clocks property after the reg line of the Ethernet node
    eth_reg_line = "\t\t\treg = <0x40c00000 0x40000>;"
    clocks_line = "\t\t\tclocks = <&clk_bus_0>;"
    eth_clocks_anchor = eth_reg_line + "\n" + clocks_line
    if eth_reg_line in content and eth_clocks_anchor not in content:
        content = content.replace(
            eth_reg_line,
            eth_clocks_anchor,
        )

    # 5. Replace minimal sdtgen PHY stub (address 1) with real DP83867
    old_mdio = (
        "\t\t\taxi_ethernet_0_mdio: mdio {\n"
        "\t\t\t\t#address-cells = <1>;\n"
        "\t\t\t\t#size-cells = <0>;\n"
        "\t\t\t\taxi_ethernet_0phy1: phy@1 {\n"
        '\t\t\t\t\tdevice_type = "ethernet-phy";\n'
        "\t\t\t\t\treg = <1>;\n"
        "\t\t\t\t};\n"
        "\t\t\t};"
    )
    new_mdio = (
        "\t\t\taxi_ethernet_0_mdio: mdio {\n"
        "\t\t\t\t#address-cells = <1>;\n"
        "\t\t\t\t#size-cells = <0>;\n"
        "\t\t\t\tphy1: phy@3 {\n"
        "\t\t\t\t\treg = <3>;\n"
        '\t\t\t\t\tdevice_type = "ethernet-phy";\n'
        "\t\t\t\t\tti,sgmii-ref-clock-output-enable;\n"
        "\t\t\t\t\tti,dp83867-rxctrl-strap-quirk;\n"
        "\t\t\t\t\tti,rx-internal-delay = <0x8>;\n"
        "\t\t\t\t\tti,tx-internal-delay = <0xa>;\n"
        "\t\t\t\t\tti,fifo-depth = <0x1>;\n"
        "\t\t\t\t};\n"
        "\t\t\t};"
    )
    if old_mdio in content:
        content = content.replace(old_mdio, new_mdio)
        logger.info("Applied VCU118 Ethernet PHY fix to %s", pl_dtsi)
    else:
        logger.warning("VCU118 Ethernet PHY fix — pattern not found in %s", pl_dtsi)

    return content


# ---------------------------------------------------------------------------
# VCU118 IIO node name fixups
# ---------------------------------------------------------------------------


@register_fixup("adrv937x_zc706")
def _fix_adrv9371_iio_names(content: str, pl_dtsi: Path) -> str:
    """Keep primary RX and observation IIO devices distinguishable."""
    for old, new in (
        ("ad_ip_jesd204_tpl_adc@44a00000", "axi-ad9371-rx-hpc@44a00000"),
        ("ad_ip_jesd204_tpl_adc@44a08000", "axi-ad9371-rx-obs-hpc@44a08000"),
        ("ad_ip_jesd204_tpl_dac@44a04000", "axi-ad9371-tx-hpc@44a04000"),
    ):
        content = content.replace(old, new)
    return content


@register_fixup("ad9084_vcu118")
def _fix_vcu118_iio_names(content: str, pl_dtsi: Path) -> str:
    """Rename sdtgen TPL node names to match ADI reference naming.

    sdtgen uses generic Xilinx IP names (``ad_ip_jesd204_tpl_adc`` /
    ``_dac``) for the JESD204 TPL cores.  The Linux IIO driver sets
    ``indio_dev->name`` from the OF node name, so pyadi-iio expects the
    ADI reference naming convention.
    """
    renames = [
        ("ad_ip_jesd204_tpl_adc@44a10000", "axi-ad9084-rx-hpc@44a10000"),
        ("ad_ip_jesd204_tpl_adc@44ab0000", "axi-ad9084b-rx-b@44ab0000"),
        ("ad_ip_jesd204_tpl_dac@44b10000", "axi-ad9084-tx-hpc@44b10000"),
        ("ad_ip_jesd204_tpl_dac@44bb0000", "axi-ad9084b-tx-b@44bb0000"),
    ]

    applied = []
    for old, new in renames:
        if old in content:
            content = content.replace(old, new)
            applied.append(f"{old} -> {new}")

    if applied:
        logger.info(
            "Applied VCU118 IIO name fixes to %s: %s",
            pl_dtsi,
            "; ".join(applied),
        )

    return content


@register_fixup("ad9084_vpk180")
def _fix_vpk180_iio_names(content: str, pl_dtsi: Path) -> str:
    """Name the AD9084 TPL cores as the 2026.1 kernel tree does.

    cf_axi_adc / cf_axi_dds name the IIO device after the DT node; sdtgen
    names it after the IP (``ad_ip_jesd204_tpl_adc``), while the kernel's
    ``versal-vpk180-reva-ad9084.dts`` and pyadi-iio use
    ``axi-ad9084-rx-hpc`` / ``axi-ad9084-tx-hpc``.
    """
    for old, new in (
        ("ad_ip_jesd204_tpl_adc@a4a10000", "axi-ad9084-rx-hpc@a4a10000"),
        ("ad_ip_jesd204_tpl_dac@a4b10000", "axi-ad9084-tx-hpc@a4b10000"),
    ):
        content = content.replace(old, new)
    return content


@register_fixup("adrv9009_zu11eg")
def _fix_zu11eg_board_io(content: str, pl_dtsi: Path) -> str:
    """Supply Rev.B carrier PHY/reference clocks and the stock SD DMA policy.

    XSA describes PS configuration but not the external PHYs/oscillators.
    The ADI reference board leaves the SMMU disabled; enabling translated SD
    DMA with this production handoff produces invalid ADMA addresses.
    """
    for old, new in (
        ("ad_ip_jesd204_tpl_adc@84a00000", "axi-adrv9009-rx-hpc@84a00000"),
        ("ad_ip_jesd204_tpl_adc@84a08000", "axi-adrv9009-rx-obs-hpc@84a08000"),
        ("ad_ip_jesd204_tpl_dac@84a04000", "axi-adrv9009-tx-hpc@84a04000"),
    ):
        content = content.replace(old, new)
    pcw = pl_dtsi.parent / "pcw.dtsi"
    marker = "/* pyadi-dt ZU11EG Rev.B carrier IO */"
    text = pcw.read_text()
    if marker not in text:
        text += r'''
/* pyadi-dt ZU11EG Rev.B carrier IO */
&smmu { status = "disabled"; };
&gic_r5 { status = "disabled"; };
&sdhci1 { bus-width = <4>; disable-wp; no-1-8-v; };
/ {
    aliases { mmc0 = &sdhci1; };
    adidt_gtr_ref1: adidt-gtr-ref1 {
        compatible = "fixed-clock"; #clock-cells = <0>;
        clock-frequency = <125000000>;
    };
    adidt_gtr_ref2: adidt-gtr-ref2 {
        compatible = "fixed-clock"; #clock-cells = <0>;
        clock-frequency = <27000000>;
    };
    adidt_gtr_ref3: adidt-gtr-ref3 {
        compatible = "fixed-clock"; #clock-cells = <0>;
        clock-frequency = <26000000>;
    };
};
&psgtr {
    clocks = <&adidt_gtr_ref1>, <&adidt_gtr_ref2>, <&adidt_gtr_ref3>;
    clock-names = "ref1", "ref2", "ref3";
};
&gem3 {
    phy-handle = <&adidt_phy0>;
    adidt_phy0: ethernet-phy@0 {
        reg = <0>;
        marvell,reg-init = <3 16 0xff00 0x1e 3 17 0xfff0 0>;
        reset-gpios = <&gpio 25 1>;
    };
    adidt_phy1: ethernet-phy@1 {
        reg = <1>;
        reset-gpios = <&gpio 31 1>;
    };
};
&gem0 {
    phy-handle = <&adidt_phy1>;
    phys = <&psgtr 0 8 0 1>;
    mdiobus-connected = <&gem3>;
};
'''
        pcw.write_text(text)
    return content
