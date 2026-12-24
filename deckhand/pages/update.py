"""The UpdatePage: an update run while it goes, a row for each app with what it goes from and to."""
from __future__ import annotations

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QProgressBar, QVBoxLayout

from .. import core, updates, versions
from ..widgets import SUB_ROLE, VERSION_ROLE, button, label
from .common import PAGE_MARGINS, Page, app_row_icon, page_header, select_row, set_pill


class UpdatePage(Page):
    title = "Update"

    def __init__(self, win):
        super().__init__(win)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*PAGE_MARGINS)
        lay.setSpacing(14)
        self.cancel_btn = button("Cancel", "danger", self.back)
        self.later_btn = button("Later", "", self.back)
        self.restart_btn = button("Restart Deckhand", "primary", self._finish)
        self.what, self.notes = page_header(lay, "updates", "Updating", "…"), label("", "dim")
        self.heading = self.findChild(QLabel, "h1")
        self.notes.setMaximumHeight(110)
        lay.addWidget(self.notes)
        self.list = QListWidget()
        self.list.setIconSize(QSize(44, 44))
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # (nothing to pick: it shows how far they are)
        self.list.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        lay.addWidget(self.list, 1)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        lay.addWidget(self.bar)
        row = QHBoxLayout()
        row.setSpacing(12)
        self.status = label("", "status")
        row.addWidget(self.status, 1)
        for b in (self.cancel_btn, self.later_btn, self.restart_btn):
            row.addWidget(b)
        lay.addLayout(row)
        self.finished = False
        self.deckhand_updated = False
        self.current = ""  # (the app being updated right now)
        self.parts: dict[str, versions.Info] = {}  # id → its versions, for what this run updates, in its order

    def reset(self, parts: list[versions.Info], notes: str = "") -> None:
        """A run starts. `notes`: what's new in Deckhand, when it's one of them."""
        self.finished = self.deckhand_updated = False
        self.parts = {i.id: i for i in parts}
        self.current = ""
        names = [i.name for i in parts]
        self.heading.setText("Updating")
        self.what.setText(updates.joined(names) if len(names) < 4 else f"{len(names)} apps, one after another")
        self.notes.setText(notes)
        self.notes.setVisible(bool(notes) and len(parts) == 1)
        self.list.clear()
        for i in parts:
            it = QListWidgetItem(app_row_icon(i.id), f"{i.name}\n{i.line}")
            it.setData(Qt.ItemDataRole.UserRole, i.id)
            it.setData(SUB_ROLE, "Last, as it restarts then" if i.id == "deckhand" and len(parts) > 1 else "")
            it.setData(VERSION_ROLE, (i.line, "", ""))
            set_pill(it, "Waiting")
            self.list.addItem(it)
        self.on_phase("Starting…")
        self.bar.show()
        self.cancel_btn.show()
        self.cancel_btn.setEnabled(True)
        self.restart_btn.hide()
        self.later_btn.hide()

    def _item(self, part: str) -> QListWidgetItem | None:
        return next((self.list.item(i) for i in range(self.list.count())
                     if self.list.item(i).data(Qt.ItemDataRole.UserRole) == part), None)

    def on_part(self, part: str) -> None:
        self.current = part
        it = self._item(part)
        if it is not None:
            set_pill(it, "Updating…", "busy")
            self.list.scrollToItem(it)

    def on_part_done(self, part: str, got) -> None:
        it = self._item(part)
        if it is None:
            return
        set_pill(it, "Failed" if got.error else "Updated", "todo" if got.error else "done")
        if got.error:
            it.setData(SUB_ROLE, got.error.partition("\n")[0])
        elif part == "deckhand":
            it.setData(SUB_ROLE, "Restart Deckhand to use it")

    def on_phase(self, text: str) -> None:
        """The next download starts: progress is counted from its start again."""
        self.xfer = core.Transfer(text)
        self.on_status(text)

    def on_status(self, text: str) -> None:
        """Something other than bytes moving ("Adding Arcadia to Steam…"): the bar is busy, not a percentage."""
        if self.cancel_btn.isEnabled():  # ("Cancelling…" stays)
            self.status.setText(text)
        self.bar.setRange(0, 0)

    def on_progress(self, done: int, total: int) -> None:
        if total:
            self.on_percent(done * 100 / total, self.xfer.text(done, total))
        elif self.cancel_btn.isEnabled():
            self.status.setText(self.xfer.text(done))

    def on_percent(self, pct: float, text: str = "") -> None:
        self.bar.setRange(0, 1000)
        self.bar.setValue(int(pct * 10))
        if self.cancel_btn.isEnabled():
            self.status.setText(text or f"Updating {versions.name(self.current)}…  {int(pct)}%")

    def on_run_done(self, result) -> None:
        """The run is over: what went in, which ones failed, and one restart when Deckhand was updated."""
        self.finished = True
        done = [updates.label(p, result.parts[p].version if p in result.parts else "") for p in self.parts
                if p in result.parts and result.parts[p].version]
        failed = [versions.name(p) for p in self.parts if p in result.parts and result.parts[p].error]
        self.deckhand_updated = "deckhand" in result.parts and bool(result.parts["deckhand"].version)
        said = f"{updates.joined(done) if len(done) < 4 else f'{len(done)} apps'} updated" if done else ""
        lost = f"{updates.joined(failed)} couldn't be updated" if failed else ""
        self.heading.setText("Updated" if done else "Update failed")
        self.what.setText("  ·  ".join(t for t in (said, lost) if t))
        self.status.setText("Restart Deckhand to use the new version." if self.deckhand_updated else
                            "What failed is still as it was." if failed else "All done.")
        self.bar.setRange(0, 1)
        self.bar.setValue(1)
        self.bar.setVisible(not failed)
        self.cancel_btn.hide()
        self.later_btn.setVisible(self.deckhand_updated)
        self.restart_btn.setText("Restart Deckhand" if self.deckhand_updated else "Done")
        self.restart_btn.show()
        self.restart_btn.setFocus()
        self.win.update_hints()

    def _finish(self) -> None:
        if self.deckhand_updated:
            self.win.restart_after_update()
        else:
            self.win.go(self.win.updates)

    def enter(self) -> None:
        select_row(self.list, self.current)
        (self.restart_btn if self.finished else self.cancel_btn).setFocus()

    def hints(self):
        how = "Later" if self.finished and self.deckhand_updated else "Done" if self.finished else "Cancel"
        return [("A", "Select", self.win.nav_activate), ("B", how, self.back)]

    def back(self) -> None:
        if self.finished:
            self.win.go(self.win.updates)
        else:
            self.win.cancel_update()
