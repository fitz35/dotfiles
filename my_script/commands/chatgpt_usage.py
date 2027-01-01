# ChatGPT (Codex) usage : the real % of the plan windows (same endpoint as Codex), else the last known values.
# Usage : my_script chatgpt_usage          : waybar json (% of each window and the time left before the first reset)
#         my_script chatgpt_usage short    : waybar json, only the icon (the drawer leader)
#         my_script chatgpt_usage report   : the plan, each window with its % and its reset time
# Only the Codex quota : the message limits of the chatgpt.com chat aren't in this data.
import base64
import glob
import json
import os
import sys
import time
import urllib.request
from datetime import datetime
from http.client import HTTPResponse
from typing import TypedDict, cast

URL = "https://chatgpt.com/backend-api/wham/usage"  # undocumented
CODEX = os.path.expanduser("~/.codex")
CACHE = os.path.expanduser("~/.cache/my_script/chatgpt_usage.json")
RETRY = CACHE + ".retry"  # touched on a failure : no retry at each refresh of the bar
ICON = "\U000f06a9"  # robot (there is no OpenAI logo in the Nerd Fonts)


class Window(TypedDict):
    pct: float
    minutes: int
    reset: float  # unix time


class Usage(TypedDict):
    """what is cached"""
    at: float  # unix time of the values
    plan: str
    windows: list[Window]


class ApiWindow(TypedDict):
    used_percent: float
    limit_window_seconds: int
    reset_at: float


class ApiLimit(TypedDict):
    primary_window: ApiWindow | None
    secondary_window: ApiWindow | None


class ApiUsage(TypedDict):
    plan_type: str
    rate_limit: ApiLimit


class LogWindow(TypedDict):
    used_percent: float
    window_minutes: int
    resets_at: float


class LogLimits(TypedDict):
    plan_type: str | None
    primary: LogWindow | None
    secondary: LogWindow | None


class LogPayload(TypedDict):
    rate_limits: LogLimits


class LogEntry(TypedDict):
    """a line of the ~/.codex/sessions logs (the fields used here)"""
    timestamp: str
    payload: LogPayload


class Tokens(TypedDict):
    access_token: str
    account_id: str
    id_token: str


class Auth(TypedDict):
    tokens: Tokens


Claims = TypedDict("Claims", {"https://api.openai.com/auth": dict[str, object]})
Bar = TypedDict("Bar", {"text": str, "class": str, "tooltip": str})  # "class" is a keyword


def read_tokens() -> Tokens:
    """The Codex sign-in, read only : Codex refreshes it itself."""
    with open(f"{CODEX}/auth.json") as f:
        return cast(Auth, json.load(f))["tokens"]


def signed_in_plan() -> str | None:
    """The plan written in the sign-in token : right after a plan change, the quota data can lag behind it."""
    try:
        payload = read_tokens()["id_token"].split(".")[1]
        claims = cast(Claims, json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))))
        plan = claims["https://api.openai.com/auth"].get("chatgpt_plan_type")
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError):
        return None
    return plan if isinstance(plan, str) else None


def read_cache() -> Usage | None:
    try:
        with open(CACHE) as f:
            return cast(Usage, json.load(f))
    except (OSError, ValueError):
        return None


def fetch() -> Usage:
    tokens = read_tokens()
    request = urllib.request.Request(URL, headers={
        "Authorization": f"Bearer {tokens['access_token']}", "ChatGPT-Account-Id": tokens["account_id"]})
    with cast(HTTPResponse, urllib.request.urlopen(request, timeout=5)) as response:
        raw = cast(ApiUsage, json.load(response))
    limit = raw["rate_limit"]
    windows: list[Window] = [
        {"pct": w["used_percent"], "minutes": w["limit_window_seconds"] // 60, "reset": w["reset_at"]}
        for w in (limit["primary_window"], limit["secondary_window"]) if w]
    return {"at": time.time(), "plan": raw["plan_type"], "windows": windows}


def from_logs() -> Usage | None:
    """The last limits Codex wrote in its session logs (they come with each answer)."""
    paths = glob.glob(f"{CODEX}/sessions/**/*.jsonl", recursive=True)
    for path in sorted(paths, key=os.path.getmtime, reverse=True)[:5]:
        last: Usage | None = None
        with open(path, errors="replace") as f:
            for line in f:
                if '"rate_limits":{' not in line:
                    continue
                try:
                    entry = cast(LogEntry, json.loads(line))
                    limits = entry["payload"]["rate_limits"]
                    windows: list[Window] = [
                        {"pct": w["used_percent"], "minutes": w["window_minutes"], "reset": w["resets_at"]}
                        for w in (limits["primary"], limits["secondary"]) if w]
                    last = {"at": datetime.fromisoformat(entry["timestamp"]).timestamp(),
                            "plan": limits["plan_type"] or "?", "windows": windows}
                except (ValueError, KeyError, TypeError):
                    continue
        if last:
            return last
    return None


def last_known(cached: Usage | None) -> Usage | None:
    """The newer of the cache and the logs, without the windows already reset since (their % would be wrong)."""
    known = [u for u in (cached, from_logs()) if u]
    if not known:
        return None
    newest = max(known, key=lambda u: u["at"])
    windows = [w for w in newest["windows"] if w["reset"] > time.time()]
    return {"at": newest["at"], "plan": newest["plan"], "windows": windows} if windows else None


def get_usage() -> tuple[Usage | None, bool]:
    """(usage, live). Cached 60 s so the bar doesn't hammer the endpoint, no retry for 120 s after a failure."""
    cached = read_cache()
    if cached and time.time() - cached["at"] < 60:
        return cached, True
    try:
        if time.time() - os.path.getmtime(RETRY) < 120:
            return last_known(cached), False
    except OSError:
        pass  # no failure yet
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    try:
        usage = fetch()
    except (OSError, ValueError, KeyError, TypeError):
        with open(RETRY, "w"):
            pass
        return last_known(cached), False
    temporary = f"{CACHE}.{os.getpid()}"  # the two modules of the drawer run at the same time
    with open(temporary, "w") as f:
        json.dump(usage, f)
    os.replace(temporary, CACHE)
    return usage, True


def label(minutes: int) -> str:
    if minutes == 7 * 24 * 60:
        return "week"
    return f"{minutes // 1440}d" if minutes >= 1440 else f"{minutes // 60}h"


def reset_in(reset: float) -> str:
    left = max(int(reset - time.time()), 0)
    days, seconds = divmod(left, 86400)
    if days:
        return f"{days}d{seconds // 3600:02d}h"
    return f"{seconds // 3600}h{seconds % 3600 // 60:02d}"


def details(usage: Usage, live: bool) -> list[str]:
    lines = [f"ChatGPT plan usage (Codex), plan : {usage['plan']}"]
    lines += [f"{label(w['minutes'])} : {w['pct']:.0f}% (reset in {reset_in(w['reset'])}, "
              + f"{datetime.fromtimestamp(w['reset']):%a %d %b %H:%M})" for w in usage["windows"]]
    if not usage["windows"]:
        lines.append("No limit window in the answer")
    if not live:
        lines.append(f"Last known values, from {datetime.fromtimestamp(usage['at']):%a %d %b %H:%M} (endpoint unreachable)")
    plan = signed_in_plan()
    if plan and plan != usage["plan"]:
        lines.append(f"Signed in with the plan {plan} : these values are still those of the plan {usage['plan']}")
    return lines


def emit(text: str, css: str, tooltip: str) -> None:
    bar: Bar = {"text": ICON if "short" in sys.argv[1:] else text, "class": css, "tooltip": tooltip}
    print(json.dumps(bar))


def waybar() -> None:
    usage, live = get_usage()
    if usage is None or not usage["windows"]:
        reason = "\n".join(details(usage, live)) if usage else "ChatGPT : no usage known (offline, or Codex signed out)"
        emit("-", "idle", reason)
        return
    windows = usage["windows"]
    pct = max(w["pct"] for w in windows)
    css = "critical" if pct >= 90 else "warning" if pct >= 75 else "active"
    # the 5 h window goes without its name, as in the Claude module
    parts = [f"{w['pct']:.0f}%" + ("" if w["minutes"] == 300 else f" {label(w['minutes'])}") for w in windows]
    first = min(w["reset"] for w in windows)
    emit(" · ".join([*parts, reset_in(first)]), css, "\n".join([*details(usage, live), "Click : the usage report"]))


def report() -> None:
    usage, live = get_usage()
    if usage is None:
        print("No usage known : offline, or Codex signed out (~/.codex/auth.json)")
        return
    print("\n".join(details(usage, live)))


if __name__ == "__main__":
    if sys.argv[1:] == ["report"]:
        report()
    else:
        waybar()
