"""Preparation must not build unselected platforms or bypass existing overrides."""

import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from test.test_kernel_artifacts import isolated_environment, manifest  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "prepare_cim_kernel", ROOT / ".github/scripts/prepare_cim_kernel.py"
)
prep = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(prep)


def options(tmp_path, **kw):
    return SimpleNamespace(
        **(
            dict(
                platform="zynq",
                release=None,
                source="https://github.com/tfcollins/datax-manifests.git",
                version="a" * 40,
                workspace=tmp_path / "workspace",
                cim=None,
                jobs=2,
            )
            | kw
        )
    )


@pytest.mark.parametrize("mode", ["image", "artifacts", "disabled"])
def test_prepared_or_disabled_never_calls_cim(
    tmp_path, monkeypatch, capsys, fake_adicim, mode
):
    path, image, _ = manifest(tmp_path)
    if mode == "disabled":
        monkeypatch.setenv("ADI_XSA_BUILD_KERNEL", "0")
    else:
        variable = (
            "ADIDT_KERNEL_IMAGE_ZYNQ"
            if mode == "image"
            else "ADIDT_KERNEL_ARTIFACTS_ZYNQ"
        )
        monkeypatch.setenv(variable, str(image if mode == "image" else path))
    run = Mock(side_effect=AssertionError("must not build"))
    monkeypatch.setattr(prep.subprocess, "run", run)
    prep.prepare(options(tmp_path, source=None, version=None))
    run.assert_not_called()
    assert fake_adicim.calls == []
    out = capsys.readouterr().out
    assert ("export ADIDT_KERNEL_" in out) == (mode != "disabled")


@pytest.mark.parametrize("version", [None, "main", "2023_R2", "abcd", "z" * 40])
def test_requires_immutable_manifest_version(tmp_path, version):
    with pytest.raises(ValueError, match="full Git commit"):
        prep.prepare(options(tmp_path, version=version))


def test_existing_workspace_never_overwritten(tmp_path):
    with pytest.raises(ValueError, match="Refusing to overwrite"):
        prep.prepare(options(tmp_path, workspace=tmp_path))


class FakeCimError(Exception):
    pass


@pytest.fixture
def fake_adicim(monkeypatch):
    """Stand-in for pyadi-cim: records calls, never runs cim or make."""
    calls = []
    hooks = {}

    class Workspace:
        def __init__(self, path):
            self.path = Path(path)

        def makefile(self, **kw):
            calls.append(("makefile", self.path, kw))

        def make(self, *targets, **kw):
            calls.append(("make", self.path, targets, kw))
            if "make" in hooks:
                hooks["make"](kw)

    def init(target, **kw):
        calls.append(("init", target, kw))
        if "init" in hooks:
            hooks["init"](kw)
        return Workspace(kw["workspace"])

    module = SimpleNamespace(init=init, CimError=FakeCimError)
    monkeypatch.setitem(sys.modules, "adicim", module)
    return SimpleNamespace(calls=calls, hooks=hooks)


@pytest.mark.parametrize("release", [None, "2023_R2", "2026-R1"])
@pytest.mark.parametrize("platform", ["zynq", "zynqmp"])
@pytest.mark.parametrize("cim", [None, "/opt/cim/bin/cim"])
def test_exact_cim_contract_and_validated_handoff(
    tmp_path, monkeypatch, capsys, fake_adicim, release, platform, cim
):
    args = options(tmp_path, release=release, platform=platform, cim=cim)
    release = release or "2023_R2"
    builder_release = prep.CIM_RELEASES[release]["builder_release"]
    output = args.workspace / "artifacts"
    if release != "2023_R2":
        output /= builder_release
    output /= platform

    def built(kw):
        output.mkdir(parents=True)
        manifest(output, platform, release)

    fake_adicim.hooks["make"] = built
    runs = []
    monkeypatch.setattr(
        prep.subprocess, "run", lambda command, **kw: runs.append((command, kw))
    )
    prep.prepare(args)
    # Tool output must never reach stdout: the caller sources it as shell.
    assert fake_adicim.calls == [
        (
            "init",
            "adi-linux",
            dict(
                source=args.source,
                version=args.version,
                workspace=args.workspace,
                cim=cim,
                stdout=prep.sys.stderr,
            ),
        ),
        ("makefile", args.workspace, dict(stdout=prep.sys.stderr)),
        (
            "make",
            args.workspace,
            ("sdk-build",),
            dict(
                variables={
                    "KERNEL_RELEASE": builder_release,
                    "KERNEL_PLATFORM": platform,
                    "KERNEL_OUTPUT": output,
                    "KERNEL_JOBS": 2,
                },
                stdout=prep.sys.stderr,
            ),
        ),
    ]
    assert [command for command, _ in runs] == [
        [
            prep.sys.executable,
            str(args.workspace / "scripts/build-kernel.py"),
            "--platform",
            platform,
            "--release",
            builder_release,
            "--output",
            str(output),
            "--verify",
        ],
    ]
    assert runs[0][1]["stdout"] is prep.sys.stderr
    out = capsys.readouterr().out
    assert (
        f"export ADIDT_KERNEL_ARTIFACTS_{platform.upper()}={output}/artifacts.json"
        in out
    )
    assert all(line.startswith("export ") for line in out.splitlines())


def test_cim_failure_is_reported_as_preparation_failure(tmp_path, fake_adicim):
    def fail(kw):
        raise FakeCimError("cim init exited 1")

    fake_adicim.hooks["init"] = fail
    with pytest.raises(RuntimeError, match="CIM failed: cim init exited 1"):
        prep.prepare(options(tmp_path))


def test_bad_existing_artifact_does_not_trigger_rebuild(tmp_path, monkeypatch):
    monkeypatch.setenv("ADIDT_KERNEL_ARTIFACTS_ZYNQ", str(tmp_path / "missing.json"))
    run = Mock(side_effect=AssertionError("must not build"))
    monkeypatch.setattr(prep.subprocess, "run", run)
    with pytest.raises(RuntimeError, match="not a file"):
        prep.prepare(options(tmp_path))
    run.assert_not_called()
