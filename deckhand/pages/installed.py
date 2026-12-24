"""What Deckhand installed, to uninstall things. Deliberately not a launcher: no Play here."""
from __future__ import annotations

from pathlib import Path
from typing import Callable

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QIcon, QPixmap
from PyQt6.QtWidgets import QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QProgressBar, QVBoxLayout, QWidget

from .. import addons, artwork, core, fixes, saves, streaming, versions
from ..widgets import VERSION_ROLE, Sheet, StatusLine, button, label
from .common import (page_header, KIND_LABEL, PAGE_MARGINS, Page, STEAM_STATE, ago, app_row_icon, badge_icon, glyph_icon,
                     on_choose, select_row, set_pill, version_cell)
from .threads import SizesThread

ORDERS = ("newest", "name", "size")  # Y cycles the order Installed programs is listed in
ORDER_LABEL = {"newest": "Newest first", "name": "A to Z", "size": "Largest first"}
SUBTITLE = "Pick one to fix it, back up its saves, uninstall it or add it back to Steam."
PINS = "installed_pins"  # ids of programs pinned to the top of the list


class InstalledPage(Page):
    """What Deckhand installed, to uninstall things. Deliberately not a launcher: no Play here."""

    title = "Installed programs"

    def __init__(self, win):
        super().__init__(win)
        self.order = self.win.paths.state().get("installed_order")
        if self.order not in ORDERS:
            self.order = ORDERS[0]  # (newest first, unless another order was chosen before)
        self.pins = self._state_pins()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*PAGE_MARGINS)
        lay.setSpacing(12)
        self.subtitle = page_header(lay, "installed", "Installed programs", f"{ORDER_LABEL[self.order]}  ·  {SUBTITLE}")
        # X opens the search (see x()): the list can grow to dozens of entries.
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search by name")
        self.search.setProperty("keyboard_title", "Find a program")
        self.search.textChanged.connect(lambda _text: self._apply_search())
        self._search_open = False  # (X opened the field, B closes it)
        self.search.hide()
        lay.addWidget(self.search)
        self.list = QListWidget()
        self.list.setIconSize(QSize(44, 44))
        on_choose(self.list, self._activate)
        lay.addWidget(self.list, 1)
        # Nothing installed yet: say so, and offer the two ways to start (takes the list's room meanwhile).
        self.empty = QWidget()
        box = QVBoxLayout(self.empty)
        box.setContentsMargins(0, 8, 0, 0)
        box.setSpacing(14)
        box.addWidget(label("Nothing installed with Deckhand yet. What you set up shows up here afterwards, to fix, "
                            "back up or remove.", "muted"))
        self.start_buttons = [button("Install a Windows program", "primary", lambda: win.switch_section("install")),
                              button("Browse game stores", "", lambda: win.switch_section("stores"))]
        for b in self.start_buttons:
            row = QHBoxLayout()
            row.addWidget(b)
            row.addStretch(1)
            box.addLayout(row)
        box.addStretch(1)
        lay.addWidget(self.empty, 1)
        # A search that finds nothing: say so where the list was, and how many entries are hidden.
        self.none = QWidget()
        none_box = QVBoxLayout(self.none)
        none_box.setContentsMargins(0, 8, 0, 0)
        self.none_text = label("", "muted")
        none_box.addWidget(self.none_text)
        none_box.addStretch(1)
        lay.addWidget(self.none, 1)
        self.none.hide()
        self.status = StatusLine()
        lay.addWidget(self.status)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.hide()
        lay.addWidget(self.bar)
        self.apps: dict[str, core.App] = {}
        self.sizes: dict[str, int] = {}
        self.versions: dict[str, str] = {}  # program id → the version its .exe carries ("" when it says none)
        self.steam: dict[str, str] = {}  # app id → core.steam_state
        self.leftovers: dict[str, Path] = {}  # "leftover:<folder>" → prefix of an unfinished install
        self.flatpaks: dict[str, str] = {}  # "flatpak:<id>" → a Flathub app on the Deck without an entry of its own
        self.appimages: dict[str, addons.Addon] = {}  # "addon:<id>" → the same for Arcadia, Nexus and Solstice
        self.thread: SizesThread | None = None
        self._update_subtitle()

    def refresh(self) -> None:
        picked = self.list.currentItem()
        picked = picked.data(Qt.ItemDataRole.UserRole) if picked is not None else None
        apps = sorted(self.win.library.load(), key=lambda a: a.installed_at,
                      reverse=True)  # streaming services, stores and add-ons are listed too
        self.apps = {a.id: a for a in apps}
        roots, running = core.steam_roots(), core.steam_is_running()
        entries = core.steam_shortcuts(roots)  # read Steam's list once per refresh
        self.steam = {a.id: core.steam_state(a, roots, running, entries) for a in apps}
        rows = []
        for app in apps:
            it = QListWidgetItem(self._text(app))
            icon = artwork.load_icon(app.icon)
            it.setIcon(QIcon(QPixmap.fromImage(icon)) if icon is not None
                       else badge_icon(app.name, artwork.accent_color(app.name).name()))
            it.setData(Qt.ItemDataRole.UserRole, app.id)
            it.setData(VERSION_ROLE, self._version(app))
            state = self.steam.get(app.id, "out")
            set_pill(it, STEAM_STATE[state], "done" if state == "in" else "todo")
            rows.append(it)
        busy = self.win.pending.compat_dir if self.win.pending else None
        self.leftovers = {f"leftover:{d.name}": d for d in core.orphan_prefixes(self.win.paths) if d != busy}
        for key, d in self.leftovers.items():
            it = QListWidgetItem(self._leftover_text(key))
            it.setIcon(glyph_icon("disc"))
            it.setData(Qt.ItemDataRole.UserRole, key)
            set_pill(it, "Unfinished", "busy")
            rows.append(it)
        # Apps with no entry of their own (a tool, or one whose Steam shortcut was removed) are installed all the same.
        self.flatpaks = {f"flatpak:{i}": i for i in streaming.unlisted(self.win.paths, apps, streaming.installed_apps())}
        self.appimages = {f"addon:{a.id}": a for a in addons.ADDONS
                          if f"addon-{a.id}" not in self.apps and addons.appimage(a) is not None}
        for key, what in {**self.flatpaks, **self.appimages}.items():
            app_id, name, site = (what.id, what.name, what.site) if isinstance(what, addons.Addon) else (
                versions.by_flatpak(what) or what, streaming.app_name(what), "Flathub")
            browser = what in streaming.BROWSERS
            it = QListWidgetItem(f"{name}\nFrom {site}" + ("  ·  Nothing in Deckhand uses it now" if browser else ""))
            it.setIcon(app_row_icon(app_id))
            it.setData(Qt.ItemDataRole.UserRole, key)
            if versions.tracked(app_id) is not None:
                it.setData(VERSION_ROLE, version_cell(self.win.info(app_id)))
            runs = str(addons.appimage(what)) if isinstance(what, addons.Addon) else what
            in_steam = any(runs in f"{e.get('Exe', '')} {e.get('LaunchOptions', '')}" for _cfg, e in entries)
            set_pill(it, "Not used" if browser else STEAM_STATE["in" if in_steam else "out"],
                     "done" if in_steam and not browser else "todo")
            rows.append(it)
        self.list.clear()
        for it in self._ordered(rows):
            self.list.addItem(it)
        if picked is not None:
            select_row(self.list, picked)  # (the entry that was picked stays picked)
        if self.list.currentRow() < 0 and self.list.count():
            self.list.setCurrentRow(0)
        if not self._anything():
            self._close_search(focus=False)  # (nothing installed: nothing to search)
        self._apply_search()
        if self.thread is not None:
            self.thread.requestInterruption()  # it clears self.thread when it's done; never touch a dead one
        t = SizesThread([(a.id, core.app_paths(a)) for a in apps if a.kind == "program" and a.id not in self.sizes]
                        + [(k, [d]) for k, d in self.leftovers.items() if k not in self.sizes],
                        {a.id: Path(a.exe) for a in apps if a.kind == "program" and a.id not in self.versions})
        t.size.connect(self._on_size)
        t.version.connect(self._on_version)
        t.finished.connect(lambda t=t: self._size_thread_done(t))
        self.thread = t
        t.start()

    def _anything(self) -> bool:
        return bool(self.apps or self.leftovers or self.flatpaks or self.appimages)

    def _size_thread_done(self, t: SizesThread) -> None:
        if self.thread is t:
            self.thread = None
            if self.order == "size" and not t.isInterruptionRequested():
                self._resort()  # (the rest of the sizes are in: largest first again)
        self._update_subtitle()
        t.deleteLater()

    def _state_pins(self) -> set[str]:
        for key in (PINS, "pinned_programs", "pinned"):
            raw = self.win.paths.state().get(key)
            if isinstance(raw, list):
                return {str(p) for p in raw if isinstance(p, str)}
        return set()

    def _is_pinned(self, it: QListWidgetItem) -> bool:
        key = it.data(Qt.ItemDataRole.UserRole)
        app = self.apps.get(key)
        return key in self.pins and app is not None and app.kind == "program"

    def _ordered(self, rows: list[QListWidgetItem]) -> list[QListWidgetItem]:
        """Pinned programs first A to Z, then the rest in the chosen order (name or size)."""
        pinned = sorted((it for it in rows if self._is_pinned(it)), key=lambda it: self._name(it).casefold())
        rows = [it for it in rows if not self._is_pinned(it)]
        if self.order == "name":
            return pinned + sorted(rows, key=lambda it: self._name(it).casefold())
        if self.order == "size":
            return pinned + sorted(rows, key=lambda it: (it.data(Qt.ItemDataRole.UserRole) not in self.sizes,
                                                         -self.sizes.get(it.data(Qt.ItemDataRole.UserRole), 0)))
        return pinned + rows  # (newest first: as they were built)

    def _resort(self) -> None:
        """List the rows in the chosen order again, the picked entry staying picked."""
        picked = self.list.currentItem()
        picked = picked.data(Qt.ItemDataRole.UserRole) if picked is not None else None
        rows = [self.list.takeItem(0) for _ in range(self.list.count())]
        for it in self._ordered(rows):
            self.list.addItem(it)
        if picked is not None:
            select_row(self.list, picked)
        self._apply_search()

    def _text(self, app: core.App, backups: list[Path] | None = None) -> str:
        where = STEAM_STATE[self.steam.get(app.id, "out")]
        if app.kind != "program":
            return f"{app.name}\n{KIND_LABEL[app.kind]}  ·  Added {ago(app.installed_at)}  ·  {where}"
        size = core.human_size(self.sizes[app.id]) if app.id in self.sizes else "…"
        proton = app.runtime_name or "Proton"
        pin = "Pinned  ·  " if app.id in self.pins else ""
        text = f"{app.name}\n{pin}Installed {ago(app.installed_at)}  ·  {size}  ·  {proton}  ·  {where}"
        if backups is None:
            backups = saves.backups(self.win.paths, app.name)
        line = self._saves_line(backups)
        return text + (f"\n{line}" if line else "")

    @staticmethod
    def _saves_line(backups: list[Path]) -> str:
        """A program's save backups on one line (count, newest and room they take), or "" with none."""
        if not backups:
            return ""
        n = len(backups)
        return (f"{n} save backup{'s' if n != 1 else ''}  ·  newest {ago(saves.created(backups[0]))}  ·  "
                f"{core.human_size(core.files_size(backups))}")

    def refresh_saves(self, app_id: str | None = None) -> None:
        """The save backups line on the rows after a backup changed (one program, or every program)."""
        for i in range(self.list.count()):
            it = self.list.item(i)
            key = it.data(Qt.ItemDataRole.UserRole)
            if app_id is not None and key != app_id:
                continue
            app = self.apps.get(key)
            if app is not None and app.kind == "program":
                it.setText(self._text(app))

    def _toggle_pin(self, app: core.App) -> None:
        if app.id in self.pins:
            self.pins.discard(app.id)
            self.win.flash(f"{app.name} unpinned")
        else:
            self.pins.add(app.id)
            self.win.flash(f"{app.name} pinned to the top")
        self.win.paths.remember(**{PINS: sorted(self.pins)})
        self.refresh()

    def forget_pin(self, app_id: str) -> None:
        """An uninstalled program's pin goes too."""
        if app_id in self.pins:
            self.pins.discard(app_id)
            self.win.paths.remember(**{PINS: sorted(self.pins)})

    def _leftover_text(self, key: str) -> str:
        d = self.leftovers[key]
        name = core.load_install_info(d).get("name") or d.name
        size = core.human_size(self.sizes[key]) if key in self.sizes else "…"
        return f"{name}\nUnfinished install  ·  {size}  ·  Not in Steam"

    def _on_size(self, key: str, size: int) -> None:
        self.sizes[key] = size
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.data(Qt.ItemDataRole.UserRole) != key:
                continue
            if key in self.apps:
                it.setText(self._text(self.apps[key]))
            elif key in self.leftovers:
                it.setText(self._leftover_text(key))
        self._update_subtitle()

    def _version(self, app: core.App) -> tuple[str, str, str] | None:
        """What its row says about its version: a program's own, or an app's of Deckhand's with the newest."""
        if app.kind == "program":
            return (self.versions[app.id], "Version", "") if self.versions.get(app.id) else None
        info = self.win.info(app.id.split("-", 1)[-1])
        return version_cell(info) if info.have or info.state == "update" else None

    def _on_version(self, key: str, version: str) -> None:
        self.versions[key] = version
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.data(Qt.ItemDataRole.UserRole) == key and key in self.apps:
                it.setData(VERSION_ROLE, self._version(self.apps[key]))
                it.setText(self._text(self.apps[key]))

    def _update_subtitle(self) -> None:
        """The line under the title: the order, the entries shown and how much room they take (… while counted)."""
        shown, total, counting = 0, 0, False
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.isHidden():
                continue
            shown += 1
            key = it.data(Qt.ItemDataRole.UserRole)
            if key in self.sizes:
                total += self.sizes[key]
            elif key in self.leftovers or (key in self.apps and self.apps[key].kind == "program"):
                counting = True
        room = "…" if counting else core.human_size(total)
        self.subtitle.setText(f"{ORDER_LABEL[self.order]}  ·  {shown} {'entry' if shown == 1 else 'entries'}  ·  "
                              f"{room}  ·  {SUBTITLE}")

    @staticmethod
    def _name(item: QListWidgetItem) -> str:
        """An entry's name: the first line of its row (a program's, a store's, an unfinished install's)."""
        return item.text().split("\n", 1)[0]

    def _apply_search(self) -> None:
        """Show only the entries whose name matches the search; with no match, say so and how many are hidden."""
        text = self.search.text().strip() if self._search_open else ""
        total, matches, first = 0, 0, -1
        for i in range(self.list.count()):
            it = self.list.item(i)
            total += 1
            match = not text or text.casefold() in self._name(it).casefold()
            it.setHidden(not match)
            # (the D-pad would land on a hidden row otherwise: it can't be picked, so it's passed over)
            it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable if match
                        else Qt.ItemFlag.ItemIsEnabled)
            if match:
                first = i if first < 0 else first
                matches += 1
        installed = self._anything()
        self.list.setVisible(installed and matches > 0)
        self.empty.setVisible(not installed)  # (only for nothing installed, never for a search that found nothing)
        self.none.setVisible(installed and matches == 0 and bool(text))
        if matches:
            row = self.list.currentRow()
            if row < 0 or self.list.item(row).isHidden():
                self.list.setCurrentRow(first)
        if installed and matches == 0 and text:
            self.none_text.setText(f"Nothing matches “{text}”\n{total} {'entry' if total == 1 else 'entries'} hidden")
        self._update_subtitle()

    def _activate(self, item: QListWidgetItem) -> None:
        key = item.data(Qt.ItemDataRole.UserRole)
        if key in self.leftovers:
            self.win.leftover_chosen(self.leftovers[key], self.sizes.get(key))
            return
        if key in self.flatpaks:
            self.win.uninstall_flatpak(self.flatpaks[key])
            return
        if key in self.appimages:
            self.win.uninstall_addon(self.appimages[key])
            return
        app = self.apps.get(key)
        if app is None or self.win.busy_with("uninstall") or self.win.busy_with("fix"):
            return
        state = self.steam.get(app.id, "out")
        actions: list[tuple[str, Callable | None]] = []
        if state == "in":
            text = "It's in your Steam library: play it from there."
        elif state == "sent":
            text = (f"Deckhand sent this to Steam {ago(app.steam_requested_at)}. Steam hasn't saved its list of "
                    "shortcuts since, so Deckhand can't check it yet — look in your library under Non-Steam.\n\n"
                    "Only send it again if it's not there: otherwise you'll get a duplicate.")
            actions.append(("Send to Steam again", lambda: self.win.add_to_steam(app)))
        else:
            text = f"{'This program' if app.kind == 'program' else app.name} isn't in your Steam library."
            actions.append(("Add to Steam", lambda: self.win.add_to_steam(app)))
        uninstall = len(actions)
        if app.kind == "program":
            backups = saves.backups(self.win.paths, app.name)
            item.setText(self._text(app, backups))  # (the row's save backups line is up to date)
            line = self._saves_line(backups)
            if line:
                text += f"\n\n{line}"
            actions += [("Uninstall", lambda: self.win.uninstall(app, self.sizes.get(app.id))),
                        ("Fix it: install what it's missing", lambda: self._fix(app)),
                        *([("Proton version", lambda: self._choose_proton(app))] if app.runtime_kind == "proton" else []),
                        ("Back up saves", lambda: self.win.back_up_saves(app))]
            if backups:
                actions.append(("Restore saves", lambda: self.win.restore_saves(app)))
            files = self._installer_files(app)
            if files:
                actions.append((f"Delete installer  ({core.human_size(core.files_size(files))})",
                                lambda: self._delete_installer(app)))
            actions.append(("Unpin" if app.id in self.pins else "Pin to top", lambda: self._toggle_pin(app)))
        else:
            actions.append((streaming.remove_word(app), lambda: self.win.uninstall(app)))
        actions.append(("Close", None))
        choice = Sheet.ask(self, app.name, text, tuple(t for t, _f in actions), primary=len(actions) - 1,
                           danger=(uninstall,))
        if 0 <= choice < len(actions) and actions[choice][1] is not None:
            actions[choice][1]()

    def _installer_files(self, app: core.App) -> list[Path]:
        """The setup the program was installed from, if it's still on the Deck, and its .bin parts."""
        if not app.installer or not Path(app.installer).is_file():
            return []
        return [f for f in core.installer_files(Path(app.installer)) if f.exists()]

    def _delete_installer(self, app: core.App) -> None:
        files = self._installer_files(app)
        if not files:
            return
        names = "\n".join(f"• {f.name}" for f in files[:6]) + ("\n…" if len(files) > 6 else "")
        if Sheet.ask(self, "Delete the installer?", f"{app.name} stays installed. This deletes:\n{names}",
                     ("Delete", "Keep"), primary=1, danger=(0,)) != 0:
            return
        freed = core.delete_files(files)
        self.win.flash(f"Freed {core.human_size(freed)}")
        self.win.refresh_space()

    def _choose_proton(self, app: core.App) -> None:
        """Run the program with another Proton (GE-Proton, Experimental, an older one): its launcher is rewritten."""
        protons = [r for r in core.find_runtimes(include_system_wine=False) if r.is_proton][:8]
        if not protons:
            Sheet.ask(self, "Proton version", "No Proton is installed. Install Proton Experimental from Steam, or "
                      "GE-Proton from Tools.", ("Close",))
            return
        labels = [f"{r.name}  (now)" if r.path == app.runtime_path else r.name for r in protons]
        now = next((i for i, r in enumerate(protons) if r.path == app.runtime_path), len(protons))
        choice = Sheet.ask(self, f"Proton for {app.name}", f"{app.name} runs with {app.runtime_name or 'Proton'}. "
                           "A newer one usually works better; going back to an older one can upset a program's "
                           "Windows setup.", (*labels, "Cancel"), primary=now)
        if not 0 <= choice < len(protons) or protons[choice].path == app.runtime_path:
            return
        rt = protons[choice]
        app.runtime_name, app.runtime_kind, app.runtime_path = rt.name, rt.kind, rt.path
        roots = core.steam_roots()
        try:
            core.write_launcher(app, self.win.paths, roots[0] if roots else None, roots)
        except OSError as e:
            Sheet.ask(self, "Couldn't change it", str(e), ("Close",))
            return
        self.win.library.upsert(app)
        self.win.flash(f"{app.name} now runs with {rt.name}", ms=5000)
        self.refresh()

    def _fix(self, app: core.App) -> None:
        """Install a runtime the program is missing into its prefix."""
        available = fixes.available(app)
        done = {o.split(":", 1)[1] for o in app.options if o.startswith("fixed:")}
        text = ("If it won't start, or says a file is missing (MSVCP140.dll, d3dx9_43.dll, a .NET version…), install "
                "what it needs into its own Windows setup. Deckhand downloads Microsoft's installers for it.\n\n"
                + "\n".join(f"•  {f.name}: {f.blurb}" + ("  (installed)" if f.id in done else "") for f in available))
        choice = Sheet.ask(self, f"Fix {app.name}", text, (*(f.name for f in available), "Cancel"),
                           primary=len(available))
        if not 0 <= choice < len(available):
            return
        fix = available[choice]
        self.status.setText(f"Installing {fix.name} for {app.name}…")

        def finished(_result) -> None:
            self.status.setText("")
            self.show_progress(None)
            self.win.flash(f"{fix.name} installed for {app.name} — try it again from Steam", ms=6000)

        def failed(message: str) -> None:
            self.status.setText("")
            self.show_progress(None)
            if message == "NO_RUNTIME":
                message = "No Proton is installed any more. Install Proton Experimental from Steam, then try again."
            head, _, rest = message.partition("\n\n")
            Sheet.ask(self, f"Couldn't install {fix.name}", head, ("Close",), detail=rest)

        self.win.run_worker(lambda status: fixes.apply(fix, app, self.win.paths, status), finished, failed,
                            status=self.status.setText, kind="fix", progress=self.show_progress)

    def enter(self) -> None:
        self.refresh()
        if self._search_open:
            target = self.search  # (the search stays open: keep typing)
        else:
            target = self.list if self.list.isVisible() else self.start_buttons[0]
        target.setFocus()

    def x(self) -> None:
        """X: search the list. In Game Mode Steam's own keyboard comes up, as it does for any text box."""
        if not self._anything():  # (nothing installed: nothing to search)
            return
        self._search_open = True
        self.search.show()
        self.search.setFocus()
        self.win.edit_text_with_keyboard(self.search)

    def y(self) -> None:
        """Y: list Installed programs in the next order: newest first, A to Z, largest first."""
        if not self._anything():  # (nothing installed: nothing to sort)
            return
        self.order = ORDERS[(ORDERS.index(self.order) + 1) % len(ORDERS)]
        self.win.paths.remember(installed_order=self.order)
        self.refresh()

    def _close_search(self, focus: bool = True) -> None:
        """The field goes and the search is cleared, so every entry is listed again."""
        if not self._search_open:
            return
        self._search_open = False
        self.search.hide()
        self.search.clear()  # (textChanged lists them all again)
        if focus:
            (self.list if self.list.isVisible() else self.start_buttons[0]).setFocus()

    def back(self) -> None:
        if self._search_open:
            self._close_search()
            return
        self.win.go_hub()

    def hints(self):
        if self._search_open:
            return self.with_paging([("A", "Select", self.win.nav_activate), ("B", "Close", self.back),
                                     ("Y", "Sort", self.y), ("☰", "Menu", self.win.open_menu)])
        hints = [("A", "Select", self.win.nav_activate), ("B", "Back", self.back)]
        if self._anything():  # (nothing installed: nothing to search or sort)
            hints += [("X", "Search", self.x), ("Y", "Sort", self.y)]
        return self.with_paging([*hints, ("☰", "Menu", self.win.open_menu)])
