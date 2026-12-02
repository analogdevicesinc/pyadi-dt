#!/usr/bin/env bash
# Install the adidt package (editable, with dev extras) into a
# persistent Python 3.12 uv-managed venv on the
# current runner host.
#
# Reused across runs so dependency resolution is paid once per host.
# The editable install always points at the current checkout, so PR
# code changes are picked up without recreating the venv.

set -euo pipefail

VENV="${VENV_DIR:-$HOME/.cache/adidt-ci/datax-py312-venv}"

export PATH="$HOME/.local/bin:$PATH"

if [[ ! -x "$VENV/bin/python" ]]; then
    echo "Creating adidt venv at $VENV" >&2
    uv venv --quiet --python 3.12 "$VENV"
fi

"$VENV/bin/python" -c "import sys; assert sys.version_info >= (3, 11, 8), sys.version"

uv pip install --quiet --python "$VENV/bin/python" -e ".[dev]" \
    -r requirements/requirements_hw.txt
uv pip install --quiet --python "$VENV/bin/python" \
    -r requirements/pyadi-jif-ad9371.txt

# ``sdtgen`` ships with Vivado rather than the Python ``lopper`` package.
# Publish the host installation inside the persistent venv so the dynamic test
# command has one stable PATH contract on every hardware runner.
rm -f "$VENV/bin/sdtgen"
for candidate in \
    /tools/Xilinx/2025.1/Vivado/bin/sdtgen \
    /opt/Xilinx/2025.1/Vivado/bin/sdtgen; do
    if [[ -x "$candidate" ]]; then
        # Vivado's launcher resolves setupEnv.sh relative to $0, so a symlink
        # from the venv is invalid. Use a tiny wrapper that runs from bin/.
        printf '#!/usr/bin/env bash\nset -e\ncd %q\nexec ./sdtgen "$@"\n' \
            "$(dirname "$candidate")" > "$VENV/bin/sdtgen"
        chmod +x "$VENV/bin/sdtgen"
        break
    fi
done

# Fail setup before place acquisition if the persistent runner is incomplete;
# otherwise pytest can turn infrastructure defects into skip-only green jobs.
if [[ ! -x "$VENV/bin/sdtgen" ]]; then
    echo "sdtgen not found in the venv or a supported Vivado 2025.1 path" >&2
    exit 1
fi
"$VENV/bin/sdtgen" -help >/dev/null
"$VENV/bin/python" -c "import adi_lg_plugins, adijif, iio, lopper; assert hasattr(adijif, 'ad9371')"

# CIM drives the pinned public DataX adi-linux target through pyadi-cim
# (import name ``adicim``), whose wheel bundles the matching ``cim`` executable
# in the venv's bin/, where it survives the pre-acquisition PATH sanitization.
# pyadi-cim is not on PyPI, so the exact wheel is pinned by file and SHA-256.
pyadi_cim_version=1.2.8.dev6
pyadi_cim_release=https://github.com/tfcollins/pyadi-cim/releases/download/development
cim_commit=f9b3dacd
case "$(uname -m)" in
    x86_64)
        pyadi_cim_wheel=pyadi_cim-$pyadi_cim_version-cp310-abi3-manylinux_2_28_x86_64.whl
        pyadi_cim_sha256=3c2e8530005815c30421a2c2d39ab0f289fbc0c5a8c28a99c3bee9796c94dbb7
        ;;
    aarch64)
        pyadi_cim_wheel=pyadi_cim-$pyadi_cim_version-cp310-abi3-manylinux_2_28_aarch64.whl
        pyadi_cim_sha256=1dfa29a3f2e8c23e44dc57215538354248bc1dab38331453eec03aebc2c43590
        ;;
    *) echo "Unsupported CIM runner architecture: $(uname -m)" >&2; exit 1 ;;
esac
installed=$("$VENV/bin/python" -c \
    "import importlib.metadata as m; print(m.version('pyadi-cim'))" 2>/dev/null || true)
if [[ "$installed" != "$pyadi_cim_version" ]]; then
    # Drop the standalone binary earlier versions of this script installed;
    # the wheel provides bin/cim and must not collide with a stale copy.
    rm -f "$VENV/bin/cim"
    cim_temp=$(mktemp -d)
    trap 'rm -rf "$cim_temp"' EXIT
    curl -fLsS --retry 3 "$pyadi_cim_release/$pyadi_cim_wheel" -o "$cim_temp/$pyadi_cim_wheel"
    printf '%s  %s\n' "$pyadi_cim_sha256" "$cim_temp/$pyadi_cim_wheel" | sha256sum -c -
    uv pip install --quiet --python "$VENV/bin/python" --no-deps --reinstall \
        "$cim_temp/$pyadi_cim_wheel"
fi
"$VENV/bin/cim" --version
"$VENV/bin/python" - "$VENV/bin/cim" "$cim_commit" <<'CIM'
import os, sys
import adicim

expected_bin, expected_commit = sys.argv[1:]
version = adicim.cim_version()
assert os.path.samefile(adicim.find_cim_bin(), expected_bin), adicim.find_cim_bin()
assert version.commit == expected_commit, version
CIM
