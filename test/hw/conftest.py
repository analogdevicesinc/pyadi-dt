"""Shared pytest fixtures for hardware integration tests.

Supports two connection modes:

1. **Coordinator mode** — ``LG_COORDINATOR`` is set.  The labgrid pytest
   plugin connects to the coordinator; an env YAML (``LG_ENV`` /
   ``--lg-env``) with ``RemotePlace`` resources defines which place to
   acquire.  Three exporter sub-modes are determined by additional env
   vars (see ``.env.example``).

2. **Direct mode** — only ``LG_ENV`` is set.  The labgrid pytest plugin
   loads the environment YAML directly (serial / USB / network
   resources).  This is the legacy path used by Jenkins.

The ``board`` fixture abstracts the difference — downstream test code
(``deploy_and_boot``, ``collect_dmesg``, etc.) is identical in both modes.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from test.hw.hw_helpers import build_kernel_image, require_hw_prereqs


def _hw_mode() -> str | None:
    """Return the active hardware connection mode, or ``None`` if disabled."""
    if os.environ.get("LG_COORDINATOR"):
        return "coordinator"
    if os.environ.get("LG_ENV"):
        return "direct"
    return None


def pytest_collection_finish(session):
    """Validate only selected kernels before any labgrid fixtures acquire a board."""
    if session.config.option.collectonly or not _hw_mode():
        return
    from test.hw.kernel_artifacts import _image_file

    checked = set()
    for item in session.items:
        spec = getattr(item.module, "SPEC", None)
        fixture = getattr(spec, "kernel_fixture_name", None)
        platform = {
            "built_kernel_image_zynq": "zynq",
            "built_kernel_image_zynqmp": "zynqmp",
        }.get(fixture)
        if platform is None:
            continue  # Fabric and PetaLinux flows do not consume these kernels.
        overlay = item.path.name.endswith("_overlay.py")
        key = (platform, overlay)
        if key in checked:
            continue
        checked.add(key)
        variable = f"ADIDT_OVERLAY_KERNEL_IMAGE_{platform.upper()}"
        override = os.environ.get(variable) if overlay else None
        try:
            if override:
                _image_file(override, variable)
            else:
                build_kernel_image(platform)
        except RuntimeError as exc:
            raise pytest.UsageError(str(exc)) from exc


@pytest.fixture(scope="module")
def board(strategy, request):
    """Verify tool prerequisites then transition the board to *powered_off*.

    Works identically in coordinator and direct modes — the ``strategy``
    fixture is provided by the labgrid pytest plugin in both cases (the
    plugin reads ``LG_COORDINATOR`` and ``LG_ENV`` from the environment,
    which ``pytest-dotenv`` loads from ``.env``).

    On teardown the board is returned to the ``powered_off`` state so
    lab hardware is never left running between test modules or CI
    runs.  Even if a test fails mid-transition and the strategy is in
    a broken state, we fall back to calling ``power.off()`` directly
    on the bound ``PowerProtocol`` driver.

    Args:
        strategy: Labgrid strategy fixture injected by the labgrid
            pytest plugin.

    Yields:
        The labgrid *strategy* object after the board has been
        transitioned to the ``powered_off`` state.
    """
    require_hw_prereqs()
    if type(strategy).__name__ == "BootFabric":
        # AXI UARTLite has a small receive FIFO. Bursting prompt probes while
        # MicroBlaze handles converter interrupts can drop the final newline.
        console = strategy.shell.console
        console.txdelay = max(console.txdelay, 0.002)
    strategy.transition("powered_off")
    kernel_resource = None
    original_kernel = None
    kernel_overridden = False
    jtag_hosts = []
    try:
        host = os.environ.get("ADIDT_JTAG_HOST")
        if host:
            jtag = getattr(strategy, "jtag", None)
            if jtag is None:
                pytest.fail("ADIDT_JTAG_HOST requires a JTAG strategy")
            strategy.target.activate(jtag)
            for name in ("xilinxdevicejtag", "xilinxvivado"):
                resource = getattr(jtag, name)
                jtag_hosts.append(
                    (
                        resource,
                        hasattr(resource, "host"),
                        getattr(resource, "host", None),
                    )
                )
                resource.host = host
        kernel_variable = "ADIDT_FABRIC_KERNEL_IMAGE"
        if request.node.path.name.endswith("_overlay.py") and os.environ.get(
            "ADIDT_OVERLAY_FABRIC_KERNEL_IMAGE"
        ):
            kernel_variable = "ADIDT_OVERLAY_FABRIC_KERNEL_IMAGE"
        kernel = os.environ.get(kernel_variable)
        if kernel:
            jtag = getattr(strategy, "jtag", None)
            if jtag is not None:
                # Populate remote resource parameters before overriding them.
                strategy.target.activate(jtag)
            kernel_resource = getattr(jtag, "xilinxdevicejtag", None)
            if kernel_resource is None or not hasattr(kernel_resource, "kernel_path"):
                pytest.fail(f"{kernel_variable} requires a fabric JTAG resource")
            if not Path(kernel).is_absolute():
                pytest.fail(f"{kernel_variable} must be an absolute exporter path")
            original_kernel = kernel_resource.kernel_path
            kernel_resource.kernel_path = kernel
            kernel_overridden = True
        if getattr(strategy, "sd_autoboot", False):
            # Capture a short kernel banner emitted during JTAG bootstrap.
            _activate_console(strategy)
        yield strategy
    finally:
        _teardown_power_off(strategy)
        if kernel_overridden:
            kernel_resource.kernel_path = original_kernel
        for resource, had_host, host in jtag_hosts:
            if had_host:
                resource.host = host
            else:
                del resource.host


# How long to wait for a board-powered console adapter to come up.
CONSOLE_POWER_UP_TIMEOUT_S = 90.0
CONSOLE_RETRY_INTERVAL_S = 5.0


def _console_errors() -> tuple[type[BaseException], ...]:
    """Exceptions that mean the console port is not there yet."""
    errors: tuple[type[BaseException], ...] = (OSError,)
    try:
        import serial

        errors += (serial.SerialException,)
    except ImportError:
        pass
    return errors


def _activate_console(
    strategy,
    timeout: float = CONSOLE_POWER_UP_TIMEOUT_S,
    interval: float = CONSOLE_RETRY_INTERVAL_S,
    sleep=None,
    clock=None,
) -> None:
    """Open *strategy*'s console while the board is powered off.

    Some consoles are USB-UART adapters on the carrier that only enumerate
    once the board has been powered (the ADRV1CRR-FMC CP2103 on lablp).
    After the exporter host reboots with the board off, the port does not
    exist and opening it fails at once with a broken pipe, before the
    strategy ever switches the board on.  In that case power the board on
    until the console opens, then switch it off again; the adapter stays
    enumerated, and the boot that follows cold-cycles the board anyway.
    """
    import logging
    import time

    sleep = sleep or time.sleep
    clock = clock or time.monotonic
    errors = _console_errors()
    console = strategy.shell.console
    try:
        strategy.target.activate(console)
        return
    except errors as exc:
        first_error = exc
    power = getattr(strategy, "power", None)
    if power is None:
        raise first_error
    logger = logging.getLogger(__name__)
    logger.warning(
        "Console did not open with the board off (%s); powering the board "
        "on so a board-powered console adapter can enumerate.",
        first_error,
    )
    strategy.target.activate(power)
    power.on()
    try:
        deadline = clock() + timeout
        while True:
            sleep(interval)
            try:
                strategy.target.activate(console)
                break
            except errors as exc:
                if clock() >= deadline:
                    raise RuntimeError(
                        f"Console did not open within {timeout:.0f} s of "
                        f"powering the board on ({exc}). Check that the "
                        "board's outlet switches and that its console "
                        "adapter is connected to the exporter."
                    ) from exc
        logger.info("Console opened after powering the board on.")
    finally:
        power.off()


def _teardown_power_off(strategy) -> None:
    """Best-effort power-down of *strategy*'s board at test-module exit.

    Tries the strategy's ``powered_off`` transition first (which runs
    strategy-specific cleanup — sdmux back to host, serial detach,
    etc.); if the state machine is broken from a prior failure, falls
    back to driving the ``PowerProtocol`` binding directly.  Leaving
    lab hardware energised between runs is worse than a noisy
    teardown, so we swallow any exceptions from the fallback path
    after logging.
    """
    import logging

    logger = logging.getLogger(__name__)
    try:
        strategy.transition("powered_off")
        logger.info("Board transitioned to powered_off at test teardown.")
        return
    except Exception as exc:
        logger.warning("Strategy transition to powered_off failed at teardown: %s", exc)
    try:
        power = getattr(strategy, "power", None)
        if power is None:
            return
        strategy.target.activate(power)
        power.off()
        logger.info("Board powered off directly via PowerProtocol at teardown.")
    except Exception as exc:
        logger.error("Fallback power.off() also failed at teardown: %s", exc)


@pytest.fixture(scope="session")
def built_kernel_image_zynqmp() -> Path | None:
    """Resolve a prepared Linux kernel image for ZynqMP platforms.

    Session-scoped so the image is shared across all ZCU102 hw tests in
    a single pytest run; artifacts are validated by
    :func:`~test.hw.hw_helpers.build_kernel_image`.

    Returns:
        Path to the built kernel image, or ``None`` when
        :data:`~test.hw.hw_helpers.DEFAULT_BUILD_KERNEL` is ``False``.
    """
    return build_kernel_image("zynqmp")


@pytest.fixture(scope="session")
def built_kernel_image_zynq() -> Path | None:
    """Resolve a prepared Linux kernel image for Zynq-7000 platforms.

    Session-scoped so the image is shared across all ZC706 hw tests in
    a single pytest run; artifacts are validated by
    :func:`~test.hw.hw_helpers.build_kernel_image`.

    Returns:
        Path to the built kernel image, or ``None`` when
        :data:`~test.hw.hw_helpers.DEFAULT_BUILD_KERNEL` is ``False``.
    """
    return build_kernel_image("zynq")
