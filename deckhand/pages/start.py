"""What every Deck needs, as a checklist like Arcadia's Setup, and below it what you can pick from."""
from __future__ import annotations

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtWidgets import QHBoxLayout, QListWidget, QListWidgetItem, QVBoxLayout

from .. import start, theme
from ..widgets import Ring, label
from .common import (page_header, PAGE_MARGINS, Page, add_heading, first_row, glyph_icon, on_choose, select_row,
                     set_pill)


class StartPage(Page):
    """What every Deck needs, as a checklist like Arcadia's Setup (the ring counts it), and below it what you can pick
    from: that part never makes the Deck unfinished."""

    title = "Start"

    def __init__(self, win):
        super().__init__(win)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*PAGE_MARGINS)
        lay.setSpacing(12)
        page_header(lay, "start", "Get started",
                    "Two things every Deck needs, then whatever you like. Pick one to set it up.")
        lay.addSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(28)
        side = QVBoxLayout()
        side.setSpacing(10)
        self.ring = Ring()
        side.addWidget(self.ring, 0, Qt.AlignmentFlag.AlignHCenter)
        self.summary = label("", "muted")
        self.summary.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.summary.setFixedWidth(self.ring.width())
        side.addWidget(self.summary)
        side.addStretch(1)
        row.addLayout(side)
        self.list = QListWidget()
        self.list.setIconSize(QSize(44, 44))
        on_choose(self.list, self._activate)
        row.addWidget(self.list, 1)
        lay.addLayout(row, 1)
        self.steps: list[start.Step] = []

    def refresh(self) -> None:
        first = not self.steps
        self.steps = start.steps(self.win.paths, exe=start.self_exe())
        picked = self.list.currentItem()
        picked = picked.data(Qt.ItemDataRole.UserRole) if picked is not None else None
        self.list.clear()
        group = None
        for st in self.steps:
            if st.optional != group:
                group = st.optional
                add_heading(self.list, "Pick what you like" if group else "Every Deck needs")
            icon = glyph_icon("check", theme.GREEN) if st.done else glyph_icon(st.glyph, theme.ACCENT)
            it = QListWidgetItem(icon, f"{st.title}\n{st.detail}")
            it.setData(Qt.ItemDataRole.UserRole, st.id)
            if st.done or not st.optional:
                set_pill(it, "Done" if st.done else "To do", "done" if st.done else "busy")
            self.list.addItem(it)
        counted = [st for st in self.steps if not st.optional]
        left = start.to_go(self.steps)
        self.ring.set_progress(len(counted) - left, len(counted))
        self.summary.setText("Your Deck is ready. Everything else is up to you." if not left else
                             f"{left} step{'s' * (left != 1)} to go")
        if first:  # (what is left to do, or else the first thing you could pick)
            picked = next((st.id for st in self.steps if not st.done), None)
        self.list.setCurrentRow(first_row(self.list))
        if picked:
            select_row(self.list, picked)

    def _activate(self, item: QListWidgetItem) -> None:
        win = self.win
        {"proton": lambda: win.open_addon("ge-proton"), "steam": win.add_self_to_steam,
         "stores": win.show_stores, "stream": win.show_streaming, "decky": lambda: win.open_addon("decky"),
         "arcadia": lambda: win.open_addon("arcadia"), "program": win.go_home,
         }.get(item.data(Qt.ItemDataRole.UserRole), lambda: None)()

    def enter(self) -> None:
        self.refresh()
        self.list.setFocus()

    def hints(self):
        return self.with_paging([("A", "Select", self.win.nav_activate), ("B", "Back", self.back),
                                 ("☰", "Menu", self.win.open_menu)])

    def back(self) -> None:
        self.win.go_hub()
