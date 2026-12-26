"""One app's page: its picture, what it is, its versions, and what you can do with it. The most useful thing is a big
button the controller starts on; nothing that removes something ever is."""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from .. import addons, shelf, stores, streaming
from ..tiles import BigPicture, FactRow, JobLine, OptionCard, OptionGrid, Scroller
from ..widgets import button, label
from .addons import AddonActions
from .common import Page, ago, app_picture
from .programs import ProgramActions
from .stores import StoreActions
from .streaming import StreamActions
from .tab import program_picture
from .view import Fact, View


class AppPage(AddonActions, StoreActions, StreamActions, ProgramActions, Page):
    def __init__(self, win):
        super().__init__(win)
        self.app_id = ""
        self.shown: View | None = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        content = QWidget()
        self.lay = QVBoxLayout(content)
        self.lay.addStretch(1)
        row = QHBoxLayout()
        self.row = row
        self.picture = BigPicture()
        row.addWidget(self.picture, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(0)
        self.line, self.name, self.text = label("", "dim"), label("", "name"), label("", "body")
        col.addWidget(self.line)
        col.addWidget(self.name)
        col.addSpacing(6)
        col.addWidget(self.text)
        col.addSpacing(18)
        self.facts = FactRow()
        col.addWidget(self.facts)
        col.addSpacing(22)
        self.main_btn = button("", "main")
        self.main_btn.setMinimumWidth(300)
        self.main_btn.clicked.connect(lambda _on=False: self.shown and self.shown.main and self.shown.main.run())
        main_row = QHBoxLayout()
        main_row.addWidget(self.main_btn)
        main_row.addStretch(1)
        col.addLayout(main_row)
        col.addSpacing(16)
        self.options = OptionGrid()
        col.addWidget(self.options)
        self.job = JobLine()
        col.addWidget(self.job)
        col.addStretch(1)
        row.addLayout(col, 1)
        self.lay.addLayout(row)
        self.lay.addStretch(1)
        self.scroll = Scroller(content)
        outer.addWidget(self.scroll)
        self._shape: tuple = ()
        self._fit()

    def _fit(self) -> None:
        """A smaller picture and less room around it on a small screen."""
        small = self.width() < 1100 or self.height() < 560
        self.lay.setContentsMargins(*((40, 6, 40, 20) if small else (72, 10, 60, 30)))
        self.row.setSpacing(32 if small else 56)
        side = 190 if small else 300
        self.picture.setFixedSize(side, side)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit()

    def restyle(self) -> None:
        """After the look was switched: the facts have colours of their own."""
        self._shape = ()

    def load(self, app_id: str) -> None:
        self.app_id, self._shape, self.shown = app_id, (), None
        self.scroll.verticalScrollBar().setValue(0)

    # ── what it shows ────────────────────────────────────────────────

    def known(self) -> bool:
        """Is there still such an app? (A program is gone once it's uninstalled; the others can be got again.)"""
        deck, what = self.win.deck, shelf.kind(self.app_id)
        return (self.app_id in deck.leftovers if what == "leftover" else self.app_id in deck.apps if what == "program"
                else what != "player" or deck.here(self.app_id))

    def view(self) -> View:
        view, at = self._view(), addons.updated_at(self.win.paths, self.app_id)
        if at and self.win.deck.here(self.app_id):
            view.facts.append(Fact("Updated", ago(at)))
        return view

    def _view(self) -> View:
        what, app_id = shelf.kind(self.app_id), self.app_id
        if what == "deckhand":
            return self.deckhand_view()
        if what == "leftover":
            return self.leftover_view(app_id)
        if what == "addon":
            return self.addon_view(addons.addon(app_id))
        if what == "store":
            return self.store_view(stores.store(app_id))
        if what == "stream":
            return self.stream_view(streaming.service(app_id))
        return self.player_view(app_id) if what == "player" else self.program_view(self.win.deck.apps[app_id])

    def refresh(self) -> None:
        if not self.known():
            self.win.leave_app()
            return
        view, job = self.view(), self.win.jobs.get(self.app_id)
        self.win.mine.measure()
        if job is not None:
            self.job.show_job(job.text, job.pct)
        shape = (view.shape(), job is not None)
        self.shown = view  # (what the buttons do goes with it, also when it looks the same)
        for card, o in zip(self.options.cards, view.options):
            card.run = o.run
        if shape == self._shape:
            return
        same_job = bool(self._shape) and self._shape[1] == shape[1]
        fresh, was = not self._shape, self.focused()
        self._shape = shape
        app = self.win.deck.apps.get(self.app_id)
        logo = app_picture(self.app_id)
        self.picture.show_picture(view.name, logo if logo is not None else program_picture(app))
        self.line.setText(view.line)
        self.name.setText(view.name)
        self.text.setText(view.text)
        self.text.setVisible(bool(view.text))
        self.facts.show_facts(view.facts)
        self.main_btn.setVisible(view.main is not None and job is None)
        if view.main is not None:
            self.main_btn.setText(view.main.text)
        cards = []
        for o in view.options if job is None else ():
            card = OptionCard(o.text, o.sub, o.danger, lambda: None)
            card.run = o.run
            card.clicked.connect(lambda _on=False, c=card: c.run())
            cards.append(card)
        self.options.set_cards(cards)
        self.job.setVisible(job is not None)
        if was and not fresh and not (was == "back" and same_job):
            self.focus_on(was)  # (the controller stays on what it was on, or goes to the main thing again)

    def show_job(self, app_id: str) -> None:
        job = self.win.jobs.get(app_id)
        if app_id == self.app_id and job is not None:
            self.job.show_job(job.text, job.pct)

    # ── where the controller is ──────────────────────────────────────

    def focused(self) -> str:
        """The words on the button the controller is on ("" when it isn't on this page)."""
        if self.main_btn.hasFocus():
            return "main"
        if self.win.top.back_btn.hasFocus():
            return "back"
        return next((c.text_ for c in self.options.cards if c.hasFocus()), "")

    def focus_on(self, text: str) -> None:
        card = next((c for c in self.options.cards if c.text_ == text), None)
        (card.setFocus if card is not None else self.focus_first)()

    def focus_first(self) -> None:
        first = self.shown.first() if self.shown is not None and self.app_id not in self.win.jobs else None
        if first is None:
            self.win.top.back_btn.setFocus()
        elif first is self.shown.main:
            self.main_btn.setFocus()
        else:
            self.options.cards[self.shown.options.index(first)].setFocus()

    def enter(self) -> None:
        self.refresh()
        self.settle()

    def settle(self) -> None:
        if self.shown is not None:
            self.focus_first()

    def hints(self):
        return self.with_paging([("A", "Choose", self.win.nav_activate), ("B", "Back", self.back),
                                 ("☰", "Menu", self.win.open_menu)])

    def back(self) -> None:
        self.win.leave_app()
