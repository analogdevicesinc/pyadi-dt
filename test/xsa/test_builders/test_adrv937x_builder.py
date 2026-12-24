"""Unit tests for ADRV937xBuilder."""

import pytest

from adidt.xsa.build.builders.adrv937x import (
    ADRV937xBuilder,
    check_mode_matches_hdl,
    link_mode_props,
)
from adidt.xsa.parse.topology import (
    Jesd204Instance,
    SignalConnection,
    TplCoreInstance,
)
from adidt.model.renderer import BoardModelRenderer


ADRV937X_CFG = {
    "jesd": {
        "rx": {"F": 4, "K": 32, "M": 4, "L": 2},
        "tx": {"F": 4, "K": 32, "M": 4, "L": 4},
    },
}


class TestARDV937xBuilder:
    def test_observation_dma_has_binding_and_reference_irq(self, topo_adrv937x):
        topo_adrv937x.jesd204_rx.append(
            Jesd204Instance("axi_ad9371_rx_os_jesd_rx_axi", 0x44AA0000, 2, 0, "", "rx")
        )
        topo_adrv937x.signal_connections.append(
            SignalConnection("obs", consumers=["axi_ad9371_rx_os_dma"])
        )
        model = ADRV937xBuilder().build_model(
            topo_adrv937x, ADRV937X_CFG, "clkc", 15, "gpio"
        )
        obs = next(
            link
            for link in model.jesd_links
            if link.dma_label == "axi_ad9371_rx_os_dma"
        )
        rendered = BoardModelRenderer()._render_dma_overlay(obs)
        assert "#dma-cells = <1>;" in rendered
        assert 'compatible = "adi,axi-dmac-1.00.a";' in rendered
        assert "interrupts = <0 55 4>;" in rendered

    def test_matches_adrv937x_topology(self, topo_adrv937x):
        assert ADRV937xBuilder().matches(topo_adrv937x, ADRV937X_CFG)

    def test_does_not_match_adrv9009(self, topo_adrv9009):
        assert not ADRV937xBuilder().matches(topo_adrv9009, {})

    def test_does_not_match_fmcdaq2(self, topo_fmcdaq2):
        assert not ADRV937xBuilder().matches(topo_fmcdaq2, {})

    def test_build_model_returns_model(self, topo_adrv937x):
        model = ADRV937xBuilder().build_model(
            topo_adrv937x, ADRV937X_CFG, "clkc", 15, "gpio"
        )
        assert model is not None
        assert model.name.startswith("adrv937x_")

    def test_build_model_has_clock_component(self, topo_adrv937x):
        model = ADRV937xBuilder().build_model(
            topo_adrv937x, ADRV937X_CFG, "clkc", 15, "gpio"
        )
        clock = model.get_component("clock")
        assert clock is not None
        assert "9528" in clock.part

    def test_build_model_has_rx_tx_links(self, topo_adrv937x):
        model = ADRV937xBuilder().build_model(
            topo_adrv937x, ADRV937X_CFG, "clkc", 15, "gpio"
        )
        assert len(model.jesd_links) >= 2
        directions = sorted(l.direction for l in model.jesd_links)
        assert directions == ["rx", "tx"]

    def test_build_model_phy_compatible(self, topo_adrv937x):
        model = ADRV937xBuilder().build_model(
            topo_adrv937x, ADRV937X_CFG, "clkc", 15, "gpio"
        )
        phy = model.get_component("transceiver")
        assert phy is not None
        assert "ad9371" in phy.rendered
        assert 'compatible = "adi,ad9371"' in phy.rendered

    def test_system_id_core_is_bound_when_its_label_is_given(self, topo_adrv937x):
        builder = ADRV937xBuilder()
        model = builder.build_model(topo_adrv937x, ADRV937X_CFG, "clkc", 15, "gpio")
        assert not any("axi-sysid" in n for n in model.metadata["extra_nodes_after"])
        cfg = dict(ADRV937X_CFG, adrv9009_board={"sysid_label": "axi_sysid_0"})
        model = builder.build_model(topo_adrv937x, cfg, "clkc", 15, "gpio")
        node = model.metadata["extra_nodes_after"][-1]
        assert node.startswith("\t&axi_sysid_0 {")
        assert "/delete-property/ compatible;" in node
        assert 'compatible = "adi,axi-sysid-1.00.a";' in node

    def test_clock_generators_take_the_reference_the_ad9528_sends(self, topo_adrv937x):
        # A fixed clock here hides a change of that AD9528 output from the
        # generators: the link drivers move it when a lane rate needs it.
        topo_adrv937x.jesd204_rx.append(
            Jesd204Instance("axi_ad9371_rx_os_jesd_rx_axi", 0x44AA0000, 2, 0, "", "rx")
        )
        model = ADRV937xBuilder().build_model(
            topo_adrv937x, ADRV937X_CFG, "clkc", 15, "gpio"
        )
        clkgens = [
            n
            for n in model.metadata["extra_nodes_before"]
            if '"adi,axi-clkgen-2.00.a"' in n
        ]
        assert len(clkgens) == 3
        for node in clkgens:
            assert "clocks = <&clk0_ad9528 1>, <&clkc 15>;" in node
            assert 'clock-names = "clkin1", "s_axi_aclk";' in node
            assert "misc_clk" not in node

    def test_data_path_gpios_reach_the_transport_cores(self, topo_adrv937x):
        builder = ADRV937xBuilder()

        def cores(board):
            cfg = dict(ADRV937X_CFG, adrv9009_board=board)
            model = builder.build_model(topo_adrv937x, cfg, "clkc", 15, "gpio0")
            nodes = model.metadata["extra_nodes_before"]
            rx = next(n for n in nodes if '"adi,axi-ad9371-rx-1.0"' in n)
            tx = next(n for n in nodes if '"adi,axi-ad9371-tx-1.0"' in n)
            return rx, tx

        rx, tx = cores({})
        assert "gpios" not in rx and "gpios" not in tx
        assert "adi,axi-pl-fifo-enable" not in tx

        rx, tx = cores(
            {
                "dac_fifo_bypass_gpio": 114,
                "adc_fir_filter_gpio": 115,
                "dac_fir_filter_gpio": 116,
            }
        )
        assert "decimation-gpios = <&gpio0 115 0>;" in rx
        assert "interpolation-gpios = <&gpio0 116 0>;" in tx
        # the FIFO is used, and bypassed through its GPIO when it is not
        assert "adi,axi-pl-fifo-enable;" in tx
        assert "plddrbypass-gpios = <&gpio0 114 0>;" in tx

        # left out of the path: the GPIO stays, for the driver to bypass it with
        _, tx = cores({"dac_fifo_bypass_gpio": 114, "dac_fifo_enable": False})
        assert "adi,axi-pl-fifo-enable" not in tx
        assert "plddrbypass-gpios = <&gpio0 114 0>;" in tx


def _phy(topology, jesd, board=None):
    cfg = {"jesd": jesd}
    if board:
        cfg["adrv9009_board"] = board
    model = ADRV937xBuilder().build_model(topology, cfg, "clkc", 15, "gpio")
    return model.get_component("transceiver").rendered


class TestLinkModes:
    """The AD9371's JESD204 mode: M, the lanes and the channels of each link."""

    def test_default_mode_is_stated(self):
        props = link_mode_props(
            {
                "rx": {"M": 4, "L": 2},
                "obs": {"M": 2, "L": 2},
                "tx": {"M": 4, "L": 4},
            },
            {},
        )
        assert props == (
            "adi,jesd204-rx-framer-m = <4>;",
            "adi,jesd204-rx-framer-serializer-lanes-enabled = <0x3>;",
            "adi,rx-settings-rx-channels-enable = <3>;",
            "adi,jesd204-obs-framer-m = <2>;",
            "adi,jesd204-obs-framer-serializer-lanes-enabled = <0xc>;",
            "adi,jesd204-deframer-m = <4>;",
            "adi,jesd204-deframer-deserializer-lanes-enabled = <0xf>;",
            "adi,tx-settings-tx-channels-enable = <3>;",
        )

    def test_one_channel_modes_use_the_first_lanes_and_one_channel(self):
        props = link_mode_props(
            {
                "rx": {"M": 2, "L": 1},
                "rx_os": {"M": 2, "L": 1},  # the typed pipeline config's name
                "tx": {"M": 2, "L": 2},
            },
            {},
        )
        assert props == (
            "adi,jesd204-rx-framer-m = <2>;",
            "adi,jesd204-rx-framer-serializer-lanes-enabled = <0x1>;",
            "adi,rx-settings-rx-channels-enable = <1>;",
            "adi,jesd204-obs-framer-m = <2>;",
            "adi,jesd204-obs-framer-serializer-lanes-enabled = <0x4>;",
            "adi,jesd204-deframer-m = <2>;",
            "adi,jesd204-deframer-deserializer-lanes-enabled = <0x3>;",
            "adi,tx-settings-tx-channels-enable = <1>;",
        )

    def test_a_link_without_m_and_l_is_left_to_the_driver(self):
        assert link_mode_props({"rx": {"F": 4, "K": 32}}, {}) == ()

    def test_lane_masks_can_be_given_for_another_lane_routing(self):
        props = link_mode_props({"rx": {"M": 2, "L": 1}}, {"rx_lanes_enabled": 0x2})
        assert "adi,jesd204-rx-framer-serializer-lanes-enabled = <0x2>;" in props
        with pytest.raises(ValueError, match="does not enable 1 of the four lanes"):
            link_mode_props({"rx": {"M": 2, "L": 1}}, {"rx_lanes_enabled": 0x3})
        with pytest.raises(ValueError, match="no lane assignment known"):
            link_mode_props({"obs": {"M": 2, "L": 4}}, {})

    def test_mode_reaches_the_phy_node(self, topo_adrv937x):
        phy = _phy(
            topo_adrv937x,
            {"rx": {"M": 2, "L": 1}, "tx": {"M": 2, "L": 2}},
        )
        assert "adi,jesd204-rx-framer-m = <2>;" in phy
        assert "adi,jesd204-rx-framer-serializer-lanes-enabled = <0x1>;" in phy
        assert "adi,jesd204-deframer-deserializer-lanes-enabled = <0x3>;" in phy
        assert "adi,tx-settings-tx-channels-enable = <1>;" in phy

    def test_callers_own_mode_properties_win(self, topo_adrv937x):
        phy = _phy(
            topo_adrv937x,
            {"rx": {"M": 4, "L": 2}, "tx": {"M": 4, "L": 4}},
            {"trx_profile_props": ["adi,jesd204-rx-framer-m = <2>;"]},
        )
        assert phy.count("adi,jesd204-rx-framer-m") == 1
        assert "adi,jesd204-rx-framer-m = <2>;" in phy

    def test_mode_the_hdl_was_not_built_for_is_refused(self, topo_adrv937x):
        topo_adrv937x.tpl_cores = [
            TplCoreInstance("rx_ad9371_tpl_core_adc_tpl_core", "rx", 4, 2, 1, 16, 16),
            TplCoreInstance(
                "rx_os_ad9371_tpl_core_adc_tpl_core", "rx", 2, 2, 1, 16, 16
            ),
            TplCoreInstance("tx_ad9371_tpl_core_dac_tpl_core", "tx", 4, 4, 1, 16, 16),
        ]
        default = {
            "rx": {"M": 4, "L": 2},
            "obs": {"M": 2, "L": 2},
            "tx": {"M": 4, "L": 4},
        }
        check_mode_matches_hdl(topo_adrv937x, default)
        check_mode_matches_hdl(topo_adrv937x, {"rx": {"F": 4, "K": 32}})
        for link, mode, complaint in (
            ("rx", {"M": 2, "L": 1}, "rx link is configured with M=2"),
            ("obs", {"M": 2, "L": 1}, "obs link is configured with L=1"),
            ("tx", {"M": 2, "L": 2}, "tx link is configured with M=2"),
        ):
            with pytest.raises(ValueError, match=complaint):
                ADRV937xBuilder().build_model(
                    topo_adrv937x, {"jesd": {**default, link: mode}}, "clkc", 15, "gpio"
                )
