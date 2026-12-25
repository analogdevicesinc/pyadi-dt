"""The booted-vs-generated device tree comparison used by hardware tests."""

from test.hw._dt_compare import adi_differences

BOOTED = """
/dts-v1/;
/ {
	axi {
		jesd@a4a90000 {
			compatible = "adi,axi-jesd204-rx-1.0";
			reg = <0x00 0xa4a90000 0x00 0x1000>;
			adi,octets-per-frame = <0x04>;
			phandle = <0x05>;
		};
		axi-ad9084-rx-hpc@a4a10000 {
			compatible = "adi,axi-ad9081-rx-1.0";
			reg = <0x00 0xa4a10000 0x00 0x2000>;
		};
		hsci@bc500000 {
			compatible = "adi,axi-hsci-1.0.a";
			reg = <0x00 0xbc500000 0x00 0x40000>;
			phandle = <0x07>;
		};
	};
	spi {
		clock@1 {
			compatible = "adi,hmc7044";
			reg = <0x01>;
			adi,pll2-output-frequency = <0xb71b0000>;
			adi,axi-hsci-connected = <0x07>;
			channel@1 {
				reg = <0x01>;
				adi,divider = <0x08>;
			};
		};
	};
	other@0 {
		compatible = "xlnx,versal-sysmon";
		vendor,property = <0x01>;
	};
};
"""


def _generated() -> str:
    """The same tree with other phandle numbers, as an independent compile gives."""
    return BOOTED.replace("<0x05>", "<0x30>").replace("<0x07>", "<0x31>")


def test_identical_tree_with_renumbered_phandles_matches():
    assert adi_differences(BOOTED, _generated()) == []


def test_reg_size_and_non_adi_nodes_are_ignored():
    generated = _generated().replace("0x00 0x1000>", "0x00 0x4000>")
    generated = generated.replace(
        "vendor,property = <0x01>", "vendor,property = <0x02>"
    )
    assert adi_differences(BOOTED, generated) == []


def test_changed_property_is_reported():
    generated = _generated().replace(
        "adi,octets-per-frame = <0x04>", "adi,octets-per-frame = <0x08>"
    )
    assert adi_differences(BOOTED, generated) == [
        "adi,axi-jesd204-rx-1.0@a4a90000: adi,octets-per-frame booted=<0x04> generated=<0x08>"
    ]


def test_phandle_to_another_node_is_reported():
    generated = _generated().replace(
        "adi,axi-hsci-connected = <0x31>", "adi,axi-hsci-connected = <0x30>"
    )
    [difference] = adi_differences(BOOTED, generated)
    assert difference.startswith("adi,hmc7044@1: adi,axi-hsci-connected booted=")
    assert "adi,axi-jesd204-rx-1.0" in difference


def test_child_node_property_is_compared():
    generated = _generated().replace("adi,divider = <0x08>", "adi,divider = <0x10>")
    assert adi_differences(BOOTED, generated) == [
        "adi,hmc7044@1/channel@1: adi,divider booted=<0x08> generated=<0x10>"
    ]


def test_missing_node_at_address_is_reported():
    generated = _generated().replace("jesd@a4a90000", "jesd@a4a80000")
    assert adi_differences(BOOTED, generated) == [
        "adi,axi-jesd204-rx-1.0@a4a90000: no generated node with this compatible and address"
    ]


def test_tolerated_differences_are_skipped():
    generated = _generated().replace(
        "\t\t\tadi,pll2-output-frequency = <0xb71b0000>;\n", ""
    )
    generated = generated.replace("channel@1", "channel@2")
    assert len(adi_differences(BOOTED, generated)) == 2
    assert (
        adi_differences(
            BOOTED,
            generated,
            tolerated=[
                "adi,hmc7044@1:adi,pll2-output-frequency",
                "adi,hmc7044@1/channel@1",
            ],
        )
        == []
    )


def test_node_name_is_compared_where_iio_uses_it():
    """cf_axi_adc names the IIO device after the node, so a rename matters."""
    generated = _generated().replace(
        "axi-ad9084-rx-hpc@a4a10000", "ad_ip_jesd204_tpl_adc@a4a10000"
    )
    generated = generated.replace("jesd@a4a90000", "axi_jesd204_rx@a4a90000")
    assert adi_differences(BOOTED, generated) == [
        "adi,axi-ad9081-rx-1.0@a4a10000: node name booted=axi-ad9084-rx-hpc"
        " generated=ad_ip_jesd204_tpl_adc"
    ]
    tolerated = ["adi,axi-ad9081-rx-1.0@a4a10000:name"]
    assert adi_differences(BOOTED, generated, tolerated) == []
