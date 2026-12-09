"""Predefined tiling layouts for the focused workspace (sway) : my_script layout <equal|main|stack|tabbed>.

equal : the windows side by side, same width. main : the first window 2/3 of the width, the others share the rest.
stack / tabbed : the sway stacking / tabbed layout. Floating windows are left alone. Windows already nested in
a sub-container keep their nesting (only the leaves are resized) : on a flat workspace the result is exact.
Bound in sway/config (mode "layout", $mod+y).
"""

import json
import subprocess
import sys
from typing import TypedDict, cast


class Node(TypedDict, total=False):
    id: int
    type: str
    focused: bool
    nodes: list["Node"]
    floating_nodes: list["Node"]


def swaymsg(*args: str) -> str:
    return subprocess.run(["swaymsg", *args], capture_output=True, text=True, check=False).stdout


def focused_workspace(node: Node, workspace: Node | None = None) -> Node | None:
    """The workspace containing the focused window (or being focused itself)."""
    if node.get("type") == "workspace":
        workspace = node
    if node.get("focused") and workspace is not None:
        return workspace
    for child in node.get("nodes", []) + node.get("floating_nodes", []):
        found = focused_workspace(child, workspace)
        if found is not None:
            return found
    return None


def tiled_leaves(node: Node) -> list[int]:
    """The ids of the tiled windows, left to right."""
    children = node.get("nodes", [])
    if not children:
        node_id = node.get("id")
        return [node_id] if node_id is not None and node.get("type") == "con" else []
    return [leaf for child in children for leaf in tiled_leaves(child)]


def apply(layout: str, leaves: list[int]) -> None:
    first = leaves[0]
    if layout in ("stack", "tabbed"):
        _ = swaymsg(f"[con_id={first}] focus, layout {'stacking' if layout == 'stack' else 'tabbed'}")
        return
    _ = swaymsg(f"[con_id={first}] focus, layout splith")
    count = len(leaves)
    if count < 2:
        return
    if layout == "main":
        widths = [66.0] + [34.0 / (count - 1)] * (count - 1)
    else:
        widths = [100.0 / count] * count
    # twice : resizing one window moves its neighbours, the second pass settles the rounding
    for _pass in range(2):
        for leaf, width in zip(leaves, widths, strict=True):
            _ = swaymsg(f"[con_id={leaf}] resize set width {width:.0f} ppt")


def main() -> None:
    if len(sys.argv) != 2 or sys.argv[1] not in ("equal", "main", "stack", "tabbed"):
        sys.exit("Usage : my_script layout <equal|main|stack|tabbed>")
    tree = cast(Node, json.loads(swaymsg("-t", "get_tree")))
    workspace = focused_workspace(tree)
    if workspace is None:
        sys.exit("no focused workspace")
    leaves = tiled_leaves(workspace)
    if leaves:
        apply(sys.argv[1], leaves)


if __name__ == "__main__":
    main()
