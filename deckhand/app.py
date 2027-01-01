"""Deckhand window: a Steam Deck–first installer. Three tabs (Home, Get apps, My apps) and a page for each app.

It is deliberately not a launcher or library — once installed, programs live in Steam.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import threading
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable

from PyQt6.QtCore import QEventLoop, QThread, QTimer, QUrl, Qt
from PyQt6.QtGui import QDesktopServices, QImage
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import (
    QApplication,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from . import (__version__, addons, artwork, cleanup, core, protondb, saves, shelf, start, steamgriddb, stores,
               streaming, theme, updater, updates, versions)
from .nav import Nav, focusable, scroller_of
from .pages import (AppPage, BrowserPage, DonePage, GetPage, HomePage, InstallPage, MinePage, PickPage, UpdatePage)
from .pages.common import (LEFT_IN_STEAM, Page, REMOVE_IN_STEAM, ago, app_icon, close_steam_first, count_names,
                           ensure_app_icon)
from .pages.tab import TabPage
from .pages.threads import InstallThread, UpdateCheckThread, UpdateRunThread, Worker
from .tiles import Scroller, TopBar
from .widgets import CardDelegate, HintBar, Sheet, Toast, breakable

__all__ = ["MainWindow", "SingleInstance", "main", "app_icon", "ensure_app_icon"]

TABS = (("home", "Home"), ("get", "Get apps"), ("mine", "My apps"))


@dataclass
class Job:
    """Something being done with one app: it shows on its page, on its tile and in the bar across the top."""
    text: str
    pct: int = -1  # -1: busy, no percentage


class MainWindow(QMainWindow):
    def __init__(self, paths: core.Paths | None = None, use_nav: bool = True, check_updates: bool | None = None):
        super().__init__()
        self.setObjectName("main")
        self.paths = paths or core.Paths.default()
        # Add-ons with an update out (what the last check found, until this run checks again).
        self.addon_updates: dict[str, updates.Found] = {
            f.id: f for f in updates.available(self.paths) if f.id != "deckhand"}
        # What is on the Deck: id → version (as it was last time, until it has been read again: read_versions).
        self.have: dict[str, str] = versions.last_seen(self.paths)
        self.looked_up: set[str] = {"deckhand"}  # what a check in this window has asked about
        # The Flathub apps there are ("local:<id>" for a copy of an app that came another way), None until they're read.
        self.flatpaks: set[str] | None = None
        self.read_again = self.closing = False
        self.library = core.Library(self.paths)  # bookkeeping only (ids, launch scripts, cleanup)
        self.jobs: dict[str, Job] = {}  # app id → what is being done with it
        self.installer_dirs: list[Path] | None = None  # None = Downloads, Desktop, SD/USB
        self.thread: InstallThread | None = None
        self.job: core.Installer | None = None
        self.pending: core.PendingInstall | None = None
        self.current_installer: Path | None = None
        self.current_name = ""  # the name it's installed under ("" = guessed from the file name)
        self.update_info: updater.Update | None = None
        self.update_check: UpdateCheckThread | None = None
        self.update_thread: QThread | None = None  # Deckhand's update, or Arcadia's and Deckhand's together
        self.workers: set[QThread] = set()

        self.setWindowTitle("Deckhand")
        self.resize(1280, 800)
        self.setAcceptDrops(True)
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        v = QVBoxLayout(root)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.stack = QStackedWidget()
        self.top = TopBar(TABS, self.open_tab, self.step_tab, lambda: self.stack.currentWidget().back(), self.open_job)
        v.addWidget(self.top)
        v.addWidget(self.stack, 1)
        self.hint_bar = HintBar()
        v.addWidget(self.hint_bar)
        self.toast = Toast(self)  # on the window itself, so it stays visible over sheets
        self.runtime_wait: QTimer | None = None  # (waiting for Steam to download its Linux Runtime)
        self.installing = False  # from the start of an install until it's in Steam, or over
        self.install_from = ""  # the store whose page it was started from

        self.turning = False  # while another page comes on screen
        self.tab = "home"  # the tab that's open, or that the page on screen was opened from
        self.home, self.get, self.mine = HomePage(self), GetPage(self), MinePage(self)
        self.app = AppPage(self)
        self.browser = BrowserPage(self)
        self.progress = InstallPage(self)
        self.pick = PickPage(self)
        self.done = DonePage(self)
        self.updating = UpdatePage(self)
        for p in (self.home, self.get, self.mine, self.app, self.browser, self.progress, self.pick, self.done,
                  self.updating):
            self.stack.addWidget(p)

        for lst in self.findChildren(QListWidget):
            lst.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            lst.setWordWrap(True)
        for area in self.findChildren(Scroller):  # (a page that scrolls says so in the hints)
            area.verticalScrollBar().rangeChanged.connect(lambda _low, _high: self.update_hints())
        self.updating.list.setItemDelegate(CardDelegate(self.updating.list))
        self.nav = Nav(QApplication.instance(), self.on_action, busy=lambda: self.thread is not None) \
            if use_nav else None
        if self.nav is not None:
            self.nav.text_editor = self.edit_text_with_keyboard
        # A bound method (not a lambda): Qt disconnects it automatically when the window goes away.
        QApplication.instance().focusChanged.connect(self._focus_changed)
        self.refresh_launchers()
        ensure_app_icon()
        self.sync_steam_ids()
        self.add_logos()
        self.drop_duplicate_menu_entries()
        self.look_at_deck()
        self.open_tab("home")
        dupes = core.find_duplicate_shortcuts(None, self.paths.launchers)
        if dupes:
            self.flash(f"Steam has {len(dupes)} duplicate shortcut{'s' * (len(dupes) != 1)} — "
                       "☰ Menu → Remove duplicate shortcuts", ms=8000)
        # Quiet jobs a moment after the window is up (kept so a test can stop them: they must not fire at random).
        self.startup_timers = []
        for delay, job in ((50, self.read_versions), (3500, self.auto_add_self_to_steam),
                           (2000, self.refresh_better_xcloud),
                           (2500, self.remove_left_shortcuts), (4000, self.refresh_app_art)):
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(job)
            timer.start(delay)
            self.startup_timers.append(timer)
        if check_updates is None:
            check_updates = updater.self_path() is not None and not os.environ.get("DECKHAND_NO_UPDATE_CHECK")
        self.looks_for_updates = check_updates
        if check_updates:
            self.check_for_updates()
            # The add-ons' updates, and the background check that tells you about them when Deckhand is closed.
            for delay, job in ((4500, self.keep_update_timer), (6000, self.check_addon_updates)):
                timer = QTimer(self)
                timer.setSingleShot(True)
                timer.timeout.connect(job)
                timer.start(delay)
                self.startup_timers.append(timer)

    # ── getting around ───────────────────────────────────────────────────

    def tab_page(self, key: str = "") -> TabPage:
        return {"home": self.home, "get": self.get, "mine": self.mine}[key or self.tab]

    def open_tab(self, key: str) -> None:
        if self.must_stay():
            return
        self.tab = key
        self.go(self.tab_page())

    def step_tab(self, direction: int) -> None:
        """L1 / R1: the tab before or after this one."""
        keys = [k for k, _title in TABS]
        to = keys.index(self.tab) + direction
        if 0 <= to < len(keys):
            self.open_tab(keys[to])

    def go_home(self) -> None:
        self.open_tab("home")

    def open_app(self, app_id: str) -> None:
        """An app's page. B there leads back to the tab it was opened from."""
        if self.must_stay():
            return
        self.app.load(app_id)
        self.go(self.app)

    def leave_app(self) -> None:
        self.go(self.tab_page())

    def open_job(self) -> None:
        """The bar's right side was tapped: the app that something is being done with."""
        if self.jobs and not self.busy_page():
            self.open_app(next(iter(self.jobs)))

    def busy_page(self) -> bool:
        """Is the page on screen one that can't be left: an install running, a program waiting to be picked, an update?
        Nothing else leads back to it."""
        return (self.installing or self.pending is not None or self.runtime_wait is not None
                or self.stack.currentWidget() is self.updating and self.update_thread is not None)

    def must_stay(self) -> bool:
        """busy_page, and says so."""
        if self.busy_page():
            self.flash("Finish what's running first")
            return True
        return False

    def go(self, page: Page) -> None:
        self.turning = True  # (Qt puts the focus somewhere on the page itself: not where you were, or will be)
        self.stack.setCurrentWidget(page)
        self.turning = False
        self.show_top()
        page.enter()
        self.update_hints()

    def show_top(self) -> None:
        """The bar across the top, for the page on screen."""
        page = self.stack.currentWidget()
        if page is self.app or page is self.browser and self.pending is None:
            self.top.show_back(dict(TABS)[self.tab if page is self.app else "home"])
        elif page in (self.progress, self.pick, self.updating, self.browser):
            self.top.show_nothing()
        else:
            self.top.show_tabs(self.tab)
        self.toast.keep_clear(page in (self.progress, self.pick, self.done, self.updating))
        self.top.tabs.pills["mine"].set_count(len(self.waiting()))
        self.refresh_space()

    def refresh_space(self) -> None:
        """The bar's right side: what is being done, else the room left on the Deck."""
        text = f"{core.human_size(core.free_space(self.paths.root))} free"
        if self.jobs:
            app_id, job = next(iter(self.jobs.items()))
            text = f"{self.deck.name(app_id)}…" + (f"  {job.pct}%" if job.pct >= 0 else "")
            text += f"  +{len(self.jobs) - 1}" if len(self.jobs) > 1 else ""
        self.top.right.setText(text)

    def _focus_changed(self, _old, new) -> None:
        page = self.stack.currentWidget()
        if (isinstance(page, TabPage) and not self.turning and new is not None and new.isVisible()
                and page.isAncestorOf(new)):
            page.focus_moved(new)
        self.update_hints()

    def update_hints(self) -> None:
        page = self.stack.currentWidget()
        if isinstance(page, Page):
            note = "A or STEAM + X opens the keyboard" if core.in_game_mode() and \
                isinstance(QApplication.focusWidget(), QLineEdit) else ""
            self.hint_bar.set_hints(page.hints(), note)

    def page_down(self, direction: int) -> None:
        """L2 / R2: jump a screenful up (-1) or down (1) in what scrolls on this page."""
        page, w = self.stack.currentWidget(), QApplication.focusWidget()
        area = page.findChild(Scroller)
        if area is None:
            self._page_list(page, w, direction)
            return
        there = [x for x in focusable(self) if scroller_of(x) is area]
        if not there:
            return

        def middle(x: QWidget) -> tuple[int, int]:
            at = x.mapTo(area.widget(), x.rect().center())
            return at.x(), at.y()

        x0, y0 = middle(w) if w in there else (0, area.goal())
        goal = y0 + direction * area.viewport().height() * 0.8
        there = [x for x in there if (middle(x)[1] - y0) * direction > 4]
        if there:
            min(there, key=lambda x: (abs(middle(x)[1] - goal), abs(middle(x)[0] - x0))).setFocus()

    @staticmethod
    def _page_list(page: QWidget, w: QWidget | None, direction: int) -> None:
        """The same, in a list."""
        if not isinstance(w, QListWidget):
            w = next((x for x in page.findChildren(QListWidget) if x.isVisible() and x.count()), None)
        first = Nav.next_row(w, 0, 1) if w is not None else None
        if first is None:
            return
        step = max(3, w.viewport().height() // max(1, w.sizeHintForRow(first)) - 1)
        target = max(0, min(w.count() - 1, max(w.currentRow(), 0) + direction * step))
        # (a row that can't be picked is passed over: the nearest one that can, that way, else the other way)
        row = Nav.next_row(w, target, direction)
        w.setCurrentRow(row if row is not None else Nav.next_row(w, target, -direction))
        w.setFocus()

    # ── what is on the Deck, and what is being done with it ──────────────

    def look_at_deck(self) -> None:
        busy = self.pending.compat_dir if self.pending is not None else None
        self.deck = shelf.OnDeck(self.paths, self.have, self.flatpaks, busy)

    def changed(self) -> None:
        """Something about the apps changed: look again, and show it on the page that is open."""
        self.look_at_deck()
        self.show_page_again()

    def show_page_again(self) -> None:
        page = self.stack.currentWidget()
        if isinstance(page, Page):
            page.refresh()
        self.show_top()
        self.update_hints()
        focus = QApplication.focusWidget()
        if Sheet.current is None and isinstance(page, (TabPage, AppPage)) and (focus is None or not focus.isVisible()):
            page.settle()  # (what the controller was on is gone)

    def measured(self, key: str) -> None:
        """The room a program takes is known now."""
        page = self.stack.currentWidget()
        if page is self.mine:
            self.mine.show_job(key)
        elif page is self.app and self.deck.id_of_key(key) == self.app.app_id:
            self.app.refresh()

    def run_job(self, app_id: str, text: str, fn, done: Callable, kind: str, title: str = "",
                failed: Callable[[str], None] | None = None) -> None:
        """Do something with an app in the background; how far it is shows wherever the app does. `title`: what to say
        when it doesn't work ("Couldn't set up Arcadia"). `failed`: or what to do then."""
        name = self.deck.name(app_id)
        job = self.jobs[app_id] = Job(text)

        def show() -> None:
            page = self.stack.currentWidget()
            if isinstance(page, (TabPage, AppPage)):
                page.show_job(app_id)
            self.refresh_space()

        def said(words: str) -> None:
            job.text = words
            show()

        def moved(pct: int) -> None:
            job.pct = pct
            show()

        def over() -> None:
            if self.jobs.get(app_id) is job:
                del self.jobs[app_id]

        def finished(result) -> None:
            over()
            done(result)
            self.changed()

        def broke(message: str) -> None:
            over()
            self.changed()
            if failed is not None:
                failed(message)
                return
            head, _, rest = message.partition("\n\n")
            self.tell(title or f"Couldn't set up {name}", head, rest)

        self.run_worker(fn, finished, broke, status=said, kind=kind, progress=moved)
        self.show_page_again()

    def tell(self, title: str, text: str, detail: str = "") -> None:
        """Something you have to know: it stays until you close it."""
        Sheet.ask(self, title, text, ("Close",), detail=detail)

    def arrived(self, app_id: str, flatpak: str = "") -> None:
        """An app was just installed: it's on the Deck (its version is read in a moment)."""
        self.have = {app_id: "", **self.have}
        if flatpak and self.flatpaks is not None:
            self.flatpaks = self.flatpaks | {flatpak}
        self.changed()

    def gone(self, app_id: str, flatpak: str = "") -> None:
        """An app was just uninstalled."""
        self.have = {i: v for i, v in self.have.items() if i != app_id}
        if self.flatpaks is not None:
            self.flatpaks = self.flatpaks - {flatpak or shelf.flatpak_of(app_id), f"local:{app_id}"}
        if self.addon_updates.pop(app_id, None) is not None:
            updates.forget(self.paths, app_id)
        self.changed()

    def added(self, app: core.App, app_id: str) -> None:
        """An app was set up in Steam: its artwork, and where to find it."""
        self._write_art(app, artwork.load_icon(app.icon))
        self.changed()
        self._say_added(app)

    def edit_text_with_keyboard(self, field: QLineEdit) -> None:
        """A on a text box. In Game Mode there is no keyboard, so Steam's own is brought up (it types into the box).
        On the desktop A just means Enter. DECKHAND_OSK=1 uses Deckhand's own on-screen keyboard instead of Steam's."""
        if os.environ.get("DECKHAND_OSK"):
            if Sheet.current is not None:  # (that dialog has its own keyboard already)
                field.returnPressed.emit()
                return
            title = str(field.property("keyboard_title") or field.placeholderText() or "Type here")
            choice, value = Sheet.ask_text(self, title, "", ("OK", "Cancel"), placeholder=field.placeholderText(),
                                           value=field.text())
            if choice == 0:
                field.setText(value)
            field.setFocus()
        elif core.in_game_mode():
            field.setFocus()
            core.show_steam_keyboard()
        else:
            field.returnPressed.emit()

    def nav_activate(self) -> None:
        if self.nav:
            self.nav.activate()

    def on_action(self, action: str) -> None:
        if Sheet.current is not None:
            osk = Sheet.current.osk
            if osk is not None and osk.handle(action):  # (typing: B deletes, X is space, Y is shift, ☰ is done)
                return
            if action == "b":
                Sheet.current.reject()
            return
        page = self.stack.currentWidget()
        if not isinstance(page, Page):
            return
        if action == "b":
            page.back()
        elif action == "x":
            page.x()
        elif action == "y":
            page.y()
        elif action in ("start", "select"):
            self.open_menu()
        elif action in ("lb", "rb"):
            self.step_tab(-1 if action == "lb" else 1)
        elif action in ("lt", "rt"):
            self.page_down(-1 if action == "lt" else 1)

    def flash(self, text: str, ms: int = 2600, tone: str = ""):
        """A notification: `tone` (success, warning, info…) is guessed from the words when not given. Returns it, for
        toast.dismiss."""
        return self.toast.show_message(text, ms, tone)

    # ── install flow ─────────────────────────────────────────────────────

    def browse_installers(self) -> None:
        home = Path.home()
        places = [("Downloads", home / "Downloads"), ("Desktop", home / "Desktop"), ("Home", home)]
        places += [(p.name, p) for p in core.removable_media()]

        def picked(path: Path) -> None:
            self.paths.remember(browse_dir=str(self.browser.cwd))
            self.confirm_install(path)

        def left() -> None:
            self.paths.remember(browse_dir=str(self.browser.cwd))
            self.go_home()

        last = str(self.paths.state().get("browse_dir") or "")
        self.browser.open("Choose an installer", places, core.INSTALLER_SUFFIXES + core.ARCHIVE_SUFFIXES,
                          picked, left, start=Path(last) if last else None)
        self.go(self.browser)

    PROTONDB_WAIT = 2.0  # seconds the install sheet waits for ProtonDB (the lookup goes on in the background)

    def protondb_line(self, name: str) -> str:
        """ProtonDB's line for a guessed program name, or "" (no Steam store match, offline, or nothing back in
        about two seconds). What is found is kept in Deckhand's state for a week per name; a lookup that only
        comes in after the wait is kept all the same, for next time."""
        known = protondb.remembered(self.paths, name)
        if known is not None:
            return known
        if not core._words(name):  # (nothing in the name to search for)
            return ""
        got = {"line": "", "waiting": True}

        def done(answer: protondb.Answer) -> None:
            if answer.keep:
                protondb.remember(self.paths, name, answer.line)
            if got["waiting"]:
                got["line"] = answer.line
                got["waiting"] = False

        def failed(_message: str) -> None:
            if got["waiting"]:
                got["waiting"] = False

        capture = self.nav.capture if self.nav is not None else None
        if self.nav is not None:  # (a second A while waiting does nothing)
            self.nav.capture = lambda _action, _pressed, _device: None
        try:
            self.run_worker(lambda _status: protondb.fetch_line(name), done, failed, kind="protondb")
            deadline = time.monotonic() + self.PROTONDB_WAIT
            while got["waiting"] and time.monotonic() < deadline:
                QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
                if got["waiting"]:
                    time.sleep(0.02)
        finally:
            if self.nav is not None:
                self.nav.capture = capture
            got["waiting"] = False
        return got["line"]

    def confirm_install(self, installer: Path) -> bool:
        """Ask, then install. True if an install was started."""
        if self.thread is not None or self.pending is not None or self.update_thread is not None \
                or any(getattr(w, "kind", "") not in ALONGSIDE_INSTALL for w in self.workers):
            self.flash("Finish what's running first")
            return False
        if installer.suffix.lower() in core.ARCHIVE_SUFFIXES:
            self.unpack_then_confirm(installer)
            return False
        name = core.guess_name(installer)
        size_b = core.files_size(core.installer_files(installer))
        free_b = core.free_space(self.paths.root)
        notes = []
        before = next((a for a in self.library.load() if a.installer == str(installer)), None)
        if before is not None:
            notes.append(f"You already installed this as {before.name} ({ago(before.installed_at)}). "
                         "Installing again makes a second copy.")
        else:
            words = core._words(name)
            same = next((str(e.get("AppName", "")) for _c, e in core.steam_shortcuts()
                         if words and core._words(str(e.get("AppName", ""))) == words), None)
            if same:
                notes.append(f"Your Steam library already has “{same}” — it may already be installed.")
        if size_b and free_b < size_b * 2:
            notes.append("Free space looks tight — installed games usually take more room than their "
                         "installer.")
        line = self.protondb_line(name)
        facts = (("Installer", core.human_size(size_b), ""), ("Free space", core.human_size(free_b), ""))
        icon = self.home.icon_of(installer)
        text = f"{breakable(installer)}\n\n" + (f"{line}\n\n" if line else "")
        text += "\n".join(f"⚠  {n}" for n in notes) + ("\n\n" if notes else "")
        text += ("The installer opens next — click through it as usual. Deckhand then finds the program "
                 "and adds it to Steam.")
        if core.quiet_args(installer) is not None:
            text += ("\n\nQuick install lets the installer use its own default choices, so there is nothing to "
                     "click. Choose Install if you want to pick the folder or options yourself.")
            choice = Sheet.ask(self, f"Install {name}?", text, ("Quick install", "Install", "Cancel"), icon=icon,
                               facts=facts)
            if choice in (0, 1):
                self.start_install(installer, quiet=choice == 0)
                return True
            return False
        if Sheet.ask(self, f"Install {name}?", text, ("Install", "Cancel"), icon=icon, facts=facts) == 0:
            self.start_install(installer)
            return True
        return False

    UNPACKED = "unpacked"  # (a folder in Deckhand's downloads: archives are opened here, and deleted afterwards)

    def unpack_then_confirm(self, archive: Path) -> None:
        """A .zip/.7z/.rar/.iso: unpack it, find its setup file, and go on as if that was picked."""
        dest = self.paths.downloads / self.UNPACKED / core.guess_name(archive).replace("/", "_")
        if self.busy_with("unpack"):
            return
        self.flash(f"Opening {archive.name}…")

        def done(setup: Path) -> None:
            if not self.confirm_install(setup):
                self.drop_download(setup)

        def failed(message: str) -> None:
            Sheet.ask(self, "Couldn't open it", message.partition("\n\n")[0], ("Close",),
                      detail=message.partition("\n\n")[2])

        self.run_worker(lambda _s: core.extract_archive(archive, dest), done, failed, kind="unpack")

    def start_install(self, installer: Path, allow_no_container: bool = False, name: str = "",
                      quiet: bool = False, app_id: str = "") -> None:
        """`app_id`: the store whose page it was started from ("" for a setup file you picked)."""
        if self.thread is not None:
            return
        self.installing, self.install_from = True, app_id
        installer = Path(installer)
        self.current_installer, self.current_name, self.current_quiet = installer, name, quiet
        self.progress.reset(installer, name)
        t = InstallThread(installer, self.paths, allow_no_container, name, quiet)
        t.status.connect(lambda text: self.progress.on_status(text, t.job.stage))
        t.log.connect(self.progress.log.appendPlainText)
        t.done.connect(self.on_installed)
        t.failed.connect(self.on_failed)
        t.cancelled.connect(self.on_cancelled)
        t.finished.connect(self._thread_finished)
        self.thread, self.job = t, t.job
        self.go(self.progress)
        t.start()

    def leave_install(self) -> None:
        """An install didn't happen after all: back to where it was started from."""
        self.installing = False
        self.look_at_deck()
        if self.install_from:
            self.open_app(self.install_from)
        else:
            self.go_home()

    def _thread_finished(self) -> None:
        if self.job:
            # The thread's signals die with it; route later updates straight to the UI.
            job = self.job
            job.status = lambda text: self.progress.on_status(text, job.stage)
            job._log_cb = self.progress.log.appendPlainText
        if self.thread:
            self.thread.deleteLater()
        self.thread = None

    def continue_install(self) -> None:
        if self.thread:
            self.thread.job.continue_now()

    def wait_for_runtime(self, appid: int) -> None:
        """Steam is downloading the Steam Linux Runtime the install needs: wait for it on the install screen (with
        Cancel), then carry on with the same installer, instead of asking for the install to be started again."""
        installer, name = self.current_installer, self.current_name
        quiet = getattr(self, "current_quiet", False)
        self.progress.reset(installer, name)
        self.runtime_wait = timer = QTimer(self)
        self.go(self.progress)
        self.progress.status.setText("Waiting for Steam to download the Steam Linux Runtime… (choose Install in "
                                     "Steam's window if it's asking). The install carries on by itself.")
        started, app_id = time.time(), self.install_from

        def check() -> None:
            if core.container_installed(appid) is not None:
                timer.stop()
                self.runtime_wait = None
                self.flash("The Steam Linux Runtime is ready: installing now")
                self.start_install(installer, name=name, quiet=quiet, app_id=app_id)
            elif time.time() - started > 45 * 60:
                timer.stop()
                self.runtime_wait = None
                self.leave_install()
                Sheet.ask(self, "Still waiting for Steam", "The Steam Linux Runtime hasn't finished downloading. "
                          "Check Steam's Downloads, then run the install again.", ("Close",))

        timer.timeout.connect(check)
        timer.start(4000)

    def cancel_install(self) -> None:
        if self.runtime_wait is not None:  # (waiting for Steam, nothing running yet)
            self.runtime_wait.stop()
            self.runtime_wait = None
            self.progress.stop()
            self.drop_download(self.current_installer)
            self.leave_install()
            self.flash("Install cancelled")
            return
        if not self.thread:
            return
        if Sheet.ask(self, "Cancel the install?", "The installer is closed and everything it installed so far "
                     "is removed.", ("Keep installing", "Cancel install"), danger=(1,)) == 1 and self.thread:
            self.progress.cancel_btn.setEnabled(False)
            self.progress.status.setText("Cancelling…")
            self.thread.job.cancel()

    def drop_download(self, installer: Path | None) -> None:
        """A store's installer that Deckhand downloaded itself is deleted once its install is over
        (the user never saw it, and the big ones take a few hundred MB)."""
        if installer is None:
            return
        if installer.resolve().parent == self.paths.downloads.resolve():
            installer.unlink(missing_ok=True)
            return
        unpacked = (self.paths.downloads / self.UNPACKED).resolve()
        if installer.resolve().is_relative_to(unpacked) and installer.resolve() != unpacked:
            shutil.rmtree(unpacked / installer.resolve().relative_to(unpacked).parts[0], ignore_errors=True)

    def on_cancelled(self) -> None:
        self.progress.stop()
        self.drop_download(self.current_installer)
        self.leave_install()
        self.flash("Install cancelled")

    def on_failed(self, message: str) -> None:
        self.progress.stop()
        self.leave_install()
        if not message.startswith("NO_CONTAINER:"):  # (that one can be continued with the same file)
            self.drop_download(self.current_installer)
        if message == "NO_RUNTIME":
            if Sheet.ask(self, "Proton is needed", "Deckhand uses Proton to run Windows installers. Steam "
                         "can download it for you — try again when it's done.", ("Install Proton", "Close")) == 0:
                QDesktopServices.openUrl(QUrl(f"steam://install/{core.PROTON_EXPERIMENTAL_APPID}"))
            return
        if message.startswith("NO_CONTAINER:"):
            appid = message.split(":", 1)[1]
            choice = Sheet.ask(self, "One more Steam download needed",
                               "Proton runs inside the Steam Linux Runtime, which isn't installed yet. Without "
                               "it, installers often can't download anything.\n\nSteam can install it (a few "
                               "hundred MB). Steam asks twice: choose Install both times (the shortcut boxes can "
                               "be unticked, a runtime doesn't need them). The install here carries on by itself "
                               "when it's done.",
                               ("Install it", "Continue without it", "Cancel"))
            if choice == 1 and self.current_installer:
                self.start_install(self.current_installer, allow_no_container=True, name=self.current_name,
                                   quiet=getattr(self, "current_quiet", False), app_id=self.install_from)
                return
            if choice == 0 and self.current_installer:
                QDesktopServices.openUrl(QUrl(f"steam://install/{appid}"))
                self.wait_for_runtime(int(appid))
                return
            self.drop_download(self.current_installer)
            return
        head, _, rest = message.partition("\n\n")
        Sheet.ask(self, "Install failed", head, ("Close",), detail=rest)

    def on_installed(self, pending: core.PendingInstall) -> None:
        self.pending, self.installing = pending, True
        cands = pending.candidates
        if core.is_confident(cands, pending.installer):
            self.finish_install(cands[0].exe, core.best_name(pending, cands[0]))
            return
        self.progress.stop()
        self.pick.load(pending)
        self.go(self.pick)

    def use_portable(self) -> None:
        if not self.pending:
            return
        pending = self.pending
        whole = False
        offer = core.portable_folder(pending)
        if offer is not None:
            folder, size = offer
            choice = Sheet.ask(self, "Copy its folder too?",
                               f"“{folder.name}” ({core.human_size(size)}) has other files next to "
                               f"{pending.installer.name}. Portable programs usually need them.",
                               ("Copy the folder", "Just the file", "Cancel"))
            if choice not in (0, 1):
                return
            whole = choice == 0
        # Copying can take a while: it happens in the background.
        self.finish_install(lambda: core.adopt_portable(pending, whole), self.pick.name.text(),
                            icon_from=pending.installer)

    def browse_program_for_pending(self) -> None:
        if not self.pending:
            return
        drive_c = self.pending.pfx / "drive_c"
        places = [("C: drive", drive_c), ("Home", Path.home())]
        self.browser.open("Choose the program", places, (".exe",),
                          lambda p: self.finish_install(p, self.pick.name.text()), lambda: self.go(self.pick))
        self.go(self.browser)

    def discard_pending(self) -> None:
        if self.pending:
            if self.job:
                self.job.close()
            core.remove_tree(self.pending.compat_dir)
            self.drop_download(self.pending.installer)
            self.pending = None
        self.leave_install()

    def finish_install(self, exe: Path | Callable[[], Path], name: str, icon_from: Path | None = None) -> None:
        """Finish in the background. `exe` may be a function producing it (e.g. copying a portable
        program into place first)."""
        pending, self.pending = self.pending, None
        if pending is None or self.job is None:
            return
        icon_img = artwork.load_exe_icon(icon_from or exe)
        icon_path = artwork.save_icon(icon_img, self.paths.icons / f"{pending.id}.png") if icon_img else ""
        job = self.job
        if self.stack.currentWidget() is not self.progress:
            self.go(self.progress)
        self.progress.on_status("Adding to Steam…", "steam")

        def run(status: Callable[[str], None]) -> core.App:
            job.status, job._log_cb = status, lambda _line: None
            program = exe() if callable(exe) else exe
            return job.finish(pending, program, name, icon=icon_path)

        def finished(app: core.App) -> None:
            self.progress.stop()
            self._write_art(app, icon_img)
            self.drop_download(pending.installer)
            self.installing = False
            self.look_at_deck()
            self.done.load(app)
            self.go(self.done)

        def failed(message: str) -> None:
            self.progress.stop()
            self.drop_download(pending.installer)
            self.leave_install()
            Sheet.ask(self, "Couldn't finish", message, ("Close",))

        self.run_worker(run, finished, failed, status=lambda text: self.progress.on_status(text, "steam"))

    @property
    def busy(self) -> bool:
        return bool(self.workers)

    def busy_with(self, kind: str) -> bool:
        if any(getattr(w, "kind", "") == kind for w in self.workers):
            self.flash("Still working on the last one…")
            return True
        return False

    def run_worker(self, fn, on_done, on_failed, status=None, kind: str = "", progress=None) -> None:
        w = Worker(fn)
        w.kind = kind
        w.done.connect(on_done)
        w.failed.connect(on_failed)
        if status:
            w.status.connect(status)
        if progress:
            w.progress.connect(progress)
        w.finished.connect(w.deleteLater)
        w.finished.connect(lambda: self._worker_over(w))
        self.workers.add(w)
        w.start()

    def _worker_over(self, w: Worker) -> None:
        self.workers.discard(w)
        if w.kind == "versions" and self.read_again or w.kind in CHANGES_APPS:
            self.read_versions()
        if w.kind == "addon-updates":
            self.show_page_again()  # (its answer came while it still counted as checking)

    # ── versions ─────────────────────────────────────────────────────────

    def read_versions(self) -> None:
        """Read which apps are on the Deck, and their versions, in the background (apps update themselves, and Discover
        installs, updates and removes them too)."""
        if self.closing:
            return
        self.read_again = self.busy_with_quietly("versions")  # (something changed while they were being read)
        if not self.read_again:
            self.run_worker(lambda _s: read_deck(self.paths), lambda got: self.got_versions(*got), lambda _m: None,
                            kind="versions")

    def got_versions(self, have: dict[str, str], flatpaks: set[str] | None = None) -> None:
        if self.read_again:  # (it changed meanwhile: what is read next is right)
            return
        if have != self.paths.state().get(versions.HERE):
            self.paths.remember(**{versions.HERE: have})
        # An update that is no longer one: the app went, or was updated from somewhere else.
        over = [i for i, f in self.addon_updates.items() if i not in have or
                (have[i] and have[i] != f.current and not updater.is_newer(f.latest, have[i]))]
        for i in over:
            del self.addon_updates[i]
            updates.forget(self.paths, i)
        if have == self.have and (flatpaks is None or flatpaks == self.flatpaks) and not over:
            return
        self.have = have
        self.flatpaks = flatpaks if flatpaks is not None else self.flatpaks
        self.changed()

    def waiting(self) -> dict[str, str]:
        """Everything with an update: id → its version, Deckhand first."""
        out = {"deckhand": self.update_info.version} if self.update_info is not None else {}
        return {**out, **{i: f.latest for i, f in self.addon_updates.items()}}

    def info(self, app_id: str, state: dict | None = None) -> versions.Info:
        """One app's versions: on the Deck, and the newest. `state`: the remembered state, when it's at hand."""
        info = versions.info(app_id, self.have, self.waiting(), self.paths.state() if state is None else state)
        if info.state == versions.MISSING and self.deck.here(app_id):  # (its version hasn't been read, or can't be)
            return replace(info, state=versions.UNKNOWN)
        return info

    def _write_art(self, app: core.App, icon_img: QImage | None) -> None:
        key = artwork.app_art_key(app.id)
        if key:
            appid = app.steam_appid
            if not appid and key == "arcadia":
                appid = self._arcadia_appid(app)
            elif not appid and key == "solstice":
                appid = self._solstice_appid(app)
            app.artwork = self._write_app_art(appid, key) if appid else []
        else:
            artwork.remove_files(app.artwork)
            app.artwork = artwork.write_steam_artwork(app.steam_appid, app.name, icon_img, core.steam_grid_dirs())
        self.library.upsert(app)
        if self.sgdb_key():
            self.fetch_art([app], quiet=True)

    def _app_art_files(self) -> dict[str, str]:
        raw = self.paths.state().get("app_art_files")
        if not isinstance(raw, dict):
            return {}
        return {str(k): str(v) for k, v in raw.items() if isinstance(v, str)}

    def _write_app_art(self, appid: int, key: str, if_changed: bool = False) -> list[str]:
        """Write Deckhand's, Arcadia's or Solstice's own art for a shortcut, replacing only images Deckhand wrote
        before (and that are unchanged since); art the user or SteamGridDB added is left alone.
        `if_changed`: leave images that already match the bundled set alone and only return the rest."""
        if not appid:
            return []
        files = self._app_art_files()
        owned = {p for p, digest in files.items() if artwork.file_digest(p) == digest}
        grid_dirs = core.steam_grid_dirs()
        owned |= artwork.old_drawn_art(key, appid, grid_dirs)  # (generic art older Deckhand versions drew)
        written = artwork.write_steam_artwork(appid, key.title(), None, grid_dirs, app_art=key, replace=owned,
                                              if_changed=if_changed)
        files = {p: d for p, d in files.items() if p in owned}
        for f in written:
            digest = artwork.file_digest(f)
            if digest:
                files[f] = digest
        self.paths.remember(app_art_files=files)
        return written

    def _arcadia_appid(self, app: core.App | None = None) -> int:
        """The Steam shortcut id of the Arcadia on the Deck (Deckhand's or one the user made), 0 if not in Steam."""
        roots = core.steam_roots()
        entries = core.steam_shortcuts(roots)
        running = core.steam_is_running()
        if app is None:
            app = next((a for a in self.library.load() if a.id == "addon-arcadia"), None)
        if app is not None and app.launcher:
            found = core.find_shortcut(app.launcher, roots, app.steam_appid, entries)
            if found:
                return found
            if app.steam_added == "requested" and app.steam_appid and running \
                    and core.shortcuts_saved_at(roots) < app.steam_requested_at:
                return app.steam_appid  # (handed to Steam, which hasn't saved its list yet)
        return addons.arcadia_shortcut_of_yours(roots)

    def _solstice_appid(self, app: core.App | None = None) -> int:
        """The Steam shortcut id of the Solstice on the Deck (Deckhand's or one you made), 0 if not in Steam."""
        roots = core.steam_roots()
        entries = core.steam_shortcuts(roots)
        running = core.steam_is_running()
        if app is None:
            app = next((a for a in self.library.load() if a.id == "addon-solstice"), None)
        if app is not None and app.launcher:
            found = core.find_shortcut(app.launcher, roots, app.steam_appid, entries)
            if found:
                return found
            if app.steam_added == "requested" and app.steam_appid and running \
                    and core.shortcuts_saved_at(roots) < app.steam_requested_at:
                return app.steam_appid  # (handed to Steam, which hasn't saved its list yet)
        return addons.solstice_shortcut_of_yours(roots)

    # ── SteamGridDB ──────────────────────────────────────────────────

    def sgdb_key(self) -> str:
        return str(self.paths.state().get("steamgriddb_key") or "")

    def fetch_art(self, apps: list[core.App], quiet: bool = False) -> None:
        """Replace Deckhand's drawn art with SteamGridDB's, where it has some, in the background."""
        key = self.sgdb_key()
        # (Deckhand's and Arcadia's own art stays theirs: SteamGridDB is for everything else.)
        apps = [a for a in apps if a.steam_appid and not artwork.app_art_key(a.id)]
        if not key or not apps:
            return

        def run(status) -> dict[str, dict[str, bytes]]:
            found = {}
            for i, a in enumerate(apps, 1):
                if not quiet:
                    status(f"Looking up art on SteamGridDB…  {i} of {len(apps)}: {a.name}")
                found[a.id] = steamgriddb.art(a.name, key)
            return found

        shown: list = []

        def say(text: str) -> None:
            while shown:
                self.toast.dismiss(shown.pop())
            shown.append(self.flash(text, ms=60_000))

        def finished(found: dict[str, dict[str, bytes]]) -> None:
            while shown:
                self.toast.dismiss(shown.pop())
            got = 0
            for app in self.library.load():  # (as they are now: one may have been uninstalled meanwhile)
                images = found.get(app.id)
                if not images:
                    continue
                artwork.remove_files(app.artwork)
                app.artwork = artwork.write_steam_artwork(app.steam_appid, app.name, artwork.load_icon(app.icon),
                                                          core.steam_grid_dirs(), images)
                self.library.upsert(app)
                got += 1
            if not quiet:
                self.flash(f"Art from SteamGridDB for {got} of {len(apps)}" if got else
                           "SteamGridDB has no art for these", ms=5000)

        def failed(message: str) -> None:
            while shown:
                self.toast.dismiss(shown.pop())
            if not quiet:
                Sheet.ask(self, "SteamGridDB", message, ("Close",))

        self.run_worker(run, finished, failed, status=None if quiet else say,
                        kind="art")

    def steamgriddb_menu(self) -> None:
        key = self.sgdb_key()
        if key:
            choice = Sheet.ask(self, "SteamGridDB art", "Deckhand uses library art from SteamGridDB for what it adds "
                               f"to Steam (with the API key ending in …{key[-4:]}). Art you added yourself is never "
                               "replaced.", ("Get art for everything now", "Change the API key",
                                             "Stop using SteamGridDB", "Close"), primary=3)
            if choice == 0:
                if not self.busy_with("art"):
                    self.fetch_art(self.library.load())
            elif choice == 1:
                self.ask_sgdb_key()
            elif choice == 2:
                self.paths.remember(steamgriddb_key="")
                self.flash("Deckhand draws its own art again (the art already in Steam stays)")
            return
        self.ask_sgdb_key()

    def ask_sgdb_key(self) -> None:
        choice, value = Sheet.ask_text(
            self, "SteamGridDB art", "SteamGridDB (steamgriddb.com) has library art made by the community for "
            "most games and apps. Deckhand can use it instead of the art it draws itself.\n\nIt needs a free API "
            "key: sign in at steamgriddb.com (with your Steam account), open Preferences → API and generate one, "
            "then type or paste it here." + ("  (Steam's keyboard opens by itself; if it doesn't, press STEAM + X.)"
                                             if core.in_game_mode() else ""),
            ("Save", "Cancel"), placeholder="API key")
        key = value.strip()
        if choice != 0 or not key:
            return

        def saved(_result) -> None:
            self.paths.remember(steamgriddb_key=key)
            self.flash("SteamGridDB key saved — getting art…")
            self.fetch_art(self.library.load())

        self.run_worker(lambda _s: steamgriddb.check_key(key), saved,
                        lambda m: Sheet.ask(self, "SteamGridDB", m, ("Close",)), kind="art")

    def add_to_steam(self, app: core.App) -> None:
        """Put an installed program (back) into Steam — e.g. if a Steam restart dropped it."""
        def run(_status) -> core.App:
            core.add_to_steam(app)
            return app

        def finished(a: core.App) -> None:
            if a.steam_added in ("live", "file", "requested"):
                self._write_art(a, artwork.load_icon(a.icon))
            else:
                self.library.upsert(a)
            self.changed()
            self._say_added(a)

        if not self.busy_with("steam"):
            self.run_job(self.deck.id_of(app), f"Adding {app.name} to Steam…", run, finished, "steam",
                         "Couldn't add to Steam")

    def _say_added(self, app: core.App) -> None:
        """Where an app that was just set up stands in Steam."""
        msg = {"live": f"{app.name} is in your Steam library",
               "file": f"{app.name} will be in your Steam library when Steam starts",
               "requested": f"Sent {app.name} to Steam — look in your library under Non-Steam"}
        if app.steam_added in msg:
            self.flash(msg[app.steam_added], ms=5000)
        elif app.steam_added == "unavailable":
            self.tell("Couldn't reach Steam", "Steam didn't respond, so nothing was added.\n\n"
                      + close_steam_first(f"My apps → {app.name} → Add to Steam"))
        else:
            self.tell("Couldn't add to Steam", "No Steam account was found on this Deck.")

    def set_up_store(self, s: stores.Store) -> None:
        """A store's Linux app (Heroic, itch): from Flathub if needed, into Steam."""
        if self.busy_with("store"):
            return

        def finished(app: core.App) -> None:
            self.arrived(s.id, "" if f"local:{s.id}" in (self.flatpaks or ()) else s.app)
            self.added(app, s.id)

        self.run_job(s.id, f"Setting up {s.name}…", lambda status: stores.set_up(s, self.paths, status), finished,
                     "store")

    def set_up_stream(self, svc: streaming.Service, better_xcloud: bool | None = None,
                      browser: str | None = None) -> None:
        """A streaming service: what it runs in from Flathub if needed, into Steam."""
        if self.busy_with("stream"):
            return

        def finished(app: core.App) -> None:
            uses = streaming.uses(svc, self.flatpaks or set(), bool(better_xcloud), browser or "")
            if not uses.startswith("local:"):
                self.arrived(versions.by_flatpak(uses), uses)
            addons.remember_updated(self.paths, svc.id)
            self.added(app, svc.id)

        self.run_job(svc.id, f"Setting up {svc.name}…",
                     lambda status: streaming.set_up(svc, self.paths, status, better_xcloud=better_xcloud,
                                                     browser=browser), finished, "stream")

    def refresh_better_xcloud(self) -> None:
        """Keep Better xCloud current for someone who has it on, even if they only open Deckhand."""
        if not any(a.kind == "stream" and streaming.BETTER_XCLOUD in a.options for a in self.library.load()):
            return
        if self.busy_with_quietly("better-xcloud"):
            return
        self.run_worker(lambda _s: streaming.update_better_xcloud(),
                        lambda r: self.flash(r.message) if r.status == "updated" else None,
                        lambda _m: None, kind="better-xcloud")

    def delete_leftover(self, compat: Path, size: int | None) -> None:
        """What an install that didn't finish left on the Deck."""
        if core.prefix_in_use(compat):
            self.flash("Its installer is still running")
            return

        def finished(gone: bool) -> None:
            self.mine.forget(f"leftover:{compat.name}")
            self.flash("Some of it couldn't be deleted: restart the Deck, then try again" if not gone else
                       f"Deleted — freed {core.human_size(size)}" if size else "Deleted")

        self.run_job(f"leftover:{compat.name}", "Deleting it…", lambda _s: core.remove_tree(compat), finished,
                     "uninstall", "Couldn't delete it")

    def finish_leftover(self, compat: Path) -> None:
        """An unfinished install: find what it installed, and go on from there."""
        if self.busy_page() or any(w.kind not in ALONGSIDE_INSTALL for w in self.workers):
            self.flash("Finish what's running first")
            return
        pending = core.resume_install(self.paths, compat)
        if pending is None:
            if Sheet.ask(self, self.deck.name(f"leftover:{compat.name}"), "No program was installed in it. Delete it?",
                         ("Delete", "Keep"), danger=(0,)) == 0:
                self.delete_leftover(compat, self.mine.sizes.get(f"leftover:{compat.name}"))
            return
        self.job = core.Installer(pending.installer, self.paths, runtime=pending.runtime)
        self.current_installer, self.install_from = pending.installer, ""
        self.progress.reset(pending.installer)
        self.on_installed(pending)

    def busy_with_quietly(self, kind: str) -> bool:
        return any(getattr(w, "kind", "") == kind for w in self.workers)

    def sync_steam_ids(self) -> None:
        """Steam may give a shortcut an id of its own, or save one we handed it later: follow it, so
        the program's artwork is filed under the id Steam uses."""
        entries = core.steam_shortcuts()
        for app in self.library.load():
            if core.sync_steam_appid(app, entries):
                self._write_art(app, artwork.load_icon(app.icon))

    def drop_duplicate_menu_entries(self) -> None:
        """An app that's in the app menu by itself (a Flathub app with its own entry) doesn't get a second entry from
        Deckhand; one an older Deckhand added is removed. Entries that stay get their comment refreshed too: older
        ones all carried the same generic line."""
        for app in self.library.load():
            if core.own_menu_entry(app) is not None:
                core.remove_desktop_entry(app)
            elif core.desktop_entry_path(app).exists():
                core.write_desktop_entry(app)

    def add_logos(self) -> None:
        """Streaming services and store apps added before Deckhand had their logos, or whose logo has changed since: use
        the logo for their Steam artwork and app menu entry. (A shortcut added without one keeps its small icon until
        it's added to Steam again: Steam's list can't be changed behind a running Steam.)"""
        for app in self.library.load():
            if app.kind not in ("stream", "store", "addon"):
                continue
            key = app.id.split("-", 1)[1]
            if (not app.icon or core.logo_is_old(app, self.paths, key)) and core.use_logo(app, self.paths, key):
                core.write_desktop_entry(app)
                self._write_art(app, artwork.load_icon(app.icon))

    def remove_duplicates(self) -> None:
        roots = core.steam_roots()
        names = core.find_duplicate_shortcuts(roots, self.paths.launchers)
        running = core.steam_is_running()
        if not names:
            note = " (Steam is open: anything added since it last saved its list isn't in it yet.)" if running else ""
            Sheet.ask(self, "No duplicates", "Steam's list of non-Steam shortcuts has no duplicates." + note,
                      ("Close",))
            return
        found = f"Steam's list has {len(names)} extra cop{'y' if len(names) == 1 else 'ies'} of shortcuts:\n" \
                + count_names(names)
        if running:
            Sheet.ask(self, "Close Steam first", found + "\n\nSteam is open, and would put them back the next time "
                      "it saves its list. To remove them all at once: in Desktop Mode, exit Steam (Steam menu → "
                      "Exit), open Deckhand from the app menu and pick ☰ Menu → Remove duplicate Steam "
                      "shortcuts again.\n\nOr one at a time: " + REMOVE_IN_STEAM, ("Close",))
            return
        if Sheet.ask(self, "Remove duplicate shortcuts?", found + "\n\nOne of each stays. A backup of Steam's list "
                     "is kept next to it (shortcuts.vdf.before-dedupe).", ("Remove duplicates", "Cancel")) != 0:
            return
        n = core.remove_duplicate_shortcuts(roots, self.paths.launchers,
                                            [a.steam_appid for a in self.library.load()])
        self.sync_steam_ids()
        self.flash(f"Removed {n} duplicate shortcut{'s' * (n != 1)}")

    def refresh_launchers(self) -> None:
        """Rewrite launch scripts so programs installed by older versions get current fixes."""
        roots = core.steam_roots()
        apps = self.library.load()
        for app in apps:
            folder = core.guess_program_dir(app)
            if folder is not None:  # recorded without its folder on D: (see guess_program_dir)
                app.extra_dirs = [str(folder)]
                self.library.upsert(app)
            if app.kind == "program" and app.launcher and app.prefix and Path(app.prefix).is_dir():
                try:
                    core.write_launcher(app, self.paths, roots[0] if roots else None, roots)
                except OSError:
                    pass
        if not any(a.kind in ("stream", "store", "addon") for a in apps):
            return

        def rewrite(installed: set[str]) -> None:
            for app in apps:
                if app.kind == "stream":
                    svc = streaming.service(app.id.split("-", 1)[1])
                elif app.kind == "store":
                    s = stores.store(app.id.split("-", 1)[1])
                    svc = s.service if s and not s.is_windows else None
                elif app.kind == "addon":
                    a = addons.addon(app.id.split("-", 1)[1])
                    svc = a.service if a and a.app else None
                else:
                    continue
                if svc is None:
                    continue
                have = streaming.detect(installed, (svc,))
                bx = streaming.BETTER_XCLOUD in app.options
                # Only rewrite when what it runs in is confirmed present: never downgrade a working
                # Edge/Chromium launcher to Chrome because flatpak list failed or came back empty.
                if streaming.needs(svc, have, bx) is not None:
                    continue
                try:
                    streaming.write_launcher(svc, self.paths, have, bx, app.kind,
                                             own_profile=streaming.OWN_PROFILE in app.options)
                except OSError:
                    pass

        self.run_worker(lambda _s: streaming.installed_apps(), rewrite, lambda _m: None, kind="launchers")

    # ── menu ─────────────────────────────────────────────────────────────

    def open_menu(self) -> None:
        if Sheet.current is not None:
            return

        def about() -> None:
            Sheet.ask(self, "Deckhand",
                      "Installs Windows programs and games on Steam Deck and adds them to your Steam library.\n\n"
                      f"Installed programs: {self.paths.prefixes}\nInstall logs: {self.paths.logs}", ("Close",),
                      facts=(("Deckhand", __version__, ""), ("SteamOS", core.steamos_version() or "Not found", ""),
                             ("Free space", core.human_size(core.free_space(self.paths.root)), "")))

        def any_saves() -> bool:
            return not self.busy_with_quietly("saves") and any(
                saves.has_saves(a) for a in self.library.load() if a.kind == "program" and a.prefix)

        deck = [("Check for updates", self.check_from_menu), ("Free up space", self.free_up_space),
                ("Install from a file", lambda: self.must_stay() or self.browse_installers())]
        if any_saves():
            deck.insert(2, ("Back up all saves", self.back_up_all_saves))
        steam = [("Add Deckhand to Steam", self.add_self_to_steam),
                 ("Remove duplicate shortcuts", self.remove_duplicates), ("SteamGridDB art", self.steamgriddb_menu)]
        if self._own_app_shortcuts():
            steam.append(("Refresh app art", self.refresh_app_art_now))
        own = [("Light look" if theme.SCHEME == "dusk" else "Dark look", self.switch_look),
               ("Turn off notifications" if updates.enabled(self.paths) else "Turn on notifications",
                self.toggle_update_notifications),
               ("About", about), ("Uninstall Deckhand", self.uninstall_self), ("Quit Deckhand", self.close)]
        items = [*deck, *steam, *own, ("Close", None)]
        choice = Sheet.ask(self, "Menu", "", tuple(t for t, _ in items), primary=0,
                           groups=(("Your Deck", len(deck)), ("Steam", len(steam)), ("Deckhand", len(own))))
        if 0 <= choice < len(items) and items[choice][1] is not None:
            items[choice][1]()

    # ── uninstalling ─────────────────────────────────────────────────────

    def uninstall(self, app: core.App, size: int | None = None) -> None:
        addon = addons.addon(app.id.removeprefix("addon-")) if app.kind == "addon" else None
        if addon is not None:
            self.uninstall_addon(addon)
            return
        if app.kind != "program":
            self.uninstall_linux_app(app)
            return
        extra = core.safe_extra_dirs(app)
        parts = ["the program and anything saved inside its Windows folder (many games keep their saves "
                 "there)"]
        parts += [f"its folder {breakable(d)}" for d in extra]
        in_use = bool(app.prefix) and core.prefix_in_use(Path(app.prefix))
        running = core.steam_is_running()
        if app.steam_appid and running:
            parts.append("its Steam artwork (Steam is open, so you'll remove the shortcut itself in Steam)")
        else:
            parts.append("its Steam shortcut and artwork" if app.steam_appid else "its shortcut")
        freed = f"This frees {core.human_size(size)}.\n\n" if size else ""
        text = (f"{app.name} is running: it's closed first.\n\n" if in_use else "") + freed
        text += "Deletes " + "; ".join(parts) + "."
        has_saves = saves.has_saves(app)
        buttons = ("Uninstall", "Back up saves, then uninstall", "Keep") if has_saves else ("Uninstall", "Keep")
        choice = Sheet.ask(self, f"Uninstall {app.name}?", text, buttons, primary=len(buttons) - 1, danger=(0,))
        if choice not in range(len(buttons) - 1):
            return
        back_up = has_saves and choice == 1
        app_id = self.deck.id_of(app)

        def run(_status) -> bool:
            if back_up:
                saves.backup(app, self.paths)
            return core.uninstall(app, self.paths)

        def finished(left_in_steam: bool) -> None:
            self.mine.forget(app.id)
            msg = f"{app.name} uninstalled"
            if size:
                msg += f" — freed {core.human_size(size)}"
            if back_up:
                msg += " (saves backed up)"
            self.flash(msg)
            self.gone(app_id)
            if left_in_steam:
                self.tell(msg, LEFT_IN_STEAM)

        def failed(message: str) -> None:
            self.mine.sizes.pop(app.id, None)  # (some of it may be gone: counted again)
            self.tell("Couldn't uninstall", message)

        # (Deleting a big game can take a while.)
        self.run_job(app_id, f"Uninstalling {app.name}…", run, finished, "uninstall", failed=failed)

    def _uninstall_in_background(self, app_id: str, name: str, work: Callable[[], bool], said: str = "",
                                 kind: str = "uninstall", after: Callable[[], None] = lambda: None,
                                 flatpak: str | None = "") -> None:
        """Uninstall a Linux app; `work` says whether its shortcut was left in Steam. `flatpak`: the Flathub app that
        goes (its own when not said, None when only its shortcut goes)."""
        def finished(left_in_steam: bool) -> None:
            self.flash(said or f"{name} uninstalled")
            if flatpak is None:
                self.changed()
            else:
                self.gone(versions.by_flatpak(flatpak) if flatpak else app_id, flatpak)
            if left_in_steam:
                self.tell(said or f"{name} uninstalled", LEFT_IN_STEAM)
            after()

        self.run_job(app_id, f"Uninstalling {name}…", lambda _s: work(), finished, kind,
                     f"Couldn't uninstall {name}")

    def remove_from_steam(self, app: core.App, app_id: str) -> None:
        """Take only the Steam shortcut of a Linux app away."""
        if self.busy_with("uninstall"):
            return
        if Sheet.ask(self, f"Remove {app.name} from Steam?", f"Its Steam shortcut and artwork go. {app.name} stays "
                     "installed.", ("Remove from Steam", "Keep"), primary=1, danger=(0,)) == 0:
            self._uninstall_in_background(app_id, app.name, lambda: core.uninstall(app, self.paths),
                                          f"{app.name} removed from Steam", flatpak=None)

    def uninstall_linux_app(self, app: core.App) -> None:
        """A store or streaming service: uninstall its app, or only remove it from Steam. A cloud service is a page in
        a browser: the browser goes only when that's asked for."""
        if self.busy_with("uninstall"):
            return
        app_id, have, apps = self.deck.id_of(app), self.deck.flatpaks, self.library.load()
        streaming.remember_ours(self.paths, apps, have)
        flatpak = streaming.runs(app, have)
        others = [a for a in streaming.used_by(flatpak, apps, have) if a.id != app.id] if flatpak else []
        what = streaming.app_name(flatpak) if flatpak else ""
        only_steam = (lambda: core.uninstall(app, self.paths), f"{app.name} removed")
        if not flatpak or others:
            if others:
                stays = f"{what} stays installed: {', '.join(a.name for a in others)} uses it too."
            else:
                svc = streaming.service(app.id.removeprefix("stream-")) if app.kind == "stream" else None
                store = stores.store(app.id.removeprefix("store-")) if app.kind == "store" else None
                own = streaming.local_copy(svc or store.service) if svc or store else None
                stays = (f"{app.name} itself didn't come from Flathub, so Deckhand can't uninstall it: delete "
                         f"{breakable(own)} yourself." if own else "What it ran in isn't on the Deck any more."
                         if have else "Flatpak didn't say what is installed, so its app stays if it's here.")
            if Sheet.ask(self, f"Remove {app.name}?", f"Removes its Steam shortcut and artwork. {stays}",
                         ("Remove", "Keep"), primary=1, danger=(0,)) == 0:
                self._uninstall_in_background(app_id, app.name, *only_steam, flatpak=None)
            return

        def both() -> bool:  # (the app first: if that fails, its shortcut is still there and works)
            streaming.uninstall_app(flatpak)
            streaming.forget_ours(self.paths, flatpak)
            return core.uninstall(app, self.paths)

        if flatpak in streaming.BROWSERS:
            choice = Sheet.ask(self, f"Remove {app.name}?", f"It opens in {what}, which nothing else in Deckhand uses. "
                               f"Remove only {app.name}, or uninstall {what} from the Deck too (keep it if you browse "
                               f"with it yourself).", ("Remove", "Remove both", "Keep"), primary=2, danger=(0, 1))
            if choice in (0, 1):
                self._uninstall_in_background(app_id, app.name, *(
                    only_steam if choice == 0 else (both, f"{app.name} removed and {what} uninstalled")),
                    flatpak=None if choice == 0 else flatpak)
            return
        keeps = ("The games you installed with it stay in its folders" if app.kind == "store" else
                 "Its settings and sign-ins stay")
        choice = Sheet.ask(self, f"Uninstall {app.name}?", f"Removes {what} from the Deck, with its Steam shortcut and "
                           f"artwork. {keeps} (~/.var/app/{flatpak}), in case you install it again.",
                           ("Uninstall", "Only the shortcut", "Keep"), primary=2, danger=(0, 1))
        if choice in (0, 1):
            self._uninstall_in_background(app_id, app.name, *((both,) if choice == 0 else only_steam),
                                          flatpak=flatpak if choice == 0 else None)

    def uninstall_addon(self, a: addons.Addon) -> None:
        """Uninstall an add-on."""
        if self.busy_with("addon"):
            return
        yours = addons.shortcut_of_yours(a)
        shortcut = (" The Steam shortcut you added yourself stays: remove it in Steam if you like." if yours else
                    " Its Steam shortcut goes too." if any(x.id == f"addon-{a.id}" for x in self.library.load())
                    else "")
        if Sheet.ask(self, f"Uninstall {a.name}?", f"Removes {a.name} from the Deck.{shortcut} {addons.keeps(a)}, in "
                     "case you install it again.", ("Uninstall", "Keep"), primary=1, danger=(0,)) != 0:
            return

        def after() -> None:
            left = addons.appimage(a)
            if left is not None:  # (the one its own installer made: ~/.local/opt/xodus-nexus)
                self.tell(f"{a.name} is still here", f"Its own installer put a copy in {breakable(left.parent)}. "
                          "Use that installer's uninstall script to remove it.")

        self._uninstall_in_background(a.id, a.name, lambda: addons.uninstall(a, self.paths), kind="addon", after=after)

    def uninstall_flatpak(self, flatpak: str) -> None:
        """Uninstall a Flathub app (and the Deckhand entries that run in it, which can't work without it)."""
        a = next((x for x in addons.ADDONS if x.app == flatpak), None)
        if a is not None:
            self.uninstall_addon(a)
            return
        if self.busy_with("uninstall"):
            return
        what = streaming.app_name(flatpak)
        users = self.deck.users(flatpak)
        also = (f" {', '.join(u.name for u in users)} stop{'s' if len(users) == 1 else ''} working without it, so "
                f"{'its Steam shortcut goes' if len(users) == 1 else 'their Steam shortcuts go'} too.") if users else ""
        if Sheet.ask(self, f"Uninstall {what}?", f"Removes {what} from the whole Deck.{also} Its settings and "
                     f"sign-ins stay in ~/.var/app/{flatpak}, in case you install it again (Discover can too).",
                     ("Uninstall", "Keep"), primary=1, danger=(0,)) != 0:
            return

        def work() -> bool:
            streaming.uninstall_app(flatpak)
            streaming.forget_ours(self.paths, flatpak)
            return any([core.uninstall(u, self.paths) for u in users])

        self._uninstall_in_background(versions.by_flatpak(flatpak), what, work)

    def switch_look(self) -> None:
        """Dusk ⇄ cloud, Arcadia's two schemes. Remembered; everything drawn from now on uses it."""
        look = "cloud" if theme.SCHEME == "dusk" else "dusk"
        theme.use(look)
        self.paths.remember(look=look)
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(theme.STYLE)
        for part in (self.top, self.hint_bar, self.app, self.progress):
            part.restyle()
        self.show_page_again()
        self.update()

    # ── free up space ────────────────────────────────────────────────────

    def free_up_space(self) -> None:
        # (an install, or a download for one, may be using what's in the downloads folder)
        if self.thread is not None or self.pending is not None or \
                any(self.busy_with_quietly(k) for k in ("store", "fix", "addon", "cleanup")):
            self.flash("Finish what's running first")
            return
        self.flash("Looking for leftovers…", ms=60_000)

        def run(_status) -> list[cleanup.Leftover]:
            items = cleanup.find(paths=self.paths)
            cleanup.name_games([i for i in items if i.kind == "compatdata"])
            return items

        self.run_worker(run, self._offer_cleanup, lambda m: Sheet.ask(self, "Free up space", m, ("Close",)),
                        kind="cleanup")

    def _offer_cleanup(self, items: list[cleanup.Leftover]) -> None:
        self.toast.hide()
        safe = [i for i in items if i.kind in ("shadercache", "download")]
        setups = [i for i in items if i.kind in ("compatdata", "common")]

        def total(xs) -> str:
            return core.human_size(sum(x.size for x in xs))

        def games(xs) -> str:
            return f"{len(xs)} game that isn't" if len(xs) == 1 else f"{len(xs)} games that aren't"

        lines = []
        caches = [i for i in safe if i.kind == "shadercache"]
        downloads = [i for i in safe if i.kind == "download"]
        if caches:
            lines.append(f"•  Shader caches of {games(caches)} installed: {total(caches)}. Safe to delete: Steam "
                         "builds them again if you reinstall a game.")
        if downloads:
            lines.append(f"•  Deckhand's leftover downloads: {total(downloads)}.")
        prefixes = [i for i in setups if i.kind == "compatdata"]
        folders = [i for i in setups if i.kind == "common"]

        def biggest(xs) -> str:
            return ", ".join(f"{i.name or f'app {i.appid}'} ({core.human_size(i.size)})" for i in xs[:4]) + \
                (", …" if len(xs) > 4 else "")
        if prefixes:
            lines.append(f"•  Windows setups (compatdata) of {games(prefixes)} installed: {total(prefixes)} — "
                         f"{biggest(prefixes)}. Games without Steam Cloud keep their saves in these.")
        if folders:
            lines.append(f"•  Folders Steam left in steamapps/common after uninstalling: {total(folders)} — "
                         f"{biggest(folders)}. A game may have kept saves or mods in its folder.")
        unfinished = core.orphan_prefixes(self.paths)
        if unfinished:
            lines.append(f"•  {len(unfinished)} unfinished install{'s' * (len(unfinished) != 1)}: first in My "
                         "apps.")
        groups = saves.backup_sets(self.paths)
        backups = [p for group in groups for p in group]
        older = [p for group in groups for p in group[1:]]
        backup_size = core.files_size(backups)
        older_size = core.files_size(older)
        if older:
            old_programs = sum(1 for group in groups if len(group) > 1)
            lines.append(f"•  Deckhand's save backups: {len(backups)} "
                         f"{'backup' if len(backups) == 1 else 'backups'} of {len(groups)} "
                         f"{'program' if len(groups) == 1 else 'programs'}: {core.human_size(backup_size)} "
                         f"(older ones: {len(older)} {'backup' if len(older) == 1 else 'backups'} of "
                         f"{old_programs} {'program' if old_programs == 1 else 'programs'}: "
                         f"{core.human_size(older_size)}).")
        if not safe and not setups and not older:
            Sheet.ask(self, "Free up space", "Nothing left over by uninstalled games was found." +
                      ("\n\n" + lines[0] if lines else ""), ("Close",))
            return
        choices: list[tuple[str, str, object]] = []
        danger: list[int] = []
        if safe:
            choices.append((f"Delete the safe ones ({total(safe)})", "leftovers", safe))
        if setups:
            danger.append(len(choices))
            choices.append((f"Delete all of it ({total(safe + setups)})", "leftovers", safe + setups))
        if older:
            danger.append(len(choices))
            n = len(older)
            choices.append((f"Delete older save backups ({n} {'file' if n == 1 else 'files'} · "
                            f"{core.human_size(older_size)})", "backups", older))
        choices.append(("Close", "", None))
        choice = Sheet.ask(self, "Free up space", "\n".join(lines), tuple(t for t, _k, _x in choices),
                           primary=len(choices) - 1, danger=tuple(danger))
        if not 0 <= choice < len(choices) or choices[choice][2] is None:
            return
        how, chosen = choices[choice][1], choices[choice][2]

        def done(freed: int) -> None:
            if how == "backups":
                n = sum(1 for p in chosen if not p.exists())
                self.flash(f"Deleted {n} {'file' if n == 1 else 'files'} — freed {core.human_size(freed)}", ms=5000)
            else:
                self.flash(f"Freed {core.human_size(freed)}", ms=5000)
            self.changed()

        def work(_status) -> int:
            if how == "backups":
                return saves.delete_backups(chosen)
            return cleanup.delete(chosen)

        self.run_worker(work, done,
                        lambda m: Sheet.ask(self, "Couldn't delete everything", m, ("Close",)), kind="cleanup")

    # ── save backups ─────────────────────────────────────────────────────

    def back_up_saves(self, app: core.App) -> None:
        if self.busy_with("saves"):
            return

        def finished(archive: Path | None) -> None:
            if archive is None:
                self.flash(f"No saves found in {app.name}'s Windows folder", ms=5000)
            else:
                self.flash(f"Saves backed up ({core.human_size(archive.stat().st_size)})", ms=5000)

        self.run_job(self.deck.id_of(app), "Backing up its saves…", lambda _s: saves.backup(app, self.paths), finished,
                     "saves", "Couldn't back up the saves")

    def back_up_all_saves(self) -> None:
        """☰ Menu → Back up all saves: back up each installed program that has saves, one after another in
        the background (the same backup as a program's own, keeping the newest five of each)."""
        if self.busy_with("saves"):
            return
        programs = [a for a in self.library.load() if a.kind == "program" and a.prefix]
        shown: list = []

        def say(text: str) -> None:
            while shown:
                self.toast.dismiss(shown.pop())
            shown.append(self.flash(text, ms=60_000))

        say("Backing up saves…")

        def run(status) -> tuple[int, int]:
            todo = [a for a in programs if saves.has_saves(a)]
            backed = size = 0
            for i, a in enumerate(todo, 1):
                status(f"Backing up saves…  {i} of {len(todo)}: {a.name}")
                archive = saves.backup(a, self.paths)
                if archive is not None:
                    backed += 1
                    try:
                        size += archive.stat().st_size
                    except OSError:
                        pass
            return backed, size

        def finished(result: tuple[int, int]) -> None:
            while shown:
                self.toast.dismiss(shown.pop())
            backed, size = result
            self.show_page_again()
            if backed:
                self.flash(f"Backed up saves for {backed} program{'s' * (backed != 1)} — {core.human_size(size)}",
                           ms=5000)
            else:
                self.flash("No installed program has saves to back up", ms=5000)

        def failed(message: str) -> None:
            while shown:
                self.toast.dismiss(shown.pop())
            Sheet.ask(self, "Couldn't back up the saves", message, ("Close",))

        self.run_worker(run, finished, failed, status=say, kind="saves")

    def restore_saves(self, app: core.App, then: Callable[[], None] = lambda: None) -> None:
        """Pick one of the program's backups and put its saves back."""
        found = saves.backups(self.paths, app.name)[:4]
        if not found or self.busy_with("saves"):
            return
        if core.prefix_in_use(Path(app.prefix)):
            Sheet.ask(self, app.name, f"{app.name} is running. Close it first (STEAM → Exit game).", ("Close",))
            return
        labels = [f"{time.strftime('%b %d, %Y  %H:%M', time.localtime(saves.created(b)))}  ·  "
                  f"{core.human_size(b.stat().st_size)}" for b in found]
        choice = Sheet.ask(self, f"Restore {app.name}'s saves?", "Puts the saves from a backup back into its Windows "
                           "folder, replacing the ones with the same names.", (*labels, "Cancel"),
                           primary=len(labels))
        if not 0 <= choice < len(found):
            return

        def finished(count: int) -> None:
            self.flash(f"Restored {count} file{'s' * (count != 1)} — play it from Steam", ms=5000)
            then()

        self.run_job(self.deck.id_of(app), "Putting its saves back…", lambda _s: saves.restore(app, found[choice]),
                     finished, "saves", "Couldn't restore the saves")

    # ── updates ──────────────────────────────────────────────────────────

    def check_for_updates(self) -> None:
        """Look for a newer Deckhand (the apps' updates: check_addon_updates)."""
        if self.update_check is not None:
            return
        t = UpdateCheckThread()
        t.result.connect(self.on_update_checked)
        t.finished.connect(t.deleteLater)
        t.finished.connect(self._update_check_over)
        self.update_check = t
        t.start()

    def _update_check_over(self) -> None:
        self.update_check = None
        self.show_page_again()

    def updates_checked_line(self) -> str:
        """When the update list was last checked, from the time every check keeps in state; "" before any."""
        try:
            at = float(self.paths.state().get("updates_checked_at") or 0)
        except (TypeError, ValueError):
            return ""
        return f"Checked {ago(at)}" if at > 0 else ""

    def updates_checking(self) -> bool:
        return self.update_check is not None or self.busy_with_quietly("addon-updates")

    def check_updates_again(self) -> None:
        """Check for updates: Home and My apps say "Checking…" until the answer is in."""
        if self.updates_checking():
            return
        if updater.self_path() is not None:
            self.check_for_updates()
        self.looked_up |= set(self.have)
        self.check_addon_updates()
        self.show_page_again()

    def check_from_menu(self) -> None:
        self.open_tab("mine")
        if self.stack.currentWidget() is self.mine:
            self.check_updates_again()

    def look_up_if_old(self) -> None:
        """My apps was opened: check for updates again when the last time is a while ago."""
        try:
            at = float(self.paths.state().get("updates_checked_at") or 0)
        except (TypeError, ValueError):
            at = 0.0
        if not self.looks_for_updates or self.updates_checking():
            return
        age, state = time.time() - at, self.paths.state()
        infos = [i for i in (self.info(i, state) for i in versions.catalog() if i in self.have) if not i.failed]
        # (Something set up since the last check isn't known of yet; and what wasn't offered then may be now.)
        new = {i.id for i in infos if i.state == versions.UNKNOWN} - self.looked_up
        if age > CHECK_AGAIN_AFTER or new or age > 300 and any(i.state == versions.LATER for i in infos):
            self.check_updates_again()

    def update_all(self) -> None:
        self.start_updates(list(self.waiting()))

    def on_update_checked(self, update: updater.Update | None, online: bool = True) -> None:
        if update is not None:
            self.update_info = update
        if update is not None or online:
            versions.remember_newest(self.paths, {"deckhand": update.version if update is not None else __version__})
        else:
            versions.remember_newest(self.paths, {}, {"deckhand": "GitHub couldn't be reached"})

    def remove_left_shortcuts(self) -> None:
        """Shortcuts that uninstalls left while Steam was open go now, if it's closed (core.PENDING_REMOVALS)."""
        if not core.pending_shortcut_removals(self.paths):
            return
        gone = core.remove_pending_shortcuts(self.paths)
        if gone:
            what = gone[0] if len(gone) == 1 else f"{len(gone)} shortcuts"
            self.flash(f"Removed {what} from your Steam library (uninstalled earlier)", 6000)
            self.changed()

    def keep_update_timer(self) -> None:
        """The background check (a systemd user timer): there when update notifications are on, gone when off."""
        exe = start.self_exe() if updater.self_path() is not None else None
        threading.Thread(target=updates.keep_timer, args=(self.paths, exe), daemon=True).start()

    def check_addon_updates(self) -> None:
        if any(getattr(w, "kind", "") == "addon-updates" for w in self.workers):
            return

        # (Deckhand's own update: check_for_updates.)
        def look(_s) -> tuple[list[updates.Found], updates.Report]:
            report = updates.Report()
            found = updates.check(self.paths, deckhand_sources=[], report=report, flathub=True)
            for told in (report.newest, report.failed):
                told.pop("deckhand", None)
            return found, report

        self.run_worker(look, lambda got: self.got_addon_updates(*got), lambda _m: self.show_page_again(),
                        kind="addon-updates")

    def got_addon_updates(self, found: list, report: updates.Report | None = None) -> None:
        # What couldn't be looked up this time keeps the update that was known.
        missed = report.failed if report is not None else {}
        found = found + [f for i, f in self.addon_updates.items() if i in missed and all(g.id != i for g in found)]
        mine = [f for f in updates.available(self.paths) if f.id == "deckhand"]
        updates.remember(self.paths, mine + found, report)
        self.addon_updates = {f.id: f for f in found}
        self.have = {**{f.id: f.current for f in found}, **self.have}  # (found before the versions were read)
        self.changed()

        def tell(title: str, _body: str) -> bool:
            self.flash(f"{title} · see My apps", 8000)
            return True

        updates.notify(self.paths, found, tell)  # (each version once, here or by the background check)

    def addon_updated(self, addon_id: str, version: str = "") -> None:
        """An app was just updated (or installed fresh): it's no longer waiting."""
        addons.remember_updated(self.paths, addon_id)
        if version:
            self.have = {**self.have, addon_id: version}
            versions.remember_newest(self.paths, {addon_id: version})
        if self.addon_updates.pop(addon_id, None) is not None:
            updates.forget(self.paths, addon_id)
        self.changed()

    def toggle_update_notifications(self) -> None:
        on = not updates.enabled(self.paths)
        self.paths.remember(update_notifications=on)
        self.keep_update_timer()
        self.flash("Update notifications on: Deckhand checks every few hours and tells you, in Game Mode too" if on
                   else "Update notifications off. My apps still shows updates when you open Deckhand", 6000)

    def start_updates(self, parts: list[str]) -> None:
        """Update Deckhand and/or the apps it updates itself, one after another on the update page. Deckhand goes last:
        it restarts once, when they are all done."""
        waiting = self.waiting()
        parts = [p for p in updates.run_order(parts) if p in waiting]
        if "deckhand" in parts and updater.self_path() is None:
            parts.remove("deckhand")
        if not parts or self.update_thread is not None:
            return
        if self.thread is not None or self.pending is not None:
            Sheet.ask(self, "Finish the install first", "Updates can start once the current install is done.",
                      ("Close",))
            return
        update = self.update_info if "deckhand" in parts else None
        state = self.paths.state()
        self.updating.reset([self.info(p, state) for p in parts], update.notes if update is not None else "")
        # (One app, from its own page: back there when it's updated.)
        self.update_from = self.app.app_id if self.stack.currentWidget() is self.app and len(parts) == 1 else ""
        self._start_update_run(UpdateRunThread(parts, update, updater.self_path() if update is not None else None,
                                               self.paths))
        self.go(self.updating)

    def _start_update_run(self, t: UpdateRunThread) -> None:
        t.part.connect(self.updating.on_part)
        t.part_done.connect(self.updating.on_part_done)
        t.phase.connect(self.updating.on_phase)
        t.status.connect(self.updating.on_status)
        t.progress.connect(self.updating.on_progress)
        t.percent.connect(self.updating.on_percent)
        t.done.connect(self.on_update_run_done)
        t.finished.connect(t.deleteLater)
        t.finished.connect(lambda: setattr(self, "update_thread", None))
        self.update_thread = t
        t.start()

    def cancel_update(self) -> None:
        if self.update_thread is not None:
            self.updating.cancel_btn.setEnabled(False)
            self.updating.status.setText("Cancelling…")
            self.update_thread.requestInterruption()
        else:
            self.leave_updating()

    def leave_updating(self) -> None:
        """Back to where the updates were started: an app's page, or My apps."""
        if self.update_from:
            self.app.load(self.update_from)
            self.go(self.app)
        else:
            self.tab = "home" if self.tab == "home" else "mine"
            self.go(self.tab_page())

    # Where the version of an app Deckhand downloads itself is noted, and what the download log calls it.
    DOWNLOADED = {"arcadia": ("arcadia_version", "Arcadia"), "nexus": ("nexus_version", "Nexus Launcher"),
                  "solstice": ("solstice_version", "Solstice"), "ge-proton": ("", "GE-Proton")}

    def on_update_run_done(self, result) -> None:
        """The run is over: its afterwards, and the page says what went in and which ones failed."""
        for part, got in result.parts.items():
            if not got.version:
                continue
            if part == "deckhand":  # (no longer waiting; the restart brings the new version)
                self.update_info = None
                updates.forget(self.paths, "deckhand")
                continue
            if part in self.DOWNLOADED:
                key, called = self.DOWNLOADED[part]
                if key:
                    self.paths.remember(**{key: got.version})
                core.record_download(self.paths, called, got.version, got.info)
            self.addon_updated(part, got.version)
            if got.app is not None:
                self._write_art(got.app, artwork.load_icon(got.app.icon))
        self.read_versions()
        if result.cancelled:
            self.leave_updating()
            done = [updates.label(p, g.version) for p, g in result.parts.items() if g.version]
            self.flash("Update cancelled" + (f" — {updates.joined(done)} {'was' if len(done) == 1 else 'were'} "
                                             "updated" if done else ""))
            return
        part, got = next(iter(result.parts.items()), ("", None))
        if self.update_from and part != "deckhand" and got is not None and got.version:
            self.leave_updating()
            self.flash(f"{updates.label(part, got.version)} is installed", ms=5000)
            return
        self.updating.on_run_done(result)

    def restart_after_update(self) -> None:
        target = updater.self_path()
        if target is None:
            return
        if self.nav:
            self.nav.stop()
        updater.restart(target)

    def uninstall_self(self) -> None:
        """Remove Deckhand itself (see selfremove). What it installed stays, and keeps working from Steam."""
        if self.must_stay():
            return
        from . import selfremove
        exe = updater.self_path()
        apps = self.library.load()
        kept = (f"\n\nWhat you installed with it stays and keeps working from Steam ({len(apps)} "
                f"{'thing' if len(apps) == 1 else 'things'}). To remove those too, uninstall them first, in "
                "My apps.") if apps else ""
        if Sheet.ask(self, "Uninstall Deckhand?", "Removes Deckhand, its app-menu entry, its update check and its "
                     f"Steam shortcut.{kept}", ("Uninstall Deckhand", "Keep"), primary=1, danger=(0,)) != 0:
            return
        result = selfremove.uninstall(exe)
        text = UNINSTALLED_TEXT
        if exe is None:
            text = "This Deckhand runs from source, so there was nothing to uninstall."
        if result.left_in_steam:
            text += "\n\n" + SHORTCUT_GOES
        Sheet.ask(self, "Deckhand uninstalled", text, ("Close Deckhand",))
        self.close()

    def add_self_to_steam(self) -> None:
        exe = updater.app_file() or Path.home() / ".local/bin/deckhand"
        if not exe.exists():
            Sheet.ask(self, "Add to Steam", "Install Deckhand with get.sh first.", ("Close",))
            return
        appid = core.find_shortcut(str(exe))
        if appid:
            self._say_art_refreshed(self._write_app_art(appid, "deckhand", if_changed=True))
            return
        sent = self.paths.state().get("self_steam_requested_at", 0)
        if sent and core.steam_is_running() and core.shortcuts_saved_at() < sent:
            if Sheet.ask(self, "Add to Steam", f"Deckhand was sent to Steam {ago(sent)}. Steam hasn't saved its "
                         "list of shortcuts since, so Deckhand can't check it yet — look in your library under "
                         "Non-Steam.\n\nOnly send it again if it's not there: otherwise you'll get a duplicate.",
                         ("Close", "Send again")) != 1:
                return
        if self.busy_with("steam"):
            return
        self.flash("Adding Deckhand to Steam…")
        started = time.time()

        def finished(result) -> None:
            appid, how = result
            if how == "requested":
                self.paths.remember(self_steam_requested_at=started)
            if how in ("live", "file", "requested"):
                self._write_app_art(appid, "deckhand")
            self.changed()
            done = {"live": "Deckhand is in your Steam library",
                    "file": "Deckhand will be in your Steam library when Steam starts",
                    "requested": "Deckhand was sent to Steam: look in your library under Non-Steam"}.get(how)
            if done is not None:
                self.flash(done, ms=6000)
                return
            Sheet.ask(self, "Add to Steam", "Steam didn't respond, so nothing was added.\n\n"
                      + close_steam_first("☰ Menu → Add Deckhand to Steam") if how == "unavailable" else
                      "No Steam account found on this device.", ("Close",))

        icon = artwork.install_app_icon() or ""
        self.run_worker(lambda _s: core.add_shortcut("Deckhand", str(exe), str(exe.parent), str(icon)), finished,
                        lambda m: Sheet.ask(self, "Couldn't add to Steam", m, ("Close",)), kind="steam")

    def auto_add_self_to_steam(self) -> None:
        """The first time Deckhand runs from its installed copy, put it in Steam by itself, so it is already there
        when you switch to Game Mode. Once only: if you remove it afterwards, you are not given it back. If Steam
        can't be reached it tries again next time."""
        if os.environ.get("DECKHAND_NO_AUTO_STEAM") or self.paths.state().get("self_auto_added"):
            return
        exe = start.self_exe()
        if exe is None or not core.steam_roots():  # (run from source, or no Steam here: nothing to do)
            return
        if core.find_shortcut(str(exe)):  # (it is there already, however it got there)
            self.paths.remember(self_auto_added=True)
            return
        if self.thread is not None or self.busy_with_quietly("steam"):
            return
        started = time.time()

        def finished(result) -> None:
            appid, how = result
            if how not in ("live", "file", "requested"):
                return  # (Steam didn't answer, or there is no account yet: try again next time)
            self.paths.remember(self_auto_added=True, **({"self_steam_requested_at": started}
                                                         if how == "requested" else {}))
            self._write_app_art(appid, "deckhand")
            self.flash({"live": "Deckhand is now in your Steam library, so you can open it in Game Mode.",
                        "file": "Deckhand will be in your Steam library when Steam starts.",
                        "requested": "Deckhand was sent to Steam. Look under Non-Steam in your library (restart Steam "
                                     "if it isn't there)."}[how], 6000)

        icon = artwork.install_app_icon() or ""
        self.run_worker(lambda _s: core.add_shortcut("Deckhand", str(exe), str(exe.parent), str(icon)), finished,
                        lambda _m: None, kind="steam")

    def refresh_app_art(self) -> None:
        """Once per Deckhand version, re-apply Deckhand's, Arcadia's and Solstice's own Steam art: make sure
        Deckhand's shortcut is in Steam again (adding it if it was removed) and refresh Arcadia's or Solstice's if
        installed and in Steam (including a shortcut the user made themselves). Silent when all is already in
        place."""
        if self.paths.state().get("app_art_version") == __version__:
            return
        exe = start.self_exe()
        if exe is None or not core.steam_roots():  # (run from source, or no Steam here: try again next time)
            return
        if self.thread is not None or self.busy_with_quietly("steam"):
            return
        appid = core.find_shortcut(str(exe))
        if appid:
            self._apply_app_art(appid)
            return
        sent = float(self.paths.state().get("self_steam_requested_at") or 0)
        if sent and core.steam_is_running() and core.shortcuts_saved_at() < sent:
            self._apply_app_art(core.shortcut_appid(f'"{exe}"', "Deckhand"))
            return
        if os.environ.get("DECKHAND_NO_AUTO_STEAM"):  # (the user turned the automatic shortcut off)
            self._apply_app_art(0)
            return
        started = time.time()

        def finished(result) -> None:
            appid_, how = result
            if how not in ("live", "file", "requested"):
                return  # (Steam didn't answer, or there is no account yet: try again next time)
            self.paths.remember(self_auto_added=True, **({"self_steam_requested_at": started}
                                                         if how == "requested" else {}))
            self._apply_app_art(appid_)

        icon = artwork.install_app_icon() or ""
        self.run_worker(lambda _s: core.add_shortcut("Deckhand", str(exe), str(exe.parent), str(icon)),
                        finished, lambda _m: None, kind="steam")

    def _apply_app_art(self, deckhand_appid: int) -> None:
        if deckhand_appid:
            self._write_app_art(deckhand_appid, "deckhand")
        arcadia = self._arcadia_appid()
        if arcadia:
            self._write_app_art(arcadia, "arcadia")
        solstice = self._solstice_appid()
        if solstice:
            self._write_app_art(solstice, "solstice")
        self.paths.remember(app_art_version=__version__)

    def _own_app_shortcuts(self) -> list[tuple[str, int]]:
        """Deckhand's, Arcadia's and Solstice's Steam shortcuts (by their art set), where they have one."""
        found: list[tuple[str, int]] = []
        exe = start.self_exe()
        if exe is not None:
            appid = core.find_shortcut(str(exe))
            if not appid:
                sent = float(self.paths.state().get("self_steam_requested_at") or 0)
                if sent and core.steam_is_running() and core.shortcuts_saved_at() < sent:
                    appid = core.shortcut_appid(f'"{exe}"', "Deckhand")
            if appid:
                found.append(("deckhand", appid))
        arcadia = self._arcadia_appid()
        if arcadia:
            found.append(("arcadia", arcadia))
        solstice = self._solstice_appid()
        if solstice:
            found.append(("solstice", solstice))
        return found

    def refresh_app_art_now(self) -> None:
        """☰ Menu → Refresh app art: write any missing or Deckhand-written images of Deckhand's, Arcadia's and
        Solstice's own art sets for every Steam user, leaving art the user or SteamGridDB added alone."""
        written: list[str] = []
        for key, appid in self._own_app_shortcuts():
            written += self._write_app_art(appid, key, if_changed=True)
        self._say_art_refreshed(written)

    def _say_art_refreshed(self, written: list[str]) -> None:
        if written:
            n = len(written)
            self.flash(f"Refreshed {n} image{'s' if n != 1 else ''}")
        else:
            self.flash("The art is already up to date")

    def open_files(self, files: list[str]) -> None:
        """Another launch (e.g. Open With in Desktop Mode) handed us an installer."""
        if self.isMinimized():
            self.showNormal()
        self.raise_()
        self.activateWindow()
        if files and not self.busy_page() and Sheet.current is None:
            self.confirm_install(Path(files[0]))

    # ── drag & drop, closing ─────────────────────────────────────────────

    def _dropped_installer(self, event) -> Path | None:
        urls = event.mimeData().urls() if event.mimeData().hasUrls() else []
        if len(urls) == 1 and urls[0].isLocalFile():
            p = Path(urls[0].toLocalFile())
            if p.suffix.lower() in core.INSTALLER_SUFFIXES + core.ARCHIVE_SUFFIXES:
                return p
        return None

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if not self.busy_page() and self._dropped_installer(event):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        p = self._dropped_installer(event)
        if p:
            self.confirm_install(p)

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.thread is not None:
            if Sheet.ask(self, "Quit?", "An install is running. Cancel it and quit?", ("Keep installing", "Quit"),
                         danger=(1,)) != 1:
                event.ignore()
                return
            self.thread.job.cancel()
            self.thread.wait(15000)
        elif self.pending is not None:
            if Sheet.ask(self, "Quit?", "The program is installed but not in Steam yet. You can finish later "
                         "from My apps.", ("Stay", "Quit"), primary=0) != 1:
                event.ignore()
                return
        self.closing = True
        # Let background jobs (adding to Steam, uninstalling, updating) finish: a QThread destroyed
        # mid-run takes the whole app down with it.
        if self.update_thread is not None:
            self.update_thread.requestInterruption()
        for t in [*self.workers, self.update_thread, self.update_check, self.mine.thread]:
            if t is not None:
                try:
                    t.wait(20000)
                except RuntimeError:  # already deleted
                    pass
        if self.nav:
            self.nav.stop()
        event.accept()


# Background jobs an install can start alongside: they only read, or touch what an install never does (opening an
# archive leads to an install; the others check what's installed, look for updates, rewrite launchers, fetch art or
# update Steam's shortcuts). Anything else — another install, an uninstall, a fix — makes it wait.
ALONGSIDE_INSTALL = frozenset({"unpack", "addon-updates", "launchers", "art", "better-xcloud", "steam", "protondb",
                               "versions"})
# Background jobs after which other apps, or other versions of them, are on the Deck.
CHANGES_APPS = frozenset({"addon", "store", "stream", "uninstall", "better-xcloud"})
CHECK_AGAIN_AFTER = 3600.0  # seconds: opening My apps checks for updates again when the last check is older


def read_deck(paths: core.Paths) -> tuple[dict[str, str], set[str]]:
    """What is on the Deck (this asks Flatpak and looks into files, so it runs in the background): every app of ours
    with its version, and the Flathub apps, plus "local:<id>" for a copy of one that came another way."""
    found = streaming.installed_versions()
    streaming.give_access_to_installed(set(found))
    services = [*streaming.SERVICES, *(s.service for s in stores.STORES if not s.is_windows)]
    return versions.on_deck(paths, flatpaks=found), streaming.detect(set(found), services)


def update_better_xcloud_cli(force: bool = False, out=print, fetch=None) -> int:
    """`deckhand --update-better-xcloud [--force]`: look for a newer Better xCloud and install it."""
    result = streaming.update_better_xcloud(force=force, fetch=fetch)
    if result.status != "skipped":
        out(result.message)
    return 0 if result.ok else 1


def add_arcadia_cli(out=print) -> int:
    """`deckhand --add-arcadia`: download Arcadia, the sister app, and set it up (menu entry, Steam shortcut)."""
    from PyQt6.QtGui import QGuiApplication

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    gui = QGuiApplication(sys.argv[:1])  # the artwork is painted
    try:
        out("Downloading Arcadia…")
        paths = core.Paths.default()
        version = addons.download_arcadia()
        addons.set_up_arcadia(paths)
        addons.remember_updated(paths, "arcadia")
    except (core.InstallError, OSError) as e:
        out(f"Couldn't set up Arcadia: {e}")
        return 1
    finally:
        del gui
    out(f"Arcadia {version} is installed in ~/Applications and added to Steam.")
    return 0


UNINSTALLED_TEXT = "Deckhand is uninstalled. To install it again, run its get.sh command (see its GitHub page)."
SHORTCUT_GOES = ("Its shortcut stays in your Steam library until Steam is next closed (Steam undoes changes made "
                 "while it's open); it's removed then, by itself.")


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    args = argv[1:]
    if "--version" in args:
        print(f"Deckhand {__version__}")
        return 0
    if "-h" in args or "--help" in args:
        print("usage: deckhand [INSTALLER.exe|.msi]\n"
              "       deckhand --update\n"
              "       deckhand --add-arcadia\n"
              "       deckhand --update-better-xcloud [--force]\n\n"
              "Opens Deckhand. Given an installer, asks to install it right away.\n"
              "--update downloads and installs the newest Deckhand.")
        return 0
    if "--check-updates" in args:  # the background check (a systemd user timer; see updates.py)
        return updates.run_check()
    if updates.FINISH_UNINSTALL in args:  # the same timer, after an uninstall while Steam was open (selfremove)
        from . import selfremove
        selfremove.finish()
        return 0
    if "--update" in args:
        return updater.cli_update(__version__)
    if "--update-better-xcloud" in args:  # run by the Xbox launcher before it starts the browser
        return update_better_xcloud_cli(force="--force" in args)
    if "--add-arcadia" in args:  # used by get.sh --with-arcadia: the same thing as Get apps → Arcadia
        return add_arcadia_cli()
    if "--install-icon" in args:  # used by get.sh: put the app icon where the desktop finds it
        from PyQt6.QtGui import QGuiApplication

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        gui = QGuiApplication(argv[:1])  # painting needs one
        ok = gui is not None and artwork.install_app_icon() is not None
        return 0 if ok else 1
    app = QApplication(argv[:1])
    app.setApplicationName("Deckhand")
    app.setDesktopFileName("deckhand")
    app.setWindowIcon(app_icon())
    from . import selfremove
    if selfremove.uninstalling():  # (opened from the shortcut an uninstall left in a running Steam)
        from PyQt6.QtWidgets import QMessageBox
        QMessageBox.information(None, "Deckhand", UNINSTALLED_TEXT + "\n\n" + SHORTCUT_GOES)
        return 0
    files = [str(Path(a).resolve()) for a in args if not a.startswith("-")]
    if SingleInstance.hand_off(files):
        print("Deckhand is already open — passed it on.")
        return 0
    app.setStyle("Fusion")
    theme.load_fonts()
    theme.use(core.Paths.default().state().get("look", "cloud"))
    app.setStyleSheet(theme.STYLE)
    win = MainWindow()
    instance = SingleInstance()
    instance.listen(win.open_files)
    if core.in_game_mode() or os.environ.get("DECKHAND_FULLSCREEN"):
        win.showFullScreen()
    else:
        win.show()
    if files:
        QTimer.singleShot(0, lambda: win.confirm_install(Path(files[0])))
    return app.exec()


class SingleInstance:
    """One Deckhand at a time: a second launch hands its installer to the open window.

    Two windows installing at once would race on the same records and prefixes."""

    NAME = f"deckhand-{os.getuid()}"

    def __init__(self) -> None:
        self.server: QLocalServer | None = None
        self.pending: dict[QLocalSocket, bytes] = {}

    @classmethod
    def hand_off(cls, files: list[str], name: str | None = None) -> bool:
        sock = QLocalSocket()
        sock.connectToServer(name or cls.NAME)
        if not sock.waitForConnected(500):
            return False
        sock.write(json.dumps(files).encode())
        sock.flush()
        sock.waitForBytesWritten(1000)
        sock.disconnectFromServer()
        return True

    def listen(self, on_files: Callable[[list[str]], None], name: str | None = None) -> None:
        name = name or self.NAME
        QLocalServer.removeServer(name)  # a stale socket from a crash
        self.server = QLocalServer()
        self.server.listen(name)

        def accept() -> None:
            while self.server.hasPendingConnections():
                sock = self.server.nextPendingConnection()
                self.pending[sock] = b""
                sock.readyRead.connect(lambda s=sock: self.pending.__setitem__(s, self.pending[s] + bytes(s.readAll())))
                sock.disconnected.connect(lambda s=sock: done(s))

        def done(sock: QLocalSocket) -> None:
            data = self.pending.pop(sock, b"") + bytes(sock.readAll())
            sock.deleteLater()
            try:
                files = [str(f) for f in json.loads(data.decode() or "[]")]
            except (ValueError, UnicodeDecodeError, TypeError):
                files = []
            on_files(files)

        self.server.newConnection.connect(accept)
