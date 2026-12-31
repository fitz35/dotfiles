# Vibe usage : tokens of the local session logs (~/.vibe/logs/session/unified/*/journal/*.jsonl), plus the
# monthly spend of the admin usage API when an admin key is in ~/.config/my_script/mistral_api_key (read only,
# never copied ; the /v1/admin/* endpoints reject a personal key, and Vibe has no 5 h block like Claude's
# /usage : the bar shows rolling windows, not a plan %).
# Usage : my_script vibe_usage        : waybar json (tokens of the last 24 h, avg context per request of the week,
#                                       + the monthly spend of the API quota, colored against MONTHLY_BUDGET)
#         my_script vibe_usage report : the last 7 days, per day + per model + context per request + the API quota
# The journal records carry no timestamp : each journal file's mtime is used for the calls it holds
# (written continuously while a session runs, so day buckets stay right).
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
QUOTA_URL = "https://api.mistral.ai/v1/admin/usage"  # monthly spend, needs an admin key (a personal key gets a 403)
DAY = timedelta(hours=24)
WEEK = timedelta(days=7)
# the bar colors of the quota : warning from WARNING_PCT, critical from CRITICAL_PCT of MONTHLY_BUDGET
# (edit to your own monthly spend limit, in the currency of the API response)
MONTHLY_BUDGET = 20.0
WARNING_PCT = 70
CRITICAL_PCT = 90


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


class Money(TypedDict):
    amount: float
    currency: str


class AdminUsage(TypedDict):
    """the response of GET /v1/admin/usage?month=..&year=.."""
    total: Money
    start_date: NotRequired[str]
    end_date: NotRequired[str]
    currency: NotRequired[str]
    by_category: NotRequired[dict[str, Money]]


class Quota(TypedDict):
    """what is cached from the admin usage endpoint"""
    month: str
    total: Money
    vibe_code: NotRequired[Money | None]
    end_date: NotRequired[str]  # when the monthly usage resets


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


def money(m: Money) -> str:
    return f"{m['amount']:.2f} {m['currency']}"


def quota() -> Quota | None:
    """The monthly spend of the admin usage API, cached 300 s so the bar doesn't hammer it. None when there is
    no key or the call fails (offline, personal key rejected) : the local logs remain the only source then."""
    cache = os.path.expanduser("~/.cache/my_script/vibe_quota.json")
    retry = cache + ".retry"  # touched on a failure : no retry every second
    last: Quota | None = None
    try:
        with open(cache) as f:
            last = cast(Quota | None, json.load(f) or None)
        if last and time.time() - os.path.getmtime(cache) < 300:
            return last
        if time.time() - os.path.getmtime(retry) < 120 and os.path.getmtime(retry) > os.path.getmtime(cache):
            return last
    except (OSError, ValueError):
        pass
    try:
        with open(KEY_FILE) as f:
            key = f.read().strip()
        now = datetime.now().astimezone()
        request = urllib.request.Request(f"{QUOTA_URL}?month={now.month}&year={now.year}", headers={
            "Authorization": f"Bearer {key}", "x-api-key": key})
        with cast(HTTPResponse, urllib.request.urlopen(request, timeout=5)) as response:
            raw = cast(AdminUsage, json.load(response))
        data: Quota = {"month": f"{now:%Y-%m}", "total": raw["total"],
                       "vibe_code": raw.get("by_category", {}).get("vibe_code"),
                       "end_date": raw.get("end_date", "")}
        os.makedirs(os.path.dirname(cache), exist_ok=True)
        with open(cache, "w") as f:
            json.dump(data, f)
        return data
    except (OSError, ValueError, KeyError, TypeError):
        os.makedirs(os.path.dirname(cache), exist_ok=True)
        with open(retry, "w"):
            pass
        return last


def waybar() -> None:
    now = datetime.now().astimezone()
    day = read_entries(now - DAY)
    week = read_entries(now - WEEK)
    day_tokens = sum(weighted(u) for _, _, u in day)
    contexts = [context(u) for _, _, u in week]
    avg = sum(contexts) // len(contexts) if contexts else 0
    top = f", {100 * sum(c > 100_000 for c in contexts) // len(contexts)}% above 100k" if contexts else ""
    lines = [
        "Vibe usage (local logs ~/.vibe/logs/session)",
        f"24 h : {human(day_tokens)} tokens in {len(day)} requests",
        f"7 d : avg context per request {human(avg)}{top}",
    ]
    q = quota()
    text = f"{human(day_tokens)} · ctx {human(avg)}"
    css = "active" if day else "idle"
    if q:
        pct = 100 * q["total"]["amount"] / MONTHLY_BUDGET
        text += f" · {money(q['total'])}"
        line = f"API {q['month']} : {money(q['total'])} spent, {pct:.0f}% of the {MONTHLY_BUDGET:g} {q['total']['currency']} monthly budget"
        vibe_code = q.get("vibe_code")
        if vibe_code:
            line += f" (vibe_code {money(vibe_code)})"
        end_date = q.get("end_date")
        if end_date:
            line += f" · resets {end_date}"
        lines.append(line)
        if pct >= CRITICAL_PCT:
            css = "critical"
        elif pct >= WARNING_PCT:
            css = "warning"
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
    q = quota()
    if q:
        pct = 100 * q["total"]["amount"] / MONTHLY_BUDGET
        print(f"\nMistral API (admin usage, {q['month']}) : {money(q['total'])} spent, {pct:.0f}% of the {MONTHLY_BUDGET:g} {q['total']['currency']} monthly budget")
        end_date = q.get("end_date")
        if end_date:
            print(f"  resets {end_date}")
        vibe_code = q.get("vibe_code")
        if vibe_code:
            print(f"  of which vibe_code : {money(vibe_code)}")
    else:
        print(f"\nNo quota from the Mistral API (admin key missing/rejected in {KEY_FILE}, or offline) : only the local logs above")
    print("\nGoal : the average context per request goes down (compact, handoff, new session).")


if __name__ == "__main__":
    if sys.argv[1:] == ["report"]:
        report()
    else:
        waybar()
