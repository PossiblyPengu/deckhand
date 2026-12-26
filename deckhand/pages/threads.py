"""Background work: installs, downloads, size counts, update checks and updates."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from PyQt6.QtCore import QThread, pyqtSignal

from .. import __version__, addons, core, proton, streaming, updater, versions


class InstallThread(QThread):
    status = pyqtSignal(str)
    log = pyqtSignal(str)
    done = pyqtSignal(object)  # core.PendingInstall
    failed = pyqtSignal(str)
    cancelled = pyqtSignal()

    def __init__(self, installer: Path, paths: core.Paths, allow_no_container: bool = False, name: str = "",
                 quiet: bool = False):
        super().__init__()
        self.job = core.Installer(installer, paths, status=self.status.emit, log=self.log.emit,
                                  allow_no_container=allow_no_container, name=name, quiet=quiet)

    def run(self) -> None:
        try:
            self.done.emit(self.job.run())
        except core.Cancelled:
            self.cancelled.emit()
        except Exception as e:  # noqa: BLE001 — anything here is shown to the user
            self.failed.emit(str(e) or type(e).__name__)


class Worker(QThread):
    """Runs fn(status) off the UI thread: adding to Steam can wait a few seconds for Steam."""

    status = pyqtSignal(str)
    progress = pyqtSignal(int)  # percent, or -1 for "busy, no percentage"
    done = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, fn: Callable[[Callable[[str], None]], object]):
        super().__init__()
        self.fn = fn

    def run(self) -> None:
        def status(text: str) -> None:
            self.status.emit(text)

        status.progress = self.progress.emit  # jobs that can count report percentages here
        try:
            self.done.emit(self.fn(status))
        except Exception as e:  # noqa: BLE001 — shown to the user
            self.failed.emit(str(e) or type(e).__name__)


class SizesThread(QThread):
    size = pyqtSignal(str, object)  # key, bytes (object: sizes can exceed 32-bit int)
    version = pyqtSignal(str, str)  # key, the version its .exe carries

    def __init__(self, items: list[tuple[str, list[Path]]], programs: dict[str, Path] | None = None):
        """`programs`: the .exe of each program whose version isn't known yet."""
        super().__init__()
        self.items, self.programs = items, programs or {}

    def run(self) -> None:
        for key, exe in self.programs.items():  # (first: that takes no time)
            self.version.emit(key, core.exe_version(exe))
        for key, folders in self.items:
            if self.isInterruptionRequested():
                return
            self.size.emit(key, sum(core.dir_size(f) for f in folders))


class UpdateCheckThread(QThread):
    result = pyqtSignal(object, bool)  # updater.Update | None, reached any source

    def run(self) -> None:
        errors: list[Exception] = []
        update = updater.check(__version__, errors=errors)
        self.result.emit(update, len(errors) < len(updater.default_sources()))


@dataclass
class PartResult:
    """How one part of an update run went (UpdateRunThread)."""
    version: str = ""  # the version that went in ("" when it didn't)
    error: str = ""  # why it didn't ("" when it worked, or didn't run)
    app: core.App | None = None  # (an app set up with a launcher and Steam shortcut: for its artwork)
    info: dict = field(default_factory=dict)  # what was fetched, for the download log
    removed: list[str] = field(default_factory=list)  # (GE-Proton: builds for another processor that went)


@dataclass
class UpdateResult:
    """What came of an update run (UpdateRunThread): how each part it ran went, and whether it was cancelled."""
    parts: dict[str, PartResult] = field(default_factory=dict)  # id (see versions.catalog) → how it went
    cancelled: bool = False


class UpdateRunThread(QThread):
    """The updates Deckhand runs itself, one after another: Arcadia, Nexus Launcher, Solstice, GE-Proton, the Flathub
    apps and Deckhand's own (`parts` names them in the order to do them). Each gets its download, checksum check and
    setup; whichever fails, the rest still get theirs."""
    part = pyqtSignal(str)  # this one starts now
    part_done = pyqtSignal(str, object)  # and it's over: its PartResult
    phase = pyqtSignal(str)  # the download starting now ("Downloading Arcadia…", "Downloading Deckhand 5.0.0…")
    status = pyqtSignal(str)  # what it's doing when no bytes are moving ("Adding Arcadia to Steam…")
    progress = pyqtSignal(int, int)
    percent = pyqtSignal(int)  # (Flatpak counts in percent, not bytes)
    done = pyqtSignal(object)  # UpdateResult

    def __init__(self, parts: list[str], update: updater.Update | None, target: Path | None, paths: core.Paths):
        super().__init__()
        self.parts, self.update_, self.target, self.paths = parts, update, target, paths

    def run(self) -> None:
        result = UpdateResult()
        steps = {"arcadia": self._arcadia, "nexus": self._nexus, "solstice": self._solstice,
                 "ge-proton": self._ge_proton, "deckhand": self._deckhand}
        for part in self.parts:
            if self.isInterruptionRequested():
                result.cancelled = True  # (cancelled between two: the rest don't start)
                break
            got = PartResult()
            self.part.emit(part)
            try:
                steps[part](got) if part in steps else self._flathub(part, got)
            except (updater.Cancelled, core.Cancelled):
                result.cancelled = True
                break
            except Exception as e:  # noqa: BLE001 — shown to the user
                got.error = str(e) or type(e).__name__
            result.parts[part] = got
            self.part_done.emit(part, got)
        self.done.emit(result)

    def _flathub(self, part: str, got: PartResult) -> None:
        app = versions.tracked(part).app
        self.phase.emit(f"Updating {versions.name(part)} from Flathub…")
        streaming.update_app(app, progress=self.percent.emit, cancelled=self.isInterruptionRequested)
        got.version = streaming.installed_versions().get(app) or "the newest version"

    def _arcadia(self, got: PartResult) -> None:
        self.phase.emit("Downloading Arcadia…")
        info: dict = {}
        version = addons.download_arcadia(self.progress.emit, info=info, cancelled=self.isInterruptionRequested)
        self.status.emit("Adding Arcadia to Steam…")
        got.app = addons.set_up_arcadia(self.paths)
        got.version, got.info = version, info

    def _nexus(self, got: PartResult) -> None:
        self.phase.emit("Downloading Nexus Launcher…")
        info: dict = {}
        version = addons.download_nexus(self.progress.emit, info=info, note=lambda text: info.update(note=text),
                                        cancelled=self.isInterruptionRequested)
        self.status.emit("Adding Nexus Launcher to Steam…")
        got.app = addons.set_up_nexus(self.paths)
        got.version, got.info = version, info

    def _solstice(self, got: PartResult) -> None:
        self.phase.emit("Downloading Solstice…")
        info: dict = {}
        version = addons.download_solstice(self.progress.emit, info=info, cancelled=self.isInterruptionRequested)
        self.status.emit("Adding Solstice to Steam…")
        got.app = addons.set_up_solstice(self.paths)
        got.version, got.info = version, info

    def _ge_proton(self, got: PartResult) -> None:
        release = proton.latest()
        self.phase.emit(f"Downloading {release.version}…")
        proton.install(release, progress=self.progress.emit, status=self.status.emit,
                       cancelled=self.isInterruptionRequested)
        got.version = release.version
        got.info = {"url": release.url, "algo": "sha512", "sha": "(from its .sha512sum file)", "verified": True}
        got.removed = proton.remove_foreign()

    def _deckhand(self, got: PartResult) -> None:
        self.phase.emit(f"Downloading Deckhand {self.update_.version}…")
        tmp = updater.download(self.update_, self.target.parent, self.progress.emit, self.isInterruptionRequested)
        updater.install(tmp, self.target)
        got.version = self.update_.version
