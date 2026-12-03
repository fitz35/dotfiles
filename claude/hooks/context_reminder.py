# Claude Code Stop hook, after each reply :
# - remind me to open a new agent window when the context gets large (every message re-sends the whole
#   conversation, so the cost of a message grows with the session) ;
# - save the handoff of the reply, if it has one, to the project's handoff.md in the vault
#   (the latest on top, cut after KEEP), so the next session, on either machine, starts from it.
# A handoff is a line `Handoff:` followed by `- ` lines, at the end of a reply (see ~/.claude/CLAUDE.md).
# Input (stdin) : the hook json, with `transcript_path` (the session's jsonl) and `cwd`.
# Output : {"systemMessage": ...} when there is something to say, nothing otherwise.
# It always exits 0 : a bug here must never block a session.
import json
import re
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import cast

sys.path.insert(0, str(Path(__file__).resolve().parent))
from usage import new_warning
from vault import HookInput, Project, TranscriptEntry, git, machine, project_for

WARN = 100_000  # tokens : finish the step, then open a new agent window
URGENT = 150_000  # tokens : new agent window now
TAIL = 2 * 1024 * 1024  # bytes read from the end of the transcript (the files reach 15 MB)
KEEP = 5  # handoffs kept in handoff.md
MAX_LINES = 8  # lines of a handoff

HANDOFF_START = re.compile(r"^\**Handoff:\**\s*$")


@dataclass
class LastReply:
    tokens: int | None  # context size of the last main-thread reply
    text: str | None  # its last text block


def last_reply(path: Path) -> LastReply:
    """Context size (input + cache write + cache read) and text of the last main-thread reply."""
    size = path.stat().st_size
    with open(path, "rb") as f:
        _ = f.seek(max(0, size - TAIL))
        lines = f.read().decode("utf-8", errors="replace").splitlines()
    reply = LastReply(None, None)
    in_last_reply = True  # the text is looked for only after my last prompt (no older handoff)
    # the first line may be cut by the seek : it fails to parse and is skipped
    for line in reversed(lines):
        try:
            entry = cast(TranscriptEntry, json.loads(line))
        except json.JSONDecodeError:
            continue
        if entry.get("isSidechain"):
            continue  # subagents have their own context
        message = entry.get("message", {})
        content = message.get("content", [])
        if entry.get("type") == "user" and isinstance(content, str):
            in_last_reply = False  # a prompt I typed (tool results are lists)
        if entry.get("type") != "assistant":
            continue
        usage = message.get("usage")
        if reply.tokens is None and usage:
            reply.tokens = (usage.get("input_tokens", 0)
                            + usage.get("cache_creation_input_tokens", 0)
                            + usage.get("cache_read_input_tokens", 0))
        if reply.text is None and in_last_reply and isinstance(content, list):
            texts = [block.get("text", "") for block in content if block.get("type") == "text"]
            if texts:
                reply.text = texts[-1]
        if reply.tokens is not None and (reply.text is not None or not in_last_reply):
            break
    return reply


def handoff_lines(text: str) -> list[str] | None:
    """The `- ` lines after the last `Handoff:` line of a reply, None if there are none."""
    lines = text.splitlines()
    starts = [i for i, line in enumerate(lines) if HANDOFF_START.match(line.strip())]
    if not starts:
        return None
    items: list[str] = []
    for line in lines[starts[-1] + 1:]:
        if line.strip().startswith("- "):
            items.append(line.strip())
        elif line.strip() or items:
            break  # blank lines are allowed only before the first item
    return items[:MAX_LINES] or None


def save_handoff(project: Project, items: list[str]) -> bool:
    """Put the handoff on top of handoff.md, keep KEEP entries. False if it equals the latest one."""
    path = project.folder / "handoff.md"
    text = path.read_text(encoding="utf-8") if path.exists() else f"# {project.name}: handoffs\n"
    header, *entries = re.split(r"(?m)^(?=## )", text)
    body = "\n".join(items)
    if entries and entries[0].split("\n", 1)[-1].strip() == body:
        return False  # the same reply seen twice
    branch = git(project.repo, "rev-parse", "--abbrev-ref", "HEAD") or "?"
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    entry = f"## {stamp} · {machine()} · {branch}\n{body}\n\n"
    _ = path.write_text(header.rstrip() + "\n\n" + entry + "".join(entries[:KEEP - 1]).rstrip() + "\n",
                        encoding="utf-8")
    return True


def main() -> None:
    hook = cast(HookInput, json.load(sys.stdin))
    transcript = hook.get("transcript_path")
    if not transcript:
        return
    reply = last_reply(Path(transcript).expanduser())
    messages: list[str] = []

    if reply.text:
        items = handoff_lines(reply.text)
        cwd = hook.get("cwd")
        project = project_for(Path(cwd)) if items and cwd else None
        if items and project and save_handoff(project, items):
            messages.append(f"Handoff saved to Projects/{project.name}/handoff.md")

    tokens = reply.tokens
    if tokens is not None and tokens >= WARN:
        k = round(tokens / 1000)
        if tokens >= URGENT:
            messages.append(f"Context at {k}k tokens : write a short handoff (`Handoff:` + 3-5 `- ` lines), "
                            + "then open a new agent window now")
        else:
            messages.append(f"Context at {k}k tokens : finish the step, then open a new agent window")

    warning = new_warning()  # once per quota level crossing (statusline.py saves the %)
    if warning:
        messages.append(warning)

    if messages:
        print(json.dumps({"systemMessage": " · ".join(messages)}))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:  # noqa: BLE001 : a bug in a hook must never block a session
        print(f"{Path(__file__).name}: {error!r}", file=sys.stderr)
    sys.exit(0)
