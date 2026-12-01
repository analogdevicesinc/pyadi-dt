"""AD9084 board builder (HMC7044 + ADF4382 + dual-link AD9084).

Handles the AD9084 "apollo" dual-link design with HMC7044 clock distribution,
optional ADF4382 PLL, HSCI, and per-link JESD204 device clocks.
Topology match: converter IP ``axi_ad9084``.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from ...platforms import platform_info
from ....model.board_model import (
    BoardModel,
    ComponentModel,
    FpgaConfig,
    JesdLinkModel,
)
from ....devices.clocks import ADF4030, ADF4030Channel, ADF4382, HMC7044, ClockChannel
from ....devices.converters import AD9084
from ...._utils import coerce_board_int
from ....devices.fpga_ip import (
    build_adxcvr_ctx,
    build_jesd204_overlay_ctx,
    build_tpl_core_ctx,
)
from ....model.renderer import BoardModelRenderer
from ...parse.topology import XsaTopology


# Versal: the JESD204 PHY is a GT wizard (no ADXCVR), link and lane clocks are fixed clocks
_VERSAL_PLATFORMS = {"vpk180", "vck190"}


class AD9084Builder:
    """Board builder for AD9084 dual-link designs."""

    def matches(self, topology: XsaTopology, cfg: dict[str, Any]) -> bool:
        return any(c.ip_type == "axi_ad9084" for c in topology.converters)

    def build_nodes(
        self,
        node_builder: Any,
        topology: XsaTopology,
        cfg: dict[str, Any],
        ps_clk_label: str,
        ps_clk_index: int | None,
        gpio_label: str,
    ) -> list[str]:
        model = self.build_model(topology, cfg, ps_clk_label, ps_clk_index, gpio_label)
        rendered = BoardModelRenderer().render(model)
        nodes: list[str] = []
        nodes.extend(rendered["converters"])
        nodes.extend(rendered["jesd204_rx"])
        nodes.extend(rendered["jesd204_tx"])
        return nodes

    def build_model(
        self,
        topology: XsaTopology,
        cfg: dict[str, Any],
        ps_clk_label: str,
        ps_clk_index: int | None,
        gpio_label: str,
    ) -> BoardModel:
        """Construct a :class:`BoardModel` for an AD9084 dual-link design."""
        platform = topology.inferred_platform()

        jesd_cfg = cfg.get("jesd", {})
        rx_cfg = jesd_cfg.get("rx", {})
        tx_cfg = jesd_cfg.get("tx", {})
        rx_f = int(rx_cfg.get("F", 6))
        rx_k = int(rx_cfg.get("K", 32))
        tx_f = int(tx_cfg.get("F", 6))
        tx_k = int(tx_cfg.get("K", 32))
        clock_cfg = deepcopy(cfg.get("clock", {}))
        board_cfg = deepcopy(cfg.get("ad9084_board", {}))

        # Per-link device_clk from clock config
        rx_dev_clk_label = str(clock_cfg.get("rx_device_clk_label", "axi_hsci_clkgen"))
        rx_dev_clk_index = clock_cfg.get("rx_device_clk_index", 0)
        tx_dev_clk_label = str(clock_cfg.get("tx_device_clk_label", rx_dev_clk_label))
        tx_dev_clk_index = clock_cfg.get("tx_device_clk_index", rx_dev_clk_index)
        rx_b_dev_clk_index = clock_cfg.get("rx_b_device_clk_index", rx_dev_clk_index)
        tx_b_dev_clk_index = clock_cfg.get("tx_b_device_clk_index", tx_dev_clk_index)

        # XCVR PLL selection (defaults for VCU118 GTY)
        rx_sys_clk_select = int(board_cfg.get("rx_sys_clk_select", 3))
        tx_sys_clk_select = int(board_cfg.get("tx_sys_clk_select", 3))
        rx_out_clk_select = int(board_cfg.get("rx_out_clk_select", 4))
        tx_out_clk_select = int(board_cfg.get("tx_out_clk_select", 4))

        # JESD204 link IDs for the four links
        rx_a_link_id = int(board_cfg.get("rx_a_link_id", 0))
        rx_b_link_id = int(board_cfg.get("rx_b_link_id", 1))
        tx_a_link_id = int(board_cfg.get("tx_a_link_id", 2))
        tx_b_link_id = int(board_cfg.get("tx_b_link_id", 3))

        # SPI configuration
        converter_spi = str(board_cfg.get("converter_spi", "axi_spi_2"))
        converter_cs = int(board_cfg.get("converter_cs", 0))
        clock_spi = str(board_cfg.get("clock_spi", "axi_spi"))
        hmc7044_cs = int(board_cfg.get("hmc7044_cs", 0))

        # HMC7044 configuration
        vcxo_hz = int(board_cfg.get("vcxo_hz", 125_000_000))
        pll2_output_hz = int(board_cfg.get("pll2_output_hz", 2_500_000_000))

        # HMC7044 channel index that provides the FPGA reference clock
        fpga_refclk_channel = int(board_cfg.get("fpga_refclk_channel", 10))

        # Firmware / profile
        firmware_name = board_cfg.get("firmware_name")
        reset_gpio = board_cfg.get("reset_gpio")
        # GPIO controller of the reset lines (e.g. ``axi_gpio`` on VPK180)
        gpio_label = str(board_cfg.get("gpio_label", gpio_label))

        # Versal designs: fixed-clock link/lane clocks instead of ADXCVR outputs, PHY resets
        # through GPIOs (``rx_phy_reset_gpios`` / ``tx_phy_reset_gpios``: property -> line).
        fixed_link_clocks = bool(
            board_cfg.get("fixed_link_clocks", platform in _VERSAL_PLATFORMS)
        )
        # One AXI JESD204 core per direction carrying the links of both sides (NUM_LINKS=2):
        # the side B link ids are announced by the converter without a side B core.
        shared_side_b_links = bool(board_cfg.get("shared_side_b_links", False))

        # --- Categorise JESD instances from topology ---
        rx_a_jesd = rx_b_jesd = tx_a_jesd = tx_b_jesd = None
        for j in topology.jesd204_rx:
            n = j.name.lower()
            if "_b_" in n or n.startswith("axi_apollo_rx_b"):
                rx_b_jesd = j
            else:
                rx_a_jesd = j
        for j in topology.jesd204_tx:
            n = j.name.lower()
            if "_b_" in n or n.startswith("axi_apollo_tx_b"):
                tx_b_jesd = j
            else:
                tx_a_jesd = j

        # --- Build link descriptors ---
        _links = []
        for jesd, direction, variant, link_id, sys_sel, out_sel in [
            (
                rx_a_jesd,
                "rx",
                "",
                rx_a_link_id,
                rx_sys_clk_select,
                rx_out_clk_select,
            ),
            (
                rx_b_jesd,
                "rx",
                "_b",
                rx_b_link_id,
                rx_sys_clk_select,
                rx_out_clk_select,
            ),
            (
                tx_a_jesd,
                "tx",
                "",
                tx_a_link_id,
                tx_sys_clk_select,
                tx_out_clk_select,
            ),
            (
                tx_b_jesd,
                "tx",
                "_b",
                tx_b_link_id,
                tx_sys_clk_select,
                tx_out_clk_select,
            ),
        ]:
            if jesd is None:
                continue
            prefix = jesd.name.replace(f"_jesd_{direction}_axi", "")
            jesd_label = jesd.name.replace("-", "_")
            xcvr_label = f"{prefix}_xcvr"
            dma_label = f"{prefix}_dma"
            if direction == "rx":
                if variant:
                    tpl_label = "rx_b_apollo_tpl_core_adc_tpl_core"
                else:
                    tpl_label = "rx_apollo_tpl_core_adc_tpl_core"
                tpl_compatible = "adi,axi-ad9081-rx-1.0"
            else:
                if variant:
                    tpl_label = "tx_b_apollo_tpl_core_dac_tpl_core"
                else:
                    tpl_label = "tx_apollo_tpl_core_dac_tpl_core"
                tpl_compatible = "adi,axi-ad9081-tx-1.0"
            _links.append(
                {
                    "direction": direction,
                    "variant": variant,
                    "link_id": link_id,
                    "sys_clk_select": sys_sel,
                    "out_clk_select": out_sel,
                    "jesd_label": jesd_label,
                    "xcvr_label": xcvr_label,
                    "dma_label": dma_label,
                    "tpl_label": tpl_label,
                    "tpl_compatible": tpl_compatible,
                }
            )

        ad9084_spi_label = "trx0_ad9084"

        # PS clock string for DMA overlays
        ps_clk_str = (
            f"<&{ps_clk_label}"
            + (f" {ps_clk_index}" if ps_clk_index is not None else "")
            + ">"
        )

        # --- Build JESD link models ---
        jesd_links = []
        for lk in _links:
            direction = lk["direction"]
            variant = lk["variant"]
            is_rx = direction == "rx"
            gt_prefix = "rx" if is_rx else "tx"

            # ADXCVR context (none on Versal: GT wizard PHY with fixed link/lane clocks)
            xcvr_ctx = None if fixed_link_clocks else build_adxcvr_ctx(
                label=lk["xcvr_label"],
                sys_clk_select=lk["sys_clk_select"],
                out_clk_select=lk["out_clk_select"],
                clk_ref=f"hmc7044 {fpga_refclk_channel}",
                use_div40=False,
                div40_clk_ref=None,
                clock_output_names_str=(
                    f'"{gt_prefix}{variant}_gt_clk", "{gt_prefix}{variant}_out_clk"'
                ),
                use_lpm_enable=False,
                jesd_l=None,
                jesd_m=None,
                jesd_s=None,
                jesd204_inputs=f"hmc7044 0 {lk['link_id']}",
                is_rx=is_rx,
            )

            # JESD204 overlay context — 4-clock format
            if is_rx:
                dev_label = rx_dev_clk_label
                dev_idx = rx_b_dev_clk_index if variant else rx_dev_clk_index
            else:
                dev_label = tx_dev_clk_label
                dev_idx = tx_b_dev_clk_index if variant else tx_dev_clk_index

            axi_clk = ps_clk_str
            dev_idx_str = f" {dev_idx}" if dev_idx is not None else ""
            if fixed_link_clocks:
                clocks_str = (
                    f"{axi_clk}, <&{dev_label}{dev_idx_str}>, "
                    f"<&{direction}{variant}_fixed_link_clk>, <&{direction}{variant}_fixed_linerate>"
                )
                clock_names_str = '"s_axi_aclk", "device_clk", "link_clk", "lane_clk"'
                clock_output_name = f"jesd_{direction}{variant}_lane_clk"
                jesd_inputs = f"{dev_label} 0 {lk['link_id']}"
            else:
                clocks_str = (
                    f"{axi_clk}, <&{lk['xcvr_label']} 1>, "
                    f"<&{dev_label}{dev_idx_str}>, <&{lk['xcvr_label']} 0>"
                )
                clock_names_str = '"s_axi_aclk", "link_clk", "device_clk", "lane_clk"'
                clock_output_name = None
                jesd_inputs = f"{lk['xcvr_label']} 0 {lk['link_id']}"

            f_val = rx_f if is_rx else tx_f
            k_val = rx_k if is_rx else tx_k

            jesd_overlay_ctx = build_jesd204_overlay_ctx(
                label=lk["jesd_label"],
                direction=direction,
                clocks_str=clocks_str,
                clock_names_str=clock_names_str,
                clock_output_name=clock_output_name,
                f=f_val,
                k=k_val,
                jesd204_inputs=jesd_inputs,
                converter_resolution=None,
                converters_per_device=None,
                bits_per_sample=None,
                control_bits_per_sample=None,
            )

            # TPL core context
            if direction == "tx":
                sampl_clk_ref = f"{ad9084_spi_label} 1"
                sampl_clk_name = "sampl_clk"
            else:
                sampl_clk_ref = None
                sampl_clk_name = None

            tpl_ctx = build_tpl_core_ctx(
                label=lk["tpl_label"],
                compatible=lk["tpl_compatible"],
                direction=direction,
                dma_label=lk["dma_label"],
                spibus_label=ad9084_spi_label,
                jesd_label=lk["jesd_label"],
                jesd_link_offset=0,
                link_id=lk["link_id"],
                pl_fifo_enable=direction == "tx",
                sampl_clk_ref=sampl_clk_ref,
                sampl_clk_name=sampl_clk_name,
            )

            jesd_links.append(
                JesdLinkModel(
                    direction=direction,
                    jesd_label=lk["jesd_label"],
                    xcvr_label=lk["xcvr_label"],
                    core_label=lk["tpl_label"],
                    dma_label=lk["dma_label"],
                    link_params={"F": f_val, "K": k_val},
                    xcvr_rendered=xcvr_ctx,
                    jesd_overlay_rendered=jesd_overlay_ctx,
                    tpl_core_rendered=tpl_ctx,
                    dma_clocks_str=ps_clk_str,
                )
            )

        # --- Build HMC7044 component ---
        custom_hmc7044_blocks = board_cfg.get("hmc7044_channel_blocks")
        if custom_hmc7044_blocks:
            raw_channels: str | None = "".join(
                _format_nested_block(str(block)) for block in custom_hmc7044_blocks
            )
            channels_map: dict[int, ClockChannel] = {}
        else:
            raw_channels = None
            _default_specs = [
                {"id": 1, "name": "ADF4030_REFIN", "divider": 20, "driver_mode": 2},
                {
                    "id": 3,
                    "name": "ADF4030_BSYNC0",
                    "divider": 256,
                    "driver_mode": 2,
                    "is_sysref": True,
                },
                {"id": 8, "name": "CORE_CLK_TX", "divider": 8, "driver_mode": 2},
                {"id": 9, "name": "CORE_CLK_RX", "divider": 8, "driver_mode": 2},
                {"id": 10, "name": "FPGA_REFCLK", "divider": 8, "driver_mode": 2},
                {"id": 11, "name": "CORE_CLK_RX_B", "divider": 8, "driver_mode": 2},
                {"id": 12, "name": "CORE_CLK_TX_B", "divider": 8, "driver_mode": 2},
                {
                    "id": 13,
                    "name": "FPGA_SYSREF",
                    "divider": 256,
                    "driver_mode": 2,
                    "is_sysref": True,
                },
            ]
            _specs = board_cfg.get("hmc7044_channels", _default_specs)
            channels_map = {spec["id"]: ClockChannel(**spec) for spec in _specs}

        adf4382_cs = board_cfg.get("adf4382_cs")
        clkin0_ref = "clkin_125" if adf4382_cs is not None else None

        # ADF4030 (SYSREF/BSYNC provider of JESD204 subclass 1 designs)
        adf4030_cfg = dict(board_cfg.get("adf4030") or {})
        adf4030 = None
        if adf4030_cfg:
            adf4030 = ADF4030(
                label="adf4030",
                spi_max_hz=int(adf4030_cfg.get("spi_max_hz", 1_000_000)),
                spi_3wire=bool(adf4030_cfg.get("spi_3wire", True)),
                jesd204_max_sysref_hz=int(adf4030_cfg.get("jesd204_max_sysref_hz", 2_000_000)),
                vco_hz=int(adf4030_cfg.get("vco_hz", 2_500_000_000)),
                bsync_hz=int(adf4030_cfg.get("bsync_hz", 9_765_625)),
                autoalign_ref_channel=adf4030_cfg.get("autoalign_ref_channel"),
                autoalign_iterations=adf4030_cfg.get("autoalign_iterations"),
                bsync_secondary_hz=adf4030_cfg.get("bsync_secondary_hz"),
                refin_str=f"<&{adf4030_cfg.get('refin', 'hmc7044 1')}>",
                bsync_channels=[ADF4030Channel(**ch) for ch in adf4030_cfg.get("channels", [])],
            )
        # With an ADF4030 the HMC7044 takes SYSREF from it instead of providing it
        hmc_jesd_inputs = None
        if adf4030 is not None:
            hmc_jesd_inputs = ", ".join(
                f"<&adf4030 0 {lk['link_id']}>" for lk in _links if not lk["variant"]
            )

        hmc7044 = HMC7044(
            label="hmc7044",
            spi_max_hz=int(board_cfg.get("hmc7044_spi_max_hz", 1_000_000)),
            pll1_clkin_frequencies=board_cfg.get(
                "pll1_clkin_frequencies", [vcxo_hz, 10_000_000, 0, 0]
            ),
            vcxo_hz=vcxo_hz,
            pll2_output_hz=pll2_output_hz,
            channels=channels_map,
            raw_channels=raw_channels,
            jesd204_sysref_provider=adf4030 is None,
            jesd204_inputs_str=hmc_jesd_inputs,
            jesd204_max_sysref_hz=int(
                board_cfg.get("jesd204_max_sysref_hz", 2_000_000)
            ),
            pll1_loop_bandwidth_hz=int(board_cfg.get("pll1_loop_bandwidth_hz", 200)),
            pll1_ref_prio_ctrl=board_cfg.get("pll1_ref_prio_ctrl", "0xE1"),
            pll1_ref_autorevert=board_cfg.get("pll1_ref_autorevert", True),
            # null in the profile: property left out, the driver's default applies
            pll1_charge_pump_ua=_opt_int(board_cfg, "pll1_charge_pump_ua", 720),
            pfd1_max_freq_hz=_opt_int(board_cfg, "pfd1_max_freq_hz", 1_000_000),
            sysref_timer_divider=int(board_cfg.get("sysref_timer_divider", 1024)),
            pulse_generator_mode=int(board_cfg.get("pulse_generator_mode", 0)),
            clkin0_buffer_mode=board_cfg.get("clkin0_buffer_mode", "0x07"),
            clkin1_buffer_mode=board_cfg.get("clkin1_buffer_mode", "0x07"),
            oscin_buffer_mode=board_cfg.get("oscin_buffer_mode", "0x15"),
            gpi_controls=board_cfg.get("gpi_controls", [0x00, 0x00, 0x00, 0x00]),
            gpo_controls=board_cfg.get("gpo_controls", [0x37, 0x33, 0x00, 0x00]),
            clkin0_ref=clkin0_ref,
        )
        hmc7044_rendered = hmc7044.render_dt(cs=hmc7044_cs)

        # --- Build components list ---
        # ADF4382 + HMC7044 share the same SPI bus.
        # ADF4382 must appear before HMC7044 for correct probe ordering.
        components: list[ComponentModel] = []

        if adf4382_cs is not None:
            adf4382_freq = int(
                clock_cfg.get("adf4382_output_frequency", 20_000_000_000)
            )
            adf4382 = ADF4382(
                label="adf4382",
                spi_max_hz=int(board_cfg.get("adf4382_spi_max_hz", 1_000_000)),
                spi_3wire=True,
                power_up_frequency=adf4382_freq,
                clks_str=f"<&{board_cfg.get('adf4382_ref_clk', 'hmc7044 1')}>",
                clock_output_names_str='"adf4382_out_clk"',
            )
            components.append(
                ComponentModel(
                    role="clock_pll",
                    part="adf4382",
                    spi_bus=clock_spi,
                    spi_cs=int(adf4382_cs),
                    rendered=adf4382.render_dt(cs=int(adf4382_cs)),
                )
            )

        components.append(
            ComponentModel(
                role="clock",
                part="hmc7044",
                spi_bus=clock_spi,
                spi_cs=hmc7044_cs,
                rendered=hmc7044_rendered,
            )
        )

        if adf4030 is not None:
            adf4030_cs = int(adf4030_cfg.get("cs", 2))
            components.append(
                ComponentModel(
                    role="clock_sync",
                    part="adf4030",
                    spi_bus=str(adf4030_cfg.get("spi", clock_spi)),
                    spi_cs=adf4030_cs,
                    rendered=adf4030.render_dt(cs=adf4030_cs),
                )
            )

        # --- AD9084 converter ---
        tpl_inputs = []
        all_link_ids = []
        for lk in _links:
            tpl_inputs.append(f"<&{lk['tpl_label']} 0 {lk['link_id']}>")
            all_link_ids.append(str(lk["link_id"]))
        if shared_side_b_links:
            # TX A, TX B, RX A, RX B (the order of the ADI reference devicetrees)
            all_link_ids = [
                str(i) for i in (tx_a_link_id, tx_b_link_id, rx_a_link_id, rx_b_link_id)
            ]

        dev_clk_ref = board_cfg.get("dev_clk_ref")
        if not dev_clk_ref:
            dev_clk_ref = f"hmc7044 {int(board_cfg.get('dev_clk_channel', 9))}"
        dev_clk_scales = board_cfg.get("dev_clk_scales")

        # Subclass 1 with an ADF4030: the converter reads BSYNC (and the ADF4382 clock) as IIO channels
        io_channels_str = io_channel_names_str = None
        if adf4030 is not None:
            io = [(f"<&adf4030 {int(adf4030_cfg.get('bsync_channel', 5))}>", '"bsync"')]
            if adf4382_cs is not None:
                io.append(("<&adf4382 0>", '"clk"'))
            io_channels_str = ", ".join(ref for ref, _ in io)
            io_channel_names_str = ", ".join(name for _, name in io)

        ad9084 = AD9084(
            label=ad9084_spi_label,
            spi_max_hz=int(board_cfg.get("converter_spi_max_hz", 1_000_000)),
            reset_gpio=reset_gpio,
            dev_clk_scales=dev_clk_scales,
            firmware_name=firmware_name,
            subclass=board_cfg.get("subclass", 0),
            side_b_separate_tpl=bool(board_cfg.get("side_b_separate_tpl", True)),
            jrx0_physical_lane_mapping=board_cfg.get("jrx0_physical_lane_mapping"),
            jtx0_logical_lane_mapping=board_cfg.get("jtx0_logical_lane_mapping"),
            jrx1_physical_lane_mapping=board_cfg.get("jrx1_physical_lane_mapping"),
            jtx1_logical_lane_mapping=board_cfg.get("jtx1_logical_lane_mapping"),
            hsci_label=board_cfg.get("hsci_label"),
            hsci_auto_linkup=bool(board_cfg.get("hsci_auto_linkup", False)),
            io_channels_str=io_channels_str,
            io_channel_names_str=io_channel_names_str,
            extra_props=list(board_cfg.get("converter_extra_props") or []),
        )
        ad9084_rendered = ad9084.render_dt(
            cs=converter_cs,
            context={
                "gpio_label": gpio_label,
                "dev_clk_ref": dev_clk_ref,
                "link_ids": " ".join(all_link_ids),
                "jesd204_inputs": ", ".join(tpl_inputs),
            },
        )
        components.append(
            ComponentModel(
                role="transceiver",
                part="ad9084",
                spi_bus=converter_spi,
                spi_cs=converter_cs,
                rendered=ad9084_rendered,
            )
        )

        # --- Extra nodes (fixed clock, HSCI) ---
        extra_nodes: list[str] = []

        if adf4382_cs is not None:
            extra_nodes.append(
                "\tclkin_125: clock@0 {\n"
                "\t\t#clock-cells = <0>;\n"
                '\t\tcompatible = "fixed-clock";\n'
                "\t\tclock-frequency = <125000000>;\n"
                '\t\tclock-output-names = "clkin_125";\n'
                "\t};"
            )

        if fixed_link_clocks:
            jesd204c = bool(board_cfg.get("jesd204c", True))
            for lk in _links:
                d, v = lk["direction"], lk["variant"]
                lane_khz = board_cfg.get(f"{d}_lane_rate_khz")
                if lane_khz is None:
                    raise ValueError(
                        f"ad9084_board.{d}_lane_rate_khz is required for fixed link clocks"
                    )
                lane_khz = int(lane_khz)
                # 204C: 64b/66b, link clock = lane rate / 66 (204B: 8b/10b, / 40);
                # an explicit None (e.g. overriding a profile default) also means "derive"
                link_hz = board_cfg.get(f"{d}_link_clk_hz")
                if link_hz is None:
                    link_hz = lane_khz * 1000 // (66 if jesd204c else 40)
                link_hz = int(link_hz)
                for label, name, freq in (
                    (f"{d}{v}_fixed_linerate", f"{d}{v}_lane_clk", lane_khz),
                    (f"{d}{v}_fixed_link_clk", f"{d}{v}_link_clk", link_hz),
                ):
                    node = label.replace("_", "-")
                    extra_nodes.append(
                        f"\t{label}: {node} {{\n"
                        "\t\t#clock-cells = <0>;\n"
                        '\t\tcompatible = "fixed-clock";\n'
                        f"\t\tclock-frequency = <{freq}>;\n"
                        f'\t\tclock-output-names = "{name}";\n'
                        "\t};"
                    )
                resets = board_cfg.get(f"{d}_phy_reset_gpios") or {}
                if resets and not v:
                    props = "".join(
                        f"\t\t{prop} = <&{gpio_label} {int(line)} 0>;\n"
                        for prop, line in resets.items()
                    )
                    extra_nodes.append(f"\t&{lk['jesd_label']} {{\n{props}\t}};")

        hsci_label = board_cfg.get("hsci_label")
        if hsci_label:
            hsci_speed = int(board_cfg.get("hsci_speed_mhz", 800))
            hsci_clk_label = board_cfg.get("hsci_clkgen_label") or next(
                (c.name.replace("-", "_") for c in topology.clkgens),
                "axi_hsci_clkgen",
            )
            hsci_clk_ref = (
                f"<&{hsci_clk_label}>" if fixed_link_clocks else f"<&{hsci_clk_label} 0>"
            )
            if fixed_link_clocks:
                # sdtgen leaves the ADI clkgen with a generic compatible
                extra_nodes.append(
                    f"\t&{hsci_clk_label} {{\n"
                    "\t\t/delete-property/ compatible;\n"
                    '\t\tcompatible = "adi,axi-clkgen-2.00.a";\n'
                    "\t\t#clock-cells = <0>;\n"
                    f"\t\tclocks = {ps_clk_str}, {ps_clk_str};\n"
                    '\t\tclock-names = "s_axi_aclk", "clkin1";\n'
                    '\t\tclock-output-names = "hsci_clkgen";\n'
                    "\t};"
                )
            extra_nodes.append(
                f"\t&{hsci_label} {{\n"
                "\t\t/delete-property/ compatible;\n"
                '\t\tcompatible = "adi,axi-hsci-1.0.a";\n'
                f"\t\tclocks = {hsci_clk_ref};\n"
                '\t\tclock-names = "pclk";\n'
                f"\t\tadi,hsci-interface-speed-mhz = <{hsci_speed}>;\n"
                "\t};"
            )

        # ADI IP that sdtgen leaves with generic compatibles (labels from the board config)
        for key, compatible in (
            ("rx_data_offload_label", "adi,axi-data-offload-1.0.a"),
            ("tx_data_offload_label", "adi,axi-data-offload-1.0.a"),
            ("sysid_label", "adi,axi-sysid-1.00.a"),
        ):
            label = board_cfg.get(key)
            if label:
                extra_nodes.append(
                    f"\t&{label} {{\n"
                    "\t\t/delete-property/ compatible;\n"
                    f'\t\tcompatible = "{compatible}";\n'
                    "\t};"
                )
        tx_offload = board_cfg.get("tx_data_offload_label")
        if tx_offload:
            for lk in _links:
                if lk["direction"] == "tx" and not lk["variant"]:
                    extra_nodes.append(
                        f"\t&{lk['tpl_label']} {{\n"
                        f"\t\tadi,axi-data-offload-connected = <&{tx_offload}>;\n"
                        "\t};"
                    )

        # --- Determine addr_cells from platform ---
        addr_cells = platform_info(platform).addr_cells

        fpga_config = FpgaConfig(
            platform=platform,
            addr_cells=addr_cells,
            ps_clk_label=ps_clk_label,
            ps_clk_index=ps_clk_index,
            gpio_label=gpio_label,
        )

        return BoardModel(
            name=f"ad9084_{platform}",
            platform=platform,
            components=components,
            jesd_links=jesd_links,
            fpga_config=fpga_config,
            extra_nodes=extra_nodes,
        )

    def skips_generic_jesd(self) -> bool:
        return True

    def skip_ip_types(self) -> set[str]:
        return {"axi_ad9084"}


def _opt_int(cfg: dict[str, Any], key: str, default: int) -> int | None:
    """``cfg[key]`` as an int, *default* when missing, None when explicitly null."""
    if key in cfg and cfg[key] is None:
        return None
    return int(cfg.get(key, default))


def _format_nested_block(block: str, prefix: str = "\t\t\t") -> str:
    """Re-indent each line of *block* with *prefix* and return the result."""
    lines = block.strip("\n").splitlines()
    if not lines:
        return ""
    return "".join(f"{prefix}{line.lstrip()}\n" for line in lines)
