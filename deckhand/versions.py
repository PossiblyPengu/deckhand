"""Which version of each app is on the Deck, and which one is the newest.

What is on the Deck is read from the app itself, so it is right however the app got there or updated itself: an
AppImage carries its version inside, Flatpak lists its apps' versions, Decky and GE-Proton say theirs in their own
files, a Windows program in its .exe. The newest versions are what the last check found (updates.check looks them up
and `remember_newest` keeps them), so a page can show both at once, without waiting for the network.
"""
from __future__ import annotations

import os
import re
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from . import __version__, addons, betterxcloud, core, proton, stores, streaming, updater

NEWEST = "newest_versions"  # state: app id → {"version", "at"}, from the checks
FAILED = "updates_failed"  # state: app id → why the last check couldn't look


# ── The apps ─────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Tracked:
    """An app Deckhand installs and can say the version of."""
    id: str  # "deckhand", an add-on's, store's or streaming service's id, or a browser's Flatpak id
    name: str
    color: str
    section: str = ""  # where Deckhand lists it: "stores" (Games), "addons" (Tools), "stream", or "" for Deckhand
    app: str = ""  # its Flatpak id, when it comes from Flathub
    by_itself: bool = False  # keeps itself up to date (Windows stores, Better xCloud): the newest isn't looked up

    @property
    def where(self) -> str:
        """Where to find it in Deckhand: "Games → Arcadia"."""
        title = {**addons.SECTION_TITLES, "stream": "Stream"}.get(self.section)
        return f"{title} → {self.name}" if title else "Deckhand"


BROWSER_COLOR = {streaming.CHROME: "#4285f4", streaming.EDGE: "#0c7bd1", streaming.CHROMIUM: "#4587f3"}


def catalog() -> dict[str, Tracked]:
    """Everything whose version Deckhand can tell, by id, in the order lists show it."""
    out = [Tracked("deckhand", "Deckhand", "#f7b2c4")]
    out += [Tracked(a.id, a.name, a.color, a.section, a.app) for a in addons.ADDONS]
    out += [Tracked(s.id, s.name, s.color, "stores", s.app, by_itself=s.is_windows) for s in stores.STORES]
    out += [Tracked(s.id, s.name, s.color, "stream", s.app or s.native) for s in streaming.SERVICES
            if s.app or s.native]
    out += [Tracked(streaming.BETTER_XCLOUD, "Better xCloud", "#107c10", "stream", by_itself=True)]
    out += [Tracked(b, streaming.APP_NAMES[b], BROWSER_COLOR[b], "stream", b) for b in streaming.BROWSERS]
    return {t.id: t for t in out}


def tracked(app_id: str) -> Tracked | None:
    return catalog().get(app_id)


def name(app_id: str) -> str:
    t = tracked(app_id)
    return t.name if t is not None else app_id


def by_flatpak(flatpak: str) -> str:
    """The id of the app with this Flatpak id ("" when it's none of ours)."""
    return next((t.id for t in catalog().values() if t.app == flatpak), "")


# ── What is on the Deck ──────────────────────────────────────────────────────


def _stamp(path: Path) -> str:
    st = path.stat()
    return f"{path}|{st.st_ino}|{st.st_size}|{st.st_mtime_ns}"


def _extract(appimage: Path, pattern: str, into: str) -> None:
    subprocess.run([str(appimage), "--appimage-extract", pattern], cwd=into, env=core.clean_env(), timeout=20,
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def read_appimage_version(appimage: Path) -> str:
    """The version an AppImage carries (X-AppImage-Version in its menu entry), "" when it says none. Only that entry
    is unpacked, by the AppImage's own small runtime: the app inside isn't started."""
    try:
        with appimage.open("rb") as f:
            head = f.read(11)
        if head[:4] != b"\x7fELF" or head[8:11] != b"AI\x02":  # (not an AppImage that can unpack itself)
            return ""
        with tempfile.TemporaryDirectory(prefix="deckhand-version-") as d:
            _extract(appimage, "*.desktop", d)
            root = Path(d) / "squashfs-root"
            for entry in sorted(root.glob("*.desktop")):
                if entry.is_symlink():  # (a link to the entry under usr/share, which has to be unpacked too)
                    target = os.path.normpath(os.readlink(entry))
                    if target.startswith(("/", "..")):
                        continue
                    _extract(appimage, target, d)
                    entry = root / target
                if entry.is_symlink() or not entry.is_file():
                    continue
                m = re.search(r"^X-AppImage-Version=(\S+)\s*$", entry.read_text("utf-8", "replace"), re.M)
                if m:
                    return core.strip_v(m.group(1))
    except (OSError, subprocess.TimeoutExpired):
        pass
    return ""


APPIMAGE_VERSIONS = "appimage_versions"  # state: the file as it was (path, size, time…) → its version


def appimage_version(appimage: Path | None, paths: core.Paths | None = None) -> str:
    """read_appimage_version, remembered while the file is the same one."""
    if appimage is None:
        return ""
    try:
        stamp = _stamp(appimage)
    except OSError:
        return ""
    known = (paths.state().get(APPIMAGE_VERSIONS) or {}) if paths else {}
    if stamp in known:
        return str(known[stamp])
    version = read_appimage_version(appimage)
    if paths:
        remember_appimage(paths, appimage, version)
    return version


def remember_appimage(paths: core.Paths, appimage: Path, version: str) -> None:
    """This file is that version (its checksum is the one that version's release lists, or it says so itself)."""
    try:
        stamp = _stamp(appimage)
    except OSError:
        return

    def change(state: dict) -> dict:
        kept = {k: v for k, v in (state.get(APPIMAGE_VERSIONS) or {}).items() if not k.startswith(f"{appimage}|")}
        return {APPIMAGE_VERSIONS: {**kept, stamp: version}}

    paths.change(change)


def _recorded(paths: core.Paths | None, addon_id: str, appimage: Path) -> str:
    """The version Deckhand noted when it downloaded this file, unless the file has changed since."""
    if paths is None:
        return ""
    try:
        if appimage.stat().st_mtime > addons.updated_at(paths, addon_id):
            return ""
    except OSError:
        return ""
    return str(paths.state().get(f"{addon_id}_version") or "")


def arcadia(home: Path | None = None, paths: core.Paths | None = None) -> str | None:
    """The version of an app on the Deck: "" when it's there but doesn't say, None when it isn't there."""
    app = addons.arcadia_app(home)
    if app is None:
        return None
    return appimage_version(app, paths) or addons.arcadia_version(home) or _recorded(paths, "arcadia", app)


def nexus(home: Path | None = None, paths: core.Paths | None = None) -> str | None:
    app = addons.nexus_app(home)
    return None if app is None else appimage_version(app, paths) or _recorded(paths, "nexus", app)


def solstice(home: Path | None = None, paths: core.Paths | None = None) -> str | None:
    app = addons.solstice_app(home)
    return None if app is None else appimage_version(app, paths) or _recorded(paths, "solstice", app)


def decky(home: Path | None = None) -> str | None:
    v = addons.decky_version(home)
    return None if v is None else "" if v == "installed" else core.strip_v(v)


def ge_proton(roots=None) -> str | None:
    have = proton.installed(roots)
    return proton.base_name(have[0]) if have else None


def on_deck(paths: core.Paths, home: Path | None = None, roots=None,
            flatpaks: dict[str, str] | None = None) -> dict[str, str]:
    """Every app of ours that is on the Deck: id → version ("" when it doesn't say one)."""
    flatpaks = streaming.installed_versions() if flatpaks is None else flatpaks
    library = core.Library(paths).load()
    found: dict[str, str | None] = {
        "deckhand": __version__, "arcadia": arcadia(home, paths), "nexus": nexus(home, paths),
        "solstice": solstice(home, paths), "decky": decky(home), "ge-proton": ge_proton(roots),
        streaming.BETTER_XCLOUD: betterxcloud.installed_version(streaming.better_xcloud_dir()) or None}
    for t in catalog().values():
        if t.app and t.app in flatpaks:
            found[t.id] = flatpaks[t.app]
    for s in stores.STORES:
        app = stores.installed(s, library) if s.is_windows else None
        if app is not None:
            found[s.id] = core.exe_version(Path(app.exe))
    return {i: v for i, v in found.items() if v is not None}


HERE = "versions_here"  # state: what on_deck found last time, to show until it has been read again


def last_seen(paths: core.Paths) -> dict[str, str]:
    here = paths.state().get(HERE)
    here = {str(k): str(v) for k, v in here.items()} if isinstance(here, dict) else {}
    return {**here, "deckhand": __version__}


# ── The newest, as the last check found it ───────────────────────────────────


def remember_newest(paths: core.Paths, newest: dict[str, str], failed: dict[str, str] | None = None,
                    now: float | None = None) -> None:
    """Keep what a check found: the newest version of each app it could look up, and which ones it couldn't (`failed`:
    id → why). An app the check didn't look at keeps what was known."""
    at = time.time() if now is None else now

    def change(state: dict) -> dict:
        known = dict(state.get(NEWEST) or {})
        known.update({i: {"version": v, "at": at} for i, v in newest.items()})
        bad = {i: why for i, why in (state.get(FAILED) or {}).items() if i not in newest}
        bad.update(failed or {})
        return {NEWEST: known, FAILED: bad}

    paths.change(change)


def newest_known(state: dict, app_id: str) -> tuple[str, float]:
    """(the newest version the checks know of, when that was looked up), ("", 0) when never."""
    item = (state.get(NEWEST) or {}).get(app_id)
    if not isinstance(item, dict):
        return "", 0.0
    try:
        return str(item.get("version") or ""), float(item.get("at") or 0)
    except (TypeError, ValueError):
        return "", 0.0


# ── Both together: what a row or a dialog shows ──────────────────────────────

UPDATE, CURRENT, ITSELF, UNKNOWN, LATER, MISSING = "update", "current", "itself", "unknown", "later", "missing"


@dataclass(frozen=True)
class Info:
    """One app's versions."""
    id: str
    name: str
    # UPDATE, CURRENT, ITSELF (keeps itself up to date), UNKNOWN (not checked, or couldn't be), LATER (a newer one is
    # out, but isn't offered to this Deck yet) or MISSING
    state: str
    have: str = ""  # on the Deck ("" when it isn't, or doesn't say)
    newest: str = ""  # the newest there is ("" when not known)
    failed: str = ""  # why the last check couldn't look it up ("" when it could)

    @property
    def rebuilt(self) -> bool:
        """An update without a new number (Flathub rebuilds an app now and then)."""
        return self.state == UPDATE and bool(self.have) and self.have == self.newest

    @property
    def line(self) -> str:
        """Both on one line: "0.1.7 → 0.1.10", "0.1.10", "2.18.0 → a newer build"."""
        if self.state == UPDATE:
            new = "a newer build" if self.rebuilt or not self.newest else self.newest
            return f"{self.have} → {new}" if self.have else new
        return self.have if self.state != MISSING else self.newest

    @property
    def words(self) -> str:
        """What that means: "Newest version", "Update ready"…"""
        if self.state == UNKNOWN:
            return "Couldn't check" if self.failed else "Not checked yet"
        return {UPDATE: "Update ready", CURRENT: "Newest version", ITSELF: "Updates itself",
                LATER: "Not offered yet",
                MISSING: "Newest version" if self.newest else ""}[self.state]


def short(version: str, name: str) -> str:
    """A version without the app's name in front, for beside that name: "10-30" for "GE-Proton10-30"."""
    return version[len(name):].lstrip("- ") if version.startswith(name) else version


def info(app_id: str, have: dict[str, str], waiting: dict[str, str], state: dict) -> Info:
    """`have`: on_deck(); `waiting`: id → version of the updates found; `state`: the remembered state."""
    t, called = tracked(app_id), name(app_id)
    newest = short(newest_known(state, app_id)[0], called)
    failed = str((state.get(FAILED) or {}).get(app_id) or "")
    if app_id not in have:
        return Info(app_id, called, MISSING, "", newest)
    mine = short(have[app_id], called)
    if app_id in waiting:
        return Info(app_id, called, UPDATE, mine, short(waiting[app_id], called) or newest)
    if t is not None and t.by_itself:
        return Info(app_id, called, ITSELF, mine)
    if not newest:
        return Info(app_id, called, UNKNOWN, mine, "", failed)
    if not mine or not updater.is_newer(newest, mine):  # (the file is the newest one, or is ahead of it)
        return Info(app_id, called, CURRENT, mine or newest, mine or newest, failed)
    # A newer one is known of, but the last check didn't list it as waiting: it couldn't look this time, or (Flathub
    # publishes in steps) it can't be downloaded yet.
    return Info(app_id, called, UNKNOWN if failed else LATER, mine, newest, failed)
