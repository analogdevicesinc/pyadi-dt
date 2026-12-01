import subprocess
import stat
from unittest.mock import patch, MagicMock
import pytest

from adidt.xsa.parse.sdtgen import SdtgenRunner
from adidt.xsa.exceptions import SdtgenNotFoundError, SdtgenError


def _help_result():
    r = MagicMock()
    r.returncode = 0
    r.stdout = "sdtgen -s <xsa> -d <outdir>"
    r.stderr = ""
    return r


def _ok_result():
    r = MagicMock()
    r.returncode = 0
    r.stdout = ""
    r.stderr = ""
    return r


def _help_result_eval_only():
    r = MagicMock()
    r.returncode = 0
    r.stdout = "Usage: sdtgen [options]\\n  -eval tclcommand\\n"
    r.stderr = ""
    return r


def _help_illegal_option_result():
    r = MagicMock()
    r.returncode = 1
    r.stdout = ""
    r.stderr = "error: illegal option '--help'"
    return r


def test_run_invokes_sdtgen_with_correct_args(tmp_path):
    xsa = tmp_path / "design.xsa"
    xsa.write_bytes(b"fake")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    (out_dir / "system-top.dts").write_text("/dts-v1/;")

    # New runner per test avoids module-level cache interference
    runner = SdtgenRunner()
    with patch(
        "adidt.xsa.parse.sdtgen.subprocess.run",
        side_effect=[_help_result(), _ok_result()],
    ) as mock_run:
        result = runner.run(xsa, out_dir)

    # The second call is the actual sdtgen invocation
    sdtgen_call = mock_run.call_args_list[1]
    cmd = sdtgen_call[0][0]
    assert cmd[0] == "sdtgen"
    assert str(xsa) in cmd
    assert str(out_dir) in cmd
    assert result == out_dir / "system-top.dts"


def test_run_raises_not_found_when_binary_missing(tmp_path):
    xsa = tmp_path / "design.xsa"
    xsa.write_bytes(b"fake")
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    runner = SdtgenRunner()
    with patch("adidt.xsa.parse.sdtgen.subprocess.run", side_effect=FileNotFoundError):
        with pytest.raises(SdtgenNotFoundError):
            runner.run(xsa, out_dir)


def test_run_discovers_vitis_settings_on_missing_binary(tmp_path):
    xsa = tmp_path / "design.xsa"
    xsa.write_bytes(b"fake")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    (out_dir / "system-top.dts").write_text("/dts-v1/;")
    settings_script = tmp_path / "settings64.sh"
    settings_script.write_text("echo sourced")

    runner = SdtgenRunner()
    with (
        patch.object(
            SdtgenRunner, "_find_vitis_settings_script", return_value=settings_script
        ),
        patch(
            "adidt.xsa.parse.sdtgen.subprocess.run",
            side_effect=[FileNotFoundError, _help_result(), _ok_result()],
        ) as mock_run,
    ):
        result = runner.run(xsa, out_dir)

    assert mock_run.call_args_list[0][0][0] == ["sdtgen", "--help"]
    assert mock_run.call_args_list[1][0][0][:2] == ["bash", "-lc"]
    assert "source" in mock_run.call_args_list[1][0][0][2]
    assert mock_run.call_args_list[2][0][0][:2] == ["bash", "-lc"]
    assert str(settings_script) in mock_run.call_args_list[1][0][0][2]
    assert result == out_dir / "system-top.dts"


def test_run_raises_error_on_nonzero_exit(tmp_path):
    xsa = tmp_path / "design.xsa"
    xsa.write_bytes(b"fake")
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    fail_result = MagicMock()
    fail_result.returncode = 1
    fail_result.stderr = "fatal: bad xsa"
    fail_result.stdout = ""

    runner = SdtgenRunner()
    with patch(
        "adidt.xsa.parse.sdtgen.subprocess.run",
        side_effect=[_help_result(), fail_result],
    ):
        with pytest.raises(SdtgenError) as exc_info:
            runner.run(xsa, out_dir)
    assert "fatal: bad xsa" in exc_info.value.stderr


def test_run_raises_error_on_timeout(tmp_path):
    xsa = tmp_path / "design.xsa"
    xsa.write_bytes(b"fake")
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    runner = SdtgenRunner()
    with patch(
        "adidt.xsa.parse.sdtgen.subprocess.run",
        side_effect=[_help_result(), subprocess.TimeoutExpired("sdtgen", 5)],
    ):
        with pytest.raises(SdtgenError, match="timed out"):
            runner.run(xsa, out_dir, timeout=5)


def test_run_scans_for_dts_when_system_top_absent(tmp_path):
    xsa = tmp_path / "design.xsa"
    xsa.write_bytes(b"fake")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    (out_dir / "other_name.dts").write_text("/dts-v1/;")

    runner = SdtgenRunner()
    with patch(
        "adidt.xsa.parse.sdtgen.subprocess.run",
        side_effect=[_help_result(), _ok_result()],
    ):
        result = runner.run(xsa, out_dir)
    assert result == out_dir / "other_name.dts"


def test_run_raises_error_when_no_dts_produced(tmp_path):
    xsa = tmp_path / "design.xsa"
    xsa.write_bytes(b"fake")
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    runner = SdtgenRunner()
    with patch(
        "adidt.xsa.parse.sdtgen.subprocess.run",
        side_effect=[_help_result(), _ok_result()],
    ):
        with pytest.raises(SdtgenError, match=r"no \.dts output"):
            runner.run(xsa, out_dir)


def test_help_timeout_raises_sdtgen_error(tmp_path):
    xsa = tmp_path / "design.xsa"
    xsa.write_bytes(b"fake")
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    runner = SdtgenRunner()
    with patch(
        "adidt.xsa.parse.sdtgen.subprocess.run",
        side_effect=subprocess.TimeoutExpired("sdtgen", 10),
    ):
        with pytest.raises(SdtgenError, match="timed out"):
            runner.run(xsa, out_dir)


def test_run_uses_eval_mode_for_2025_style_sdtgen(tmp_path):
    xsa = tmp_path / "design.xsa"
    xsa.write_bytes(b"fake")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    (out_dir / "system-top.dts").write_text("/dts-v1/;")

    runner = SdtgenRunner()
    with patch(
        "adidt.xsa.parse.sdtgen.subprocess.run",
        side_effect=[_help_result_eval_only(), _ok_result()],
    ) as mock_run:
        result = runner.run(xsa, out_dir)

    sdtgen_call = mock_run.call_args_list[1]
    cmd = sdtgen_call[0][0]
    assert cmd[0] == "sdtgen"
    assert cmd[1] == "-eval"
    assert "set_dt_param" in cmd[2]
    assert str(xsa) in cmd[2]
    assert str(out_dir) in cmd[2]
    assert "generate_sdt" in cmd[2]
    assert result == out_dir / "system-top.dts"


def test_run_falls_back_to_dash_help_when_long_help_is_invalid(tmp_path):
    xsa = tmp_path / "design.xsa"
    xsa.write_bytes(b"fake")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    (out_dir / "system-top.dts").write_text("/dts-v1/;")

    runner = SdtgenRunner()
    with patch(
        "adidt.xsa.parse.sdtgen.subprocess.run",
        side_effect=[
            _help_illegal_option_result(),
            _help_result_eval_only(),
            _ok_result(),
        ],
    ) as mock_run:
        result = runner.run(xsa, out_dir)

    assert mock_run.call_args_list[0][0][0][:2] == ["sdtgen", "--help"]
    assert mock_run.call_args_list[1][0][0][:2] == ["sdtgen", "-help"]
    sdtgen_call = mock_run.call_args_list[2]
    cmd = sdtgen_call[0][0]
    assert cmd[1] == "-eval"
    assert result == out_dir / "system-top.dts"


def test_run_postprocesses_sdtgen_cpu_and_interrupt_nodes(tmp_path):
    xsa = tmp_path / "design.xsa"
    xsa.write_bytes(b"fake")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    (out_dir / "system-top.dts").write_text(
        '/dts-v1/;\n#include "zynqmp.dtsi"\n/ {\n\tcpus_a53: cpus-a53@0 {\n\t};\n};\n'
    )
    (out_dir / "zynqmp.dtsi").write_text(
        "/ {\n\ttimer {\n\t\tinterrupt-parent = <&imux>;\n\t};\n};\n"
    )
    (out_dir / "pl.dtsi").write_text(
        "/ {\n\taxi_intc {\n\t\tinterrupt-parent = <&imux>;\n\t};\n};\n"
    )

    runner = SdtgenRunner()
    with patch(
        "adidt.xsa.parse.sdtgen.subprocess.run",
        side_effect=[_help_result(), _ok_result()],
    ):
        runner.run(xsa, out_dir)

    system_top = (out_dir / "system-top.dts").read_text()
    zynqmp = (out_dir / "zynqmp.dtsi").read_text()
    pl = (out_dir / "pl.dtsi").read_text()

    assert "cpus-a53@0" not in system_top
    assert "cpus_a53: cpus {" in system_top
    assert "<&imux>" not in zynqmp
    assert "<&imux>" not in pl
    assert "<&gic_a53>" in zynqmp
    assert "<&gic_a53>" in pl


def test_run_postprocesses_readonly_dtsi(tmp_path):
    xsa = tmp_path / "design.xsa"
    xsa.write_bytes(b"fake")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    (out_dir / "system-top.dts").write_text("/dts-v1/;\n/ {}\n")

    zynqmp = out_dir / "zynqmp.dtsi"
    zynqmp.write_text("/ {\n\ttimer {\n\t\tinterrupt-parent = <&imux>;\n\t};\n};\n")
    zynqmp.chmod(stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)

    runner = SdtgenRunner()
    with patch(
        "adidt.xsa.parse.sdtgen.subprocess.run",
        side_effect=[_help_result(), _ok_result()],
    ):
        runner.run(xsa, out_dir)

    assert "<&imux>" not in zynqmp.read_text()


def test_run_disables_problematic_rpu_ipi_nodes(tmp_path):
    xsa = tmp_path / "design.xsa"
    xsa.write_bytes(b"fake")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    (out_dir / "system-top.dts").write_text("/dts-v1/;\n/ {}\n")
    (out_dir / "pcw.dtsi").write_text(
        '&ipi3 {\n\tstatus = "okay";\n};\n'
        '&ipi4 {\n\tstatus = "okay";\n};\n'
        '&ipi7 {\n\tstatus = "okay";\n};\n'
    )

    runner = SdtgenRunner()
    with patch(
        "adidt.xsa.parse.sdtgen.subprocess.run",
        side_effect=[_help_result(), _ok_result()],
    ):
        runner.run(xsa, out_dir)

    pcw = (out_dir / "pcw.dtsi").read_text()
    assert '&ipi3 {\n\tstatus = "disabled";' in pcw
    assert '&ipi4 {\n\tstatus = "disabled";' in pcw
    assert '&ipi7 {\n\tstatus = "okay";' in pcw


def test_run_adds_missing_sdhci1_properties(tmp_path):
    xsa = tmp_path / "design.xsa"
    xsa.write_bytes(b"fake")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    (out_dir / "system-top.dts").write_text("/dts-v1/;\n/ {}\n")
    (out_dir / "pcw.dtsi").write_text(
        (
            'smmu: iommu@fd800000 { status = "disabled"; };\n'
            "sdhci1: mmc@ff170000 {\n"
            '\tstatus = "okay";\n'
            "\tinterrupt-parent = <&gic_a53>;\n"
            "\tinterrupts = <0 49 4>;\n"
            "};\n"
        )
    )

    runner = SdtgenRunner()
    with patch(
        "adidt.xsa.parse.sdtgen.subprocess.run",
        side_effect=[_help_result(), _ok_result()],
    ):
        runner.run(xsa, out_dir)

    pcw = (out_dir / "pcw.dtsi").read_text()
    assert "iommus = <&smmu 0x871>;" in pcw
    assert "no-1-8-v;" in pcw


def test_run_adds_missing_sdhci1_properties_for_ref_block(tmp_path):
    xsa = tmp_path / "design.xsa"
    xsa.write_bytes(b"fake")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    (out_dir / "system-top.dts").write_text("/dts-v1/;\n/ {}\n")
    (out_dir / "pcw.dtsi").write_text(
        '&sdhci1 {\n\tstatus = "okay";\n\tclock-names = "clk_xin", "clk_ahb";\n};\n'
    )

    runner = SdtgenRunner()
    with patch(
        "adidt.xsa.parse.sdtgen.subprocess.run",
        side_effect=[_help_result(), _ok_result()],
    ):
        runner.run(xsa, out_dir)

    pcw = (out_dir / "pcw.dtsi").read_text()
    assert "iommus = <&smmu 0x871>;" in pcw
    assert "no-1-8-v;" in pcw


def test_run_sanitizes_non_ddr_memory_nodes(tmp_path):
    xsa = tmp_path / "design.xsa"
    xsa.write_bytes(b"fake")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    (out_dir / "system-top.dts").write_text("/dts-v1/;\n/ {}\n")
    (out_dir / "pcw.dtsi").write_text(
        "/ {\n"
        "  psu_ocm_ram_0_memory: memory@FFFC0000 {\n"
        '    compatible = "xlnx,psu-ocm-ram-0-1.0" , "mmio-sram";\n'
        '    device_type = "memory";\n'
        '    memory_type = "memory";\n'
        "    reg = <0x0 0xFFFC0000 0x0 0x40000>;\n"
        "  };\n"
        "  psu_ddr_0_memory: memory@0 {\n"
        '    compatible = "xlnx,psu-ddr-1.0";\n'
        '    device_type = "memory";\n'
        '    memory_type = "memory";\n'
        "    reg = <0x0 0x0 0x0 0x7FF00000>;\n"
        "  };\n"
        "  psu_ddr_1_memory: memory@800000000 {\n"
        '    compatible = "xlnx,psu-ddr-1.0";\n'
        '    device_type = "memory";\n'
        '    memory_type = "memory";\n'
        "    reg = <0x00000008 0x00000000 0x0 0x80000000>;\n"
        "  };\n"
        "  psu_qspi_linear_0_memory: memory@c0000000 {\n"
        '    compatible = "xlnx,psu-qspi-linear-1.0-memory";\n'
        '    device_type = "memory";\n'
        '    memory_type = "linear_flash";\n'
        "    reg = <0x0 0xc0000000 0x0 0x20000000>;\n"
        "  };\n"
        "};\n"
    )

    runner = SdtgenRunner()
    with patch(
        "adidt.xsa.parse.sdtgen.subprocess.run",
        side_effect=[_help_result(), _ok_result()],
    ):
        runner.run(xsa, out_dir)

    pcw = (out_dir / "pcw.dtsi").read_text()
    assert "reg = <0x0 0x0 0x0 0x7FF00000>;" in pcw
    assert "reg = <0x00000008 0x00000000 0x0 0x80000000>;" in pcw
    assert "psu_ddr_0_memory: memory@0" in pcw
    assert "psu_ddr_1_memory: memory@800000000" in pcw
    assert "psu_ocm_ram_0_memory: memory@FFFC0000" in pcw
    assert "psu_qspi_linear_0_memory: memory@c0000000" in pcw
    assert (
        'psu_ocm_ram_0_memory: memory@FFFC0000 {\n    compatible = "xlnx,psu-ocm-ram-0-1.0" , "mmio-sram";\n    memory_type = "memory";'
        in pcw
    )
    assert (
        'psu_qspi_linear_0_memory: memory@c0000000 {\n    compatible = "xlnx,psu-qspi-linear-1.0-memory";\n    memory_type = "linear_flash";'
        in pcw
    )


def test_versal_noc_ddr_stays_linux_memory():
    """Versal DDR is the NoC node: it must keep device_type and both 64-bit ranges.

    Without device_type Linux finds no RAM and panics at once ("Failed to allocate page table page").
    """
    text = (
        "/ {\n"
        "\taxi_noc_0_ddr_memory: memory@00000000 {\n"
        '\t\tcompatible = "xlnx,axi-noc-1.1";\n'
        '\t\txlnx,ip-name = "axi_noc";\n'
        '\t\tdevice_type = "memory";\n'
        "\t\treg = <0x0 0x00000000 0x0 0x80000000>, <0x00000008 0x00000000 0x0 0x80000000>;\n"
        '\t\tmemory_type = "memory";\n'
        "\t};\n"
        "\tsys_cips_pspmc_0_psv_ocm_ram_0_memory: memory@FFFC0000 {\n"
        '\t\tcompatible = "xlnx,psv-ocm-ram-0-1.0" , "mmio-sram";\n'
        '\t\tdevice_type = "memory";\n'
        "\t\treg = <0x0 0xFFFC0000 0x0 0x40000>;\n"
        "\t};\n"
        "};\n"
    )
    out = SdtgenRunner()._normalize_cpu_and_interrupt_nodes(text, "gic_a72")
    ddr, ocm = out.split("sys_cips_pspmc_0_psv_ocm_ram_0_memory")
    assert 'device_type = "memory";' in ddr
    assert "reg = <0x0 0x00000000 0x0 0x80000000>, <0x00000008 0x00000000 0x0 0x80000000>;" in ddr
    assert 'device_type = "memory";' not in ocm


def test_versal_noc_ddr_gets_device_type_when_missing():
    text = (
        "\tmemory@00000000 {\n"
        '\t\tcompatible = "xlnx,axi-noc-1.0";\n'
        "\t\treg = <0x0 0x0 0x0 0x80000000>;\n"
        "\t};\n"
    )
    out = SdtgenRunner()._normalize_cpu_and_interrupt_nodes(text)
    assert 'device_type = "memory";' in out
    assert "reg = <0x0 0x0 0x0 0x80000000>;" in out


def test_run_adds_missing_gem3_iommu_property(tmp_path):
    xsa = tmp_path / "design.xsa"
    xsa.write_bytes(b"fake")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    (out_dir / "system-top.dts").write_text("/dts-v1/;\n/ {}\n")
    (out_dir / "pcw.dtsi").write_text(
        (
            'smmu: iommu@fd800000 { status = "okay"; };\n'
            "gem3: ethernet@ff0e0000 {\n"
            '\tstatus = "okay";\n'
            '\tphy-mode = "rgmii-id";\n'
            "};\n"
        )
    )

    runner = SdtgenRunner()
    with patch(
        "adidt.xsa.parse.sdtgen.subprocess.run",
        side_effect=[_help_result(), _ok_result()],
    ):
        runner.run(xsa, out_dir)

    pcw = (out_dir / "pcw.dtsi").read_text()
    assert "iommus = <&smmu 0x877>;" in pcw


def test_zc706_base_tree_gains_its_ethernet_phy(tmp_path):
    top = tmp_path / "system-top.dts"
    top.write_text('/ {\n\tboard = "zc706";\n};\n')
    SdtgenRunner()._postprocess_generated_tree(tmp_path)
    text = top.read_text()
    assert "&gem0 {" in text
    assert "phy-handle = <&ethernet_phy>;" in text
    assert "ethernet_phy: ethernet-phy@7 {" in text
    SdtgenRunner()._postprocess_generated_tree(tmp_path)
    assert top.read_text().count("ethernet-phy@7") == 1


def test_other_boards_keep_their_ethernet_description(tmp_path):
    top = tmp_path / "system-top.dts"
    top.write_text('/ {\n\tboard = "zcu102";\n};\n')
    SdtgenRunner()._postprocess_generated_tree(tmp_path)
    assert "ethernet-phy" not in top.read_text()


def test_smmu_is_left_disabled(tmp_path):
    pcw = tmp_path / "pcw.dtsi"
    pcw.write_text(
        '&smmu {\n\tstatus = "okay";\n\txlnx,name = "psu_smmu_gpv";\n};\n'
        '&gem3 {\n\tstatus = "okay";\n};\n'
    )
    SdtgenRunner()._postprocess_generated_tree(tmp_path)
    text = pcw.read_text()
    assert '&smmu {\n\tstatus = "disabled";' in text
    assert '&gem3 {\n\tstatus = "okay";' in text


def test_run_normalizes_versal_tree(tmp_path):
    xsa = tmp_path / "design.xsa"
    xsa.write_bytes(b"fake")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    (out_dir / "versal.dtsi").write_text(
        "/ {\n"
        "  cpus_a72: cpus-a72@0 {\n  };\n"
        "  amba_apu: apu-bus {\n"
        "    gic_a72: interrupt-controller@f9000000 {\n"
        "      gic_its: msi-controller@f9020000 {\n      };\n"
        "    };\n"
        "  };\n"
        "  amba_rpu: rpu-bus {\n"
        "    gic_r5: interrupt-controller@f9000000 {\n    };\n"
        "  };\n"
        "  amba: axi {\n"
        "    ipi_pmc: mailbox@ff320000 {\n"
        '      compatible = "xlnx,zynqmp-ipi-mailbox";\n'
        "      child@0 {\n      };\n"
        "    };\n"
        "    serial0: serial@ff000000 {\n"
        '      compatible = "arm,pl011";\n'
        "    };\n"
        "  };\n"
        "};\n"
    )
    (out_dir / "pcw.dtsi").write_text(
        "&amba {\n"
        "  psm_tmr_manager_0: psm_tmr_manager_0@ffcc0000 {\n"
        "    xlnx,tmr = <1>;\n"
        '    compatible = "xlnx,tmr-manager-1.0";\n'
        "  };\n"
        "};\n"
    )
    (out_dir / "pl.dtsi").write_text(
        "&amba {\n  core@a4000000 {\n    interrupt-parent = <&imux>;\n  };\n};\n"
    )
    (out_dir / "system-top.dts").write_text(
        "/dts-v1/;\n"
        "/ {\n"
        "  axi_noc_0_ddr_memory: memory@00000000 {\n"
        '    compatible = "xlnx,axi-noc-1.1";\n'
        "    reg = <0x0 0x00000000 0x0 0x80000000>, "
        "<0x00000008 0x00000000 0x0 0x80000000>;\n"
        '    memory_type = "memory";\n'
        "  };\n"
        "};\n"
    )

    runner = SdtgenRunner()
    with patch(
        "adidt.xsa.parse.sdtgen.subprocess.run",
        side_effect=[_help_result(), _ok_result()],
    ):
        runner.run(xsa, out_dir)

    # The APU interrupt controller is the A72's on Versal, not gic_a53.
    assert "interrupt-parent = <&gic_a72>;" in (out_dir / "pl.dtsi").read_text()
    assert "cpus_a72: cpus {" in (out_dir / "versal.dtsi").read_text()
    top = (out_dir / "system-top.dts").read_text()
    # Without device_type the kernel finds no RAM and panics at boot.
    assert 'device_type = "memory";' in top
    assert (
        "reg = <0x0 0x00000000 0x0 0x80000000>, <0x00000008 0x00000000 0x0 0x80000000>;"
        in top
    )
    # Nodes of the firmware processors and the RPU are switched off; the
    # APU's own peripherals are left alone.
    for label in ("gic_its", "gic_r5", "ipi_pmc", "psm_tmr_manager_0"):
        assert f'&{label} {{\n\tstatus = "disabled";\n}};' in top
    assert "&serial0" not in top
    assert "&gic_a72" not in top


_QSPI_NODE = """\
\t\taxi_spi_2: axi_quad_spi@a4a80000 {
\t\t\tinterrupt-names = "ip2intc_irpt";
\t\t\tcompatible = "xlnx,axi-quad-spi-3.2", "xlnx,xps-spi-2.00.a";
\t\t\tinterrupt-parent = <&gic>;
\t\t\tinterrupts = <0x0 0x5d 0x1>;
\t\t\tad9084@0 {
\t\t\t\tcompatible = "adi,ad9084";
\t\t\t\tinterrupts = <0x0 0x10 0x1>;
\t\t\t};
\t\t};
\t\taxi_jesd204_rx@a4a90000 {
\t\t\tcompatible = "adi,axi-jesd204-rx-1.0";
\t\t\tinterrupts = <0 95 1>;
\t\t};
"""


def test_axi_quad_spi_interrupt_made_level_high():
    out = SdtgenRunner.level_trigger_spi_interrupts(_QSPI_NODE)
    assert "\t\t\tinterrupts = <0x0 0x5d 4>;\n" in out
    # children of the SPI controller and other nodes keep their trigger type
    assert "interrupts = <0x0 0x10 0x1>;" in out
    assert "interrupts = <0 95 1>;" in out


def test_axi_quad_spi_interrupt_decimal_and_level_untouched():
    dec = _QSPI_NODE.replace("<0x0 0x5d 0x1>", "<0 93 1>")
    assert "interrupts = <0 93 4>;" in SdtgenRunner.level_trigger_spi_interrupts(dec)
    level = _QSPI_NODE.replace("<0x0 0x5d 0x1>", "<0 93 4>")
    assert SdtgenRunner.level_trigger_spi_interrupts(level) == level


def test_fix_interrupt_triggers_rewrites_files(tmp_path):
    (tmp_path / "pl.dtsi").write_text(_QSPI_NODE)
    SdtgenRunner().fix_interrupt_triggers(tmp_path)
    assert "interrupts = <0x0 0x5d 4>;" in (tmp_path / "pl.dtsi").read_text()
