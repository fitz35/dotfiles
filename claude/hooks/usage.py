# Claude subscription usage, from two sources :
# - the quota % (5-hour window, week), account-wide, saved by statusline.py to STATE ;
# - the tokens of this machine, summed from the transcripts (~/.claude/projects/**/*.jsonl, `claude -p`
#   runs included), incrementally : CACHE keeps each file's read offset and the totals per day/model/project.
# Used by statusline.py, context_reminder.py, session_brief.py and local-ai-setup/scripts/route.py
# (warn and steer, never block). Design : local-ai-setup/docs/router-design-v1.md.
# CLI : `usage.py` prints the quota and the last 7 days ; `--vault` rewrites the vault note ;
# `--level` prints `ok|high|critical<TAB><detail>` for route.py.
import json
import os
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Literal, TypedDict, cast

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vault import VAULT

HOME = Path("~/.claude").expanduser()
STATE = HOME / "usage-state.json"  # the latest quota % (statusline.py), and the last warned level
RAW = HOME / "statusline-last.json"  # the last status line input, to check the field names
CACHE = HOME / "usage-cache.json"  # transcript offsets and token totals
TRANSCRIPTS = HOME / "projects"
NOTE = VAULT / "Setup" / "Claude usage.md"

HIGH = 70  # % : route.py downgrades Opus to Sonnet, the Stop hook warns
CRITICAL = 90  # % : route.py also advises local or waiting
KEEP_DAYS = 60  # days of totals kept in CACHE
NOTE_DAYS = 14  # days in the vault note

Level = Literal["ok", "high", "critical"]


class Window(TypedDict, total=False):
    used_percentage: float
    resets_at: int | float | str  # epoch seconds (or an ISO string, to be safe)


class RateLimits(TypedDict, total=False):
    five_hour: Window
    seven_day: Window


class TokenCounts(TypedDict, total=False):
    input_tokens: int
    output_tokens: int
    cache_creation_input_tokens: int
    cache_read_input_tokens: int


class ModelInfo(TypedDict, total=False):
    id: str
    display_name: str


class ContextWindow(TypedDict, total=False):
    current_usage: TokenCounts


class StatusInput(TypedDict, total=False):
    """The status line json (the fields used here)."""
    model: ModelInfo
    context_window: ContextWindow
    rate_limits: RateLimits


class State(TypedDict, total=False):
    at: str
    rate_limits: RateLimits
    warned: Level


class Message(TypedDict, total=False):
    id: str
    model: str
    usage: TokenCounts


class Entry(TypedDict, total=False):
    type: str
    timestamp: str
    cwd: str
    message: Message


class FileMark(TypedDict):
    offset: int
    last_id: str  # the same message is written once per content block, on consecutive lines


class Cache(TypedDict):
    files: dict[str, FileMark]
    totals: dict[str, list[int]]  # "day|model|project" -> [input, cache write, cache read, output]


# --- quota % -----------------------------------------------------------------------------------------

def read_state() -> State:
    try:
        return cast(State, json.loads(STATE.read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError):
        return {}


def write_state(state: State) -> None:
    tmp = STATE.with_suffix(".tmp")
    _ = tmp.write_text(json.dumps(state), encoding="utf-8")
    _ = os.replace(tmp, STATE)


def save_snapshot(limits: RateLimits) -> None:
    state = read_state()
    state["at"] = datetime.now().isoformat(timespec="seconds")
    state["rate_limits"] = limits
    write_state(state)


def reset_time(w: Window) -> datetime | None:
    value = w.get("resets_at")
    if value is None:
        return None
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone().replace(tzinfo=None)
        except ValueError:
            return None
    return datetime.fromtimestamp(value)


def snapshot() -> RateLimits:
    """The saved quota windows that have not reset yet."""
    limits = read_state().get("rate_limits", {})
    now = datetime.now()
    live: RateLimits = {}
    for key in ("five_hour", "seven_day"):
        w = cast(Window | None, limits.get(key))
        if w is None or w.get("used_percentage") is None:
            continue
        reset = reset_time(w)
        if reset is not None and reset <= now:
            continue  # the window has reset since : its % is stale
        live[key] = w
    return live


def peak(limits: RateLimits) -> tuple[float, str, datetime | None]:
    """The fullest window : (%, "5h" or "week", its reset), (0, "", None) without data."""
    best: tuple[float, str, datetime | None] = (0.0, "", None)
    for key, name in (("five_hour", "5h"), ("seven_day", "week")):
        w = cast(Window | None, limits.get(key))
        if w is None:
            continue
        pct = w.get("used_percentage", 0.0)
        if pct >= best[0]:
            best = (pct, name, reset_time(w))
    return best


def level(limits: RateLimits) -> Level:
    pct = peak(limits)[0]
    return "critical" if pct >= CRITICAL else "high" if pct >= HIGH else "ok"


def quota_line(limits: RateLimits) -> str | None:
    parts: list[str] = []
    for key, name in (("five_hour", "5h"), ("seven_day", "week")):
        w = cast(Window | None, limits.get(key))
        if w is None:
            continue
        reset = reset_time(w)
        when = f" (reset {reset:%a %H:%M})" if reset else ""
        parts.append(f"{name} {round(w.get('used_percentage', 0))}%{when}")
    return " · ".join(parts) or None


def new_warning() -> str | None:
    """A message when the quota level went up since the last warning (once per crossing)."""
    limits = snapshot()
    current = level(limits)
    state = read_state()
    order: list[Level] = ["ok", "high", "critical"]
    previous = state.get("warned", "ok")
    if current == previous:
        return None
    state["warned"] = current
    write_state(state)
    if order.index(current) < order.index(previous):
        return None  # went down : remember it, say nothing
    pct, name, reset = peak(limits)
    until = f", resets {reset:%a %H:%M}" if reset else ""
    advice = ("prefer local/Gollum or wait" if current == "critical"
              else "route.py now sends Opus jobs to Sonnet")
    return f"Claude quota {name} at {round(pct)}%{until} : {advice}"


# --- tokens of this machine ----------------------------------------------------------------------------

def short_model(model: str) -> str:
    for name in ("opus", "sonnet", "haiku", "fable"):
        if name in model:
            return name
    return model


def project_name(cwd: str) -> str:
    """The top folder under home : subfolders and agent worktrees count for their repository."""
    path = Path(cwd)
    try:
        return path.relative_to(Path.home()).parts[0]
    except (ValueError, IndexError):
        return path.name or "?"


def read_cache() -> Cache:
    try:
        return cast(Cache, json.loads(CACHE.read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError):
        return {"files": {}, "totals": {}}


def add_entry(entry: Entry, totals: dict[str, list[int]]) -> None:
    message = entry.get("message", {})
    usage = message.get("usage")
    model = message.get("model", "")
    stamp = entry.get("timestamp")
    if not usage or not stamp or model.startswith("<"):  # "<synthetic>" : no API call
        return
    try:
        day = datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone().date()
    except ValueError:
        return
    project = project_name(entry.get("cwd", "?"))
    key = f"{day.isoformat()}|{short_model(model)}|{project}"
    row = totals.setdefault(key, [0, 0, 0, 0])
    row[0] += usage.get("input_tokens", 0)
    row[1] += usage.get("cache_creation_input_tokens", 0)
    row[2] += usage.get("cache_read_input_tokens", 0)
    row[3] += usage.get("output_tokens", 0)


def scan_file(path: Path, mark: FileMark, totals: dict[str, list[int]]) -> FileMark:
    size = path.stat().st_size
    if size < mark["offset"]:
        mark = {"offset": 0, "last_id": ""}  # rewritten : start again
    if size == mark["offset"]:
        return mark
    with open(path, "rb") as f:
        _ = f.seek(mark["offset"])
        data = f.read()
    end = data.rfind(b"\n") + 1  # a line still being written is read next time
    last_id = mark["last_id"]
    for line in data[:end].decode("utf-8", errors="replace").splitlines():
        if '"assistant"' not in line:
            continue
        try:
            entry = cast(Entry, json.loads(line))
        except json.JSONDecodeError:
            continue
        if entry.get("type") != "assistant":
            continue
        message_id = entry.get("message", {}).get("id", "")
        if message_id and message_id == last_id:
            continue
        last_id = message_id
        add_entry(entry, totals)
    return {"offset": mark["offset"] + end, "last_id": last_id}


def tally() -> dict[str, list[int]]:
    """Token totals "day|model|project" -> [input, cache write, cache read, output], updated from
    the transcripts written since the last call."""
    cache = read_cache()
    totals = cache["totals"]
    files: dict[str, FileMark] = {}
    for path in TRANSCRIPTS.rglob("*.jsonl"):
        key = str(path)
        mark = cache["files"].get(key, {"offset": 0, "last_id": ""})
        try:
            files[key] = scan_file(path, mark, totals)
        except OSError:
            files[key] = mark
    oldest = (date.today() - timedelta(days=KEEP_DAYS)).isoformat()
    kept = {key: row for key, row in totals.items() if key[:10] >= oldest}
    fresh_cache: Cache = {"files": files, "totals": kept}
    tmp = CACHE.with_suffix(".tmp")
    _ = tmp.write_text(json.dumps(fresh_cache), encoding="utf-8")
    _ = os.replace(tmp, CACHE)
    return kept


def k(n: int) -> str:
    return f"{n / 1_000_000:.1f}M" if n >= 1_000_000 else f"{round(n / 1000)}k"


def by_day(totals: dict[str, list[int]], days: int) -> dict[str, dict[str, list[int]]]:
    """day -> model -> [input, cache write, cache read, output], the last `days` days."""
    oldest = (date.today() - timedelta(days=days - 1)).isoformat()
    out: dict[str, dict[str, list[int]]] = defaultdict(dict)
    for key, row in totals.items():
        day, model, _project = key.split("|", 2)
        if day < oldest:
            continue
        acc = out[day].setdefault(model, [0, 0, 0, 0])
        for i, n in enumerate(row):
            acc[i] += n
    return out


def fresh(row: list[int]) -> int:
    """Tokens that weigh on the quota most : input, cache write and output (cache reads are cheap)."""
    return row[0] + row[1] + row[3]


def day_line(models: dict[str, list[int]]) -> str:
    total = sum(fresh(r) for r in models.values())
    opus = fresh(models.get("opus", [0, 0, 0, 0]))
    share = f" (Opus {round(100 * opus / total)}%)" if total else ""
    return f"{k(total)} tok{share}"


def brief_line() -> str | None:
    """One line for the session brief : quota % and yesterday's tokens on this machine."""
    parts: list[str] = []
    quota = quota_line(snapshot())
    if quota:
        parts.append(quota)
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    models = by_day(tally(), 2).get(yesterday)
    if models:
        parts.append(f"yesterday {day_line(models)} here")
    return "Claude quota: " + " · ".join(parts) if parts else None


def note_text(totals: dict[str, list[int]]) -> str:
    state = read_state()
    quota = quota_line(snapshot()) or "no recent status line data"
    lines = [
        "# Claude usage",
        "",
        "Written by `~/.claude/hooks/usage.py --vault` (home PC, WSL). Quota % is account-wide, "
        + "tokens are this machine only. Fresh = input + cache write + output (cache reads are cheap).",
        "",
        f"Quota: {quota} (seen {state.get('at', '?')})",
        "",
        "| Day | Model | Fresh | Output | Cache read | Top projects |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    oldest = (date.today() - timedelta(days=NOTE_DAYS - 1)).isoformat()
    projects: dict[tuple[str, str], dict[str, int]] = defaultdict(dict)
    for key, row in totals.items():
        day, model, project = key.split("|", 2)
        if day >= oldest:
            per = projects[(day, model)]
            per[project] = per.get(project, 0) + fresh(row)
    for day, models in sorted(by_day(totals, NOTE_DAYS).items(), reverse=True):
        for model, row in sorted(models.items(), key=lambda item: -fresh(item[1])):
            top = sorted(projects[(day, model)].items(), key=lambda item: -item[1])[:3]
            names = ", ".join(f"{name} {k(n)}" for name, n in top)
            lines.append(f"| {day} | {model} | {k(fresh(row))} | {k(row[3])} | {k(row[2])} | {names} |")
    return "\n".join(lines) + "\n"


def write_note() -> bool:
    if not NOTE.parent.is_dir():
        return False
    _ = NOTE.write_text(note_text(tally()), encoding="utf-8")
    return True


def note_is_old() -> bool:
    try:
        return date.fromtimestamp(NOTE.stat().st_mtime) < date.today()
    except OSError:
        return True


def main() -> None:
    if "--level" in sys.argv[1:]:  # for route.py : `<level>\t<% and reset>`
        limits = snapshot()
        pct, name, reset = peak(limits)
        until = f", resets {reset:%a %H:%M}" if reset else ""
        print(f"{level(limits)}\t{name} {round(pct)}%{until}" if name else "ok\tno quota data")
        return
    if "--vault" in sys.argv[1:]:
        print(f"wrote {NOTE}" if write_note() else f"no vault folder {NOTE.parent}")
        return
    print("Quota:", quota_line(snapshot()) or "no recent status line data")
    for day, models in sorted(by_day(tally(), 7).items(), reverse=True):
        detail = ", ".join(f"{m} {k(fresh(r))}" for m, r in sorted(models.items()))
        print(f"{day}  {day_line(models)}  [{detail}]")


if __name__ == "__main__":
    main()
