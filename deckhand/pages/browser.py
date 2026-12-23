"""A controller-friendly file browser (the desktop file dialog is awkward with a gamepad)."""
from __future__ import annotations

import time
from pathlib import Path
from typing import Callable

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QHBoxLayout, QListWidget, QListWidgetItem, QVBoxLayout

from .. import core
from ..widgets import ElideLabel, button, label
from .common import PAGE_MARGINS, Searchable, ago, glyph_icon, on_choose

ORDERS = ("name", "newest", "size")  # Y cycles how Browse files lists folders and files
ORDER_LABEL = {"name": "A to Z", "newest": "Newest first", "size": "Largest first"}


class BrowserPage(Searchable):
    """A controller-friendly file browser (the desktop file dialog is awkward with a gamepad)."""

    title = "Browse"

    def __init__(self, win):
        super().__init__(win)
        self.order = self.win.paths.state().get("browse_order")
        if self.order not in ORDERS:
            self.order = ORDERS[0]  # (A to Z, unless another order was chosen before)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*PAGE_MARGINS)
        lay.setSpacing(12)
        self.heading = label("Choose an installer", "h1")
        lay.addWidget(self.heading)
        self.where = ElideLabel(obj="muted")
        lay.addWidget(self.where)
        self.order_line = label(ORDER_LABEL[self.order], "muted")
        lay.addWidget(self.order_line)
        self.places = QHBoxLayout()
        self.places.setSpacing(10)
        lay.addLayout(self.places)
        self.list = QListWidget()
        self.list.setIconSize(self.list.iconSize() * 1.6)
        on_choose(self.list, self._activate)
        lay.addWidget(self.list, 1)
        self.add_search(lay)
        self.cwd = Path.home()
        self.roots: list[Path] = []
        self.suffixes: tuple[str, ...] = core.INSTALLER_SUFFIXES
        self.on_pick: Callable[[Path], None] = lambda p: None
        self.on_back: Callable[[], None] = win.go_home
        self.icon_dir, self.icon_file, self.icon_up = glyph_icon("folder"), glyph_icon("download"), glyph_icon("up")
        self.has_up = False  # whether the list starts with the "Up one folder" row

    def open(self, heading: str, places: list[tuple[str, Path]], suffixes: tuple[str, ...],
             on_pick: Callable[[Path], None], on_back: Callable[[], None], start: Path | None = None) -> None:
        self._close_search()  # (a new browse lists every folder and file again)
        self.heading.setText(heading)
        self.suffixes, self.on_pick, self.on_back = suffixes, on_pick, on_back
        places = [(n, p) for n, p in places if p.is_dir()]
        self.roots = [p for _n, p in places]
        while self.places.count():
            it = self.places.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        for name, path in places:
            self.places.addWidget(button(name, slot=lambda p=path: self.show_dir(p)))
        self.places.addStretch(1)
        self.show_dir(start if start and start.is_dir() else (self.roots[0] if self.roots else Path.home()))

    def show_dir(self, path: Path) -> None:
        self.cwd = path
        self.where.setText(str(path))
        self.list.clear()
        self.has_up = path not in self.roots and path.parent != path
        if self.has_up:
            it = QListWidgetItem(self.icon_up, "Up one folder")
            it.setData(Qt.ItemDataRole.UserRole, str(path.parent))
            self.list.addItem(it)
        try:
            entries = sorted(path.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            entries = []
        dirs = [e for e in entries if e.is_dir() and not e.name.startswith(".")]
        files = [e for e in entries if e.is_file() and e.name.lower().endswith(self.suffixes)]
        bins = [e for e in entries if e.name.lower().endswith(".bin")]
        sizes = {f: core.files_size(core.installer_files(f, bins)) for f in files}
        whens = {f: self._downloaded(f) for f in files}
        files = self._ordered(files, sizes)
        self.order_line.setText(ORDER_LABEL[self.order])
        for d in dirs:
            it = QListWidgetItem(self.icon_dir, d.name)
            it.setData(Qt.ItemDataRole.UserRole, str(d))
            self.list.addItem(it)
        for f in files:
            size = core.human_size(sizes[f])
            when = whens[f]
            it = QListWidgetItem(self.icon_file, f"{f.name}     {size} · {when}")
            it.setData(Qt.ItemDataRole.UserRole, str(f))
            it.setToolTip(f"{f.name}  ·  Downloaded {when}")
            self.list.addItem(it)
        if not dirs and not files:
            it = QListWidgetItem("Nothing to pick in this folder")
            it.setFlags(Qt.ItemFlag.NoItemFlags)
            self.list.addItem(it)
        # Start on the first real entry rather than "Up one folder".
        self.list.setCurrentRow(1 if self.has_up and (dirs or files) else 0)
        self._apply_search()
        self.list.setFocus()

    def _downloaded(self, path: Path) -> str:
        """When a setup file was downloaded: "today" for one from today, else how long ago."""
        try:
            when = path.stat().st_mtime
        except OSError:
            return "today"
        if time.localtime(when)[:3] == time.localtime()[:3]:
            return "today"
        return ago(when)

    def _ordered(self, files: list[Path], sizes: dict[Path, int]) -> list[Path]:
        """The files in the chosen order: A to Z, newest first or largest first (folders stay A to Z above)."""
        def mtime(p: Path) -> float:
            try:
                return p.stat().st_mtime
            except OSError:
                return 0.0

        if self.order == "newest":
            return sorted(files, key=lambda p: (-mtime(p), p.name.lower()))
        if self.order == "size":
            return sorted(files, key=lambda p: (-sizes.get(p, 0), p.name.lower()))
        return sorted(files, key=lambda p: p.name.lower())

    def y(self) -> None:
        """Y: list the folders and files in the next order: A to Z, newest first, largest first."""
        picked = self.list.currentItem()
        picked = picked.data(Qt.ItemDataRole.UserRole) if picked is not None and not picked.isHidden() else None
        self.order = ORDERS[(ORDERS.index(self.order) + 1) % len(ORDERS)]
        self.win.paths.remember(browse_order=self.order)
        self.show_dir(self.cwd)
        if picked is not None:
            for i in range(self.list.count()):
                it = self.list.item(i)
                if it.data(Qt.ItemDataRole.UserRole) == picked and not it.isHidden():
                    self.list.setCurrentRow(i)
                    break
        if self._search_open:
            self.search.setFocus()

    def _apply_search(self) -> None:
        """X's search: only the folders and files whose name matches (ignoring case) are listed; "Up one folder"
        stays first when it's shown, an empty folder still says there is nothing to pick, and a search that finds
        nothing says so and how many entries are hidden."""
        text = self.search.text().strip() if self._search_open else ""
        total = matches = 0
        first = -1
        for i in range(self.list.count()):
            it = self.list.item(i)
            if (i == 0 and self.has_up) or not it.data(Qt.ItemDataRole.UserRole):
                continue  # ("Up one folder", and the "Nothing to pick in this folder" line: neither is an entry)
            total += 1
            name = Path(str(it.data(Qt.ItemDataRole.UserRole))).name
            match = not text or text.casefold() in name.casefold()
            it.setHidden(not match)
            # (the D-pad would land on a hidden row otherwise: it can't be picked, so it's passed over)
            it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable if match
                        else Qt.ItemFlag.ItemIsEnabled)
            if match:
                first = i if first < 0 else first
                matches += 1
        self.list.setVisible(total == 0 or matches > 0)  # (an empty folder keeps "Nothing to pick in this folder")
        self.none.setVisible(total > 0 and matches == 0 and bool(text))
        if matches:
            row = self.list.currentRow()
            picked = self.list.item(row) if 0 <= row < self.list.count() else None
            if picked is None or picked.isHidden() or not picked.flags() & Qt.ItemFlag.ItemIsSelectable \
                    or (text and row == 0 and self.has_up):
                self.list.setCurrentRow(first)  # (the row that was picked stays picked when it matches)
        if total and matches == 0 and text:
            self.none_text.setText(f"Nothing matches “{text}”\n{total} {'entry' if total == 1 else 'entries'} hidden")

    def _activate(self, item: QListWidgetItem) -> None:
        target = item.data(Qt.ItemDataRole.UserRole)
        if not target:
            return
        p = Path(target)
        if p.is_dir():
            self.show_dir(p)
        else:
            self.on_pick(p)

    def enter(self) -> None:
        (self.search if self._search_open else self.list).setFocus()

    def hints(self):
        if self._search_open:
            return self.with_paging([("A", "Open", self.win.nav_activate), ("B", "Close", self.back),
                                     ("Y", "Sort", self.y), ("☰", "Menu", self.win.open_menu)])
        return self.with_paging([("A", "Open", self.win.nav_activate), ("B", "Back", self.back),
                                 ("X", "Search", self.x), ("Y", "Sort", self.y),
                                 ("☰", "Menu", self.win.open_menu)])

    def back(self) -> None:
        if self._search_open:
            self._close_search()
            return
        if self.cwd not in self.roots and self.cwd.parent != self.cwd:
            self.show_dir(self.cwd.parent)
        else:
            self.on_back()
