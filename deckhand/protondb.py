"""What ProtonDB (protondb.com) says about a game under Proton, before Deckhand installs it.

Deckhand guesses a program's name from its setup file, has Steam's store search find the game (ProtonDB is
keyed by Steam app id) and reads ProtonDB's summary for it: the tier (Platinum, Gold…) and how many reports
there are. The install sheet shows that under the installer's size; a name with no store match, or a lookup
that can't be made (offline…), gets no line at all. Answers are kept in Deckhand's state for a week per name,
so the same installer is only looked up once.
"""
from __future__ import annotations

import json
import time
import urllib.parse
from dataclasses import dataclass
from typing import Callable

from . import core, updater

SEARCH_API = "https://store.steampowered.com/api/storesearch/?"
SUMMARY_API = "https://www.protondb.com/api/v1/reports/summaries/{}.json"
NO_REPORTS = "ProtonDB: no reports for this name"
WEEK = 7 * 24 * 60 * 60  # how long an answer is kept, per name (seconds)
KEY = "protondb"  # what Deckhand's state calls them
TIMEOUT = 6.0  # seconds a request may take


@dataclass(frozen=True)
class Answer:
    """What came of looking a name up."""
    line: str = ""  # the sheet's line; "" = no ProtonDB line (no matching store game)
    keep: bool = True  # False when it couldn't be looked up (offline…): nothing is kept for next time


def _fetch(url: str, fetch: Callable[[str], bytes] | None = None) -> bytes:
    return (fetch or (lambda u: updater.fetch(u, timeout=TIMEOUT)))(url)


def _key(name: str) -> str:
    return " ".join(name.split()).casefold()


def steam_app(name: str, fetch: Callable[[str], bytes] | None = None) -> int:
    """The Steam app id of the store's match for a guessed name, 0 when none matches it."""
    words = core._words(name)
    if not words:
        return 0
    url = SEARCH_API + urllib.parse.urlencode({"term": name, "l": "english", "cc": "us"})
    data = json.loads(_fetch(url, fetch))
    items = data.get("items") if isinstance(data, dict) else None
    loose = 0
    for item in (items if isinstance(items, list) else []):
        if not isinstance(item, dict) or item.get("type", "app") not in ("app", "", None):
            continue
        appid, title = item.get("id"), item.get("name")
        if isinstance(appid, str) and appid.isdigit():
            appid = int(appid)
        if not isinstance(appid, int) or appid <= 0 or not isinstance(title, str):
            continue
        theirs = core._words(title)
        if theirs == words:
            return appid  # (its name is the game's: the one Steam means)
        if not loose and theirs and (words <= theirs or theirs <= words):
            loose = appid  # (the same game with an edition or subtitle in its store name)
    return loose


def summary_line(appid: int, fetch: Callable[[str], bytes] | None = None) -> str:
    """ProtonDB's line for a Steam app: its tier, and the share of its reports that say it runs well. NO_REPORTS
    when ProtonDB has none for it."""
    try:
        data = json.loads(_fetch(SUMMARY_API.format(appid), fetch))
    except updater.UpdateError as e:
        if getattr(e, "code", 0) == 404 or "HTTP 404" in str(e):
            return NO_REPORTS
        raise
    if not isinstance(data, dict) or not data.get("tier") or not data.get("total"):
        return NO_REPORTS
    try:
        total = int(data["total"])
        score = float(data.get("score") or 0)
    except (TypeError, ValueError):
        return NO_REPORTS
    if total <= 0:
        return NO_REPORTS
    share = round(score * 100 if score <= 1 else score)
    says = "report says" if total == 1 else "reports say"
    return f"ProtonDB: {str(data['tier']).strip().title()} · {share}% of {total:,} {says} it runs well"


def fetch_line(name: str, fetch: Callable[[str], bytes] | None = None) -> Answer:
    """Look a guessed name up: Steam's store search for the game, then ProtonDB's summary for it. Never fails:
    something that can't be reached is no line, and nothing is kept."""
    try:
        appid = steam_app(name, fetch)
        if not appid:
            return Answer("", True)
        return Answer(summary_line(appid, fetch), True)
    except Exception:  # noqa: BLE001 — offline, rate-limited, odd JSON: no line, never an error
        return Answer("", False)


def remembered(paths: core.Paths, name: str, now: float | None = None) -> str | None:
    """The line kept for this name, when it was looked up within the week ("" when the store matched none);
    None when there is no fresh answer and it has to be looked up."""
    cache = paths.state().get(KEY)
    entry = cache.get(_key(name)) if isinstance(cache, dict) else None
    line, at = (entry.get("line"), entry.get("at")) if isinstance(entry, dict) else (None, None)
    if not isinstance(line, str) or not isinstance(at, (int, float)):
        return None
    return line if (time.time() if now is None else now) - at <= WEEK else None


def remember(paths: core.Paths, name: str, line: str, now: float | None = None) -> None:
    """Keep the answer for this name for a week (the ones that have expired go as it is written)."""
    t = time.time() if now is None else now
    cache = paths.state().get(KEY)
    kept = {}
    for key, entry in (cache.items() if isinstance(cache, dict) else []):
        if isinstance(entry, dict) and isinstance(entry.get("at"), (int, float)) and t - entry["at"] <= WEEK:
            kept[key] = entry
    kept[_key(name)] = {"at": t, "line": line}
    paths.remember(**{KEY: kept})
