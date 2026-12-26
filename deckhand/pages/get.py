"""Get apps: everything Deckhand can put on the Deck, as tiles. A opens an app's page."""
from __future__ import annotations

from .. import shelf
from ..tiles import PillRow
from .tab import TabPage


class GetPage(TabPage):
    title = "Get apps"
    key = "get"

    def __init__(self, win):
        super().__init__(win)
        self.groups = PillRow(shelf.GROUPS, height=38, size=17, pad=17)
        self.groups.chosen.connect(self.show_group)
        self.head_row.addWidget(self.groups)
        self.head_row.addStretch(1)
        self.apps = self.add_section("")
        self.body.addStretch(1)
        self.group = ""

    def head_widgets(self):
        return [self.groups]

    def show_group(self, group: str) -> None:
        self.group = group
        self.groups.choose(group)
        self.refresh()
        self.scroll.glide_to(0)

    def refresh(self) -> None:
        state, text = self.win.paths.state(), self.searching
        # (A search looks through everything, whichever group was chosen.)
        items = [i for i in shelf.SHELF if (shelf.found(text, i) if text else not self.group or i.group == self.group)]
        self.apps.show_tiles([self.app_tile(i.id, state) for i in items])
        self.none.setText(f"Nothing here goes by “{text}”.\nA Windows program of your own goes in through Home → "
                          "Browse files, with its setup file." if text and not items else "")
        self.none.setVisible(not items)
