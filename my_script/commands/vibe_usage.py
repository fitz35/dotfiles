# Vibe usage : tokens of the local session logs (~/.vibe/logs/session/unified/*/journal/*.jsonl), the only
# usage source of a personal Mistral key (the /v1/admin/* endpoints need an org admin key, and Vibe has no
# 5 h block like Claude's /usage : the bar shows rolling windows, not a plan %).
# Usage : my_script vibe_usage        : waybar json (tokens of the last 24 h, avg context per request of the week)
#         my_script vibe_usage report : the last 7 days, per day + per model + context per request
# The journal records carry no timestamp : each journal file's mtime is used for the calls it holds
# (written continuously while a session runs, so day buckets stay right).
import glob
import json
import os
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import NotRequired, TypedDict, cast

SESSIONS = os.path.expanduser("~/.vibe/logs/session/unified")
DAY = timedelta(hours=24)
WEEK = timedelta(days=7)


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


def waybar() -> None:
    now = datetime.now().astimezone()
    day = read_entries(now - DAY)
    week = read_entries(now - WEEK)
    day_tokens = sum(weighted(u) for _, _, u in day)
    contexts = [context(u) for _, _, u in week]
    avg = sum(contexts) // len(contexts) if contexts else 0
    top = f", {100 * sum(c > 100_000 for c in contexts) // len(contexts)}% above 100k" if contexts else ""
    tooltip = "\n".join([
        "Vibe usage (local logs ~/.vibe/logs/session)",
        f"24 h : {human(day_tokens)} tokens in {len(day)} requests",
        f"7 d : avg context per request {human(avg)}{top}",
        "Click : the usage report",
    ])
    css = "active" if day else "idle"
    emit({"text": f"{ICON} {human(day_tokens)} · ctx {human(avg)}", "class": css, "tooltip": tooltip})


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
    print("\nGoal : the average context per request goes down (compact, handoff, new session).")


if __name__ == "__main__":
    if sys.argv[1:] == ["report"]:
        report()
    else:
        waybar()
