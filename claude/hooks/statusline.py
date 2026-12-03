# Claude Code status line : model · context · subscription quota (5-hour window and week).
# The quota % comes from `rate_limits` in the status line json (subscription accounts) : it is the only
# account-wide number (it counts the laptop and claude.ai too), so it is also saved to usage.STATE for the
# hooks and local-ai-setup/scripts/route.py (warn and steer, never block).
# Input (stdin) : the status line json. Output : one line. Always exits 0.
import json
import sys
from pathlib import Path
from typing import cast

sys.path.insert(0, str(Path(__file__).resolve().parent))
from usage import RAW, StatusInput, Window, reset_time, save_snapshot


def window(name: str, w: Window | None) -> str | None:
    if not w or w.get("used_percentage") is None:
        return None
    pct = round(w.get("used_percentage", 0))
    reset = reset_time(w)
    when = f" (→{reset:%H:%M})" if reset and name == "5h" else ""
    return f"{name} {pct}%{when}"


def main() -> None:
    raw = sys.stdin.read()
    _ = RAW.write_text(raw, encoding="utf-8")  # the last input, to check the field names
    data = cast(StatusInput, json.loads(raw))
    parts: list[str] = [data.get("model", {}).get("display_name", "?")]
    context = data.get("context_window", {}).get("current_usage")
    if context:
        tokens = (context.get("input_tokens", 0) + context.get("cache_creation_input_tokens", 0)
                  + context.get("cache_read_input_tokens", 0))
        parts.append(f"ctx {round(tokens / 1000)}k")
    limits = data.get("rate_limits")
    if limits:
        save_snapshot(limits)
        for name, key in (("5h", "five_hour"), ("wk", "seven_day")):
            text = window(name, limits.get(key))
            if text:
                parts.append(text)
    print(" · ".join(parts))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:  # noqa: BLE001 : a status line must never break the session
        print(f"statusline: {error!r}")
    sys.exit(0)
