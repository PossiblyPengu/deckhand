"""What the three tabs share: tiles in sections that scroll, a search, and coming back to where you were."""
from __future__ import annotations

import functools
import re
from pathlib import Path

from PyQt6.QtGui import QImage
from PyQt6.QtWidgets import QHBoxLayout, QLineEdit, QVBoxLayout, QWidget

from .. import artwork, core, shelf, versions
from ..tiles import AppTile, Scroller, Section, TileData
from ..widgets import label
from .common import PAGE_MARGINS, Page, app_picture


@functools.lru_cache(maxsize=512)
def _picture_at(path: str, _changed: int) -> QImage | None:
    return artwork.load_icon(path)


def program_picture(app: core.App | None) -> QImage | None:
    """The picture Deckhand keeps for a program (None when it has none)."""
    try:
        return _picture_at(app.icon, Path(app.icon).stat().st_mtime_ns) if app is not None and app.icon else None
    except OSError:
        return None


def brief(text: str, pct: int, names: tuple[str, ...]) -> str:
    """How far something is, short enough for a tile: "Downloading Lutris…  12 MB of 80 MB" → "15%  ·  Downloading…"."""
    words = text.partition("  ")[0].replace(" from Flathub", "")
    for name in sorted(names, key=len, reverse=True):
        words = re.sub(rf" {re.escape(name)}(?=[ …]|$)", "", words)
    return f"{pct}%  ·  {words}" if pct >= 0 else words


class TabPage(Page):
    """A tab: a line of filters or facts at the top, and sections of tiles that scroll under it."""

    key = ""

    def __init__(self, win):
        super().__init__(win)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.head = QWidget()
        self.head_row = QHBoxLayout(self.head)
        self.head_row.setContentsMargins(PAGE_MARGINS[0], PAGE_MARGINS[1], PAGE_MARGINS[2], 14)
        self.head_row.setSpacing(10)
        outer.addWidget(self.head)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search")
        self.search.setProperty("keyboard_title", "Search")
        self.search.textChanged.connect(lambda _t: self.refresh())
        self.search_open = False  # (X opened the field, B closes it)
        self.search.hide()
        self.head_row.addWidget(self.search, 1)
        content = QWidget()
        self.body = QVBoxLayout(content)
        self.body.setContentsMargins(PAGE_MARGINS[0], 2, PAGE_MARGINS[2], PAGE_MARGINS[3])
        self.body.setSpacing(0)
        self.scroll = Scroller(content)
        outer.addWidget(self.scroll, 1)
        self.sections: list[Section] = []
        self.none = label("", "muted")
        self.body.addWidget(self.none)
        self.none.hide()
        self.at = ""  # the tile the controller was on
        self.last: QWidget | None = None  # or the button, when it wasn't on a tile

    def add_section(self, title: str) -> Section:
        s = Section(title, self.chosen)
        self.sections.append(s)
        self.body.addWidget(s)
        return s

    def chosen(self, key: str) -> None:
        self.at = key
        self.win.open_app(key)

    # ── what a tile says ─────────────────────────────────────────────

    def app_tile(self, app_id: str, state: dict, mine: bool = False) -> TileData:
        """`mine`: in My apps, where its version matters more than what it is."""
        deck, info = self.win.deck, self.win.info(app_id, state)
        app = deck.apps.get(app_id)
        update = info.state == versions.UPDATE
        steam = deck.in_steam(app_id) if mine else ""
        name, line, tone, mark = deck.name(app_id), deck.line(app_id), "", ""
        if app_id in deck.leftovers:
            mark = "Unfinished"
        elif update:
            mark, tone = "Update", "new"
        elif not mine:
            mark, tone = ("On this Deck", "ok") if deck.here(app_id) else ("In Steam", "ok") if \
                deck.in_steam(app_id) == "yours" else ("", "")
        elif app_id in self.win.mine.pins:
            mark = "Pinned"
        elif steam == "out" and shelf.kind(app_id) in ("program", "store", "stream"):
            mark = "Not in Steam"
        if mine and update:
            line = info.line
        elif mine and info.state != versions.MISSING and info.have:
            line = info.have if info.state != versions.CURRENT else f"{info.have}, the newest"
        elif mine and app is not None and app.kind == "program":
            line = self.win.mine.about(app)
        job = self.win.jobs.get(app_id)
        if job is not None:
            line, mark = brief(job.text, job.pct, (name, versions.name(app_id))), ""
        logo = app_picture(app_id)
        return TileData(app_id, name, line, logo if logo is not None else program_picture(app),
                        "disc" if app_id in deck.leftovers else "", mark, tone,
                        job.pct if job is not None else None, new=update and mine and job is None)

    def show_job(self, app_id: str) -> None:
        """Something moved in what is being done with an app: only its tile changes."""
        tile = self.tile(app_id)
        if tile is not None:
            tile.show_data(self.app_tile(app_id, self.win.paths.state(), self.key == "mine"))

    def tile(self, key: str) -> AppTile | None:
        return next((s.grid.tiles[key] for s in self.sections if key in s.grid.tiles), None)

    # ── where the controller is ──────────────────────────────────────

    def focus_moved(self, w: QWidget) -> None:
        """Remember it, for coming back to this tab."""
        self.at, self.last = (w.key, None) if isinstance(w, AppTile) else ("", w)

    def first(self) -> QWidget | None:
        """Where the controller starts, the first time."""
        return next((next(iter(s.grid.tiles.values())) for s in self.sections if s.grid.tiles), None)

    def enter(self) -> None:
        at, last = self.at, self.last
        self.refresh()
        if not at or self.tile(at) is not None:  # (a tile that's gone since: the one beside it)
            self.at, self.last = at, last
        self.settle()

    def settle(self) -> None:
        """Put the controller where it was on this tab, or where it starts."""
        if self.search_open:
            self.search.setFocus()
            return
        last = self.last if self.last is not None and self.last.isVisible() else None
        w = self.tile(self.at) or last or self.first()
        if w is not None:
            w.setFocus()

    # ── searching ────────────────────────────────────────────────────

    @property
    def searching(self) -> str:
        return self.search.text().strip() if self.search_open else ""

    def head_widgets(self) -> list[QWidget]:
        """What the search takes the place of."""
        return []

    def x(self) -> None:
        """X: search. In Game Mode Steam's own keyboard comes up, as it does for any text box."""
        self.search_open = True
        for w in self.head_widgets():
            w.hide()
        self.search.show()
        self.search.setFocus()
        self.win.edit_text_with_keyboard(self.search)

    def close_search(self) -> None:
        self.search_open = False
        self.search.clear()  # (textChanged lists everything again)
        self.search.hide()
        for w in self.head_widgets():
            w.show()
        self.refresh()
        w = self.first()
        if w is not None:
            w.setFocus()

    def back(self) -> None:
        if self.search_open:
            self.close_search()
        elif self.key != "home":
            self.win.go_home()

    def hints(self):
        out = [("A", "Open", self.win.nav_activate)]
        if self.search_open:
            out.append(("B", "Close search", self.back))
        elif self.key != "home":
            out += [("B", "Home", self.back), ("X", "Search", self.x)]
        # (On a small screen that one goes: the keys are beside the tabs too.)
        tabs = [("L1 R1", "Switch tab", lambda: self.win.step_tab(1))] if self.width() > 1100 else []
        return self.with_paging([*out, *self.more_hints(), *tabs, ("☰", "Menu", self.win.open_menu)])

    def more_hints(self) -> list:
        return []
