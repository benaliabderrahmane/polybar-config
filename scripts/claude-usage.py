#!/usr/bin/env python3
"""Polybar module: Claude Code rate-limit usage -- 5-hour session window + 7-day week.

Renders e.g. `CL 7%(2h14m)·64%`: session utilization, time left until the session
window resets, then the weekly utilization.

These are the same numbers `/usage` prints inside Claude Code, and they are *not*
derivable from anything on disk: ~/.claude/projects/*/*.jsonl record per-message
token counts but carry no rate-limit state, and ~/.claude/stats-cache.json is
only recomputed when you open /stats (it was 15 days stale when this was
written). The live source is the endpoint Claude Code itself calls,
`GET /api/oauth/usage`.

Response shape, verified against the live endpoint:

    {"five_hour": {"utilization": 33.0, "resets_at": "...", ...},
     "seven_day": {"utilization": 31.0, "resets_at": "...", ...},
     "seven_day_opus": null,            # null unless the plan has an Opus slice
     "limits": [{"kind": "session",     # also weekly_all, weekly_scoped
                 "percent": 33, "severity": "normal", "resets_at": "..."}, ...]}

`utilization` here is already a percentage (33.0 means 33%), *not* a 0..1
fraction -- Claude Code's internals normalize it to a fraction, so reading its
`utilization * 100` and assuming the same of the wire format yields 3300%.
We prefer the `limits` array, whose `percent` is an integer and whose `severity`
is server-computed, and fall back to the per-window objects if it is missing.
`resets_at` is ISO 8601 with a UTC offset, and is null for windows the plan does
not use (weekly_scoped, on a plan with no model-scoped slice).

Polling vs. rendering
---------------------
The countdown wants a per-minute redraw; the utilization percentages move slowly
and cost an API call each time. So the two rates are decoupled: every run reads
the cache and recomputes the countdown from the local clock, but only actually
calls the endpoint once per CACHE_TTL. `module/claude` in config.ini therefore
sets `interval = 60` while the API is still hit every 300s, exactly as often as
when this module fetched on every run.

The rate limit is keyed on the last *attempt*, not the last success, so a
network outage cannot turn a 60-second bar into one API call per minute. When
the cached numbers are older than the last successful fetch the bar prefixes
them with `~`.

polybar runs one instance of this per bar -- three on this machine -- and they
poll in near-lockstep off the one cache file. The attempt marker is therefore
written *before* the request rather than after it, so the first instance to come
due does the call and the other two serve the cache instead of firing concurrent
requests at an endpoint that answers 429 to a burst.

The OAuth access token is read from ~/.claude/.credentials.json in-process and
passed as a header. It is deliberately never placed on a command line: argv is
world-readable through /proc, so `curl -H "Authorization: Bearer $TOK"` would
leak the token to any local user running `ps`. Nothing here prints it either --
error text is built by hand rather than letting an exception stringify a request.
"""

import datetime
import json
import pathlib
import re
import time
import urllib.error
import urllib.request

CREDENTIALS = pathlib.Path.home() / ".claude" / ".credentials.json"
CACHE = pathlib.Path.home() / ".cache" / "polybar-claude-usage.json"
URL = "https://api.anthropic.com/api/oauth/usage"
TIMEOUT = 5

# Seconds between API calls. The bar redraws more often than this; see the
# module docstring. Bumping the cache layout means bumping CACHE_VERSION so an
# older file is discarded rather than misread.
CACHE_TTL = 300
CACHE_VERSION = 2

# Windows to show, left to right: (label-order key, limits[].kind, fallback key).
# The plan here has no Opus-specific weekly slice (seven_day_opus is null); add
# ("opus", "weekly_scoped", "seven_day_opus") if yours does.
WINDOWS = (
    ("session", "session", "five_hour"),
    ("week", "weekly_all", "seven_day"),
)

# Windows to annotate with a time-until-reset. Only the session window is worth
# the width: the weekly reset is days out, where a countdown says little that
# the percentage does not.
COUNTDOWNS = ("session",)

LABEL = "#8ABEB7"     # colors.secondary
WARN = "#F0C674"      # colors.primary -- 70% and above
ALERT = "#A54242"     # colors.alert   -- 90% and above
DISABLED = "#707880"  # colors.disabled -- also the countdown, which is context
                      # rather than a number to react to


def access_token():
    """Pull the OAuth access token out of the credentials file.

    The file's shape has changed across Claude Code versions, so rather than
    hard-coding a key path, walk it and take the first value under a key that
    looks like an access token. Start from `claudeAiOauth` when present: MCP
    server logins store their own accessToken under `mcpOAuth`, and the endpoint
    answers 401 to those.
    """
    blob = json.loads(CREDENTIALS.read_text())
    stack = [blob.get("claudeAiOauth", blob)]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            for key, value in node.items():
                if isinstance(value, str) and re.fullmatch(
                    r"access[_-]?token", key, re.IGNORECASE
                ):
                    return value
                stack.append(value)
        elif isinstance(node, list):
            stack.extend(node)
    raise LookupError("no access token in credentials file")


def fetch(token):
    request = urllib.request.Request(
        URL,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            # An absent User-Agent gets rejected by some Anthropic edges.
            "User-Agent": "polybar-claude-usage/1.0",
        },
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return json.loads(response.read())


def windows(payload):
    """Map each configured window to its numbers, skipping absent ones.

    Values are {"pct": int, "severity": str, "resets_at": str|None} -- plain
    JSON, because this is what gets cached and read back.
    """
    by_kind = {}
    for entry in payload.get("limits") or []:
        if isinstance(entry, dict) and isinstance(entry.get("percent"), (int, float)):
            by_kind[entry.get("kind")] = {
                "pct": int(entry["percent"]),
                "severity": entry.get("severity") or "normal",
                "resets_at": entry.get("resets_at"),
            }

    out = {}
    for name, kind, fallback in WINDOWS:
        if kind in by_kind:
            out[name] = by_kind[kind]
            continue
        # No limits[] entry -- fall back to the per-window object. Its
        # utilization is already a percentage, so it is used as-is.
        entry = payload.get(fallback)
        if isinstance(entry, dict) and isinstance(
            entry.get("utilization"), (int, float)
        ):
            out[name] = {
                "pct": int(entry["utilization"]),
                "severity": "normal",
                "resets_at": entry.get("resets_at"),
            }
    return out


def seconds_until(stamp):
    """Seconds from now until `stamp`, or None if it is missing or unparseable.

    Negative once the moment has passed, which is the signal that whatever was
    cached alongside it has rolled over.
    """
    if not isinstance(stamp, str):
        return None
    try:
        moment = datetime.datetime.fromisoformat(stamp)
    except ValueError:
        return None
    if moment.tzinfo is None:
        # The endpoint always sends an offset; assume UTC rather than local time
        # if that ever changes, since the values are UTC-based.
        moment = moment.replace(tzinfo=datetime.timezone.utc)
    return (moment - datetime.datetime.now(datetime.timezone.utc)).total_seconds()


def countdown(seconds):
    """Time left, bar-sized: `2h04m`, `47m`, `<1m`. Empty if unknown or passed.

    Minutes are zero-padded inside the hours form so the module keeps a constant
    width for most of the window and the modules beside it do not shuffle.
    """
    if seconds is None or seconds <= 0:
        return ""
    minutes = int(seconds // 60)
    if minutes >= 60:
        return f"{minutes // 60}h{minutes % 60:02d}m"
    if minutes >= 1:
        return f"{minutes}m"
    return "<1m"


def any_reset_passed(values):
    """True if a cached window's reset moment is behind us -- its pct has moved."""
    for window in values.values():
        elapsed = seconds_until(window.get("resets_at"))
        if elapsed is not None and elapsed <= 0:
            return True
    return False


def render(values, stale=False):
    if not values:
        return f"%{{F{DISABLED}}}CL --%{{F-}}"
    parts = []
    for name, _kind, _fallback in WINDOWS:
        if name not in values:
            continue
        window = values[name]
        pct = window["pct"]
        severity = window.get("severity") or "normal"
        # Threshold colouring is predictable and tunable; a non-normal severity
        # is the server telling us something we can't infer from the number, so
        # it escalates at least to warn.
        if pct >= 90 or severity in ("critical", "rejected", "exceeded"):
            color = ALERT
        elif pct >= 70 or severity != "normal":
            color = WARN
        else:
            color = None
        part = f"%{{F{color}}}{pct}%%{{F-}}" if color else f"{pct}%"
        if name in COUNTDOWNS:
            left = countdown(seconds_until(window.get("resets_at")))
            if left:
                part += f"%{{F{DISABLED}}}({left})%{{F-}}"
        parts.append(part)
    mark = "~" if stale else ""
    return f"%{{F{LABEL}}}CL%{{F-}} {mark}{'·'.join(parts)}"


def load_cache():
    """The cache blob, or {} when it is absent, unreadable or an older layout."""
    try:
        blob = json.loads(CACHE.read_text())
    except Exception:
        return {}
    if not isinstance(blob, dict) or blob.get("version") != CACHE_VERSION:
        # Version 1 was a bare {name: [pct, severity]} map with no resets_at, so
        # there is nothing in it worth carrying forward.
        return {}
    return blob


def save_cache(blob):
    try:
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        CACHE.write_text(json.dumps(blob))
    except OSError:
        pass  # a bar that cannot cache still renders; there is nowhere to report


def cached_windows(blob):
    """The usable window values in a cache blob, or None if there are none."""
    values = blob.get("windows")
    if not isinstance(values, dict):
        return None
    values = {
        name: window
        for name, window in values.items()
        if isinstance(window, dict) and isinstance(window.get("pct"), int)
    }
    return values or None


def moment(value):
    """A cached timestamp as a float, or -inf when it is missing.

    -inf makes `now - moment(...)` infinitely old, so an absent stamp always
    reads as "due for a fetch" without a separate None check at each use.
    """
    return float(value) if isinstance(value, (int, float)) else float("-inf")


def main():
    blob = load_cache()
    cached = cached_windows(blob)
    now = time.time()

    # Serve straight from the cache while it is young and no window has rolled
    # over since it was written. The countdown is recomputed from the local
    # clock in render(), so this path still ticks down every time the bar polls.
    if (
        cached is not None
        and now - moment(blob.get("fetched_at")) < CACHE_TTL
        and not any_reset_passed(cached)
    ):
        print(render(cached))
        return

    # Rate-limit on the last attempt rather than the last success: a failing
    # endpoint or a dropped network must not be retried once per bar poll.
    if now - moment(blob.get("attempted_at")) < CACHE_TTL:
        print(render(cached, stale=True) if cached else render({}))
        return

    # Claim the fetch slot *before* fetching, not after. One script instance runs
    # per bar -- three, here -- and they poll in near-lockstep off a shared cache
    # file, so publishing the attempt only on the way out lets all three pass the
    # gate above and fire concurrent requests. Writing it first means the first
    # instance to get here does the call and the others serve the cache. The
    # window is now a single file write wide rather than a whole HTTP round trip.
    blob["version"] = CACHE_VERSION
    blob["attempted_at"] = now
    save_cache(blob)

    try:
        values = windows(fetch(access_token()))
    except Exception:
        # Every failure mode lands here on purpose -- no token, expired token
        # (Claude Code refreshes it on its next run), offline, endpoint change.
        # A status bar should degrade to a dim placeholder, never to a traceback,
        # and never echo anything that could carry the credential.
        values = None

    if values:
        blob["fetched_at"] = now
        blob["windows"] = values
        save_cache(blob)

    if values:
        print(render(values))
    elif cached:
        print(render(cached, stale=True))
    else:
        print(render({}))


if __name__ == "__main__":
    main()
