"""Updates for Deckhand and the apps it put on the Deck, and telling you about them, in Game Mode too.

`check()` looks up the newest version of Deckhand, Arcadia, Nexus Launcher, Solstice, Decky Loader and GE-Proton, and
of the Flathub apps Deckhand installs, and compares it with what is on the Deck (see versions.py). An AppImage that
doesn't say its version is compared by the checksum its release publishes. GitHub's API answers only so many requests
an hour from one network, so it is used only where nothing else will do: the newest version comes from where a
project's releases page leads (updater.latest_tag). An app that isn't installed is skipped, and a source that can't be
reached is noted (Report.failed), so "couldn't check" is never shown as "up to date".

`notify()` tells you about the ones you haven't been told about yet, with an ordinary desktop notification. In
Desktop Mode KDE shows it; in Game Mode SteamOS's steam_notif_daemon takes the same notification and Steam shows it as
a toast. So a check that runs in the background (a systemd user timer, `deckhand --check-updates`; see `install_timer`)
reaches you without Deckhand being open.

What was found is kept (state "updates_available", and versions.NEWEST) so Deckhand shows it as soon as it opens.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

from . import __version__, addons, core, proton, streaming, updater, versions

DECKY_RELEASE_API = "https://api.github.com/repos/SteamDeckHomebrew/decky-loader/releases/latest"
ARCADIA_PAGE = "https://github.com/PossiblyPengu/arcadia/releases"
NEXUS_PAGE = "https://github.com/domsvoboda/nexus-launcher/releases"
DECKY_PAGE = "https://github.com/SteamDeckHomebrew/decky-loader/releases"
GE_PROTON_PAGE = "https://github.com/GloriousEggroll/proton-ge-custom/releases"
TIMER = "deckhand-updates"
EVERY_HOURS = 6

# What the Updates page updates by itself, as it names them (in that order), and the order it runs them in: Deckhand
# last, so it is restarted once, when the others are done. The Flathub apps come before it, in the order they're listed.
# (Decky Loader isn't one of them: its installer asks for the admin password.)
SELF_UPDATES = ("deckhand", "arcadia", "nexus", "solstice", "ge-proton")
RUN_ORDER = ("arcadia", "nexus", "solstice", "ge-proton", "deckhand")


name_of = versions.name

def by_itself(part: str) -> bool:
    """Can the Updates page update this one without asking you for anything?"""
    t = versions.tracked(part)
    return part in SELF_UPDATES or bool(t is not None and t.app)


def run_order(parts) -> list[str]:
    """`parts` in the order to update them."""
    first = [p for p in RUN_ORDER if p in parts and p != "deckhand"]
    apps = [p for p in versions.catalog() if p in parts and p not in RUN_ORDER and by_itself(p)]
    return first + apps + (["deckhand"] if "deckhand" in parts else [])


def label(part: str, version: str) -> str:
    """One of them as the page and messages name it: "Deckhand 9.0.0", "GE-Proton10-30"."""
    name = name_of(part)
    if version.startswith(name):  # ("GE-Proton10-30", not "GE-Proton GE-Proton10-30")
        return version
    return f"{name} {version}" if version else name


def joined(names: list[str]) -> str:
    """"A", "A and B", or "A, B and C"."""
    if len(names) < 2:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


def standing(infos: list[versions.Info], checked: bool) -> tuple[str, list[str], str]:
    """How everything on the Deck stands: (a title, what is behind it, a tone: "new", "ok", "alert" or "busy").
    `checked`: whether there ever was a check."""
    def few(names: list[str], among: int) -> str:
        return joined(names) if len(names) < 4 else f"{len(names)} of {among} apps"

    ready = [i for i in infos if i.state == versions.UPDATE]
    if ready:
        return f"{len(ready)} update{'s' * (len(ready) != 1)} ready", [f"{i.name} {i.line}" for i in ready], "new"
    if not checked:
        return "Versions and updates", ["What is on this Deck, and the newest of each"], "busy"
    # (A Deckhand that can't update itself, as when it runs from its source, is never looked up.)
    asked = [i for i in infos if i.state != versions.ITSELF and (i.id != "deckhand" or updater.self_path() is not None)]
    missed = [i.name for i in asked if i.failed]
    if missed and len(missed) == len(asked):
        return "Couldn't check for updates", ["Is the Deck online? Open this to try again."], "alert"
    if missed:
        return "No updates found", [f"Couldn't check {few(missed, len(asked))}"], "alert"
    new = [i.name for i in asked if i.state == versions.UNKNOWN]
    if new:
        return "No updates found", [f"Not checked yet: {few(new, len(asked))}"], "busy"
    itself = sum(i.state == versions.ITSELF for i in infos)
    said = [f"{len(asked)} app{'s' * (len(asked) != 1)} checked"] + [f"{itself} update{'s' * (itself == 1)} "
                                                                      f"{'itself' if itself == 1 else 'themselves'}"] * bool(itself)
    return "Everything is up to date", said, "ok"


@dataclass(frozen=True)
class Found:
    id: str  # "deckhand", or an add-on's id
    name: str
    latest: str  # the version that is out
    current: str = ""  # the one on the Deck, when it's known

    @property
    def key(self) -> str:
        return f"{self.id}:{self.latest}"

    @property
    def text(self) -> str:
        if self.latest.startswith(self.name):  # ("GE-Proton10-30", not "GE-Proton GE-Proton10-30")
            return self.latest
        return f"{self.name} {self.latest}" if self.latest else self.name

    @property
    def section(self) -> str:
        """Which section of Deckhand lists it: "stores" (Games), "addons" (Tools), "stream", or "" for Deckhand."""
        t = versions.tracked(self.id)
        return t.section if t is not None else ""

    @property
    def where(self) -> str:
        """Where to find it in Deckhand: "Games → Arcadia", "Tools → Decky Loader"."""
        t = versions.tracked(self.id)
        return t.where if t is not None else "Deckhand"


# ── Checking ─────────────────────────────────────────────────────────────────


def _hash(path: Path, algorithm: str, paths: core.Paths | None) -> str:
    """A file's checksum, remembered while the file is the same one, unchanged (an AppImage is large; it rarely
    changes, and an update replaces the file)."""
    st = path.stat()
    stamp = f"{path}|{st.st_ino}|{st.st_size}|{st.st_mtime_ns}|{algorithm}"
    cache = (paths.state().get("file_hashes") or {}) if paths else {}
    if cache.get(stamp):
        return str(cache[stamp])
    h = hashlib.new(algorithm)
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    digest = h.hexdigest()
    if paths:
        kept = {k: v for k, v in cache.items() if not k.startswith(f"{path}|")}
        paths.remember(file_hashes={**kept, stamp: digest})
    return digest


@dataclass
class Report:
    """What a check learned besides the updates it found."""
    newest: dict[str, str] = field(default_factory=dict)  # id → the newest version there is
    failed: dict[str, str] = field(default_factory=dict)  # id → why it couldn't be looked up


def _by_version(app_id: str, have: str, latest: str, report: Report | None) -> Found | None:
    if latest and report is not None:
        report.newest[app_id] = latest
    return Found(app_id, name_of(app_id), latest, have) if latest and updater.is_newer(latest, have) else None


def _latest(page: str) -> str:
    """The newest version by a project's releases page, "" when it couldn't be told that way."""
    try:
        return core.strip_v(updater.latest_tag(page))
    except (updater.UpdateError, OSError):
        return ""


def _by_file(app_id: str, app: Path, have: str, release: tuple[str, str, str], algorithm: str,
             paths: core.Paths | None, report: Report | None) -> Found | None:
    """An AppImage against its latest release: by version when it says one, else by checksum (a file that differs
    from the latest one is out of date; one that doesn't is that version)."""
    version, _url, sha = release
    if have:
        return _by_version(app_id, have, version, report)
    if report is not None:
        report.newest[app_id] = version
    if not sha:
        return None
    if _hash(app, algorithm, paths) != sha.lower():
        return Found(app_id, name_of(app_id), version)
    if paths is not None:
        versions.remember_appimage(paths, app, version)
    return None


def check_deckhand(sources=None, report: Report | None = None) -> Found | None:
    if updater.self_path() is None and sources is None:  # (run from source: it doesn't update itself)
        return None
    errors: list[Exception] = []
    u = updater.check(__version__, sources, errors)
    if errors and u is None and len(errors) == len(updater.default_sources() if sources is None else sources):
        raise errors[0]
    if report is not None and (u is not None or sources is None):
        report.newest["deckhand"] = u.version if u is not None else __version__
    return Found("deckhand", "Deckhand", u.version, __version__) if u else None


def check_arcadia(home: Path | None = None, fetch=None, paths: core.Paths | None = None,
                  report: Report | None = None) -> Found | None:
    app = addons.arcadia_app(home)
    if app is None:
        return None
    have = versions.arcadia(home, paths) or ""
    if have and fetch is None and (latest := _latest(ARCADIA_PAGE)):
        return _by_version("arcadia", have, latest, report)
    return _by_file("arcadia", app, have, addons.arcadia_release(fetch), "sha256", paths, report)


def check_nexus(home: Path | None = None, fetch=None, paths: core.Paths | None = None,
                report: Report | None = None) -> Found | None:
    app = addons.nexus_app(home)
    if app is None:
        return None
    have = versions.nexus(home, paths) or ""
    if have and fetch is None and (latest := _latest(NEXUS_PAGE)) and not updater.is_newer(latest, have):
        return _by_version("nexus", have, latest, report)
    # (A newer release may have no AppImage for this Deck: the project publishes other kinds too. Only the API says.)
    return _by_file("nexus", app, have, addons.nexus_release(fetch), "sha512", paths, report)


def check_solstice(home: Path | None = None, fetch=None, paths: core.Paths | None = None,
                   report: Report | None = None) -> Found | None:
    app = addons.solstice_app(home)
    if app is None:
        return None
    have = versions.solstice(home, paths) or ""
    return _by_file("solstice", app, have, addons.solstice_release(fetch), "sha512", paths, report)


def check_decky(home: Path | None = None, fetch=None, report: Report | None = None) -> Found | None:
    have = versions.decky(home)
    if have is None:
        return None
    latest = _latest(DECKY_PAGE) if fetch is None else ""
    if not latest:
        data = json.loads((fetch or (lambda url: updater.fetch(url, timeout=30)))(DECKY_RELEASE_API))
        latest = core.strip_v(str(data.get("tag_name", "")))
    if not have:  # (it's there, but doesn't say its version: nothing to compare)
        return None
    return _by_version("decky", have, latest, report)


def check_ge_proton(roots=None, fetch=None, report: Report | None = None) -> Found | None:
    have = proton.installed(roots)
    if not have:
        return None
    latest = _latest(GE_PROTON_PAGE) if fetch is None else ""
    latest = proton.base_name(latest or proton.latest(fetch).version)
    if latest and report is not None:
        report.newest["ge-proton"] = latest
    if latest and not proton.has(latest, have) and updater.is_newer(latest, proton.base_name(have[0])):
        return Found("ge-proton", "GE-Proton", latest, have[0])
    return None


A_DAY = 24 * 3600.0


def check_flathub(paths: core.Paths, report: Report, fetch=None, now: float | None = None) -> list[Found]:
    """The Flathub apps Deckhand installs: the ones on the Deck with an update (as Flatpak itself says, the way
    Discover asks), and the newest version of the others (once a day: only to show it before you install one)."""
    ours = {t.id: t for t in versions.catalog().values() if t.app}
    here = streaming.installed_versions()
    if not here and streaming._flatpak() is None:
        return []
    mine = {i: here[t.app] for i, t in ours.items() if t.app in here}
    waiting = streaming.updates_waiting() if mine else {}
    if waiting is None:
        report.failed.update({i: "Flathub couldn't be reached" for i in mine})
        waiting = {}
    else:  # (up to date, says Flatpak: what is here is the newest there is for this Deck)
        report.newest.update({i: v for i, v in mine.items() if v and ours[i].app not in waiting})
    state, at = paths.state(), time.time() if now is None else now
    ask = [i for i in mine if ours[i].app in waiting]
    ask += [i for i in ours if i not in here and i not in mine and at - versions.newest_known(state, i)[1] > A_DAY]

    def look(i: str) -> str:
        try:
            return streaming.newest_on_flathub(ours[i].app, fetch)
        except Exception:  # noqa: BLE001 — offline, or an answer that makes no sense: the version just isn't shown
            return ""

    with ThreadPoolExecutor(max_workers=6) as pool:
        said = {i: v for i, v in zip(ask, pool.map(look, ask)) if v}
    report.newest.update(said)
    return [Found(i, ours[i].name, said.get(i) or waiting[ours[i].app], mine[i]) for i in mine
            if ours[i].app in waiting]


def check(paths: core.Paths | None = None, home: Path | None = None, fetch=None, roots=None,
          deckhand_sources=None, errors: list[Exception] | None = None, report: Report | None = None,
          flathub: bool = False) -> list[Found]:
    """Everything with an update, Deckhand first. Something that can't be checked (offline, rate-limited) is
    skipped, and its error collected in `errors`; `report` gets the newest versions and what couldn't be looked up.
    `flathub`: the Flathub apps too."""
    report = Report() if report is None else report
    checks: dict[str, Callable[[], Found | None]] = {
        "deckhand": lambda: check_deckhand(deckhand_sources, report),
        "arcadia": lambda: check_arcadia(home, fetch, paths, report),
        "nexus": lambda: check_nexus(home, fetch, paths, report),
        "solstice": lambda: check_solstice(home, fetch, paths, report),
        "decky": lambda: check_decky(home, fetch, report),
        "ge-proton": lambda: check_ge_proton(roots, fetch, report),
    }
    found = []
    for app_id, c in checks.items():
        try:
            f = c()
        except Exception as e:  # noqa: BLE001 — one source failing doesn't stop the others
            report.failed[app_id] = str(e) or type(e).__name__
            if errors is not None:
                errors.append(e)
            continue
        if f:
            found.append(f)
    if flathub and paths is not None:
        found += check_flathub(paths, report, fetch)
    return found


# ── Remembering and telling ──────────────────────────────────────────────────


def remember(paths: core.Paths, found: list[Found], report: Report | None = None) -> None:
    """Keep what a check found. When nothing at all could be reached, the time of the last check stays as it was."""
    if report is not None:
        versions.remember_newest(paths, report.newest, report.failed)
    reached = report is None or bool(report.newest) or not report.failed
    paths.remember(updates_available=[asdict(f) for f in found],
                   **({"updates_checked_at": time.time()} if reached else {}))


def available(paths: core.Paths) -> list[Found]:
    """What the last check found (shown when Deckhand opens, before it checks again)."""
    out = []
    for item in paths.state().get("updates_available") or []:
        try:
            out.append(Found(**item))
        except TypeError:
            continue
    return out


def forget(paths: core.Paths, app_id: str) -> None:
    """After an update: it's no longer waiting."""
    paths.remember(updates_available=[asdict(f) for f in available(paths) if f.id != app_id])


def quiet(f: Found) -> bool:
    """Shown in Deckhand, but not worth a notification: Flathub apps get small updates all the time."""
    t = versions.tracked(f.id)
    return bool(t is not None and t.app)


def message(found: list[Found]) -> tuple[str, str]:
    """(title, body) of the notification."""
    if len(found) == 1:
        f = found[0]
        return f"{f.text} is out", f"Open Deckhand to update {f.name}." if f.id == "deckhand" else \
            f"Open Deckhand and choose {f.where} to update it."
    names = ", ".join(f.text for f in found[:-1]) + f" and {found[-1].text}"
    return f"{len(found)} updates for your Deck", f"{names}. Open Deckhand to update them."


def send(title: str, body: str, icon: str = "") -> bool:
    """A desktop notification: KDE shows it in Desktop Mode, Steam (through steam_notif_daemon) in Game Mode."""
    icon = icon or "deckhand"
    tool = shutil.which("notify-send")
    if tool:
        cmd = [tool, "--app-name=Deckhand", f"--icon={icon}", title, body]
    elif shutil.which("gdbus"):
        cmd = ["gdbus", "call", "--session", "--dest", "org.freedesktop.Notifications",
               "--object-path", "/org/freedesktop/Notifications", "--method", "org.freedesktop.Notifications.Notify",
               "Deckhand", "0", icon, title, body, "[]", "{}", "-1"]
    else:
        return False
    try:
        return subprocess.run(cmd, capture_output=True, timeout=15).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def notify(paths: core.Paths, found: list[Found], sender: Callable[[str, str], bool] | None = None) -> list[Found]:
    """Tell you about the updates you haven't been told about (each version once). Returns those it told you about."""
    told = set(paths.state().get("updates_notified") or [])
    new = [f for f in found if f.key not in told and not quiet(f)]
    if not new:
        return []
    title, body = message(new)
    if not (sender or send)(title, body):
        return []  # (no notification service just now: try again next time)
    paths.remember(updates_notified=sorted(told | {f.key for f in new})[-50:])
    return new


def enabled(paths: core.Paths) -> bool:
    return paths.state().get("update_notifications", True) is not False


def run_check(paths: core.Paths | None = None, out=print, sender=None, **kw) -> int:
    """`deckhand --check-updates`: check, remember, and notify (if notifications are on)."""
    paths = paths or core.Paths.default()
    # (shortcuts left in Steam by uninstalls while it was open go now, if it's closed: see core.PENDING_REMOVALS)
    for name in core.remove_pending_shortcuts(paths, roots=kw.get("roots")):
        out(f"Removed the Steam shortcut of {name} (uninstalled earlier)")
    errors: list[Exception] = []
    report = Report()
    found = check(paths, errors=errors, report=report, flathub=True, **kw)
    remember(paths, found, report)
    for f in found:
        out(f"Update: {f.text}" + (f" (you have {f.current})" if f.current else ""))
    if not found:
        out("Everything is up to date." if not errors else f"Up to date as far as could be checked ({len(errors)} "
            "couldn't be reached).")
    if enabled(paths):
        notify(paths, found, sender)
    return 0


# ── The background check ─────────────────────────────────────────────────────


def unit_dir(home: Path | None = None) -> Path:
    return (home or Path.home()) / ".config/systemd/user"


# After Deckhand was uninstalled while Steam was open, the same timer finishes the job instead: it removes Deckhand's
# own Steam shortcut once Steam is closed, then itself (see selfremove).
FINISH_UNINSTALL = "--finish-uninstall"


def unit_files(exe: Path, command: str = "--check-updates") -> dict[str, str]:
    q = str(exe).replace("\\", "\\\\").replace('"', '\\"')
    finishing = command == FINISH_UNINSTALL
    what, every = (("finish uninstalling Deckhand once Steam is closed", "15min") if finishing else
                   ("check for updates to Deckhand and its add-ons", f"{EVERY_HOURS}h"))
    return {
        f"{TIMER}.service": (
            f"[Unit]\nDescription=Deckhand: {what}\n"
            "After=network-online.target\n\n"
            f'[Service]\nType=oneshot\nExecStart="{q}" {command}\nNice=10\n'
            "Environment=QT_QPA_PLATFORM=offscreen\n"),
        f"{TIMER}.timer": (
            f"[Unit]\nDescription=Deckhand: {what}, now and then\n\n"
            f"[Timer]\nOnStartupSec=5min\nOnUnitActiveSec={every}\nRandomizedDelaySec=10min\n\n"
            "[Install]\nWantedBy=timers.target\n"),
    }


def _systemctl(*args: str) -> bool:
    try:
        return subprocess.run(["systemctl", "--user", *args], capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def install_timer(exe: Path, home: Path | None = None, systemctl=_systemctl, command: str = "--check-updates") -> bool:
    """Write and start the timer (again, when Deckhand has moved or the units changed). True if it's running."""
    folder = unit_dir(home)
    wanted = unit_files(exe, command)
    changed = False
    try:
        folder.mkdir(parents=True, exist_ok=True)
        for name, text in wanted.items():
            p = folder / name
            if not p.exists() or p.read_text(encoding="utf-8") != text:
                p.write_text(text, encoding="utf-8")
                changed = True
    except OSError:
        return False
    if changed:
        systemctl("daemon-reload")
    return systemctl("enable", "--now", f"{TIMER}.timer")


def remove_timer(home: Path | None = None, systemctl=_systemctl) -> None:
    systemctl("disable", "--now", f"{TIMER}.timer")
    for name in unit_files(Path("x")):
        try:
            (unit_dir(home) / name).unlink()
        except OSError:
            pass
    systemctl("daemon-reload")


def keep_timer(paths: core.Paths, exe: Path | None, home: Path | None = None, systemctl=_systemctl) -> bool:
    """On every start of the installed Deckhand: the timer runs when notifications are on, and is gone when off."""
    if os.environ.get("DECKHAND_NO_UPDATE_TIMER"):
        return False
    if not enabled(paths):
        if (unit_dir(home) / f"{TIMER}.timer").exists():
            remove_timer(home, systemctl)
        return False
    if exe is None:
        return False
    return install_timer(exe, home, systemctl)
