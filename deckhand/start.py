"""The Start checklist: what every Steam Deck needs, then what you can pick from, and which of it is already done."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from . import addons, core, stores, streaming


@dataclass(frozen=True)
class Step:
    id: str
    title: str
    detail: str
    done: bool
    glyph: str
    optional: bool = False  # yours to pick: shown, but never counted in "steps to go" (nobody wants all of it)


def to_go(steps: list[Step]) -> int:
    """How many of the steps that count are left."""
    return sum(not st.done and not st.optional for st in steps)


def self_exe() -> Path | None:
    """The Deckhand binary Steam would run (None when running from source without get.sh)."""
    from . import updater

    exe = updater.app_file() or Path.home() / ".local/bin/deckhand"
    return exe if exe.exists() else None


def steps(paths: core.Paths, roots: Iterable[Path] | None = None, home: Path | None = None,
          exe: Path | None = None, entries: list[tuple[Path, dict]] | None = None,
          running: bool | None = None) -> list[Step]:
    roots = list(core.steam_roots() if roots is None else roots)
    entries = core.steam_shortcuts(roots) if entries is None else entries
    library = core.Library(paths).load()
    kinds = {a.kind for a in library}
    try:
        protons = [r for r in core.find_runtimes(roots, include_system_wine=False)]
    except OSError:
        protons = []
    store = any(stores.installed(s, library) for s in stores.STORES) or any(
        stores.spots(s, entries, paths.launchers) for s in stores.STORES)
    store = store or addons.nexus_app(home) is not None
    # (Solstice streams your PC's games: with it, streaming is set up.)
    stream = "stream" in kinds or addons.solstice_app(home) is not None or any(streaming.spots(s, entries, paths.launchers) for s in streaming.SERVICES)
    # (Open in Game Mode, it was started from the Steam library: whatever Steam's saved list says, it's there.)
    in_steam = core.in_game_mode() or bool(exe and core.find_shortcut(str(exe), entries=entries))
    # Handed to the running Steam, which hasn't saved its list since: it's there, Steam just hasn't written it down
    # (offering to add it again would make a second copy).
    sent_at = float(paths.state().get("self_steam_requested_at") or 0)
    sent = bool(exe and not in_steam and sent_at and (core.steam_is_running() if running is None else running)
                and core.shortcuts_saved_at(roots) < sent_at)
    # First what every Deck needs: Deckhand opened from Game Mode, and the Proton that Windows games run on. Then what
    # you like, games first. That part has no end to reach: someone who doesn't want retro games is done without them.
    return [
        Step("steam", "Deckhand in Game Mode",
             "In your Steam library: open it from Game Mode" if in_steam
             else "Sent to Steam: look under Non-Steam in your library (restart Steam if it isn't there)" if sent
             else "Add Deckhand to your Steam library, so you can open it from Game Mode", in_steam or sent, "stack"),
        Step("proton", "Proton for Windows games",
             f"Ready: {protons[0].name}" if protons else "Windows games and stores run on it: get GE-Proton",
             bool(protons), "plus"),
        Step("stores", "Your game stores", "Epic and GOG (Heroic), Battle.net, EA, Ubisoft and more: your games in Steam",
             store, "bag", optional=True),
        Step("program", "A Windows game or program",
             "Pick a setup file; it ends up in Steam" if protons else "Do Proton first, then pick a setup file",
             "program" in kinds, "download", optional=True),
        Step("arcadia", "Retro games with Arcadia", "Deckhand's sister app: ROMs, emulators, BIOS and saves",
             addons.arcadia_app(home) is not None, "disc", optional=True),
        Step("stream", "Game streaming", "Xbox Cloud Gaming, GeForce NOW, your own PC, PlayStation Remote Play…",
             stream, "signal", optional=True),
        Step("decky", "Decky Loader", "Plugins for the Quick Access menu",
             addons.decky_version(home) is not None, "plus", optional=True),
    ]
