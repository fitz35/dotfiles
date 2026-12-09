"""Show the eww calendar on every visible workspace that has no window (sway), hide it as soon as one opens.

Started by sway (exec). It blocks on the workspace / window / output events (no polling) and, on each one,
compares the visible workspaces with the windows of the tree : one eww window `calendar-<output>` per screen.
"""

import json
import subprocess
import sys
from collections.abc import Iterable
from typing import TypedDict, cast


class Node(TypedDict, total=False):
    type: str
    name: str
    nodes: list["Node"]
    floating_nodes: list["Node"]


class Workspace(TypedDict):
    name: str
    output: str
    visible: bool


def swaymsg(*args: str) -> str:
    return subprocess.run(["swaymsg", *args], capture_output=True, text=True, check=False).stdout


def count_windows(node: Node) -> int:
    children = node.get("nodes", []) + node.get("floating_nodes", [])
    if not children:
        return 1 if node.get("type") in ("con", "floating_con") else 0
    return sum(count_windows(child) for child in children)


def windows_per_workspace(node: Node, counts: dict[str, int]) -> None:
    if node.get("type") == "workspace":
        counts[node.get("name", "")] = count_windows(node)
        return
    for child in node.get("nodes", []):
        windows_per_workspace(child, counts)


def eww(*args: str) -> None:
    _ = subprocess.run(["eww", *args], capture_output=True, check=False)


def update(opened: set[str]) -> None:
    counts: dict[str, int] = {}
    windows_per_workspace(cast(Node, json.loads(swaymsg("-t", "get_tree"))), counts)
    workspaces = cast(list[Workspace], json.loads(swaymsg("-t", "get_workspaces")))
    wanted = {w["output"] for w in workspaces if w["visible"] and counts.get(w["name"], 0) == 0}
    for output in wanted - opened:
        eww("open", "calendar", "--id", f"calendar-{output}", "--screen", output)
    for output in opened - wanted:
        eww("close", f"calendar-{output}")
    opened.clear()
    opened.update(wanted)


def main() -> None:
    opened: set[str] = set()
    update(opened)
    events = subprocess.Popen(
        ["swaymsg", "-m", "-t", "subscribe", '["workspace","window","output"]'],
        stdout=subprocess.PIPE,
        text=True,
    )
    if events.stdout is None:
        sys.exit("no event stream")
    stream: Iterable[str] = events.stdout
    for _line in stream:
        update(opened)


if __name__ == "__main__":
    main()
