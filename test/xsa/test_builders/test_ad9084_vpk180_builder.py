"""AD9084 on VPK180 (Versal): fixed link clocks, shared side B links, ADF4030, IP fixups.

Checked against ADI's reference devicetree (linux: versal-vpk180-reva-ad9084.dts).
"""

import os
import subprocess
from pathlib import Path

import pytest

from adidt.devices.clocks import ADF4030, ADF4030Channel
from adidt.model.renderer import BoardModelRenderer
from adidt.xsa.build.builders.ad9084 import AD9084Builder
from adidt.xsa.config.profiles import ProfileManager, merge_profile_defaults
from adidt.xsa.exceptions import LopperError
from adidt.xsa.parse.lopper import LopperRunner
from adidt.xsa.parse.sdtgen import SdtgenRunner
from adidt.xsa.parse.topology import (
    ClkgenInstance,
    ConverterInstance,
    Jesd204Instance,
    XsaTopology,
)


@pytest.fixture
def topo_ad9084_vpk180():
    """AD9084 VPK180 design: one JESD204 core per direction (8 lanes, both sides)."""
    return XsaTopology(
        jesd204_rx=[
            Jesd204Instance("axi_apollo_rx_jesd_rx_axi", 0xA4A90000, 8, 95, "", "rx")
        ],
        jesd204_tx=[
            Jesd204Instance("axi_apollo_tx_jesd_tx_axi", 0xA4B90000, 8, 94, "", "tx")
        ],
        clkgens=[ClkgenInstance("axi_hsci_clkgen", 0xA4AD0000, [])],
        converters=[ConverterInstance("axi_ad9084_0", "axi_ad9084", 0, None, None)],
        signal_connections=[],
        fpga_part="xcvp1802-lsvc4072-2MP-e-S",
    )


@pytest.fixture
def vpk180_cfg():
    return merge_profile_defaults({}, ProfileManager().load("ad9084_vpk180"))


def _render(topo, cfg):
    model = AD9084Builder().build_model(topo, cfg, "versal_clk", 65, "gpio")
    return model, BoardModelRenderer().render(model)


def _all(rendered):
    return "\n".join(n for nodes in rendered.values() for n in nodes)


def test_xcvp1802_is_vpk180(topo_ad9084_vpk180):
    assert topo_ad9084_vpk180.inferred_platform() == "vpk180"


def test_versal_uses_fixed_link_clocks(topo_ad9084_vpk180, vpk180_cfg):
    model, rendered = _render(topo_ad9084_vpk180, vpk180_cfg)
    text = _all(rendered) + "\n".join(model.extra_nodes)
    assert "_xcvr" not in text  # no ADXCVR on Versal
    for d in ("rx", "tx"):
        assert f"{d}_fixed_linerate: {d}-fixed-linerate" in text
        assert f"{d}_fixed_link_clk: {d}-fixed-link-clk" in text
    assert "clock-frequency = <20625000>;" in text  # lane rate in kHz
    assert "clock-frequency = <312500000>;" in text  # 20.625 Gbps / 66
    assert (
        "<&versal_clk 65>, <&hmc7044 9>, <&rx_fixed_link_clk>, <&rx_fixed_linerate>"
        in text
    )
    assert "reset-done-gpios = <&axi_gpio 32 0>;" in text
    assert "datapath-reset-gpios = <&axi_gpio 39 0>;" in text


def test_shared_side_b_links_and_subclass1(topo_ad9084_vpk180, vpk180_cfg):
    _, rendered = _render(topo_ad9084_vpk180, vpk180_cfg)
    text = _all(rendered)
    assert "jesd204-link-ids = <0 2 4 6>;" in text
    assert "reset-gpios = <&axi_gpio 30 0>;" in text
    assert "io-channels = <&adf4030 5>, <&adf4382 0>;" in text
    assert 'adi,device-profile-fw-name = "204C_M4_L4_NP16_20p0_4x4.bin";' in text
    # SYSREF comes from the ADF4030, not from the HMC7044
    assert "jesd204-inputs = <&adf4030 0 4>, <&adf4030 0 0>;" in text
    hmc = text[text.index("hmc7044: hmc7044@1") :]
    hmc = hmc[: hmc.index("adf4030") if "adf4030:" in hmc else len(hmc)]
    assert "jesd204-sysref-provider" not in hmc.split("channel@")[0]
    assert "adf4030: adf4030@2" in text
    assert "adi,jtx-ser-pre-emphasis = <2>;" in text


def test_ip_fixups(topo_ad9084_vpk180, vpk180_cfg):
    model, _ = _render(topo_ad9084_vpk180, vpk180_cfg)
    extra = "\n".join(model.extra_nodes)
    assert 'compatible = "adi,axi-clkgen-2.00.a";' in extra
    assert "clocks = <&axi_hsci_clkgen>;" in extra
    assert 'compatible = "adi,axi-data-offload-1.0.a";' in extra
    assert (
        "adi,axi-data-offload-connected = <&apollo_tx_data_offload_i_data_offload>;"
        in extra
    )
    assert 'compatible = "adi,axi-sysid-1.00.a";' in extra


def test_lane_rate_follows_cfg(topo_ad9084_vpk180, vpk180_cfg):
    vpk180_cfg["ad9084_board"]["rx_lane_rate_khz"] = 10312500
    del vpk180_cfg["ad9084_board"]["rx_link_clk_hz"]
    model, _ = _render(topo_ad9084_vpk180, vpk180_cfg)
    extra = "\n".join(model.extra_nodes)
    assert "clock-frequency = <10312500>;" in extra
    assert "clock-frequency = <156250000>;" in extra  # derived: / 66


def test_hmc7044_pll1_uses_driver_defaults(topo_ad9084_vpk180, vpk180_cfg):
    # As the reference devicetree: no PFD1 limit or PLL1 charge pump current. With the 1 MHz
    # limit (the AD9081 value) PLL1 runs at a 625 kHz PFD and stays in "Acquisition"
    _, rendered = _render(topo_ad9084_vpk180, vpk180_cfg)
    text = _all(rendered)
    assert "adi,pll1-loop-bandwidth-hz" in text
    assert "adi,pfd1-maximum-limit-frequency-hz" not in text
    assert "adi,pll1-charge-pump-current-ua" not in text


def test_hmc7044_pll1_builder_defaults_without_profile_keys(topo_ad9084_vpk180, vpk180_cfg):
    del vpk180_cfg["ad9084_board"]["pfd1_max_freq_hz"]
    _, rendered = _render(topo_ad9084_vpk180, vpk180_cfg)
    assert "adi,pfd1-maximum-limit-frequency-hz = <1000000>;" in _all(rendered)


def test_missing_lane_rate_is_an_error(topo_ad9084_vpk180, vpk180_cfg):
    del vpk180_cfg["ad9084_board"]["tx_lane_rate_khz"]
    with pytest.raises(ValueError, match="tx_lane_rate_khz"):
        _render(topo_ad9084_vpk180, vpk180_cfg)


def test_adf4030_render():
    dev = ADF4030(
        refin_str="<&hmc7044 1>",
        bsync_hz=9_765_625,
        bsync_channels=[ADF4030Channel(id=5, name="APOLLO_SYSREF", auto_align=True, rcm=1)],
    )
    text = dev.render_dt(cs=2)
    assert "adf4030: adf4030@2 {" in text
    assert 'compatible = "adi,adf4030";' in text
    assert "jesd204-sysref-provider;" in text
    assert "adi,bsync-frequency-hz = <9765625>;" in text
    assert "channel@5 {" in text and "auto-align-on-sync-en;" in text


@pytest.mark.parametrize(
    "label, expected",
    [("gic_a53", "<&gic_a53>"), ("gic_a72", "<&gic_a72>")],
)
def test_sdtgen_imux_points_at_apu_gic(tmp_path, label, expected):
    (tmp_path / "soc.dtsi").write_text(f"/ {{ {label}: interrupt-controller@0 {{ }}; }};\n")
    (tmp_path / "pl.dtsi").write_text("/ { x { interrupt-parent = <&imux>; }; };\n")
    SdtgenRunner()._postprocess_generated_tree(tmp_path)
    assert expected in (tmp_path / "pl.dtsi").read_text()


# End to end with the real design: set ADIDT_AD9084_VPK180_XSA (and ADIDT_AD9084_VPK180_SDT to a
# pre-generated sdtgen output when sdtgen is not installed).
_XSA = os.environ.get("ADIDT_AD9084_VPK180_XSA")


@pytest.mark.skipif(not _XSA, reason="set ADIDT_AD9084_VPK180_XSA to the VPK180 AD9084 XSA")
@pytest.mark.skipif(not LopperRunner.is_available(), reason="lopper is not installed")
def test_pipeline_compiles(tmp_path):
    """With lopper: the result is a Linux devicetree for the A72 domain."""
    from adidt.xsa.pipeline import XsaPipeline

    sdt = os.environ.get("ADIDT_AD9084_VPK180_SDT")
    result = XsaPipeline().run(
        Path(_XSA), {}, tmp_path, profile="ad9084_vpk180", sdt_dir=Path(sdt) if sdt else None, linux_dt="lopper",
        emit_report=False, emit_clock_graphs=False, emit_wiring_graph=False,
    )
    dtb = Path(result["merged"]).with_suffix(".dtb")
    assert dtb.exists(), "merged devicetree did not compile"
    dts = subprocess.run(["dtc", "-q", "-I", "dtb", "-O", "dts", str(dtb)],
                         capture_output=True, text=True, check=True).stdout
    assert 'compatible = "adi,ad9084";' in dts
    assert 'compatible = "adi,adf4030";' in dts
    # What the regex normalisation did not give Linux on Versal (it did not boot)
    assert dts.count('compatible = "arm,cortex-a72') == 2, "both A72 cores"
    assert 'compatible = "xlnx,versal-firmware";' in dts
    assert "imux" not in dts
    assert 'device_type = "memory";' in dts
    # AD9084 SPI controller: level interrupt (as an edge, xilinx_spi hangs on a missed interrupt)
    spi = subprocess.run(["fdtget", str(dtb), "/amba_pl/axi_quad_spi@a4a80000", "interrupts"],
                         capture_output=True, text=True, check=True).stdout.split()
    assert spi[-1] == "4", f"axi_quad_spi interrupts = {spi}"
    # Carrier IO: USB is a host port (as OTG, Kuiper's USB gadget breaks the console getty and iiod)
    usb = subprocess.run(["fdtget", str(dtb), "/axi/usb@ff9d0000/usb@fe200000", "dr_mode"],
                         capture_output=True, text=True, check=True).stdout.strip()
    assert usb == "host"
    assert "ethernet-phy-id2000.a231" in dts and "no-1-8-v;" in dts


def test_platform_board_io(tmp_path):
    from adidt.xsa.build.board_fixups import apply_platform_board_io

    dts = tmp_path / "linux.dts"
    dts.write_text("/dts-v1/;\n/ { };\n")
    assert apply_platform_board_io("vpk180", dts)
    once = dts.read_text()
    assert 'dr_mode = "host";' in once and "&dwc3_0 {" in once
    assert apply_platform_board_io("vpk180", dts)
    assert dts.read_text() == once  # idempotent
    other = tmp_path / "zcu102.dts"
    other.write_text("/dts-v1/;\n")
    assert not apply_platform_board_io("zcu102", other)
    assert other.read_text() == "/dts-v1/;\n"


def test_lopper_is_opt_in():
    from adidt.xsa.pipeline import XsaPipeline

    assert XsaPipeline._use_lopper("lopper")
    assert not XsaPipeline._use_lopper("normalize")
    with pytest.raises(ValueError):
        XsaPipeline._use_lopper("auto")


def test_lopper_command(tmp_path, monkeypatch):
    """gen_domain_dts for the A72 domain, with symbols, and a failed assist is an error."""
    calls = []
    lops = tmp_path / "lops"
    lops.mkdir()
    (lops / "lop-a72-imux.dts").write_text("/dts-v1/;\n")

    def fake_run(cmd, **kw):
        calls.append(cmd)
        Path(cmd[cmd.index(str(tmp_path / "out" / "linux.dts"))]).write_text("/dts-v1/;\n/ { };\n")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr("adidt.xsa.parse.lopper.shutil.which", lambda b: "/usr/bin/lopper")
    monkeypatch.setattr("adidt.xsa.parse.lopper.subprocess.run", fake_run)
    out = LopperRunner(lops_dir=lops).run(tmp_path / "system-top.dts", tmp_path / "out", "vpk180")
    assert out == tmp_path / "out" / "linux.dts"
    cmd = calls[0]
    assert "--symbols" in cmd and cmd[-3:] == ["gen_domain_dts", "psv_cortexa72_0", "linux_dt"]
    assert str(lops / "lop-a72-imux.dts") in cmd

    def failing_run(cmd, **kw):
        fake_run(cmd, **kw)
        return subprocess.CompletedProcess(
            cmd, 0, stdout="", stderr="[WARNING]: assist gen_domain_dts.x failed: KeyError")

    monkeypatch.setattr("adidt.xsa.parse.lopper.subprocess.run", failing_run)
    with pytest.raises(LopperError, match="assist"):
        LopperRunner(lops_dir=lops).run(tmp_path / "system-top.dts", tmp_path / "out", "vpk180")


def test_lopper_error_names_the_load_failure(tmp_path, monkeypatch):
    """lopper 1.6 without its yaml extra exits 1 with no output; the error says why."""
    lops = tmp_path / "lops"
    lops.mkdir()
    (lops / "lop-a72-imux.dts").write_text("/dts-v1/;\n")
    stderr = (
        "cant load yaml, disabling support: No module named 'ruamel'\n"
        "[ERROR]: could not load assist: /lopper/assists/gen_domain_dts.py: "
        "No module named 'ruamel'\n"
    )
    monkeypatch.setattr("adidt.xsa.parse.lopper.shutil.which", lambda b: "/usr/bin/lopper")
    monkeypatch.setattr(
        "adidt.xsa.parse.lopper.subprocess.run",
        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, stdout="", stderr=stderr),
    )
    with pytest.raises(LopperError, match="No module named 'ruamel'"):
        LopperRunner(lops_dir=lops).run(tmp_path / "system-top.dts", tmp_path / "out", "vpk180")
