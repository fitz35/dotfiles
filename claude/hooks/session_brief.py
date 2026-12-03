# Claude Code SessionStart hook : the "where was I" brief of the project, in at most MAX_LINES lines :
# the latest handoff, the open todo items (dated ones due today or overdue first), the repo state.
# Reads Projects/<project>/handoff.md and todo.md in the vault (see vault.py) ; the repo scan is read-only.
# Input (stdin) : the hook json, with `cwd`. Output : the brief as context for Claude and shown to me,
# nothing outside a known project. It always exits 0 : a bug here must never block a session.
import json
import re
import sys
from datetime import date
from pathlib import Path
from typing import cast

sys.path.insert(0, str(Path(__file__).resolve().parent))
from usage import brief_line, note_is_old, write_note
from vault import HookInput, Project, git, project_for

MAX_LINES = 15
HANDOFF_LINES = 6  # heading + items
TODO_LINES = 5
SHOWN_BRANCHES = 3

OPEN_ITEM = re.compile(r"^\s*- \[ \] (.+)$")
DUE = re.compile(r"📅 (\d{4}-\d{2}-\d{2})")


def latest_handoff(project: Project) -> list[str]:
    path = project.folder / "handoff.md"
    if not path.exists():
        return []
    entries = re.split(r"(?m)^(?=## )", path.read_text(encoding="utf-8"))[1:]
    if not entries:
        return []
    lines = [line for line in entries[0].splitlines() if line.strip()]
    heading = "Last handoff (" + lines[0].removeprefix("## ") + "):"
    return [heading, *lines[1:HANDOFF_LINES]]


def open_items(project: Project) -> list[str]:
    """Open items : due today or overdue first (by date), then the others in file order."""
    path = project.folder / "todo.md"
    if not path.exists():
        return []
    today = date.today().isoformat()
    due: list[tuple[str, str]] = []
    other: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        match = OPEN_ITEM.match(line)
        if match is None:
            continue
        item = match.group(1).strip()
        when = DUE.search(item)
        if when is not None and when.group(1) <= today:
            label = "today" if when.group(1) == today else "OVERDUE"
            due.append((when.group(1), f"- [{label}] {item}"))
        else:
            other.append(f"- {item}")
    items = [text for _, text in sorted(due)] + other
    if not items:
        return []
    shown = items[:TODO_LINES]
    more = len(items) - len(shown)
    return [f"Todo ({len(items)} open" + (f", {more} not shown" if more else "") + "):", *shown]


def count(text: str | None) -> int:
    return len(text.splitlines()) if text else 0


def repo_state(repo: Path) -> list[str]:
    """Read-only : branch, dirty files, unpushed commits, unmerged branches, worktrees, stash."""
    branch = git(repo, "rev-parse", "--abbrev-ref", "HEAD") or "?"
    parts = [f"branch {branch}"]
    dirty = count(git(repo, "status", "--porcelain"))
    if dirty:
        parts.append(f"{dirty} uncommitted file(s)")
    if git(repo, "rev-parse", "--abbrev-ref", "@{u}") is None:
        parts.append("no upstream")
    else:
        unpushed = count(git(repo, "rev-list", "@{u}..HEAD"))
        if unpushed:
            parts.append(f"{unpushed} unpushed commit(s)")
    main = next((b for b in ("main", "master") if git(repo, "rev-parse", "--verify", "-q", b)), None)
    if main is not None:
        unmerged = [b for b in (git(repo, "branch", "--no-merged", main, "--format=%(refname:short)") or "")
                    .splitlines() if b]
        if unmerged:
            names = ", ".join(unmerged[:SHOWN_BRANCHES])
            extra = f" (+{len(unmerged) - SHOWN_BRANCHES})" if len(unmerged) > SHOWN_BRANCHES else ""
            parts.append(f"not merged into {main}: {names}{extra}")
    worktrees = sum(1 for line in (git(repo, "worktree", "list", "--porcelain") or "").splitlines()
                    if line.startswith("worktree ")) - 1
    if worktrees > 0:
        parts.append(f"{worktrees} other worktree(s)")
    stash = count(git(repo, "stash", "list"))
    if stash:
        parts.append(f"{stash} stash(es)")
    return ["Repo: " + ", ".join(parts)]


def brief(project: Project) -> str:
    lines = [f"Where was I: {project.name}", *latest_handoff(project), *open_items(project),
             *repo_state(project.repo)]
    return "\n".join(lines[:MAX_LINES])


def main() -> None:
    hook = cast(HookInput, json.load(sys.stdin))
    cwd = hook.get("cwd")
    project = project_for(Path(cwd)) if cwd else None
    if note_is_old():
        _ = write_note()  # the vault's Setup/Claude usage.md, once a day
    lines = [brief(project)] if project else []
    quota = brief_line()  # after the brief, so MAX_LINES never cuts it
    if quota:
        lines.append(quota)
    if not lines:
        return
    text = "\n".join(lines)
    print(json.dumps({
        "systemMessage": text,
        "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text},
    }))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:  # noqa: BLE001 : a bug in a hook must never block a session
        print(f"{Path(__file__).name}: {error!r}", file=sys.stderr)
    sys.exit(0)
