"""ADF4030 10-channel precision synchronizer (BSYNC / SYSREF provider) device model."""

from __future__ import annotations

from typing import Annotated, Any, ClassVar

from pydantic import BaseModel, ConfigDict, Field

from .._dt_render import render_node
from .._fields import DtSkip
from .base import ClockDevice


class ADF4030Channel(BaseModel):
    """One BSYNC channel (``channel@<id>``)."""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    id: int
    name: str | None = None
    rcm: int | None = None
    auto_align: bool = False
    output_en: bool = False
    input_output_reconfig: bool = False
    link_rx: bool = False
    float_rx: bool = False

    def render(self, prefix: str = "\t\t\t") -> str:
        inner = prefix + "\t"
        lines = [f"{prefix}channel@{self.id} {{", f"{inner}reg = <{self.id}>;"]
        if self.name:
            lines.append(f'{inner}adi,extended-name = "{self.name}";')
        for flag, prop in (
            (self.auto_align, "auto-align-on-sync-en"),
            (self.output_en, "adi,output-en"),
            (self.input_output_reconfig, "adi,input-output-reconfig-en"),
        ):
            if flag:
                lines.append(f"{inner}{prop};")
        if self.rcm is not None:
            lines.append(f"{inner}adi,rcm = <{int(self.rcm)}>;")
        for flag, prop in ((self.link_rx, "adi,link-rx-en"), (self.float_rx, "adi,float-rx-en")):
            if flag:
                lines.append(f"{inner}{prop};")
        lines.append(f"{prefix}}};")
        return "\n".join(lines) + "\n"


class ADF4030(ClockDevice):
    """ADF4030 synchronizer; in JESD204 subclass 1 designs it is the SYSREF provider."""

    part: ClassVar[str] = "adf4030"
    template: ClassVar[str] = ""

    compatible: ClassVar[str] = "adi,adf4030"
    dt_header: ClassVar[dict[str, Any]] = {
        "#clock-cells": 1,
        "#address-cells": 1,
        "#size-cells": 0,
        "#io-channel-cells": 1,
    }

    label: str = "adf4030"
    spi_max_hz: int = Field(1_000_000, alias="spi-max-frequency")
    spi_3wire: bool = Field(False, alias="adi,spi-3wire-enable")
    jesd204_max_sysref_hz: int = Field(2_000_000, alias="adi,jesd204-max-sysref-frequency-hz")
    vco_hz: int = Field(2_500_000_000, alias="adi,vco-frequency-hz")
    bsync_hz: int = Field(9_765_625, alias="adi,bsync-frequency-hz")
    autoalign_ref_channel: int | None = Field(None, alias="adi,bsync-autoalign-reference-channel")
    autoalign_iterations: int | None = Field(None, alias="adi,bsync-autoalign-iteration-count")
    bsync_secondary_hz: int | None = Field(None, alias="adi,bsync-secondary-frequency-hz")

    # Coupled / verbatim values.
    refin_str: Annotated[str | None, DtSkip()] = None
    jesd204_inputs_str: Annotated[str | None, DtSkip()] = None
    bsync_channels: Annotated[list[ADF4030Channel], DtSkip()] = Field(default_factory=list)

    def extra_dt_lines(self, context: dict | None = None) -> list[str]:
        lines: list[str] = []
        if self.refin_str:
            lines.append(f"clocks = {self.refin_str};")
            lines.append('clock-names = "refin";')
        names = ", ".join(f'"adf4030_bsync_{i}"' for i in range(10))
        lines.append(f"clock-output-names = {names};")
        lines.append(f'label = "{self.label}";')
        lines.append("jesd204-device;")
        lines.append("#jesd204-cells = <2>;")
        lines.append("jesd204-sysref-provider;")
        if self.jesd204_inputs_str:
            lines.append(f"jesd204-inputs = {self.jesd204_inputs_str};")
        return lines

    def render_dt(self, *, cs: int, context: dict | None = None) -> str:
        block = "".join(ch.render() for ch in self.bsync_channels) or None
        return render_node(
            self,
            label=self.label,
            node_name=f"adf4030@{cs}",
            reg=cs,
            context=context,
            trailing_block=block,
        )
