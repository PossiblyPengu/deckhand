"""Every app Deckhand can put on the Deck, as one list (Get apps), and what of it is here (My apps).

An app is in this list once, under one id, wherever it comes from: an add-on (addons.py), a game store (stores.py) or a
streaming service (streaming.py). `OnDeck` reads what is on the Deck in one go, so every page says the same about it."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from . import addons, betterxcloud, core, proton, stores, streaming, versions

GROUPS = (("", "Everything"), ("stores", "Game stores"), ("stream", "Streaming"), ("tools", "Tools"))


@dataclass(frozen=True)
class Item:
    """One app as Get apps shows it."""
    id: str
    group: str  # which of GROUPS it's in
    name: str  # as its tile says it
    line: str  # what it is, in a few words, under its name
    also: str = ""  # other words a search finds it by


# In the order they are listed: what most Decks want first.
SHELF = (
    Item("arcadia", "stores", "Arcadia", "Retro games", "roms emulators emulation bios"),
    Item("heroic", "stores", "Heroic", "Epic, GOG, Amazon", "heroic games launcher epic games"),
    Item("solstice", "stream", "Solstice", "Stream from your PC", "moonlight sunshine"),
    Item("xbox-cloud", "stream", "Xbox Cloud Gaming", "Game Pass, streamed", "xcloud better xcloud microsoft"),
    Item("geforce-now", "stream", "GeForce NOW", "Your games, streamed", "nvidia gfn"),
    Item("decky", "tools", "Decky Loader", "Plugins for your Deck", "quick access"),
    Item("ge-proton", "tools", "GE-Proton", "More games work", "glorious eggroll compatibility"),
    Item("battlenet", "stores", "Battle.net", "Blizzard games", "diablo overwatch warcraft windows"),
    Item("ea", "stores", "EA app", "EA games", "origin sims mass effect windows"),
    Item("ubisoft", "stores", "Ubisoft Connect", "Ubisoft games", "uplay assassin's creed far cry windows"),
    Item("lutris", "stores", "Lutris", "Many stores in one", "launcher runners"),
    Item("nexus", "stores", "Nexus Launcher", "Xbox PC games", "xodus game pass microsoft"),
    Item("prism", "stores", "Prism Launcher", "Minecraft, with mods", "java edition"),
    Item("itch", "stores", "itch", "Indie games", "itch.io"),
    Item("discord", "tools", "Discord", "Voice and text chat", ""),
    Item("moonlight", "stream", "Moonlight", "From your gaming PC", "sunshine nvidia gamestream"),
    Item("chiaki-ng", "stream", "chiaki-ng", "From your PlayStation", "remote play ps4 ps5 chiaki"),
    Item("greenlight", "stream", "Greenlight", "From your Xbox", "xcloud remote play microsoft"),
    Item("amazon-luna", "stream", "Amazon Luna", "Luna and Prime games", "prime gaming streamed"),
    Item("boosteroid", "stream", "Boosteroid", "Your games, streamed", "cloud"),
    Item("epic", "stores", "Epic Games", "Epic's own app", "epic games launcher fortnite windows"),
    Item("rockstar", "stores", "Rockstar Games", "GTA, Red Dead", "rockstar games launcher windows"),
    Item("amazon", "stores", "Amazon Games", "Amazon's own app", "prime gaming windows"),
    Item("ludusavi", "tools", "Ludusavi", "Backs up your saves", "backup"),
    Item("protonup-qt", "tools", "ProtonUp-Qt", "Proton versions", "ge-proton"),
    Item("protontricks", "tools", "Protontricks", "Fixes for Steam games", "winetricks"),
    Item("bottles", "tools", "Bottles", "Windows programs", "wine"),
    Item("flatseal", "tools", "Flatseal", "What apps may access", "permissions flatpak"),
)
BY_ID = {i.id: i for i in SHELF}

# What an app is that isn't in Get apps by itself: it comes with something that is.
WITH_OTHERS = {streaming.BETTER_XCLOUD: "For Xbox Cloud Gaming", **{b: "Web browser" for b in streaming.BROWSERS}}


def found(text: str, item: Item) -> bool:
    """Does a search for `text` find this one? By its name, what it is, or what people know it for ("epic": Heroic)."""
    words = f"{item.name} {item.line} {item.also}".casefold()
    return all(w in words for w in text.casefold().split())


def kind(app_id: str) -> str:
    """What sort of app an id is: "deckhand", "addon", "store", "stream", "player" (a browser, Better xCloud),
    "leftover" (an unfinished install) or "program" (one you installed from a setup file)."""
    if app_id == "deckhand":
        return "deckhand"
    if app_id.startswith("leftover:"):
        return "leftover"
    if addons.addon(app_id) is not None:
        return "addon"
    if stores.store(app_id) is not None:
        return "store"
    if streaming.service(app_id) is not None:
        return "stream"
    return "player" if app_id in WITH_OTHERS else "program"


def flatpak_of(app_id: str) -> str:
    """The Flathub app it is ("" for one that isn't, or that only opens in a browser)."""
    t = versions.tracked(app_id)
    return t.app if t is not None else ""


class OnDeck:
    """What is on this Deck, read once: Deckhand's own list, Steam's shortcuts and which Flathub apps there are.

    `have`: the versions read last (versions.on_deck). `flatpaks`: the Flathub apps, plus "local:<id>" for a copy that
    came another way; None while they are still being read (what `have` knows is used meanwhile). `busy`: the folder of
    an install that's going on (not one that didn't finish)."""

    def __init__(self, paths: core.Paths, have: dict[str, str], flatpaks: set[str] | None, busy: Path | None = None):
        self.paths, self.have = paths, have
        self.sure = flatpaks is not None
        self.flatpaks = set(flatpaks) if flatpaks is not None else {f for i in have if (f := flatpak_of(i))}
        self.library = core.Library(paths).load()
        roots, running = core.steam_roots(), core.steam_is_running()
        self.entries = core.steam_shortcuts(roots)
        self.apps: dict[str, core.App] = {}  # id → Deckhand's entry for it
        for app in sorted(self.library, key=lambda a: a.installed_at):
            self.apps[self.id_of(app)] = app
        self.steam = {i: core.steam_state(a, roots, running, self.entries) for i, a in self.apps.items()}
        self.outside: dict[str, list[dict]] = {}  # id → Steam shortcuts for it that Deckhand didn't make
        for s in stores.STORES:
            self.outside[s.id] = stores.spots(s, self.entries, paths.launchers)
        for svc in streaming.SERVICES:
            self.outside[svc.id] = streaming.spots(svc, self.entries, paths.launchers)
        self.leftovers = {f"leftover:{d.name}": d for d in core.orphan_prefixes(paths) if d != busy}

    def id_of(self, app: core.App) -> str:
        """The id its page has. A Windows store's app is that store, also when you ran its setup file yourself."""
        if app.kind != "program":
            return app.id.split("-", 1)[-1]
        for s in stores.STORES:
            theirs = stores.installed(s, self.library) if s.is_windows else None
            if theirs is not None and theirs.id == app.id:
                return s.id
        return app.id

    def id_of_key(self, key: str) -> str:
        """The id its page has, from the id Deckhand's list has it under."""
        app = next((a for a in self.library if a.id == key), None)
        return self.id_of(app) if app is not None else key

    def here(self, app_id: str) -> bool:
        """Is it on the Deck? A service that opens in a browser is once Deckhand has set it up."""
        what = kind(app_id)
        if what == "deckhand" or app_id in self.leftovers:
            return True
        if app_id == "decky":
            return addons.decky_version() is not None
        if app_id == "ge-proton":
            return bool(proton.installed())
        if app_id == streaming.BETTER_XCLOUD:
            return bool(betterxcloud.installed_version(streaming.better_xcloud_dir()))
        a = addons.addon(app_id)
        if a is not None and not a.app:
            return addons.appimage(a) is not None
        if flatpak_of(app_id) in self.flatpaks or f"local:{app_id}" in self.flatpaks:
            return True
        return app_id in self.apps and (what in ("store", "stream", "program"))

    def in_steam(self, app_id: str) -> str:
        """"in", "sent" (handed to Steam, not in its saved list yet), "yours" (a shortcut Deckhand didn't make) or
        "out"."""
        state = self.steam.get(app_id, "out")
        if state != "out":
            return state
        a = addons.addon(app_id)
        if self.outside.get(app_id) or a is not None and addons.shortcut_of_yours(a):
            return "yours"
        flatpak = flatpak_of(app_id)
        if flatpak and kind(app_id) == "addon" and any(
                flatpak in f"{e.get('Exe', '')} {e.get('LaunchOptions', '')}" for _cfg, e in self.entries):
            return "yours"
        return "out"

    def users(self, flatpak: str) -> list[core.App]:
        """The streaming services and stores that run in this Flathub app."""
        return streaming.used_by(flatpak, self.library, self.flatpaks)

    def mine(self, waiting: set[str] = frozenset()) -> list[str]:
        """The ids of everything on the Deck that Deckhand looks after, newest first; unfinished installs come first.
        A browser counts when Deckhand put it here, when something of yours opens in it, or when it has an update
        `waiting`: another one is your own business."""
        ids = dict.fromkeys(self.leftovers)
        ids.update(dict.fromkeys(sorted(self.apps, key=lambda i: -self.apps[i].installed_at)))
        ids.update(dict.fromkeys(i for i in versions.catalog()
                                 if i != "deckhand" and kind(i) != "player" and i not in ids and self.here(i)))
        players = {versions.by_flatpak(f) for f in streaming.unlisted(self.paths, self.library, self.flatpaks)}
        for b in (*streaming.BROWSERS, streaming.BETTER_XCLOUD):
            if self.here(b) and (b in players or b in waiting or b == streaming.BETTER_XCLOUD or self.users(b)):
                ids[b] = None
        ids["deckhand"] = None
        return list(ids)

    def name(self, app_id: str) -> str:
        if app_id in self.leftovers:
            return core.load_install_info(self.leftovers[app_id]).get("name") or \
                core.guess_name(Path(f"{self.leftovers[app_id].name}.exe"))
        if app_id in BY_ID:
            return BY_ID[app_id].name
        app = self.apps.get(app_id)
        return app.name if app is not None else versions.name(app_id)

    def line(self, app_id: str) -> str:
        """What it is, in a few words."""
        if app_id in self.leftovers:
            return "Unfinished install"
        if app_id == "deckhand":
            return "This app"
        return BY_ID[app_id].line if app_id in BY_ID else WITH_OTHERS.get(app_id, "Windows program")
