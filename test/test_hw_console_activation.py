"""The board fixture recovers a console that only exists while the board is on."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from test.hw import conftest


def _strategy(failures, with_power=True):
    """Fake strategy whose console activation fails *failures* times."""
    calls = []
    console = object()
    power = SimpleNamespace(
        on=lambda: calls.append("on"), off=lambda: calls.append("off")
    )
    remaining = [failures]

    def activate(driver):
        if driver is power:
            calls.append("activate power")
            return
        if remaining[0]:
            remaining[0] -= 1
            calls.append("console failed")
            raise BrokenPipeError(32, "Broken pipe")
        calls.append("console open")

    strategy = SimpleNamespace(
        shell=SimpleNamespace(console=console),
        target=SimpleNamespace(activate=activate),
    )
    if with_power:
        strategy.power = power
    return strategy, calls


class _Clock:
    def __init__(self):
        self.now = 0.0

    def sleep(self, seconds):
        self.now += seconds

    def __call__(self):
        return self.now


def test_console_present_does_not_touch_power():
    strategy, calls = _strategy(failures=0)
    conftest._activate_console(strategy)
    assert calls == ["console open"]


def test_missing_console_powers_board_until_it_opens_then_off():
    strategy, calls = _strategy(failures=3)
    clock = _Clock()
    conftest._activate_console(
        strategy, timeout=90, interval=5, sleep=clock.sleep, clock=clock
    )
    assert calls == [
        "console failed",
        "activate power",
        "on",
        "console failed",
        "console failed",
        "console open",
        "off",
    ]


def test_console_that_never_appears_fails_clearly_and_powers_off():
    strategy, calls = _strategy(failures=1000)
    clock = _Clock()
    with pytest.raises(RuntimeError, match="Console did not open within 90 s"):
        conftest._activate_console(
            strategy, timeout=90, interval=5, sleep=clock.sleep, clock=clock
        )
    assert calls[:3] == ["console failed", "activate power", "on"]
    assert calls[-1] == "off"
    assert clock.now <= 95


def test_missing_console_without_power_driver_reraises():
    strategy, calls = _strategy(failures=1, with_power=False)
    with pytest.raises(BrokenPipeError):
        conftest._activate_console(strategy)
    assert calls == ["console failed"]


def test_unrelated_errors_are_not_swallowed():
    strategy, _ = _strategy(failures=0)
    strategy.target.activate = Mock(side_effect=ValueError("bad config"))
    with pytest.raises(ValueError):
        conftest._activate_console(strategy)
