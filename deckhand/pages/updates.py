"""Updates: every app Deckhand looks after, the version on this Deck beside the newest there is. A opens one, X updates
all that can be, Y checks again."""
from __future__ import annotations

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtWidgets import QListWidget, QListWidgetItem, QVBoxLayout

from .. import streaming, updater, updates, versions
from ..widgets import COLUMNS_ROLE, HEADING_ROLE, SUB_ROLE, Sheet, button
from .common import (PAGE_MARGINS, Page, add_heading, app_picture, app_row_icon, facts, first_row, on_choose, page_header,
                     select_row, set_pill, update_words)

GROUPS = ((versions.UPDATE, "Ready to update"), (versions.UNKNOWN, "Not checked"), (versions.LATER, "Not offered yet"),
          (versions.CURRENT, "Up to date"),           (versions.ITSELF, "Update themselves"))
COLUMNS = (("On this Deck", ""), ("Newest", ""))
SECTION_NAMES = {"stores": "Games", "addons": "Tools", "stream": "Stream"}


class UpdatesPage(Page):
    title = "Updates"

    def __init__(self, win):
        super().__init__(win)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*PAGE_MARGINS)
        lay.setSpacing(12)
        self.again_btn = button("Check again", "small", lambda: self.win.check_updates_again())
        self.all_btn = button("Update all", "primary", lambda: self.win.update_all())
        self.subtitle = page_header(lay, "updates", "Updates", "…", self.again_btn, self.all_btn)
        self.list = QListWidget()
        self.list.setIconSize(QSize(42, 42))
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        on_choose(self.list, self._activate)
        lay.addWidget(self.list, 1)

    def infos(self) -> list[versions.Info]:
        state = self.win.paths.state()
        return [self.win.info(i, state) for i in versions.catalog() if i in self.win.have]

    def summary(self, infos: list[versions.Info]) -> str:
        if self.win.updates_checking():
            return "Checking for updates…"
        checked = self.win.updates_checked_line()
        if not checked:
            return "Not checked yet"
        what, _more, _tone = updates.standing(infos, True)
        return f"{what}  ·  {checked}"

    def refresh(self) -> None:
        infos = self.infos()
        self.subtitle.setText(self.summary(infos))
        checking = self.win.updates_checking()
        had_focus = self.all_btn.hasFocus() or self.again_btn.hasFocus()
        self.again_btn.setText("Checking…" if checking else "Check again")
        itself = [i for i in infos if i.state == versions.UPDATE and updates.by_itself(i.id)]
        self.all_btn.setText("Update all" if len(itself) > 1 else "Update now")
        self.all_btn.setVisible(bool(itself))
        if had_focus and not self.all_btn.isVisibleTo(self):
            self.again_btn.setFocus()
        picked = self.list.currentItem()
        picked = picked.data(Qt.ItemDataRole.UserRole) if picked is not None else None
        self.list.clear()
        for state, heading in GROUPS:
            rows = [i for i in infos if i.state == state]
            if not rows:
                continue
            first = self.list.count() == 0
            add_heading(self.list, heading)
            if first:  # (the first heading names the columns)
                self.list.item(0).setData(COLUMNS_ROLE, COLUMNS)
            for i in rows:
                self.list.addItem(self._row(i))
        self.list.setCurrentRow(first_row(self.list))
        if picked:
            select_row(self.list, picked)
        self.win.update_hints()

    def _row(self, i: versions.Info) -> QListWidgetItem:
        where = SECTION_NAMES.get(versions.tracked(i.id).section, "This app")
        newest, tone = {versions.UPDATE: ("A newer build" if i.rebuilt else i.newest, "new"),
                        versions.CURRENT: (i.newest or i.have, "muted"), versions.LATER: (i.newest, "muted"),
                        versions.UNKNOWN: (i.newest or i.words, "muted")}.get(i.state, (i.words, "muted"))
        it = QListWidgetItem(app_row_icon(i.id), f"{i.name}\n{where}  ·  {i.line} ({i.words.lower()})")
        it.setData(Qt.ItemDataRole.UserRole, i.id)
        it.setData(SUB_ROLE, where)
        it.setData(COLUMNS_ROLE, ((i.have or "Installed", "" if i.have else "muted"), (newest, tone)))
        if i.state == versions.UPDATE:
            set_pill(it, "Update", "busy")
        elif i.state == versions.CURRENT:
            set_pill(it, "Up to date", "done")
        return it

    # ── one app ──────────────────────────────────────────────────────

    def _words(self, i: versions.Info) -> str:
        """What there is to say about it, under its name."""
        if i.id == "deckhand" and updater.self_path() is None:
            return updater.why_no_self_update()
        if i.state == versions.UPDATE:
            if i.id == "deckhand" and self.win.update_info is not None and self.win.update_info.notes:
                return self.win.update_info.notes
            if i.id == "decky":
                return f"Decky Loader {i.newest} is out. Its own installer updates it, and asks for your admin password."
            return f"Flathub has a newer build of {i.name} {i.have}." if i.rebuilt else f"{i.name} {i.newest} is out."
        if i.state == versions.CURRENT:
            return "You have the newest version."
        if i.state == versions.ITSELF:
            return ("Deckhand gets the newest one before Xbox Cloud Gaming starts." if i.id == streaming.BETTER_XCLOUD
                    else f"{i.name} updates itself when you open it.")
        if i.state == versions.LATER:
            return f"{i.name} {i.newest} is out, but isn't offered to this Deck yet. It usually is within a day."
        return f"The last check couldn't look it up: {i.failed}" if i.failed else "Not checked yet: choose Check again."

    def _activate(self, item: QListWidgetItem) -> None:
        app_id = item.data(Qt.ItemDataRole.UserRole)
        t = versions.tracked(app_id) if app_id else None
        if t is None or item.data(HEADING_ROLE):
            return
        i = self.win.info(app_id)
        actions = []
        if i.state == versions.UPDATE:
            actions.append((update_words(i), self._decky if app_id == "decky" else
                            lambda: self.win.start_updates([app_id])))
        elif i.state in (versions.UNKNOWN, versions.LATER) and updater.self_path() is not None:
            actions.append(("Check again", self.win.check_updates_again))
        if t.section:
            actions.append((f"Show in {SECTION_NAMES[t.section]}", lambda: self.win.open_addon(app_id)))
        actions.append(("Close", None))
        choice = Sheet.ask(self, i.name, self._words(i), tuple(text for text, _f in actions), primary=0,
                           icon=app_picture(app_id), facts=facts(i))
        if 0 <= choice < len(actions) and actions[choice][1] is not None:
            actions[choice][1]()

    def _decky(self) -> None:
        self.win.open_addon("decky")
        self.win.addons._activate(self.win.addons.list.currentItem())

    # ── the controller ───────────────────────────────────────────────

    def enter(self) -> None:
        self.refresh()
        (self.all_btn if self.all_btn.isVisibleTo(self) else self.list).setFocus()

    def x(self) -> None:
        if self.all_btn.isVisibleTo(self):
            self.win.update_all()

    def y(self) -> None:
        self.win.check_updates_again()

    def hints(self):
        out = [("A", "Select", self.win.nav_activate), ("B", "Back", self.back)]
        if self.all_btn.isVisibleTo(self):
            out.append(("X", self.all_btn.text(), self.x))
        return self.with_paging([*out, ("Y", "Check again", self.y), ("☰", "Menu", self.win.open_menu)])
