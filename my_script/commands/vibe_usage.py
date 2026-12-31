# Vibe usage : tokens of the local session logs (~/.vibe/logs/session/unified/*/journal/*.jsonl), plus the
# plan quota of the MCP get_usage_limits tool when a key is in ~/.config/my_script/mistral_api_key (read only,
# never copied ; works with a personal key, unlike /v1/admin/*).
# Usage : my_script vibe_usage        : waybar json (tokens of the last 24 h, avg context per request of the week,
#                                       + the quota % of the plan, colored from WARNING_PCT).
#                                       Hard weekly cap on the tokens of the rolling 7 d from
#                                       ~/.config/my_script/vibe_caps.json ("week_tokens") : critical when over.
#                                       The quota % is also compared to the elapsed quota window (resets_at minus
#                                       one month) : warning when ahead of that pace.
#         my_script vibe_usage report : the last 7 days, per day + per model + context per request + the API quota
# The journal records carry no timestamp : each journal file's mtime is used for the calls it holds
# (written continuously while a session runs, so day buckets stay right).
import calendar
import glob
import json
import os
import sys
import time
import urllib.request
from collections import defaultdict
from datetime import date, datetime, timedelta
from http.client import HTTPResponse
from typing import NotRequired, TypedDict, cast

SESSIONS = os.path.expanduser("~/.vibe/logs/session/unified")
KEY_FILE = os.path.expanduser("~/.config/my_script/mistral_api_key")
CAPS_FILE = os.path.expanduser("~/.config/my_script/vibe_caps.json")  # machine-specific, not in the repo
MCP_URL = "https://api.mistral.ai/mcp"  # streamable HTTP ; get_usage_limits works with a personal key
DAY = timedelta(hours=24)
WEEK = timedelta(days=7)
# the bar colors of the quota : warning from WARNING_PCT, critical from CRITICAL_PCT of the plan quota
WARNING_PCT = 70
CRITICAL_PCT = 90


class Caps(TypedDict, total=False):
    """the machine-specific hard caps (CAPS_FILE)"""
    week_tokens: int  # hard limit on the weighted tokens of the rolling 7 days


def load_caps() -> Caps:
    try:
        with open(CAPS_FILE) as f:
            return cast(Caps, json.load(f))
    except (OSError, ValueError):
        return {}


class Usage(TypedDict, total=False):
    input_tokens: int
    output_tokens: int
    cache_write_tokens: int
    cached_input_tokens: int
    reasoning_tokens: int
    total_tokens: int


class Config(TypedDict, total=False):
    model_name: str


class InnerResult(TypedDict):
    usage: Usage


class OuterResult(TypedDict):
    result: InnerResult


class Payload(TypedDict):
    result: OuterResult


class JournalEntry(TypedDict):
    """a line of a session's journal (the fields used here ; missing keys are caught as KeyError)"""
    payload: Payload


class Meta(TypedDict, total=False):
    config: NotRequired[Config]
    start_time: str


Entry = tuple[datetime, str, Usage]  # (time, model, usage) of an llm call

Bar = TypedDict("Bar", {"text": str, "class": str, "tooltip": str})  # "class" is a keyword


class Budget(TypedDict, total=False):
    """one entry of the budgets list of get_usage_limits"""
    product: str
    used_percent: float
    when_exhausted: str


class Limits(TypedDict, total=False):
    """the structuredContent of the MCP get_usage_limits tool"""
    plan: str
    budgets: list[Budget]
    currency: str
    resets_at: str
    unavailable_reason: str | None


class Quota(TypedDict):
    """what is cached from get_usage_limits"""
    pct: float  # the highest used_percent of the budgets : the binding quota
    budgets: list[Budget]
    resets: str  # resets_at in local time, "" when absent
    resets_iso: str  # the raw resets_at, for the pace window ; "" when absent (older caches lack it)


class TextContent(TypedDict):
    type: str
    text: str


class ToolResult(TypedDict):
    """the result of an MCP tools/call"""
    content: list[TextContent]
    structuredContent: NotRequired[Limits]


def read_entries(since: datetime) -> list[Entry]:
    """(time, model, usage) of each llm call after `since`, in time order."""
    entries: list[Entry] = []
    for meta_path in glob.glob(f"{SESSIONS}/*/meta.json"):
        try:
            with open(meta_path) as f:
                meta = cast(Meta, json.load(f))
        except (OSError, ValueError):
            continue
        model = meta.get("config", {}).get("model_name", "?")
        for journal in glob.glob(f"{os.path.dirname(meta_path)}/journal/*.jsonl"):
            when = datetime.fromtimestamp(os.path.getmtime(journal)).astimezone()
            if when < since:
                continue
            try:
                with open(journal, errors="replace") as f:
                    lines = f.readlines()
            except OSError:
                continue
            for line in lines:
                if '"usage"' not in line:
                    continue
                try:
                    entry = cast(JournalEntry, json.loads(line))
                    usage = entry["payload"]["result"]["result"]["usage"]
                except (ValueError, KeyError, TypeError):
                    continue
                entries.append((when, model, usage))
    return sorted(entries, key=lambda e: e[0])


def human(n: float) -> str:
    for unit, size in (("M", 1e6), ("k", 1e3)):
        if n >= size:
            return f"{n / size:.1f}{unit}"
    return str(n)


def weighted(usage: Usage) -> int:
    """Tokens counted : the cache reads are left out (they are cheap and would dominate)."""
    return (usage.get("input_tokens", 0) + usage.get("output_tokens", 0)
            + usage.get("cache_write_tokens", 0) + usage.get("reasoning_tokens", 0))


def context(usage: Usage) -> int:
    """The context size of the request (what the next message re-sends)."""
    return (usage.get("input_tokens", 0) + usage.get("cached_input_tokens", 0)
            + usage.get("cache_write_tokens", 0))


def per_model(entries: list[Entry]) -> dict[str, list[Usage]]:
    models: dict[str, list[Usage]] = {}
    for _, model, usage in entries:
        models.setdefault(model, []).append(usage)
    return models


def model_lines(entries: list[Entry]) -> list[str]:
    lines: list[str] = []
    for model, usages in sorted(per_model(entries).items(),
                                key=lambda m: -sum(weighted(u) for u in m[1])):
        total = sum(weighted(u) for u in usages)
        lines.append(f"  {model.removeprefix('mistral-')} : {human(total)} tokens in {len(usages)} requests")
    return lines


ICON = "\uf013"  # cog


def emit(bar: Bar) -> None:
    """waybar json. `short` (the drawer leader) : only the icon ; otherwise the numbers (drawer child)."""
    bar["text"] = ICON if "short" in sys.argv[1:] else bar["text"].removeprefix(ICON).strip()
    print(json.dumps(bar))


def mcp_post(key: str, payload: dict[str, object], session: str | None) -> tuple[object, str | None]:
    """One JSON-RPC call of the MCP streamable HTTP transport. Returns (result, new session id) ; the body is
    plain JSON or an SSE stream (one "data:" line per event, the JSON-RPC answer is the last one)."""
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    if session:
        headers["Mcp-Session-Id"] = session
        headers["MCP-Protocol-Version"] = "2025-06-18"
    request = urllib.request.Request(MCP_URL, data=json.dumps(payload).encode(), headers=headers, method="POST")
    with cast(HTTPResponse, urllib.request.urlopen(request, timeout=10)) as response:
        body = response.read().decode()
        new_session = response.headers.get("Mcp-Session-Id")
        if response.headers.get_content_type() == "text/event-stream":
            body = "\n".join(line.removeprefix("data: ") for line in body.splitlines()
                             if line.startswith("data: "))
    if not body.strip():
        return None, new_session  # a notification (202 Accepted)
    message = cast(dict[str, object], json.loads(body))
    if "error" in message:
        raise ValueError(str(message["error"]))
    return message.get("result"), new_session


def usage_limits(key: str) -> Limits:
    """The get_usage_limits tool of the Mistral MCP server."""
    _, session = mcp_post(key, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {},
        "clientInfo": {"name": "my_script", "version": "1.0"}}}, None)
    _ = mcp_post(key, {"jsonrpc": "2.0", "method": "notifications/initialized"}, session)
    result, _ = mcp_post(key, {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                               "params": {"name": "get_usage_limits", "arguments": {}}}, session)
    tool_result = cast(ToolResult, result)
    content = tool_result.get("structuredContent")
    if content is None:  # older servers only fill the text content, with the JSON inside
        content = cast(Limits, json.loads(tool_result["content"][0]["text"]))
    return content


def quota() -> Quota | None:
    """The plan quota of the MCP get_usage_limits tool, cached 300 s so the bar doesn't hammer it. None when
    there is no key or the call fails (offline, key rejected) : the local logs remain the only source then."""
    cache = os.path.expanduser("~/.cache/my_script/vibe_quota.json")
    retry = cache + ".retry"  # touched on a failure : no retry every second
    last: Quota | None = None
    try:
        with open(cache) as f:
            loaded = cast(object, json.load(f))
        candidate = cast(Quota | None, loaded)
        last = candidate if candidate and "pct" in candidate else None  # an older cache shape is dropped
        if last and time.time() - os.path.getmtime(cache) < 300:
            return last
        if time.time() - os.path.getmtime(retry) < 120 and os.path.getmtime(retry) > os.path.getmtime(cache):
            return last
    except (OSError, ValueError):
        pass
    try:
        with open(KEY_FILE) as f:
            key = f.read().strip()
        limits = usage_limits(key)
        budgets = limits.get("budgets", [])
        resets = ""
        resets_at = limits.get("resets_at")
        if resets_at:
            resets = datetime.fromisoformat(resets_at).astimezone().strftime("%d %b %Y %H:%M")
        data: Quota = {"pct": max((b.get("used_percent", 0.0) for b in budgets), default=0.0),
                       "budgets": budgets, "resets": resets, "resets_iso": resets_at or ""}
        os.makedirs(os.path.dirname(cache), exist_ok=True)
        with open(cache, "w") as f:
            json.dump(data, f)
        return data
    except (OSError, ValueError, KeyError, TypeError):
        os.makedirs(os.path.dirname(cache), exist_ok=True)
        with open(retry, "w"):
            pass
        return last


def month_before(d: datetime) -> datetime:
    """The same date one month earlier (the day clamped when the month is shorter, e.g. Mar 31 → Feb 28)."""
    year, month = (d.year - 1, 12) if d.month == 1 else (d.year, d.month - 1)
    return d.replace(year=year, month=month, day=min(d.day, calendar.monthrange(year, month)[1]))


def window_pace(now: datetime, resets_iso: str) -> tuple[float, str]:
    """(elapsed % of the current quota window, its label) : the pace to stay on. The window ends at resets_at
    and starts one month before ; without a usable resets_at, the calendar month is used instead."""
    if resets_iso:
        try:
            reset = datetime.fromisoformat(resets_iso).astimezone()
            start = month_before(reset)
            total = (reset - start).total_seconds()
            if total > 0:
                pct = min(max((now - start).total_seconds() / total * 100, 0.0), 100.0)
                return pct, f"{start:%d %b} → {reset:%d %b}"
        except ValueError:
            pass
    days = calendar.monthrange(now.year, now.month)[1]
    return now.day / days * 100, f"{now.day}/{days} of the month"


def waybar() -> None:
    now = datetime.now().astimezone()
    day = read_entries(now - DAY)
    week = read_entries(now - WEEK)
    day_tokens = sum(weighted(u) for _, _, u in day)
    week_tokens = sum(weighted(u) for _, _, u in week)
    contexts = [context(u) for _, _, u in week]
    avg = sum(contexts) // len(contexts) if contexts else 0
    top = f", {100 * sum(c > 100_000 for c in contexts) // len(contexts)}% above 100k" if contexts else ""
    cap = load_caps().get("week_tokens", 0)
    over_week = cap > 0 and week_tokens >= cap
    week_txt = f"wk {human(week_tokens)}/{human(cap)}" if cap else f"wk {human(week_tokens)}"
    lines = [
        "Vibe usage (local logs ~/.vibe/logs/session)",
        f"24 h : {human(day_tokens)} tokens in {len(day)} requests",
        f"7 d : {human(week_tokens)} tokens in {len(week)} requests, avg context per request {human(avg)}{top}",
    ]
    if cap:
        lines.append(f"Weekly hard cap : {human(week_tokens)}/{human(cap)} tokens" + (" : OVER" if over_week else ""))
    q = quota()
    text = f"{human(day_tokens)} · {week_txt} · ctx {human(avg)}"
    css = "active" if day else "idle"
    if q:
        text += f" · {q['pct']:.1f}%"
        lines.append(f"API quota (MCP get_usage_limits) : {q['pct']:.1f}% of the plan used")
        for b in q["budgets"]:
            when = b.get("when_exhausted")
            extra = f", {when} when exhausted" if when else ""
            lines.append(f"  {b.get('product', '?')} : {b.get('used_percent', 0.0):.1f}%{extra}")
        if q["resets"]:
            lines.append(f"  resets {q['resets']}")
        pace, pace_label = window_pace(now, q.get("resets_iso", ""))
        ahead = q["pct"] > pace
        lines.append(f"Quota pace : {q['pct']:.1f}% used, {pace:.1f}% of the window elapsed ({pace_label})"
                     + (" : ahead of pace" if ahead else " : on pace"))
        if q["pct"] >= CRITICAL_PCT or over_week:
            css = "critical"
        elif q["pct"] >= WARNING_PCT or ahead:
            css = "warning"
    elif over_week:
        css = "critical"
    lines.append("Click : the usage report")
    tooltip = "\n".join(lines)
    emit({"text": f"{ICON} {text}", "class": css, "tooltip": tooltip})


def report() -> None:
    now = datetime.now().astimezone()
    entries = read_entries(now - WEEK)
    print("Vibe usage on this machine (from ~/.vibe/logs/session)\n")
    days: defaultdict[date, list[Entry]] = defaultdict(list)
    for entry in entries:
        days[entry[0].date()].append(entry)
    for day in sorted(days):
        usages = [u for _, _, u in days[day]]
        tokens = sum(weighted(u) for u in usages)
        contexts = [context(u) for u in usages]
        print(f"{day:%a %d %b} : {len(usages):5d} requests, {human(tokens):>7} tokens, context per request "
              + f"avg {human(sum(contexts) // len(contexts))} / max {human(max(contexts))}, "
              + f"{100 * sum(c > 100_000 for c in contexts) // len(contexts)}% of requests above 100k")
        print("\n".join(model_lines(days[day])))
    if not entries:
        print("No llm call in the last 7 days")
    cap = load_caps().get("week_tokens", 0)
    if cap:
        week_tokens = sum(weighted(u) for _, _, u in entries)
        print(f"\nWeekly hard cap : {human(week_tokens)}/{human(cap)} tokens"
              + (" : OVER" if week_tokens >= cap else ""))
    q = quota()
    if q:
        print(f"\nMistral plan quota (MCP get_usage_limits) : {q['pct']:.1f}% used")
        for b in q["budgets"]:
            print(f"  {b.get('product', '?')} : {b.get('used_percent', 0.0):.1f}%")
        if q["resets"]:
            print(f"  resets {q['resets']}")
        pace, pace_label = window_pace(now, q.get("resets_iso", ""))
        print(f"  quota pace : {pace:.1f}% of the window elapsed ({pace_label})"
              + (" : ahead of pace" if q["pct"] > pace else " : on pace"))
    else:
        print(f"\nNo quota from the Mistral API (key missing/rejected in {KEY_FILE}, or offline) : only the local logs above")
    print("\nGoal : the average context per request goes down (compact, handoff, new session).")


if __name__ == "__main__":
    if sys.argv[1:] == ["report"]:
        report()
    else:
        waybar()
