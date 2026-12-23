"""Public board configuration dataclasses for the XSA-to-DeviceTree pipeline.

These types formalize the raw ``dict[str, Any]`` configuration that the pipeline
has historically accepted.  Each board family has a dedicated dataclass with
typed fields and defaults matching the existing ``.get(key, default)`` patterns
in :mod:`adidt.xsa.build.node_builder`.

Backward compatibility
~~~~~~~~~~~~~~~~~~~~~~

Every config type provides a ``from_dict`` class method so that JSON profiles,
MCP server requests, and existing test dicts continue to work unchanged::

    cfg = FMCDAQ2BoardConfig.from_dict(raw_dict)

Validation
~~~~~~~~~~

``__post_init__`` on each type runs the same checks that ``profiles.py``
``_validate_typed_keys`` previously performed (non-negative ints, non-empty
strings).  Construct the object to validate; catch ``ValueError`` on failure.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field, fields
from typing import Any, Optional


# ---------------------------------------------------------------------------
# Shared types
# ---------------------------------------------------------------------------


class _ImplicitFramingDefault(int):
    """Keep the generic Python default distinct from an explicit assignment."""


@dataclass
class JesdLinkParams:
    """JESD204 framing parameters for one direction (RX or TX)."""

    F: int = _ImplicitFramingDefault(1)
    K: int = 32
    M: int = 2
    L: int = 4
    Np: int = 16
    S: int = 1

    def to_dict(self, *, default_f: int = 1) -> dict[str, int]:
        """Serialize framing with the implicit F resolved for the target board.

        The nominal generic default remains 1 for Python callers. Assigning
        any ordinary integer, including 1, makes it an explicit override.
        """
        result = dataclasses.asdict(self)
        if isinstance(self.F, _ImplicitFramingDefault):
            result["F"] = default_f
        return result

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "JesdLinkParams":
        """Construct from a dict, coercing values to int."""
        return cls(**{f.name: int(d[f.name]) for f in fields(cls) if f.name in d})


@dataclass
class JesdConfig:
    """JESD204 configuration for RX and TX directions."""

    rx: JesdLinkParams = field(default_factory=JesdLinkParams)
    tx: JesdLinkParams = field(default_factory=JesdLinkParams)
    rx_os: Optional[JesdLinkParams] = None

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "JesdConfig":
        """Construct from a ``{"rx": {...}, "tx": {...}}`` dict."""
        rx = JesdLinkParams.from_dict(d.get("rx", {}))
        tx = JesdLinkParams.from_dict(d.get("tx", {}))
        rx_os = (
            JesdLinkParams.from_dict(d["rx_os"]) if d.get("rx_os") is not None else None
        )
        return cls(rx=rx, tx=tx, rx_os=rx_os)


@dataclass
class ClockConfig:
    """Clock routing configuration shared across board families."""

    rx_device_clk_label: str = "clkgen"
    rx_device_clk_index: int = 0
    tx_device_clk_label: str = "clkgen"
    tx_device_clk_index: int = 0
    rx_b_device_clk_index: Optional[int] = None
    tx_b_device_clk_index: Optional[int] = None
    # HMC7044 channel mapping (used by AD9081 profiles)
    hmc7044_rx_channel: Optional[int] = None
    hmc7044_tx_channel: Optional[int] = None

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ClockConfig":
        """Construct from a clock config dict, ignoring unknown keys."""
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in known})


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------


def _validate_non_negative_int(value: int, name: str) -> None:
    """Raise ValueError if *value* is not a non-negative integer."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name}: expected integer, got {type(value).__name__}")
    if value < 0:
        raise ValueError(f"{name}: must be >= 0, got {value}")


def _validate_non_empty_str(value: str, name: str) -> None:
    """Raise ValueError if *value* is not a non-empty string."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name}: expected non-empty string")


def _board_from_dict(cls: type, d: dict[str, Any], strict: bool = False) -> Any:
    """Construct a board config dataclass from a dict.

    Unknown keys are silently ignored unless *strict* is True.
    Missing keys use field defaults.
    """
    known = {f.name for f in fields(cls)}
    if strict:
        unknown = sorted(set(d) - known)
        if unknown:
            raise ValueError(f"{cls.__name__}: unknown key(s): {', '.join(unknown)}")
    kwargs: dict[str, Any] = {}
    for f in fields(cls):
        if f.name in d:
            val = d[f.name]
            # Coerce int fields (but not Optional/Any/list fields)
            if f.type == "int" and val is not None:
                val = int(val)
            kwargs[f.name] = val
    return cls(**kwargs)


# ---------------------------------------------------------------------------
# FMCDAQ2
# ---------------------------------------------------------------------------


@dataclass
class FMCDAQ2BoardConfig:
    """Board-level configuration for FMCDAQ2 designs (AD9523-1 + AD9680 + AD9144).

    Example::

        cfg = FMCDAQ2BoardConfig.from_dict({
            "spi_bus": "spi0",
            "clock_cs": 0,
            "adc_cs": 2,
            "dac_cs": 1,
        })
    """

    spi_bus: str = "spi0"
    clock_cs: int = 0
    adc_cs: int = 2
    dac_cs: int = 1
    clock_vcxo_hz: int = 125_000_000
    clock_spi_max_frequency: int = 10_000_000
    adc_spi_max_frequency: int = 1_000_000
    dac_spi_max_frequency: int = 1_000_000
    adc_dma_label: str = "axi_ad9680_dma"
    dac_dma_label: str = "axi_ad9144_dma"
    adc_core_label: str = "axi_ad9680_core"
    dac_core_label: str = "axi_ad9144_core"
    adc_xcvr_label: str = "axi_ad9680_adxcvr"
    dac_xcvr_label: str = "axi_ad9144_adxcvr"
    adc_jesd_label: str = "axi_ad9680_jesd204_rx"
    dac_jesd_label: str = "axi_ad9144_jesd204_tx"
    adc_jesd_link_id: int = 0
    dac_jesd_link_id: int = 0
    gpio_controller: str = "gpio0"
    adc_device_clk_idx: int = 13
    adc_sysref_clk_idx: int = 5
    adc_xcvr_ref_clk_idx: int = 4
    adc_sampling_frequency_hz: int = 1_000_000_000
    dac_device_clk_idx: int = 1
    dac_xcvr_ref_clk_idx: int = 9
    clk_sync_gpio: Any = None
    clk_status0_gpio: Any = None
    clk_status1_gpio: Any = None
    dac_txen_gpio: Any = None
    dac_reset_gpio: Any = None
    dac_irq_gpio: Any = None
    adc_powerdown_gpio: Any = None
    adc_fastdetect_a_gpio: Any = None
    adc_fastdetect_b_gpio: Any = None

    def __post_init__(self) -> None:
        _validate_non_empty_str(self.spi_bus, "spi_bus")
        for f in fields(self):
            if f.type == "int":
                _validate_non_negative_int(getattr(self, f.name), f.name)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "FMCDAQ2BoardConfig":
        """Construct from a board config dict, ignoring unknown keys."""
        return _board_from_dict(cls, d)


# ---------------------------------------------------------------------------
# FMCDAQ3
# ---------------------------------------------------------------------------


@dataclass
class FMCDAQ3BoardConfig:
    """Board-level configuration for FMCDAQ3 designs (AD9528 + AD9680 + AD9152)."""

    spi_bus: str = "spi0"
    clock_cs: int = 0
    adc_cs: int = 2
    dac_cs: int = 1
    clock_vcxo_hz: int = 100_000_000
    clock_spi_max_frequency: int = 10_000_000
    adc_spi_max_frequency: int = 10_000_000
    dac_spi_max_frequency: int = 10_000_000
    adc_dma_label: str = "axi_ad9680_dma"
    dac_dma_label: str = "axi_ad9152_dma"
    adc_core_label: str = "axi_ad9680_tpl_core_adc_tpl_core"
    dac_core_label: str = "axi_ad9152_tpl_core_dac_tpl_core"
    adc_xcvr_label: str = "axi_ad9680_xcvr"
    dac_xcvr_label: str = "axi_ad9152_xcvr"
    adc_jesd_label: str = "axi_ad9680_jesd_rx_axi"
    dac_jesd_label: str = "axi_ad9152_jesd_tx_axi"
    adc_jesd_link_id: int = 0
    dac_jesd_link_id: int = 0
    gpio_controller: str = "gpio"
    adc_device_clk_idx: int = 13
    adc_xcvr_ref_clk_idx: int = 9
    adc_sampling_frequency_hz: int = 1_233_333_333
    dac_device_clk_idx: int = 2
    dac_xcvr_ref_clk_idx: int = 4
    clk_status0_gpio: Any = None
    clk_status1_gpio: Any = None
    dac_txen_gpio: Any = None
    dac_irq_gpio: Any = None
    adc_powerdown_gpio: Any = None
    adc_fastdetect_a_gpio: Any = None
    adc_fastdetect_b_gpio: Any = None
    ad9152_jesd_link_mode: int = 4

    def __post_init__(self) -> None:
        _validate_non_empty_str(self.spi_bus, "spi_bus")
        for f in fields(self):
            if f.type == "int":
                _validate_non_negative_int(getattr(self, f.name), f.name)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "FMCDAQ3BoardConfig":
        """Construct from a board config dict, ignoring unknown keys."""
        return _board_from_dict(cls, d)


# ---------------------------------------------------------------------------
# AD9172
# ---------------------------------------------------------------------------


@dataclass
class AD9172BoardConfig:
    """Board-level configuration for AD9172 DAC designs (HMC7044 + AD9172)."""

    spi_bus: str = "spi0"
    clock_cs: int = 0
    dac_cs: int = 1
    clock_spi_max_frequency: int = 10_000_000
    dac_spi_max_frequency: int = 1_000_000
    dac_core_label: str = "axi_ad9172_core"
    dac_xcvr_label: str = "axi_ad9172_adxcvr"
    dac_jesd_label: str = "axi_ad9172_jesd_tx_axi"
    dac_jesd_link_id: int = 0
    hmc7044_ref_clk_hz: int = 122_880_000
    hmc7044_vcxo_hz: int = 122_880_000
    hmc7044_out_freq_hz: int = 2_949_120_000
    ad9172_dac_rate_khz: int = 11_796_480
    ad9172_jesd_link_mode: int = 4
    ad9172_dac_interpolation: int = 8
    ad9172_channel_interpolation: int = 4
    ad9172_clock_output_divider: int = 4

    def __post_init__(self) -> None:
        _validate_non_empty_str(self.spi_bus, "spi_bus")
        for f in fields(self):
            if f.type == "int":
                _validate_non_negative_int(getattr(self, f.name), f.name)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "AD9172BoardConfig":
        """Construct from a board config dict, ignoring unknown keys."""
        return _board_from_dict(cls, d)


# ---------------------------------------------------------------------------
# AD9084
# ---------------------------------------------------------------------------


@dataclass
class AD9084BoardConfig:
    """Board-level configuration for AD9084 dual-link designs.

    Captures SPI bus assignments, clock chip settings, XCVR PLL selection,
    JESD204 link IDs, and lane mappings specific to AD9084 boards
    (e.g., AD9084-FMC-EBZ on VCU118).

    Example::

        cfg = AD9084BoardConfig.from_dict({
            "converter_spi": "axi_spi_2",
            "converter_cs": 0,
            "clock_spi": "axi_spi",
            "hmc7044_cs": 1,
        })
    """

    # SPI bus assignments
    converter_spi: str = "axi_spi_2"
    converter_cs: int = 0
    clock_spi: str = "axi_spi"
    hmc7044_cs: int = 1
    converter_spi_max_hz: int = 1_000_000
    hmc7044_spi_max_hz: int = 1_000_000
    # ADF4382 PLL
    adf4382_cs: Optional[int] = None
    # HMC7044 clock configuration
    pll1_clkin_frequencies: list[int] = field(
        default_factory=lambda: [125_000_000, 125_000_000, 125_000_000, 125_000_000]
    )
    vcxo_hz: int = 125_000_000
    pll2_output_hz: int = 2_500_000_000
    fpga_refclk_channel: int = 10
    # HMC7044 tuning
    pll1_loop_bandwidth_hz: int = 200
    pll1_ref_prio_ctrl: str = "0xE1"
    pll1_ref_autorevert: bool = True
    pll1_charge_pump_ua: int = 720
    pfd1_max_freq_hz: int = 1_000_000
    sysref_timer_divider: int = 1024
    pulse_generator_mode: int = 0
    clkin0_buffer_mode: str = "0x07"
    clkin1_buffer_mode: str = "0x07"
    oscin_buffer_mode: str = "0x15"
    gpi_controls: list[int] = field(default_factory=lambda: [0x00, 0x00, 0x00, 0x00])
    gpo_controls: list[int] = field(default_factory=lambda: [0x37, 0x33, 0x00, 0x00])
    jesd204_max_sysref_hz: int = 2_000_000
    hmc7044_channels: Optional[list[dict[str, Any]]] = None
    hmc7044_channel_blocks: Optional[list[Any]] = None
    # AD9084 device clock
    dev_clk_source: Optional[str] = None
    dev_clk_ref: Optional[str] = None
    dev_clk_scales: Optional[str] = None
    dev_clk_channel: int = 9
    # Device profile
    firmware_name: Optional[str] = None
    reset_gpio: Optional[int] = None
    subclass: int = 0
    side_b_separate_tpl: bool = True
    # XCVR PLL selection
    rx_sys_clk_select: int = 3
    tx_sys_clk_select: int = 3
    rx_out_clk_select: int = 4
    tx_out_clk_select: int = 4
    # JESD204 link IDs
    rx_a_link_id: int = 0
    rx_b_link_id: int = 1
    tx_a_link_id: int = 2
    tx_b_link_id: int = 3
    # Lane mappings
    jrx0_physical_lane_mapping: Optional[str] = None
    jtx0_logical_lane_mapping: Optional[str] = None
    jrx1_physical_lane_mapping: Optional[str] = None
    jtx1_logical_lane_mapping: Optional[str] = None
    # HSCI
    hsci_label: Optional[str] = None
    hsci_speed_mhz: int = 800
    hsci_auto_linkup: bool = False
    # Reset GPIO controller (e.g. ``axi_gpio``); default: the platform's
    gpio_label: Optional[str] = None
    # Versal (VPK180/VCK190): GT wizard PHY, fixed-clock link/lane clocks, GPIO PHY resets
    fixed_link_clocks: Optional[bool] = None
    jesd204c: bool = True
    rx_lane_rate_khz: Optional[int] = None
    tx_lane_rate_khz: Optional[int] = None
    rx_link_clk_hz: Optional[int] = None
    tx_link_clk_hz: Optional[int] = None
    rx_phy_reset_gpios: Optional[dict[str, int]] = None
    tx_phy_reset_gpios: Optional[dict[str, int]] = None
    # One JESD204 core per direction carries the side A and side B links
    shared_side_b_links: bool = False
    # ADF4382 reference clock (phandle + cells, e.g. ``clkin_125``) and SPI speed
    adf4382_ref_clk: Optional[str] = None
    adf4382_spi_max_hz: Optional[int] = None
    # ADF4030 SYSREF/BSYNC provider (subclass 1): cs, refin, vco_hz, bsync_hz, channels, ...
    adf4030: Optional[dict[str, Any]] = None
    # ADI IP left with generic compatibles by sdtgen (Versal), and the TX data offload of the TPL
    hsci_clkgen_label: Optional[str] = None
    rx_data_offload_label: Optional[str] = None
    tx_data_offload_label: Optional[str] = None
    sysid_label: Optional[str] = None
    # Further converter properties, verbatim
    converter_extra_props: Optional[list[str]] = None

    def __post_init__(self) -> None:
        _validate_non_empty_str(self.converter_spi, "converter_spi")
        _validate_non_empty_str(self.clock_spi, "clock_spi")
        _validate_non_negative_int(self.converter_cs, "converter_cs")
        _validate_non_negative_int(self.hmc7044_cs, "hmc7044_cs")
        _validate_non_negative_int(self.vcxo_hz, "vcxo_hz")

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "AD9084BoardConfig":
        """Construct from a board config dict, ignoring unknown keys."""
        return _board_from_dict(cls, d)


# ---------------------------------------------------------------------------
# AD9081 / MxFE
# ---------------------------------------------------------------------------


@dataclass
class AD9081BoardConfig:
    """Board-level configuration for AD9081/AD9082/AD9083 MxFE designs."""

    clock_spi: str = "spi1"
    clock_cs: int = 0
    adc_spi: str = "spi0"
    adc_cs: int = 0
    reset_gpio: Optional[int] = None
    sysref_req_gpio: Optional[int] = None
    rx1_enable_gpio: Optional[int] = None
    rx2_enable_gpio: Optional[int] = None
    tx1_enable_gpio: Optional[int] = None
    tx2_enable_gpio: Optional[int] = None
    hmc7044_channel_blocks: Optional[list[Any]] = None

    def __post_init__(self) -> None:
        _validate_non_empty_str(self.clock_spi, "clock_spi")
        _validate_non_empty_str(self.adc_spi, "adc_spi")
        _validate_non_negative_int(self.clock_cs, "clock_cs")
        _validate_non_negative_int(self.adc_cs, "adc_cs")

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "AD9081BoardConfig":
        """Construct from a board config dict, ignoring unknown keys."""
        return _board_from_dict(cls, d)


# ---------------------------------------------------------------------------
# ADRV9009 / ADRV9025
# ---------------------------------------------------------------------------


@dataclass
class ADRV9009BoardConfig:
    """Board-level configuration for ADRV9009/9025/9026 transceiver designs."""

    spi_bus: str = "spi0"
    clk_cs: int = 0
    trx_cs: int = 1
    misc_clk_hz: int = 0
    trx_reset_gpio: Optional[int] = None
    trx_sysref_req_gpio: Optional[int] = None
    trx_spi_max_frequency: int = 1_000_000
    ad9528_vcxo_freq: int = 122_880_000
    rx_link_id: int = 0
    rx_os_link_id: int = 1
    tx_link_id: int = 2
    tx_octets_per_frame: Optional[int] = None
    rx_os_octets_per_frame: Optional[int] = None
    ad9371_profile_path: Optional[str] = None
    trx_profile_props: Optional[list[Any]] = None
    ad9528_channel_blocks: Optional[list[Any]] = None
    # System ID core, left with a generic compatible by sdtgen (ADRV937x builder)
    sysid_label: Optional[str] = None
    # Data-path GPIOs of the FPGA design (ADRV937x builder): the DAC FIFO's
    # bypass and the two FIR filter enables
    dac_fifo_bypass_gpio: Optional[int] = None
    # False: keep the bypass GPIO, do not use the FIFO
    dac_fifo_enable: bool = True
    adc_fir_filter_gpio: Optional[int] = None
    dac_fir_filter_gpio: Optional[int] = None

    def __post_init__(self) -> None:
        _validate_non_empty_str(self.spi_bus, "spi_bus")
        _validate_non_negative_int(self.clk_cs, "clk_cs")
        _validate_non_negative_int(self.trx_cs, "trx_cs")
        if self.ad9371_profile_path is not None:
            _validate_non_empty_str(self.ad9371_profile_path, "ad9371_profile_path")

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ADRV9009BoardConfig":
        """Construct from a board config dict, ignoring unknown keys."""
        return _board_from_dict(cls, d)


@dataclass
class ADRV9040BoardConfig:
    """ZCU102 ADRV9040 wiring and external firmware configuration.

    ``observation=None`` selects the layout from the XSA. Explicit booleans
    require the matching standard or NLS topology.
    """

    spi_bus: str = "spi0"
    clock_cs: int = 1
    trx_cs: int = 0
    spi_max_frequency: int = 25_000_000
    reset_gpio: int | None = 134
    interrupt_gpio: int | None = 134
    sysref_req_gpio: int | None = None
    clock_reset_gpio: int | None = 147
    observation: bool | None = None
    ignore_jesd_errors: bool = False
    device_config_name: str | None = None
    arm_firmware_name: str = "ADRV9040_FW.bin"
    arm_dfe_firmware_name: str = "ADRV9040_DFE_CALS_FW.bin"
    stream_firmware_name: str = "stream_image.bin"
    rx_gaintable_names: list[str] = field(
        default_factory=lambda: ["ADRV9040_RxGainTable.csv"]
    )
    rx_gaintable_channel_masks: list[int] = field(default_factory=lambda: [255])
    tx_attntable_names: list[str] | None = None
    tx_attntable_channel_masks: list[int] | None = None
    ad9528_vcxo_hz: int = 122_880_000
    ad9528_channels: list[dict[str, Any]] | None = None

    def __post_init__(self) -> None:
        for key in (
            "spi_bus",
            "arm_firmware_name",
            "arm_dfe_firmware_name",
            "stream_firmware_name",
        ):
            _validate_non_empty_str(getattr(self, key), key)
        if self.device_config_name is not None:
            _validate_non_empty_str(self.device_config_name, "device_config_name")
        for key in (
            "clock_cs",
            "trx_cs",
            "spi_max_frequency",
            "ad9528_vcxo_hz",
            "reset_gpio",
            "interrupt_gpio",
            "clock_reset_gpio",
            "sysref_req_gpio",
        ):
            value = getattr(self, key)
            if value is not None:
                _validate_non_negative_int(value, key)
        if self.clock_cs == self.trx_cs:
            raise ValueError("clock_cs and trx_cs must differ")
        if self.spi_max_frequency == 0 or self.ad9528_vcxo_hz == 0:
            raise ValueError("clock and SPI frequencies must be positive")
        if self.observation is not None and not isinstance(self.observation, bool):
            raise ValueError("observation must be a boolean or None")
        if not isinstance(self.ignore_jesd_errors, bool):
            raise ValueError("ignore_jesd_errors must be a boolean")
        for names, masks in (
            (self.rx_gaintable_names, self.rx_gaintable_channel_masks),
            (self.tx_attntable_names, self.tx_attntable_channel_masks),
        ):
            if names is None and masks is None:
                continue
            if (
                not isinstance(names, list)
                or not isinstance(masks, list)
                or not names
                or len(names) != len(masks)
            ):
                raise ValueError(
                    "gain/attenuation table names and channel masks must be matching nonempty lists"
                )
            for name in names:
                _validate_non_empty_str(name, "table filename")
            for mask in masks:
                _validate_non_negative_int(mask, "channel mask")
                if mask > 255:
                    raise ValueError("channel mask must fit eight channels")
        if self.ad9528_channels is not None and not isinstance(
            self.ad9528_channels, list
        ):
            raise ValueError("ad9528_channels must be a list")

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ADRV9040BoardConfig":
        """Construct and validate ADRV9040 options, rejecting unknown keys."""
        return _board_from_dict(cls, d, strict=True)
