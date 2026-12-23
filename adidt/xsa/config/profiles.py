"""Built-in board profiles and profile merging utilities."""

import json
from copy import deepcopy
from pathlib import Path
from typing import Any

from ..exceptions import ProfileError


_AD9081_BOARD_ALLOWED_KEYS = {
    "clock_spi",
    "clock_cs",
    "adc_spi",
    "adc_cs",
    "reset_gpio",
    "sysref_req_gpio",
    "rx1_enable_gpio",
    "rx2_enable_gpio",
    "tx1_enable_gpio",
    "tx2_enable_gpio",
    "hmc7044_channel_blocks",
}
_ADRV9009_BOARD_ALLOWED_KEYS = {
    "misc_clk_hz",
    "spi_bus",
    "clk_cs",
    "trx_cs",
    "trx_reset_gpio",
    "trx_sysref_req_gpio",
    "trx_spi_max_frequency",
    "ad9528_vcxo_freq",
    "ad9528_reset_gpio",
    "ad9528_jesd204_max_sysref_hz",
    "rx_link_id",
    "rx_os_link_id",
    "tx_link_id",
    "tx_octets_per_frame",
    "rx_os_octets_per_frame",
    "ad9371_profile_path",
    "trx_profile_props",
    "ad9528_channel_blocks",
    "sysid_label",
    "dac_fifo_bypass_gpio",
    "dac_fifo_enable",
    "adc_fir_filter_gpio",
    "dac_fir_filter_gpio",
    # HMC7044 / dual-transceiver (FMComms8, ADRV9009-ZU11EG SoM) keys
    "hmc7044_vcxo_frequency",
    "hmc7044_pll2_output_frequency",
    "hmc7044_rx_channel",
    "hmc7044_tx_channel",
    "hmc7044_xcvr_channel",
    "hmc7044_tx_xcvr_channel",
    "hmc7044_trx0_dev_channel",
    "hmc7044_trx0_sysref_dev_channel",
    "hmc7044_trx0_sysref_fmc_channel",
    "hmc7044_trx1_dev_channel",
    "hmc7044_trx1_sysref_dev_channel",
    "hmc7044_trx1_sysref_fmc_channel",
    "trx2_cs",
    "trx2_reset_gpio",
    "hmc7044_channel_blocks",
}
_AD9084_BOARD_ALLOWED_KEYS = {
    "converter_spi",
    "converter_cs",
    "clock_spi",
    "hmc7044_cs",
    "vcxo_hz",
    "pll2_output_hz",
    "fpga_refclk_channel",
    "firmware_name",
    "reset_gpio",
    "rx_sys_clk_select",
    "tx_sys_clk_select",
    "rx_out_clk_select",
    "tx_out_clk_select",
    "rx_a_link_id",
    "rx_b_link_id",
    "tx_a_link_id",
    "tx_b_link_id",
    "hmc7044_channel_blocks",
    "hmc7044_channels",
    "hmc7044_spi_max_hz",
    "pll1_clkin_frequencies",
    "jesd204_max_sysref_hz",
    "pll1_loop_bandwidth_hz",
    "pll1_ref_prio_ctrl",
    "pll1_ref_autorevert",
    "pll1_charge_pump_ua",
    "pfd1_max_freq_hz",
    "sysref_timer_divider",
    "pulse_generator_mode",
    "clkin0_buffer_mode",
    "clkin1_buffer_mode",
    "oscin_buffer_mode",
    "gpi_controls",
    "gpo_controls",
    "adf4382_cs",
    "dev_clk_source",
    "dev_clk_ref",
    "dev_clk_scales",
    "dev_clk_channel",
    "converter_spi_max_hz",
    "subclass",
    "side_b_separate_tpl",
    "jrx0_physical_lane_mapping",
    "jtx0_logical_lane_mapping",
    "jrx1_physical_lane_mapping",
    "jtx1_logical_lane_mapping",
    "hsci_label",
    "hsci_speed_mhz",
    "hsci_auto_linkup",
    # Versal / VPK180
    "gpio_label",
    "fixed_link_clocks",
    "shared_side_b_links",
    "jesd204c",
    "rx_lane_rate_khz",
    "tx_lane_rate_khz",
    "rx_link_clk_hz",
    "tx_link_clk_hz",
    "rx_phy_reset_gpios",
    "tx_phy_reset_gpios",
    "adf4382_ref_clk",
    "adf4382_spi_max_hz",
    "adf4030",
    "hsci_clkgen_label",
    "rx_data_offload_label",
    "tx_data_offload_label",
    "sysid_label",
    "converter_extra_props",
}
_FMCDAQ2_BOARD_ALLOWED_KEYS = {
    "spi_bus",
    "clock_cs",
    "adc_cs",
    "dac_cs",
    "clock_vcxo_hz",
    "clock_spi_max_frequency",
    "adc_spi_max_frequency",
    "dac_spi_max_frequency",
    "adc_core_label",
    "dac_core_label",
    "adc_dma_label",
    "dac_dma_label",
    "adc_xcvr_label",
    "dac_xcvr_label",
    "adc_jesd_label",
    "dac_jesd_label",
    "adc_jesd_link_id",
    "dac_jesd_link_id",
    "adc_device_clk_idx",
    "adc_sysref_clk_idx",
    "adc_xcvr_ref_clk_idx",
    "adc_sampling_frequency_hz",
    "dac_device_clk_idx",
    "dac_xcvr_ref_clk_idx",
    "gpio_controller",
    "clk_sync_gpio",
    "clk_status0_gpio",
    "clk_status1_gpio",
    "dac_txen_gpio",
    "dac_reset_gpio",
    "dac_irq_gpio",
    "adc_powerdown_gpio",
    "adc_fastdetect_a_gpio",
    "adc_fastdetect_b_gpio",
}
_LIST_ONLY_KEYS = {
    "hmc7044_channel_blocks",
    "hmc7044_channels",
    "pll1_clkin_frequencies",
    "gpi_controls",
    "gpo_controls",
    "trx_profile_props",
    "ad9528_channel_blocks",
}

_AD9081_BOARD_INT_KEYS = {
    "clock_cs",
    "adc_cs",
    "reset_gpio",
    "sysref_req_gpio",
    "rx1_enable_gpio",
    "rx2_enable_gpio",
    "tx1_enable_gpio",
    "tx2_enable_gpio",
}
_AD9081_BOARD_STR_KEYS = {"clock_spi", "adc_spi"}
_ADRV9009_BOARD_INT_KEYS = {
    "misc_clk_hz",
    "dac_fifo_bypass_gpio",
    "adc_fir_filter_gpio",
    "dac_fir_filter_gpio",
    "clk_cs",
    "trx_cs",
    "trx_reset_gpio",
    "trx_sysref_req_gpio",
    "trx_spi_max_frequency",
    "ad9528_vcxo_freq",
    "ad9528_reset_gpio",
    "ad9528_jesd204_max_sysref_hz",
    "rx_link_id",
    "rx_os_link_id",
    "tx_link_id",
    "tx_octets_per_frame",
    "rx_os_octets_per_frame",
    # HMC7044 / dual-transceiver numeric keys
    "hmc7044_vcxo_frequency",
    "hmc7044_pll2_output_frequency",
    "hmc7044_rx_channel",
    "hmc7044_tx_channel",
    "hmc7044_xcvr_channel",
    "hmc7044_tx_xcvr_channel",
    "hmc7044_trx0_dev_channel",
    "hmc7044_trx0_sysref_dev_channel",
    "hmc7044_trx0_sysref_fmc_channel",
    "hmc7044_trx1_dev_channel",
    "hmc7044_trx1_sysref_dev_channel",
    "hmc7044_trx1_sysref_fmc_channel",
    "trx2_cs",
    "trx2_reset_gpio",
}
_AD9084_BOARD_INT_KEYS = {
    "converter_cs",
    "hmc7044_cs",
    "vcxo_hz",
    "pll2_output_hz",
    "fpga_refclk_channel",
    "reset_gpio",
    "rx_sys_clk_select",
    "tx_sys_clk_select",
    "rx_out_clk_select",
    "tx_out_clk_select",
    "rx_a_link_id",
    "rx_b_link_id",
    "tx_a_link_id",
    "tx_b_link_id",
    "hmc7044_spi_max_hz",
    "jesd204_max_sysref_hz",
    "pll1_loop_bandwidth_hz",
    "pll1_charge_pump_ua",
    "pfd1_max_freq_hz",
    "sysref_timer_divider",
    "pulse_generator_mode",
    "adf4382_cs",
    "dev_clk_channel",
    "converter_spi_max_hz",
    "subclass",
    "hsci_speed_mhz",
}
_ADRV9009_BOARD_STR_KEYS = {"spi_bus", "ad9371_profile_path", "sysid_label"}
_ADRV9003_BOARD_ALLOWED_KEYS = {
    "label",
    "spi_cs",
    "spi_max_frequency",
    "reset_gpio",
    "rx_link_id",
    "tx_link_id",
    "trx_profile_props",
}
_ADRV9003_BOARD_INT_KEYS = {
    "spi_cs",
    "spi_max_frequency",
    "reset_gpio",
    "rx_link_id",
    "tx_link_id",
}
_ADRV9003_BOARD_STR_KEYS = {"label"}
_AD9084_BOARD_STR_KEYS = {
    "converter_spi",
    "clock_spi",
    "firmware_name",
    "pll1_ref_prio_ctrl",
    "clkin0_buffer_mode",
    "clkin1_buffer_mode",
    "oscin_buffer_mode",
    "dev_clk_source",
    "dev_clk_ref",
    "dev_clk_scales",
    "jrx0_physical_lane_mapping",
    "jtx0_logical_lane_mapping",
    "jrx1_physical_lane_mapping",
    "jtx1_logical_lane_mapping",
    "hsci_label",
}
_FMCDAQ2_BOARD_INT_KEYS = {
    "clock_cs",
    "adc_cs",
    "dac_cs",
    "clock_vcxo_hz",
    "clock_spi_max_frequency",
    "adc_spi_max_frequency",
    "dac_spi_max_frequency",
    "adc_jesd_link_id",
    "dac_jesd_link_id",
    "adc_device_clk_idx",
    "adc_sysref_clk_idx",
    "adc_xcvr_ref_clk_idx",
    "adc_sampling_frequency_hz",
    "dac_device_clk_idx",
    "dac_xcvr_ref_clk_idx",
    "clk_sync_gpio",
    "clk_status0_gpio",
    "clk_status1_gpio",
    "dac_txen_gpio",
    "dac_reset_gpio",
    "dac_irq_gpio",
    "adc_powerdown_gpio",
    "adc_fastdetect_a_gpio",
    "adc_fastdetect_b_gpio",
}
_FMCDAQ2_BOARD_STR_KEYS = {
    "spi_bus",
    "adc_core_label",
    "dac_core_label",
    "adc_dma_label",
    "dac_dma_label",
    "adc_xcvr_label",
    "dac_xcvr_label",
    "adc_jesd_label",
    "dac_jesd_label",
    "gpio_controller",
}


# Keys a profile may set to null: the property is then left out of the devicetree and the
# driver's own default applies (instead of the builder's)
_NULLABLE_KEYS = {"pll1_charge_pump_ua", "pfd1_max_freq_hz"}


def _is_valid_int(value: Any) -> bool:
    """Return True if *value* is a plain integer (not a bool)."""
    return isinstance(value, int) and not isinstance(value, bool)


def _validate_typed_keys(
    board_name: str,
    values: dict[str, Any],
    int_keys: set[str],
    str_keys: set[str],
) -> None:
    """Raise ProfileError if any key in *values* has the wrong type for its category."""
    for key in int_keys.intersection(values):
        value = values[key]
        if value is None and key in _NULLABLE_KEYS:
            continue
        if not _is_valid_int(value):
            raise ProfileError(
                f"invalid profile defaults.{board_name}.{key}: expected integer"
            )
        if value < 0:
            raise ProfileError(
                f"invalid profile defaults.{board_name}.{key}: must be >= 0"
            )
    for key in str_keys.intersection(values):
        value = values[key]
        if not isinstance(value, str) or not value.strip():
            raise ProfileError(
                f"invalid profile defaults.{board_name}.{key}: expected non-empty string"
            )


def _validate_board_defaults(
    board_name: str, values: dict[str, Any], allowed: set[str]
) -> None:
    """Raise ProfileError if *values* contains unknown keys or list-only keys with wrong types."""
    unknown_keys = sorted(set(values) - allowed)
    if unknown_keys:
        unknown = ", ".join(unknown_keys)
        raise ProfileError(
            f"invalid profile defaults.{board_name}: unknown key(s): {unknown}"
        )
    for key in _LIST_ONLY_KEYS.intersection(values):
        if not isinstance(values[key], list):
            raise ProfileError(
                f"invalid profile defaults.{board_name}.{key}: must be a list"
            )


def _validate_profile_defaults(defaults: dict[str, Any]) -> None:
    """Validate all recognised board-defaults sections in *defaults*, raising ProfileError on violations."""
    ad9081_board = defaults.get("ad9081_board")
    if ad9081_board is not None:
        if not isinstance(ad9081_board, dict):
            raise ProfileError("invalid profile defaults.ad9081_board: expected object")
        _validate_board_defaults(
            "ad9081_board", ad9081_board, _AD9081_BOARD_ALLOWED_KEYS
        )
        _validate_typed_keys(
            "ad9081_board",
            ad9081_board,
            _AD9081_BOARD_INT_KEYS,
            _AD9081_BOARD_STR_KEYS,
        )

    adrv9009_board = defaults.get("adrv9009_board")
    if adrv9009_board is not None:
        if not isinstance(adrv9009_board, dict):
            raise ProfileError(
                "invalid profile defaults.adrv9009_board: expected object"
            )
        _validate_board_defaults(
            "adrv9009_board", adrv9009_board, _ADRV9009_BOARD_ALLOWED_KEYS
        )
        _validate_typed_keys(
            "adrv9009_board",
            adrv9009_board,
            _ADRV9009_BOARD_INT_KEYS,
            _ADRV9009_BOARD_STR_KEYS,
        )

    if "adrv9040_board" in defaults:
        from .board_configs import ADRV9040BoardConfig

        try:
            ADRV9040BoardConfig.from_dict(defaults["adrv9040_board"])
        except (TypeError, ValueError) as exc:
            raise ProfileError(
                f"invalid profile defaults.adrv9040_board: {exc}"
            ) from exc

    adrv9003_board = defaults.get("adrv9003_board")
    if adrv9003_board is not None:
        if not isinstance(adrv9003_board, dict):
            raise ProfileError(
                "invalid profile defaults.adrv9003_board: expected object"
            )
        _validate_board_defaults(
            "adrv9003_board", adrv9003_board, _ADRV9003_BOARD_ALLOWED_KEYS
        )
        _validate_typed_keys(
            "adrv9003_board",
            adrv9003_board,
            _ADRV9003_BOARD_INT_KEYS,
            _ADRV9003_BOARD_STR_KEYS,
        )

    ad9084_board = defaults.get("ad9084_board")
    if ad9084_board is not None:
        if not isinstance(ad9084_board, dict):
            raise ProfileError("invalid profile defaults.ad9084_board: expected object")
        _validate_board_defaults(
            "ad9084_board", ad9084_board, _AD9084_BOARD_ALLOWED_KEYS
        )
        _validate_typed_keys(
            "ad9084_board",
            ad9084_board,
            _AD9084_BOARD_INT_KEYS,
            _AD9084_BOARD_STR_KEYS,
        )

    fmcdaq2_board = defaults.get("fmcdaq2_board")
    if fmcdaq2_board is not None:
        if not isinstance(fmcdaq2_board, dict):
            raise ProfileError(
                "invalid profile defaults.fmcdaq2_board: expected object"
            )
        _validate_board_defaults(
            "fmcdaq2_board", fmcdaq2_board, _FMCDAQ2_BOARD_ALLOWED_KEYS
        )
        _validate_typed_keys(
            "fmcdaq2_board",
            fmcdaq2_board,
            _FMCDAQ2_BOARD_INT_KEYS,
            _FMCDAQ2_BOARD_STR_KEYS,
        )


def _is_lines(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(line, str) for line in value)


def _validate_design(name: str, design: Any) -> None:
    """Check the shape of a declarative profile's ``design`` section."""

    def fail(reason: str) -> None:
        raise ProfileError(f"invalid profile design for {name}: {reason}")

    if not isinstance(design, dict):
        fail("expected object")
    for key in ("project", "carrier"):
        if not isinstance(design.get(key), str) or not design[key]:
            fail(f"missing {key}")
    for index, entry in enumerate(design.get("pl", [])):
        where = f"pl[{index}]"
        if not isinstance(entry, dict):
            fail(f"{where}: expected object")
        if isinstance(entry.get("instance"), str) == isinstance(
            entry.get("address"), int
        ):
            fail(f"{where}: needs exactly one of instance or address")
        if not isinstance(entry.get("node"), str) or not entry["node"]:
            fail(f"{where}: missing node")
        if not _is_lines(entry.get("body", [])) or not _is_lines(
            entry.get("labels", [])
        ):
            fail(f"{where}: body and labels must be lists of strings")
        reg = entry.get("reg", [])
        if not isinstance(reg, list) or not all(
            isinstance(pair, list)
            and len(pair) == 2
            and all(_is_valid_int(cell) for cell in pair)
            for pair in reg
        ):
            fail(f"{where}: reg must be a list of [offset, size] pairs")
    if not _is_lines(design.get("root", [])):
        fail("root must be a list of strings")
    bus = design.get("bus", [])
    if not isinstance(bus, list) or not all(_is_lines(node) for node in bus):
        fail("bus must be a list of node line lists")
    for index, overlay in enumerate(design.get("overlays", [])):
        if (
            not isinstance(overlay, dict)
            or not isinstance(overlay.get("target"), str)
            or not overlay["target"].startswith("&")
            or not _is_lines(overlay.get("body"))
        ):
            fail(f"overlays[{index}]: needs an &target and a body of strings")


class ProfileManager:
    """Loads built-in XSA board profiles."""

    def __init__(self, profile_dir: Path | None = None):
        """Initialize the manager, defaulting to the built-in ``profiles/`` directory."""
        self.profile_dir = profile_dir or (Path(__file__).parent / "profiles")

    def list_profiles(self) -> list[str]:
        """Return sorted names of all available profile JSON files."""
        if not self.profile_dir.exists():
            return []
        return sorted(p.stem for p in self.profile_dir.glob("*.json"))

    def find_design_profile(
        self, project: str, carrier: str, variant: str = ""
    ) -> str | None:
        """Return the profile declared for an HDL design, or None.

        Profiles with a ``design`` section name the HDL project, carrier and
        build variant they describe; that identity comes from the XSA's
        system-ID ROM, so it selects the right profile even where the
        netlist alone is ambiguous.
        """
        if not project or not carrier:
            return None
        for name in self.list_profiles():
            try:
                design = json.loads((self.profile_dir / f"{name}.json").read_text())
            except (OSError, json.JSONDecodeError):
                continue
            design = design.get("design") if isinstance(design, dict) else None
            if (
                isinstance(design, dict)
                and design.get("project") == project
                and design.get("carrier") == carrier
                and (design.get("variant") or "") == variant
                and design.get("default", True)
            ):
                return name
        return None

    def load(self, name: str) -> dict[str, Any]:
        """Load, validate, and return the profile dict for *name*; raises ProfileError on failure."""
        path = self.profile_dir / f"{name}.json"
        if not path.exists():
            raise ProfileError(f"profile not found: {name}")
        try:
            profile = json.loads(path.read_text())
        except json.JSONDecodeError as ex:
            raise ProfileError(f"invalid profile JSON for {name}: {ex}") from ex

        if not isinstance(profile, dict):
            raise ProfileError(f"invalid profile format for {name}: expected object")
        defaults = profile.get("defaults")
        if defaults is None or not isinstance(defaults, dict):
            raise ProfileError(f"invalid profile format for {name}: missing defaults")
        _validate_profile_defaults(defaults)
        if "design" in profile:
            _validate_design(name, profile["design"])
        return profile


def merge_profile_defaults(
    cfg: dict[str, Any], profile: dict[str, Any]
) -> dict[str, Any]:
    """Merge profile defaults into cfg, preserving explicit cfg values."""

    def _merge(defaults: dict[str, Any], current: dict[str, Any]) -> dict[str, Any]:
        merged: dict[str, Any] = deepcopy(current)
        for key, val in defaults.items():
            if key not in merged:
                merged[key] = deepcopy(val)
            elif isinstance(val, dict) and isinstance(merged[key], dict):
                merged[key] = _merge(val, merged[key])
        return merged

    defaults = profile.get("defaults", {})
    return _merge(defaults, cfg)
