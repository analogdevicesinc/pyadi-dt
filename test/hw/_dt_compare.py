"""Compare a generated device tree with the one a board actually booted.

Used where a rig cannot boot a generated DTB (the VPK180 has no SD mux,
so overwriting its ``system.dtb`` with an untested tree could leave it
unbootable). The board boots its own verified tree, and the generated
tree is held to it: every ADI device node in the booted tree must exist
in the generated one at the same address, with the same ``adi,*``
properties, and with the same node name where the driver names its IIO
device after the node (``NAMED_BY_NODE``; userspace such as pyadi-iio
finds the device by that name).

Both trees are expected as ``dtc -I dtb -O dts`` output, so values share
one notation and labels are gone. Phandle values differ between two
independently compiled trees, so properties that hold a phandle are
compared by the node they point at instead.
"""

from __future__ import annotations

from collections.abc import Iterable

from adidt.xsa.declarative.dts_source import DtsNode, DtsTree, parse_cells

# ``adi,*`` properties whose value is a single phandle.
PHANDLE_PROPERTIES = frozenset(
    {"adi,axi-hsci-connected", "adi,axi-data-offload-connected"}
)

# Compatibles whose driver (cf_axi_adc / cf_axi_dds) names the IIO device
# after the DT node, so the node name is part of the userspace interface.
NAMED_BY_NODE = frozenset({"adi,axi-ad9081-rx-1.0", "adi,axi-ad9081-tx-1.0"})

NodeKey = tuple[str, int | None]


def _index(tree: DtsTree) -> tuple[dict[NodeKey, DtsNode], dict[int, DtsNode]]:
    """Return ``{(compatible, unit address): node}`` for ADI nodes, and phandles."""
    adi: dict[NodeKey, DtsNode] = {}
    phandles: dict[int, DtsNode] = {}
    for node in tree.root.walk():
        compatible = node.compatible()
        if compatible and compatible[0].startswith("adi,"):
            adi.setdefault((compatible[0], node.unit_address), node)
        handle = node.properties.get("phandle")
        cells = parse_cells(handle.value) if handle is not None else None
        if cells:
            phandles[cells[0]] = node
    return adi, phandles


def _identity(node: DtsNode) -> NodeKey:
    compatible = node.compatible()
    return (compatible[0] if compatible else node.name, node.unit_address)


def _value(name: str, value: str | None, phandles: dict[int, DtsNode]):
    text = " ".join((value or "").split())
    if name in PHANDLE_PROPERTIES and text.startswith("<"):
        cells = parse_cells(text)
        if cells and len(cells) == 1 and cells[0] in phandles:
            return ("phandle", _identity(phandles[cells[0]]))
    return text


def _label(key: NodeKey) -> str:
    compatible, address = key
    return compatible if address is None else f"{compatible}@{address:x}"


def _compare(
    live: DtsNode,
    generated: DtsNode,
    live_phandles: dict[int, DtsNode],
    generated_phandles: dict[int, DtsNode],
    path: str,
    tolerated: set[str],
    out: list[str],
) -> None:
    for name, prop in live.properties.items():
        if not name.startswith("adi,") or f"{path}:{name}" in tolerated:
            continue
        if name not in generated.properties:
            out.append(f"{path}: generated tree lacks {name}")
            continue
        want = _value(name, prop.value, live_phandles)
        got = _value(name, generated.properties[name].value, generated_phandles)
        if want != got:
            out.append(f"{path}: {name} booted={want} generated={got}")
    generated_children = {child.name: child for child in generated.children}
    for child in live.children:
        # Children with their own compatible are matched as ADI nodes.
        if child.compatible() or not child.properties:
            continue
        child_path = f"{path}/{child.name}"
        if child_path in tolerated:
            continue
        if child.name not in generated_children:
            out.append(f"{child_path}: generated tree lacks this node")
            continue
        _compare(
            child,
            generated_children[child.name],
            live_phandles,
            generated_phandles,
            child_path,
            tolerated,
            out,
        )


def adi_differences(
    booted_dts: str, generated_dts: str, tolerated: Iterable[str] = ()
) -> list[str]:
    """Return how *generated_dts* falls short of *booted_dts*, one line each.

    *tolerated* names known, explained differences to skip, as
    ``"<compatible>@<hex address>:<property>"`` for a property
    (``:name`` for the node name of a ``NAMED_BY_NODE`` node), or
    ``"<compatible>@<hex address>/<child>"`` for a whole child node.
    An empty result means every ADI node of the booted tree is matched.
    """
    allowed = set(tolerated)
    booted, booted_phandles = _index(DtsTree.parse(booted_dts))
    generated, generated_phandles = _index(DtsTree.parse(generated_dts))
    out: list[str] = []
    for key in sorted(booted, key=_label):
        path = _label(key)
        if key not in generated:
            out.append(f"{path}: no generated node with this compatible and address")
            continue
        want, got = booted[key].base_name, generated[key].base_name
        if key[0] in NAMED_BY_NODE and want != got and f"{path}:name" not in allowed:
            out.append(f"{path}: node name booted={want} generated={got}")
        _compare(
            booted[key],
            generated[key],
            booted_phandles,
            generated_phandles,
            path,
            allowed,
            out,
        )
    return out
