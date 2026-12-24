"""Game streaming services as Steam shortcuts.

Cloud services (Xbox Cloud Gaming, GeForce NOW, …) run full screen in a browser in Game Mode or in a closable
app window in Desktop Mode; home streaming (Moonlight, chiaki-ng) uses its own app. Either way the app comes
from Flathub, installed the way Discover does it (so Discover keeps it updated), and the service ends up in Steam like an
App with kind "stream", a launcher script, artwork, and Steam's own add-a-game hand-off.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import signal
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

from . import betterxcloud, core

FLATHUB = "https://dl.flathub.org/repo/flathub.flatpakrepo"
CHROME, EDGE, CHROMIUM = "com.google.Chrome", "com.microsoft.Edge", "org.chromium.Chromium"
BROWSERS = (CHROME, EDGE, CHROMIUM)  # any one of them will do; Chrome is installed if none is
APP_NAMES = {CHROME: "Google Chrome", EDGE: "Microsoft Edge", CHROMIUM: "Chromium"}
# About how much each browser downloads from Flathub (from its listing), so people know before it starts.
BROWSER_DOWNLOAD = {CHROME: 157_000_000, EDGE: 211_000_000, CHROMIUM: 181_000_000}
# A cloud service set up by Deckhand keeps its own sign-in: the browser is started with its own profile folder, so the
# service never mixes with the browser you use for everything else, and a browser that is already open can't swallow
# the full-screen window (a second launch of an open browser just opens a tab in the first one).
OWN_PROFILE = "own-profile"

# Better xCloud (github.com/redphx/better-xcloud): an optional userscript for Xbox Cloud Gaming
# (better picture, stream stats, remote play, mouse & keyboard…). It needs nothing from a
# userscript manager (@grant none), so Deckhand wraps it in a tiny browser extension and
# loads it with --load-extension. Google Chrome no longer accepts that switch; Chromium does.
BETTER_XCLOUD = "better-xcloud"
BETTER_XCLOUD_URL = betterxcloud.URL


@dataclass(frozen=True)
class Service:
    id: str
    name: str
    blurb: str
    url: str = ""  # cloud services: the page to open full screen
    app: str = ""  # home streaming: the Flathub app that does it
    args: tuple[str, ...] = ()
    native: str = ""  # a Flatpak app that does it natively, used instead of the browser if installed
    local: tuple[str, ...] = ()  # names of a non-Flatpak copy: commands on PATH, or AppImage file names
    spot: str = ""  # regex that finds this service in a Steam shortcut someone else made
    color: str = "#555a66"  # badge colour

    @property
    def is_web(self) -> bool:
        return bool(self.url)


SERVICES = (
    Service("xbox-cloud", "Xbox Cloud Gaming", "Game Pass Ultimate games, streamed", url="https://www.xbox.com/play",
            spot=r"xbox\.com/(?:[a-z]{2}-[a-z]{2}/)?play|xbox cloud|xcloud", color="#107c10"),
    Service("geforce-now", "GeForce NOW", "Your Steam, Epic and other PC games, streamed",
            url="https://play.geforcenow.com", native="com.nvidia.geforcenow", spot=r"geforce ?now|geforcenow",
            color="#5f9400"),
    Service("amazon-luna", "Amazon Luna", "Luna+ and Prime Gaming, streamed", url="https://luna.amazon.com",
            spot=r"luna\.amazon|amazon luna", color="#6b3fd6"),
    Service("boosteroid", "Boosteroid", "Your PC games, streamed", url="https://cloud.boosteroid.com",
            spot=r"boosteroid", color="#e0561b"),
    Service("moonlight", "Moonlight", "Stream from your own gaming PC", app="com.moonlight_stream.Moonlight",
            local=("moonlight-qt", "moonlight", "Moonlight*.AppImage"), spot=r"moonlight", color="#3f63d8"),
    Service("chiaki-ng", "chiaki-ng", "Remote Play from your PlayStation", app="io.github.streetpea.Chiaki4deck",
            local=("chiaki-ng", "chiaki", "chiaki*.AppImage"), spot=r"chiaki", color="#1d4fa3"),
    Service("greenlight", "Greenlight", "Stream from your own Xbox, or Xbox Cloud, in an open-source app",
            app="io.github.unknownskl.greenlight", local=("greenlight", "Greenlight*.AppImage"), spot=r"greenlight",
            color="#107c10"),
)

# Full screen on the Deck's 1280×800 screen, the way Valve's and Microsoft's own Deck guides do it:
# Chrome's window size is in device-independent pixels, so 1024×640 at 1.25 scale fills the screen
# and is sized for 7". Kiosk mode has no address bar; leave with Steam's own "Exit game".
BROWSER_ARGS = ("--kiosk", "--window-size=1024,640", "--force-device-scale-factor=1.25",
                "--device-scale-factor=1.25", "--no-first-run", "--no-default-browser-check")
# Desktop Mode has no "Exit game": open the page as a Chrome app window instead — no address bar, but a normal
# maximized window with a title bar and close button.
DESKTOP_BROWSER_ARGS = ("--start-maximized", "--force-device-scale-factor=1.25", "--device-scale-factor=1.25",
                        "--no-first-run", "--no-default-browser-check")
# core.in_game_mode(), for bash.
GAME_MODE_TEST = '[ "$SteamGamepadUI" = 1 ] || [ "${XDG_CURRENT_DESKTOP,,}" = gamescope ] || [ -n "$GAMESCOPE_WAYLAND_DISPLAY" ]'


def service(service_id: str) -> Service | None:
    return next((s for s in SERVICES if s.id == service_id), None)


def profile_dir(browser_id: str, svc: Service, home: Path | None = None) -> Path:
    """The service's own profile folder, inside the browser's own data folder (which its sandbox can always use)."""
    return (home or Path.home()) / ".var/app" / browser_id / "data/deckhand" / svc.id


def download_note(app_id: str) -> str:
    """'about 160 MB' for a browser Deckhand would install, '' for anything it has no figure for."""
    size = BROWSER_DOWNLOAD.get(app_id)
    return f"about {round(size / 1e6, -1):.0f} MB" if size else ""


# ── Flatpak ──────────────────────────────────────────────────────────────────


def _flatpak() -> str | None:
    import shutil

    return shutil.which("flatpak")


def installed_apps() -> set[str]:
    """Flatpak app ids installed for this user or system-wide."""
    exe = _flatpak()
    if not exe:
        return set()
    try:
        out = subprocess.run([exe, "list", "--app", "--columns=application"], capture_output=True, text=True,
                             timeout=30, env=core.clean_env()).stdout
    except (OSError, subprocess.TimeoutExpired):
        return set()
    return {line.strip() for line in out.splitlines() if line.strip()}


def _columns(args: list[str], timeout: float) -> dict[str, str] | None:
    """What `flatpak <args> --columns=application,version` lists: app id → version ("" when it says none). None when
    flatpak isn't here or couldn't answer."""
    exe = _flatpak()
    if not exe:
        return None
    try:
        r = subprocess.run([exe, *args, "--columns=application,version"], capture_output=True, text=True,
                           timeout=timeout, env=core.clean_env())
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0:
        return None
    out = {}
    for line in r.stdout.splitlines():
        app, _, version = line.strip().partition("\t")
        if re.fullmatch(r"[\w-]+(\.[\w-]+)+", app):
            out[app] = core.strip_v(version.partition("\t")[0].strip())
    return out


def installed_versions() -> dict[str, str]:
    """Every Flatpak app on the Deck (for this user or system-wide) and its version."""
    return _columns(["list", "--app"], 30) or {}


def updates_waiting() -> dict[str, str] | None:
    """The Flatpak apps that have an update, and its version ("" when it isn't said), as Discover would list them. None
    when that couldn't be asked (offline)."""
    return _columns(["remote-ls", "--app", "--updates"], 90)


FLATHUB_APP = "https://flathub.org/api/v2/appstream/"


def newest_on_flathub(app_id: str, fetch: Callable[[str], bytes] | None = None) -> str:
    """The version of an app's newest release on Flathub, "" when it doesn't say."""
    from . import updater

    data = json.loads((fetch or (lambda url: updater.fetch(url, timeout=15, limit=8 << 20)))(FLATHUB_APP + app_id))
    releases = data.get("releases") if isinstance(data, dict) else None
    for r in releases if isinstance(releases, list) else []:
        if isinstance(r, dict) and r.get("version") and r.get("type", "stable") == "stable":
            return core.strip_v(str(r["version"]).strip())
    return ""


APPIMAGE_DIRS = ("Applications", "AppImages", ".local/bin", "Desktop", "Downloads")


def local_copy(svc: Service, home: Path | None = None) -> str | None:
    """A copy of the service's app installed without Flatpak (a command, or an AppImage)."""
    import shutil

    home = home or Path.home()
    for name in svc.local:
        if "*" in name:
            for d in APPIMAGE_DIRS:
                try:
                    hits = sorted((p for p in (home / d).glob(name) if p.is_file() and os.access(p, os.X_OK)),
                                  key=lambda p: p.name.lower(), reverse=True)
                except OSError:
                    hits = []
                if hits:
                    return str(hits[0])
        elif (found := shutil.which(name)) is not None:
            return found
    return None


def detect(installed: set[str], services: Iterable[Service] = SERVICES) -> set[str]:
    """Everything the services could run in that's already here: Flatpak ids, plus "local:<service id>"."""
    return set(installed) | {f"local:{s.id}" for s in services if s.local and local_copy(s)}


def spots(svc: Service, entries: list[tuple[Path, dict]], launchers: Path) -> list[dict]:
    """Steam shortcuts for this service that were made outside this app (by hand, a guide, another tool)."""
    if not svc.spot:
        return []
    out = []
    for _cfg, e in entries:
        exe = str(e.get("Exe", ""))
        if str(launchers) in exe:
            continue  # one of ours
        text = " ".join(str(e.get(k, "")) for k in ("AppName", "appname", "Exe", "LaunchOptions")).lower()
        if re.search(svc.spot, text) and e not in out:
            out.append(e)
    return out


def browser(installed: set[str], better_xcloud: bool = False) -> str | None:
    if better_xcloud:
        return CHROMIUM if CHROMIUM in installed else None
    return next((b for b in BROWSERS if b in installed), None)


def needs(svc: Service, installed: set[str], better_xcloud: bool = False, prefer: str = "") -> str | None:
    """The Flathub app that must be installed first, or None."""
    if uses(svc, installed, better_xcloud, prefer) in installed:
        return None
    return uses(svc, installed, better_xcloud, prefer)


def uses(svc: Service, installed: set[str], better_xcloud: bool = False, prefer: str = "") -> str:
    """What the service runs in: a Flatpak id, or "local:<service id>" for a copy installed another way.
    `prefer`: the browser to install if none is here yet (Google Chrome if not said)."""
    if svc.native and svc.native in installed and not better_xcloud:
        return svc.native
    if svc.is_web:
        return browser(installed, better_xcloud) or (
            CHROMIUM if better_xcloud else prefer if prefer in BROWSERS else CHROME)
    if svc.app not in installed and f"local:{svc.id}" in installed:
        return f"local:{svc.id}"
    return svc.app


def app_name(app_id: str) -> str:
    if app_id.startswith("local:"):
        svc = service(app_id[6:])
        return f"{svc.name if svc else app_id[6:]} (not from Flathub)"
    if app_id == "com.nvidia.geforcenow":
        return "GeForce NOW app"
    from . import versions  # (versions imports this module)

    return APP_NAMES.get(app_id) or catalog().get(app_id) or versions.name(versions.by_flatpak(app_id)) or app_id


def catalog() -> dict[str, str]:
    """Every Flathub app Deckhand installs for a streaming service or a store: id → name. (Add-ons from Flathub are
    installed and uninstalled in the Games and Tools sections.)"""
    from . import stores  # (stores imports this module)

    out = dict(APP_NAMES)
    out["com.nvidia.geforcenow"] = "GeForce NOW app"
    out.update({s.app: s.name for s in SERVICES if s.app})
    out.update({s.app: s.name for s in stores.STORES if s.app})
    return out


def runs(app: core.App, installed: set[str]) -> str | None:
    """The Flathub app a stream or store entry runs in right now, read from its launcher (a cloud service's launcher
    settles on a browser when it starts: the one chosen at set-up, else the first other one that's installed)."""
    try:
        text = Path(app.launcher).read_text(encoding="utf-8")
    except (OSError, ValueError):
        return None
    chosen = re.search(r"^B=(\S+)$", text, re.M)
    if chosen:
        others = re.search(r"^\s*for c in ([^;]+);", text, re.M)
        order = [chosen.group(1).strip("'\""), *(others.group(1).split() if others else [])]
        return next((b for b in order if b in installed), None)
    direct = re.search(r"exec flatpak run '?([A-Za-z0-9_.-]+)'?", text)
    return direct.group(1) if direct and direct.group(1) in installed else None


def used_by(app_id: str, apps: Iterable[core.App], installed: set[str]) -> list[core.App]:
    """The stream and store entries that run in this Flatpak app."""
    return [a for a in apps if a.kind in ("stream", "store") and runs(a, installed) == app_id]


def remove_word(app: core.App) -> str:
    """What taking this entry away is called: a cloud service is only a page in a browser, the rest are apps."""
    in_browser = app.kind == "stream" and runs(app, set(BROWSERS)) is not None
    return "Remove" if in_browser else "Uninstall"


def remember_ours(paths: core.Paths, apps: Iterable[core.App], installed: set[str], also: Iterable[str] = ()) -> set[str]:
    """The Flathub apps Deckhand put on this Deck (or that its entries run in): kept in its state, so each can be
    uninstalled from Deckhand later, once nothing uses it. Returns them all."""
    known = set(paths.state().get("flathub_apps") or [])
    now = known | set(also) | {r for a in apps if a.kind in ("stream", "store") for r in [runs(a, installed)] if r}
    now &= set(catalog())
    if now != known:
        paths.remember(flathub_apps=sorted(now))
    return now


def unlisted(paths: core.Paths, apps: Iterable[core.App], installed: set[str]) -> list[str]:
    """The Flathub apps on the Deck that Deckhand can set up but has no entry for, to list them as installed too: a tool
    without a Steam shortcut, or an app whose shortcut was removed. A browser counts only if Deckhand put it here (or
    used it): another one is your own."""
    from . import addons  # (addons imports this module)

    apps = list(apps)
    ours = remember_ours(paths, apps, installed)
    entries = {a.id for a in apps}
    tools = {a.app for a in addons.ADDONS if a.app and f"addon-{a.id}" not in entries}
    known = {i for i in catalog() if i not in APP_NAMES or i in ours}
    return sorted((i for i in (known | tools) & installed if not used_by(i, apps, installed)), key=app_name)


def forget_ours(paths: core.Paths, app_id: str) -> None:
    paths.remember(flathub_apps=sorted(set(paths.state().get("flathub_apps") or []) - {app_id}))


def better_xcloud_dir() -> Path:
    """Inside Chromium's own data folder, which its sandbox can always read."""
    return Path.home() / ".var/app" / CHROMIUM / "data/deckhand-better-xcloud"


def install_better_xcloud(dest: Path | None = None, fetch: Callable[[str], bytes] | None = None) -> str:
    """Download Better xCloud and wrap it as an unpacked extension (see betterxcloud.py). Returns its version."""
    result = betterxcloud.update(dest or better_xcloud_dir(), fetch=fetch, force=True)
    if not result.ok:
        raise core.InstallError(result.message)
    return result.version


def update_better_xcloud(force: bool = False, fetch: Callable[[str], bytes] | None = None) -> betterxcloud.Result:
    """Look for a newer Better xCloud (at most every six hours unless `force`) and install it."""
    return betterxcloud.update(better_xcloud_dir(), fetch=fetch, force=force)


def better_xcloud_updater(d: Path) -> list[str]:
    """Bash for a launcher: get the newest Better xCloud *before* the browser starts, so this launch already has it.
    Deckhand does the work (at most every six hours, never more than 15 seconds); a copy of Deckhand that can't be
    found falls back to a plain background download, used from the next launch."""
    from . import start

    q = shlex.quote
    deckhand = start.self_exe() or Path.home() / ".local/bin/deckhand"
    new = q(str(d / ".new.js"))
    return [f"D={q(str(d))}", f"DH={q(str(deckhand))}",
            'if [ -x "$DH" ]; then',
            '  if [ ! -e "$D/.checked" ] || [ -n "$(find "$D/.checked" -mmin +360 2>/dev/null)" ]; then',
            '    timeout 15 "$DH" --update-better-xcloud || true', "  fi", "else",
            f"  ( curl -fsL --max-time 60 {q(BETTER_XCLOUD_URL)} -o {new} "
            f"&& grep -q '==UserScript==' {new} "
            f"&& mv {new} {q(str(d / 'better-xcloud.user.js'))} ) >/dev/null 2>&1 &", "fi"]


class FlatpakProgress:
    """Overall percent from flatpak's output: "Installing 2/3… ███ 45%" means 1 of 3 done plus 45% of
    the second. flatpak redraws its progress line with \\r, so each redraw is fed separately."""

    def __init__(self) -> None:
        self.step, self.steps = 1, 1

    def feed(self, text: str) -> int | None:
        m = re.search(r"(\d+)/(\d+)", text)
        if m and 0 < int(m.group(1)) <= int(m.group(2)):
            self.step, self.steps = int(m.group(1)), int(m.group(2))
        pct = re.findall(r"(\d{1,3})\s*%", text)
        if not pct:
            return None
        part = min(100, int(pct[-1]))
        return min(100, int(((self.step - 1) + part / 100) * 100 / self.steps))


def _run_flatpak(cmd: list[str], progress: Callable[[int], None],
                 cancelled: Callable[[], bool] = lambda: False) -> tuple[int, list[str]]:
    """Run flatpak, telling how far it is: (its exit code, the last lines it said). Without --noninteractive, which also
    leaves out how far it is; -y answers its questions, and there is no terminal to ask in."""
    proc = subprocess.Popen(cmd, env=core.clean_env(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            stdin=subprocess.DEVNULL, text=True, errors="replace", start_new_session=True)
    over = threading.Event()

    def stop(sig: int) -> None:
        try:
            os.killpg(proc.pid, sig)  # (with the helpers it started)
        except OSError:
            pass  # (it just ended by itself)

    def watch() -> None:
        """Cancel at once, not when flatpak says something next (which may take until its download is done). What it
        hasn't finished is dropped: the version in use stays as it was."""
        while not over.wait(0.2):
            if cancelled():
                stop(signal.SIGTERM)
                if not over.wait(10):
                    stop(signal.SIGKILL)
                return

    threading.Thread(target=watch, daemon=True).start()
    tail: list[str] = []
    meter, told = FlatpakProgress(), None
    assert proc.stdout is not None
    try:
        with proc.stdout:
            for raw in proc.stdout:
                for line in raw.split("\r"):
                    line = line.strip()
                    pct = meter.feed(line)
                    if pct is not None:
                        if pct != told:
                            progress(pct)
                        told = pct
                    elif line:
                        tail = (tail + [line])[-8:]
        return proc.wait(), tail
    finally:
        over.set()


def system_flathub() -> bool:
    """Is Flathub set up system-wide (as on SteamOS, where Discover installs from it)?"""
    exe = _flatpak()
    if not exe:
        return False
    try:
        out = subprocess.run([exe, "remotes", "--system", "--columns=name"], capture_output=True, text=True,
                             timeout=30, env=core.clean_env()).stdout
    except (OSError, subprocess.TimeoutExpired):
        return False
    return "flathub" in out.split()


def install_app(app_id: str, log: Callable[[str], None] = lambda s: None,
                progress: Callable[[int], None] = lambda pct: None) -> str:
    """Install a Flathub app the way Discover does: system-wide, from the system's Flathub, so it shows
    up in Discover and Discover keeps it updated. (SteamOS lets the deck user do that without a
    password: Flatpak's own rule for the wheel group.) Where that isn't allowed, it's installed for
    this user instead, which Discover also lists and updates. Returns "system" or "user"."""
    exe = _flatpak()
    if not exe:
        raise core.InstallError("Flatpak isn't available on this system, so Deckhand can't install "
                                f"{app_id}.")
    tail: list[str] = []
    if system_flathub():
        rc, tail = _run_flatpak([exe, "install", "--system", "-y", "flathub", app_id], progress)
        if rc == 0:
            give_access(app_id)
            return "system"
        log("Installing for the whole Deck wasn't allowed; installing for this user instead.")
    subprocess.run([exe, "remote-add", "--user", "--if-not-exists", "flathub", FLATHUB], env=core.clean_env(),
                   capture_output=True, timeout=120)
    rc, user_tail = _run_flatpak([exe, "install", "--user", "-y", "flathub", app_id], progress)
    if rc == 0:
        give_access(app_id)
        return "user"
    raise core.InstallError(f"Couldn't install {app_name(app_id)} from Flathub (is the Deck online?).\n\n"
                            + "\n".join(user_tail or tail))


def update_app(app_id: str, progress: Callable[[int], None] = lambda pct: None,
               cancelled: Callable[[], bool] = lambda: False) -> None:
    """Update a Flatpak app where it's installed (system-wide or for this user), with the runtime it needs."""
    exe = _flatpak()
    if not exe:
        raise core.InstallError("Flatpak isn't available on this system.")
    rc, tail = _run_flatpak([exe, "update", "-y", app_id], progress, cancelled)
    if cancelled():
        raise core.Cancelled()
    if rc != 0:
        raise core.InstallError(f"Couldn't update {app_name(app_id)} from Flathub (is the Deck online?).\n\n"
                                + "\n".join(tail))
    give_access(app_id)


def _copies(exe: str, app_id: str) -> list[tuple[str, str]] | None:
    """Every copy of a Flatpak app on the Deck: (the option that picks where it is, its ref). There can be more than
    one: system-wide and for this user, a beta beside the stable one, or on an SD card (an installation of its own).
    None when flatpak couldn't say."""
    try:
        r = subprocess.run([exe, "list", "--app", "--columns=application,ref,installation"], capture_output=True,
                           text=True, errors="replace", timeout=30, env=core.clean_env())
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0:
        return None
    out = []
    for line in r.stdout.splitlines():
        app, ref, where = (*line.strip().split("\t"), "", "")[:3]
        if app == app_id and ref:
            other = re.fullmatch(r"system \((.+)\)", where)  # (what flatpak calls an installation with a name)
            out.append(("--user" if where == "user" else f"--installation={other.group(1)}" if other else "--system",
                        ref))
    return out


def uninstall_app(app_id: str) -> None:
    """Uninstall a Flatpak app: every copy of it, wherever it is. One that's gone already is fine."""
    exe = _flatpak()
    if not exe:
        raise core.InstallError("Flatpak isn't available on this system.")
    env, errors = core.clean_env(), []
    copies = _copies(exe, app_id)
    for where, ref in copies or ():
        try:
            proc = subprocess.run([exe, "uninstall", where, "-y", "--noninteractive", f"app/{ref}"], env=env,
                                  stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace",
                                  timeout=300)
        except subprocess.TimeoutExpired:
            errors.append("Flatpak didn't finish.")
            continue
        if proc.returncode != 0:
            errors.append((proc.stdout + proc.stderr).strip()[-800:])
    if copies is None or errors and _copies(exe, app_id) != []:  # (what counts is whether it's gone)
        raise core.InstallError(f"Couldn't uninstall {app_name(app_id)}. Remove it in Discover (Desktop Mode) "
                                "instead.\n\n" + "\n".join(errors or ["Flatpak didn't answer."]))
    # What Deckhand gave it (APP_ACCESS) goes too, when that's all there is (access you set yourself stays).
    granted = _granted(exe, app_id)
    if granted and granted <= set(APP_ACCESS.get(app_id, ())):
        subprocess.run([exe, "override", "--user", "--reset", app_id], env=env, capture_output=True, timeout=60)


def open_app(app_id: str) -> None:
    """Start a Flatpak app, independent of Deckhand."""
    subprocess.Popen(["flatpak", "run", app_id], env=core.clean_env(), start_new_session=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)


# What an app installed from Flathub needs, beyond what its own package allows, to work on a Steam Deck. Given right
# after it installs (and to one installed earlier, when Deckhand next looks: see give_access_to_installed).
SD_CARD = "/run/media"  # where SteamOS mounts SD cards and drives
APP_ACCESS = {
    # Games on an SD card: Protontricks fixes them (its own instructions add this by hand), Bottles and itch run and
    # install them there.
    "com.github.Matoking.protontricks": (SD_CARD,),
    "com.usebottles.bottles": (SD_CARD,),
    "io.itch.itch": (SD_CARD,),
    # Browsers for cloud gaming: game controllers (the Gamepad API needs udev's device info).
    CHROME: ("/run/udev:ro",),
    EDGE: ("/run/udev:ro",),
    CHROMIUM: ("/run/udev:ro",),
}


def _granted(exe: str, app_id: str) -> set[str]:
    try:
        out = subprocess.run([exe, "override", "--user", "--show", app_id], capture_output=True, text=True,
                             timeout=30, env=core.clean_env()).stdout
    except (OSError, subprocess.TimeoutExpired):
        return set()
    m = re.search(r"^filesystems=(.*)$", out, re.M)
    return {f for f in (m.group(1).split(";") if m else []) if f}


def give_access(app_id: str) -> bool:
    """Give an app what APP_ACCESS says it needs (once: what it has already is left). True if anything was added."""
    exe = _flatpak()
    wanted = APP_ACCESS.get(app_id, ())
    if not exe or not wanted:
        return False
    missing = [w for w in wanted if w not in _granted(exe, app_id)]
    if not missing:
        return False
    try:
        subprocess.run([exe, "override", "--user", *[f"--filesystem={w}" for w in missing], app_id],
                       env=core.clean_env(), capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return True


def give_access_to_installed(installed: set[str]) -> list[str]:
    """APP_ACCESS for apps installed before Deckhand gave it as they install. Returns the ones given something."""
    return [a for a in APP_ACCESS if a in installed and give_access(a)]


def installed_and_set_up() -> set[str]:
    """installed_apps(), after giving any of them what APP_ACCESS says they still need (run in the background)."""
    apps = installed_apps()
    give_access_to_installed(apps)
    return apps


def allow_controllers(app_id: str) -> None:
    """Let a browser see game controllers (see APP_ACCESS)."""
    give_access(app_id)


# ── Launchers and the Steam side ─────────────────────────────────────────────


def web_args(svc: Service, better_xcloud: bool = False, desktop: bool = False, profile: str = "") -> list[str]:
    """What follows the browser's name on its command line. `profile`: its own profile folder, if it gets one."""
    ext = [f"--load-extension={better_xcloud_dir()}"] if better_xcloud else []
    own = [f"--user-data-dir={profile}"] if profile else []
    if desktop:
        return [*DESKTOP_BROWSER_ARGS, *own, *ext, *svc.args, f"--app={svc.url}"]
    return [*BROWSER_ARGS, *own, *ext, *svc.args, svc.url]


def command(svc: Service, installed: set[str], better_xcloud: bool = False, desktop: bool = False,
            own_profile: bool = False) -> list[str]:
    runner = uses(svc, installed, better_xcloud)
    if runner.startswith("local:"):
        return [local_copy(svc) or svc.local[0], *svc.args]
    if runner == svc.native:
        return ["flatpak", "run", svc.native]
    if svc.is_web:
        b = uses(svc, installed, better_xcloud)
        profile = str(profile_dir(b, svc)) if own_profile else ""
        return ["flatpak", "run", b, *web_args(svc, better_xcloud, desktop, profile)]
    return ["flatpak", "run", svc.app, *svc.args]


def _browser_picker(svc: Service, baked: str, better_xcloud: bool) -> list[str]:
    """Bash that settles on the browser when the launcher runs: the one chosen at set-up, else any other that is
    installed now, else a plain message (instead of Steam showing a game that quietly never starts)."""
    allowed = (CHROMIUM,) if better_xcloud else BROWSERS  # (Better xCloud only loads in Chromium)
    others = " ".join(b for b in allowed if b != baked)
    q = shlex.quote
    msg = (f"{svc.name} needs a web browser and none is installed. Open Deckhand, go to Game streaming and pick "
           f"{svc.name} again to set it up.")
    fallback = (['if ! flatpak info "$B" >/dev/null 2>&1; then', f"  for c in {others}; do",
                 '    if flatpak info "$c" >/dev/null 2>&1; then B="$c"; break; fi', "  done", "fi"] if others else [])
    return [f"B={q(baked)}", *fallback,
            'if ! flatpak info "$B" >/dev/null 2>&1; then',
            f"  MSG={q(msg)}",
            '  echo "$MSG"',
            '  (zenity --error --no-markup --text="$MSG" || kdialog --error "$MSG" || notify-send "Deckhand" "$MSG") '
            ">/dev/null 2>&1",
            "  exit 1", "fi"]


def write_launcher(svc: Service, paths: core.Paths, installed: set[str], better_xcloud: bool = False,
                   kind: str = "stream", own_profile: bool = False) -> Path:
    paths.launchers.mkdir(parents=True, exist_ok=True)
    script = paths.launchers / f"{kind}-{svc.id}.sh"
    log = paths.logs / f"{kind}-{svc.id}-launch.log"
    q = shlex.quote
    lines = ["#!/bin/bash", f"# Deckhand: {svc.name}",
             f"{{ mkdir -p {q(str(log.parent))} && exec >{q(str(log))} 2>&1; }} || true"]
    if better_xcloud:
        lines += better_xcloud_updater(better_xcloud_dir())  # (see there: updated before the browser starts)
    runner = uses(svc, installed, better_xcloud)
    if svc.is_web and runner in BROWSERS:
        def line(desktop: bool) -> str:
            profile = f"$HOME/.var/app/$B/data/deckhand/{svc.id}" if own_profile else ""
            args = web_args(svc, better_xcloud, desktop, "@PROFILE@" if own_profile else "")
            # (the profile folder is the one argument that needs the shell to expand it)
            return " ".join(f'"{a.replace("@PROFILE@", profile)}"' if "@PROFILE@" in a else q(a) for a in args)

        lines += _browser_picker(svc, runner, better_xcloud)
        lines += [f"if {GAME_MODE_TEST}; then", f'  exec flatpak run "$B" {line(False)}', "fi",
                  "# Desktop Mode's only keyboard is Steam's (STEAM + X), which needs Steam running.",
                  "if ! pgrep -x steam >/dev/null 2>&1 && command -v steam >/dev/null 2>&1; then",
                  "  (steam -silent >/dev/null 2>&1 &)", "fi", f'exec flatpak run "$B" {line(True)}']
    elif svc.is_web:
        game_mode = " ".join(q(c) for c in command(svc, installed, better_xcloud))
        desktop = " ".join(q(c) for c in command(svc, installed, better_xcloud, desktop=True))
        lines += [f"if {GAME_MODE_TEST}; then", f"  exec {game_mode}", "fi",
                  "# Desktop Mode's only keyboard is Steam's (STEAM + X), which needs Steam running.",
                  "if ! pgrep -x steam >/dev/null 2>&1 && command -v steam >/dev/null 2>&1; then",
                  "  (steam -silent >/dev/null 2>&1 &)", "fi", f"exec {desktop}"]
    else:
        lines.append(f"exec {' '.join(q(c) for c in command(svc, installed, better_xcloud))}")
    script.write_text("\n".join(lines) + "\n", encoding="utf-8")
    script.chmod(0o755)
    return script


def app_for(svc: Service, paths: core.Paths, kind: str = "stream") -> core.App | None:
    return next((a for a in core.Library(paths).load() if a.kind == kind and a.id == f"{kind}-{svc.id}"), None)


def set_up(svc: Service, paths: core.Paths, status: Callable[[str], None] = lambda s: None,
           roots=None, better_xcloud: bool | None = None, fetch: Callable[[str], bytes] | None = None,
           kind: str = "stream", browser: str | None = None) -> core.App:
    """Install what the service needs, write its launcher and add it to Steam (only once).
    `better_xcloud` (Xbox Cloud Gaming only): turn it on/off; None keeps the current choice.
    `kind` is the App's kind: "stream", or "store" for a game store's Linux app (stores.py).
    `browser`: which browser to install if the Deck has none (a cloud service); ignored if one is already there."""
    existing = app_for(svc, paths, kind)
    if better_xcloud is None:
        better_xcloud = bool(existing and BETTER_XCLOUD in existing.options)
    better_xcloud = better_xcloud and svc.id == "xbox-cloud"
    # A service set up before profiles existed keeps its shared sign-in (changing it would sign people out).
    own_profile = svc.is_web and (existing is None or OWN_PROFILE in existing.options)
    installed = detect(installed_apps(), (svc,))
    need = needs(svc, installed, better_xcloud, browser or "")
    if need:
        report = getattr(status, "progress", lambda pct: None)
        what = svc.name if need == svc.app else app_name(need)
        status(f"Installing {what} from Flathub…")
        report(-1)
        install_app(need, status,
                    lambda pct: (status(f"Installing {what} from Flathub…  {pct}%"), report(pct)))
        remember_ours(paths, (), set(), also=(need,))
        report(-1)
        installed = detect(installed_apps(), (svc,)) | {need}
    if better_xcloud:
        status("Installing Better xCloud…")
        install_better_xcloud(fetch=fetch)
    if svc.is_web and uses(svc, installed, better_xcloud) in BROWSERS:
        allow_controllers(uses(svc, installed, better_xcloud))
    status("Adding to Steam…")
    launcher = write_launcher(svc, paths, installed, better_xcloud, kind, own_profile)
    app = existing or core.App(
        id=f"{kind}-{svc.id}", name=svc.name, exe=str(launcher), prefix="", runtime_name="", runtime_kind="",
        runtime_path="", kind=kind)
    app.options = ([BETTER_XCLOUD] if better_xcloud else []) + ([OWN_PROFILE] if own_profile else [])
    app.launcher = app.exe = str(launcher)
    app.installed_at = time.time()
    core.use_logo(app, paths, svc.id)
    core.write_desktop_entry(app)
    if core.steam_state(app, roots) != "sent":  # (the running Steam has it, unsaved: again would be a duplicate)
        core.add_to_steam(app, roots)
    core.Library(paths).upsert(app)
    return app
