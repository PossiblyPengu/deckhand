"""What every page shares: the Page base class, list helpers and icons."""
from __future__ import annotations

import time
from typing import Callable, TYPE_CHECKING

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .. import artwork, core, theme, versions
from ..widgets import HEADING_ROLE, PILL_ROLE, SUB_ROLE, TONE_ROLE, VERSION_ROLE, draw_glyph, label

if TYPE_CHECKING:
    from ..app import MainWindow

COLUMNS = 5  # tiles per row across the full width

PAGE_MARGINS = (40, 30, 40, 22)  # every page lines up with the hub's wordmark

MAX_FOUND = 2 * COLUMNS - 1  # two rows of tiles, the first being "Browse files"


def ago(ts: float) -> str:
    d = time.time() - ts
    if d < 90:
        return "just now"
    if d < 3600:
        return f"{int(d // 60)} min ago"
    if d < 86400:
        return f"{int(d // 3600)} h ago"
    if d < 2 * 86400:
        return "yesterday"
    if d < 30 * 86400:
        return f"{int(d // 86400)} days ago"
    return time.strftime("%b %d, %Y", time.localtime(ts))


def on_choose(lst: QListWidget, handler: Callable[[QListWidgetItem], None]) -> None:
    """Call handler once per choice: tap/click, Enter, or the controller's A.

    A mouse double-click emits clicked, then doubleClicked + activated (or, if the list changed in
    between, a second clicked); only the first click counts. Keyboard/controller use activated.
    """
    state = {"double": False, "last_click": 0.0}

    def clicked(item: QListWidgetItem) -> None:
        # If the first click changed the list (opened a folder), Qt turns the second click of a
        # double-click into a fresh click on whatever is now under the pointer. Ignore it.
        now = time.monotonic()
        if now - state["last_click"] < QApplication.doubleClickInterval() / 1000:
            return
        state["last_click"] = now
        handler(item)

    def activated(item: QListWidgetItem) -> None:
        if state["double"]:
            state["double"] = False
            return
        handler(item)

    lst.itemClicked.connect(clicked)
    lst.itemDoubleClicked.connect(lambda _i: state.update(double=True))
    lst.itemActivated.connect(activated)


def add_heading(lst: QListWidget, text: str) -> None:
    """A heading over the rows that follow (CardDelegate draws it): it can't be picked, and the D-pad passes over it."""
    it = QListWidgetItem(text)
    it.setData(HEADING_ROLE, True)
    it.setFlags(Qt.ItemFlag.NoItemFlags)
    lst.addItem(it)


def first_row(lst: QListWidget) -> int:
    """The first row that isn't a heading (-1 in an empty list)."""
    return next((i for i in range(lst.count()) if not lst.item(i).data(HEADING_ROLE)), -1)


def keep_row(lst: QListWidget, row: int) -> None:
    """Select `row` again after the list was rebuilt (the nearest row that isn't a heading)."""
    rows = [i for i in range(lst.count()) if not lst.item(i).data(HEADING_ROLE)]
    if rows:
        lst.setCurrentRow(min(rows, key=lambda i: (abs(i - row), -i)) if row >= 0 else rows[0])


def set_pill(item: QListWidgetItem, text: str, tone: str = "todo") -> None:
    """The status pill on a card row (see CardDelegate): "done" is green."""
    item.setData(PILL_ROLE, text)
    item.setData(TONE_ROLE, tone)


def version_cell(info: versions.Info) -> tuple[str, str, str] | None:
    """What a row says of an app's versions (VERSION_ROLE): "0.1.7 → 0.1.10" over "Update ready"."""
    if not info.line:
        return None
    return info.line, info.words, {versions.UPDATE: "new", versions.MISSING: "muted"}.get(info.state, "")


def set_versions(item: QListWidgetItem, info: versions.Info, sub: str) -> None:
    """An app's versions on its row, and `sub` under its name. The item's text says them too, for a screen reader."""
    item.setData(SUB_ROLE, sub)
    cell = version_cell(info)
    if cell is not None:
        item.setData(VERSION_ROLE, cell)
        item.setText(f"{item.text()}  ·  {info.line} ({info.words.lower()})")


def facts(info: versions.Info, *more: tuple[str, str, str]) -> list[tuple[str, str, str]]:
    """The tiles of an app's dialog: the version on the Deck, the newest there is, and `more`."""
    here = info.have or ("Yes" if info.state != versions.MISSING else "No")
    newest = {versions.UPDATE: "A newer build" if info.rebuilt else info.newest,
              versions.ITSELF: "Updates itself"}.get(info.state) or info.newest or info.words or "Not known"
    tone = "new" if info.state == versions.UPDATE else "" if info.newest else "muted"
    return [("On this Deck", here, ""), ("Newest", newest, tone), *more]


def steam_fact(state: str) -> tuple[str, str, str]:
    """The tile that says whether it's in Steam. `state`: core.steam_state."""
    return "Steam library", {"in": "Added", "sent": "Sent to Steam"}.get(state, "Not added"), "" if state in (
        "in", "sent") else "muted"


def update_words(info: versions.Info) -> str:
    """An update button's label: "Update to 0.1.10", or "Update" when it has no number of its own."""
    return f"Update to {info.newest}" if info.newest and not info.rebuilt else "Update"


def select_row(lst: QListWidget, key: str) -> None:
    for i in range(lst.count()):
        if lst.item(i).data(Qt.ItemDataRole.UserRole) == key:
            lst.setCurrentRow(i)
            return


def app_icon() -> QIcon:
    icon = QIcon()
    for n in artwork.ICON_SIZES:
        icon.addPixmap(QPixmap.fromImage(artwork.logo_image(n)))
    return icon


def ensure_app_icon() -> None:
    """The app menu's icon (get.sh installs it too; this covers copies run another way)."""
    data = core.data_home()
    if not (data / "icons/hicolor/256x256/apps/deckhand.png").exists():
        artwork.install_app_icon(data)


def glyph_icon(kind: str, color: str | None = None) -> QIcon:
    color = color or theme.TEXT_DIM
    pm = QPixmap(48, 48)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    draw_glyph(p, QRectF(8, 8, 32, 32), kind, QColor(color))
    p.end()
    return QIcon(pm)


def badge_icon(name: str, color: str) -> QIcon:
    """A rounded square in a service's colour with its initials."""
    pm = QPixmap(96, 96)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    p.drawRoundedRect(QRectF(4, 4, 88, 88), 22, 22)
    f = p.font()
    f.setPixelSize(36)
    f.setBold(True)
    p.setFont(f)
    p.setPen(QColor("#ffffff"))
    p.drawText(QRectF(4, 4, 88, 88), Qt.AlignmentFlag.AlignCenter, artwork.initials(name))
    p.end()
    return QIcon(pm)


def logo_icon(key: str, name: str, color: str) -> QIcon:
    """A service's, store's or add-on's own logo; a badge with its initials if it has none."""
    img = artwork.logo(key)
    if img is None:
        return badge_icon(name, color)
    return QIcon(pixmap(img, 96, 96))


def app_row_icon(app_id: str) -> QIcon:
    """The picture of an app Deckhand looks after (versions.catalog), Deckhand's own too."""
    t = versions.tracked(app_id)
    return app_icon() if app_id == "deckhand" or t is None else logo_icon(app_id, t.name, t.color)


def app_picture(app_id: str) -> QImage:
    """The same, for the head of its dialog."""
    return app_row_icon(app_id).pixmap(128, 128).toImage()


def pixmap(img: QImage, w: int, h: int) -> QPixmap:
    return QPixmap.fromImage(img.scaled(w, h, Qt.AspectRatioMode.KeepAspectRatio,
                                        Qt.TransformationMode.SmoothTransformation))


def page_header(lay: QVBoxLayout, section: str, title: str, subtitle: str = "", *buttons: QWidget) -> QLabel | None:
    """A section page's heading: the section's badge (the same colour and picture as its card on the home screen), the
    title and one line about it, so each page reads as the card you chose; `buttons` go at the right. Returns the line,
    to change it later."""
    from ..widgets import Badge, label
    from .hub import SECTIONS

    keys = [k for k, *_ in SECTIONS]
    row = QHBoxLayout()
    row.setSpacing(20)
    if section in keys or section == "updates":
        i = keys.index(section) if section in keys else 0
        glyph = SECTIONS[i][2] if section in keys else "download"
        badge = Badge(size=60, glyph=glyph, color=theme.HUB_TINTS[i % len(theme.HUB_TINTS)])
        badge.setObjectName(f"badge-{section}")
        row.addWidget(badge, 0, Qt.AlignmentFlag.AlignVCenter)
    words = QVBoxLayout()
    words.setSpacing(2)
    words.addWidget(label(title, "h1"))
    sub = None
    if subtitle:
        sub = label(subtitle, "dim")
        words.addWidget(sub)
    row.addLayout(words, 1)
    for b in buttons:
        row.addWidget(b, 0, Qt.AlignmentFlag.AlignVCenter)
    lay.addLayout(row)
    return sub


class Page(QWidget):
    title = ""

    def __init__(self, win: "MainWindow"):
        super().__init__()
        self.win = win

    def enter(self) -> None:
        """Called every time the page is shown."""

    def hints(self) -> list[tuple[str, str, Callable]]:
        return self.with_paging([("A", "Select", self.win.nav_activate), ("B", "Back", self.back),
                                 ("☰", "Menu", self.win.open_menu)])

    def with_paging(self, hints: list[tuple[str, str, Callable]]) -> list[tuple[str, str, Callable]]:
        """`hints`, plus "L1/R1 Page" (before the last one, ☰ Menu) when this page has a list long enough to need it."""
        if not any(lst.isVisible() and lst.count() > 6 for lst in self.findChildren(QListWidget)):
            return hints
        return [*hints[:-1], ("LR", "Page", lambda: self.win.page_list(1)), hints[-1]]

    def back(self) -> None:
        self.win.go_hub()

    def x(self) -> None:
        pass

    def y(self) -> None:
        pass

    def scroll_area(self) -> QScrollArea | None:
        return self.findChild(QScrollArea)

    def show_progress(self, pct: int) -> None:
        """For pages with a `bar`: a percentage, -1 for busy, or None to hide it."""
        bar = getattr(self, "bar", None)
        if bar is None:
            return
        if pct is None:
            bar.hide()
            return
        bar.setRange(0, 0 if pct < 0 else 100)
        if pct >= 0:
            bar.setValue(pct)
        bar.show()


class Searchable(Page):
    """A page whose list can be searched by name: X opens a field above the list (in Game Mode Steam's own
    keyboard comes up, as it does for any text box), typing shows only what matches, and B closes it and clears
    it. A heading stays while one of the entries under it matches. A search that finds nothing says so, where the
    list was, and how many entries are hidden."""

    def add_search(self, lay: QVBoxLayout) -> None:
        """Call right after the list is in `lay`: puts the field above it and the "no match" line after it."""
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search by name")
        self.search.setProperty("keyboard_title", "Search")
        self.search.textChanged.connect(lambda _text: self._apply_search())
        self._search_open = False  # (X opened the field, B closes it)
        self.search.hide()
        lay.insertWidget(lay.indexOf(self.list), self.search)
        self.none = QWidget()
        box = QVBoxLayout(self.none)
        box.setContentsMargins(0, 8, 0, 0)
        self.none_text = label("", "muted")
        box.addWidget(self.none_text)
        box.addStretch(1)
        lay.insertWidget(lay.indexOf(self.list) + 1, self.none, 1)
        self.none.hide()

    def _apply_search(self) -> None:
        """Show only the entries whose name matches the search; with no match, say so and how many are hidden."""
        text = self.search.text().strip() if self._search_open else ""
        total = matches = 0
        first = -1
        heading, heading_on = None, False
        for i in range(self.list.count() + 1):  # (one past the end settles the last heading)
            it = self.list.item(i) if i < self.list.count() else None
            if it is None or it.data(HEADING_ROLE):
                if heading is not None:
                    heading.setHidden(not heading_on)
                heading, heading_on = it, False
                continue
            total += 1
            match = not text or text.casefold() in it.text().split("\n", 1)[0].casefold()
            it.setHidden(not match)
            # (the D-pad would land on a hidden row otherwise: it can't be picked, so it's passed over)
            it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable if match
                        else Qt.ItemFlag.ItemIsEnabled)
            if match:
                heading_on = True
                first = i if first < 0 else first
                matches += 1
        self.list.setVisible(matches > 0)
        self.none.setVisible(matches == 0 and bool(text))
        row = self.list.currentRow()
        picked = self.list.item(row) if 0 <= row < self.list.count() else None
        if matches and (picked is None or picked.isHidden()
                        or not picked.flags() & Qt.ItemFlag.ItemIsSelectable):
            self.list.setCurrentRow(first)  # (the row that was picked stays picked when it matches)
        if matches == 0 and text:
            self.none_text.setText(f"Nothing matches “{text}”\n{total} {'entry' if total == 1 else 'entries'} hidden")

    def enter(self) -> None:
        self.refresh()
        (self.search if self._search_open else self.list).setFocus()

    def x(self) -> None:
        """X: search the list. In Game Mode Steam's own keyboard comes up, as it does for any text box."""
        self._search_open = True
        self.search.show()
        self.search.setFocus()
        self.win.edit_text_with_keyboard(self.search)

    def _close_search(self) -> None:
        """B: the field goes and the search is cleared, so every entry is listed again."""
        self._search_open = False
        self.search.hide()
        self.search.clear()  # (textChanged lists every entry again)
        self.list.setFocus()

    def back(self) -> None:
        if self._search_open:
            self._close_search()
            return
        self.win.go_hub()

    def hints(self):
        if self._search_open:
            return self.with_paging([("A", "Select", self.win.nav_activate), ("B", "Close", self.back),
                                     ("☰", "Menu", self.win.open_menu)])
        return self.with_paging([("A", "Select", self.win.nav_activate), ("B", "Back", self.back),
                                 ("X", "Search", self.x), ("☰", "Menu", self.win.open_menu)])


def close_steam_first(then: str = "☰ Menu → Installed programs → Add to Steam") -> str:
    return ("To add it with Steam closed: in Desktop Mode, exit Steam (Steam menu → Exit), open Deckhand "
            f"from the app menu and use {then}.")


REMOVE_IN_STEAM = "In Steam, open it and choose ⚙ → Manage → Remove non-Steam game from your library."
# After an uninstall while Steam is open (always, in Game Mode): what happens to its shortcut (core.queue_shortcut_removal).
LEFT_IN_STEAM = ("Its shortcut stays in your Steam library until Steam is next closed (Steam undoes changes made while "
                 "it's open); Deckhand removes it then, by itself. Opened meanwhile, it says the program was "
                 "uninstalled.\n\nTo remove it now: " + REMOVE_IN_STEAM[0].lower() + REMOVE_IN_STEAM[1:])

STEAM_STATE = {"in": "In Steam", "sent": "Sent to Steam", "out": "Not in Steam"}

KIND_LABEL = {"stream": "Streaming service", "store": "Game store", "addon": "Add-on"}


def count_names(names: list[str], limit: int = 8) -> str:
    """'• Name — 2 extra copies' lines for a list of duplicate shortcut names."""
    import collections

    counts = collections.Counter(names).most_common()
    lines = [f"•  {n} — {c} extra cop{'y' if c == 1 else 'ies'}" for n, c in counts[:limit]]
    if len(counts) > limit:
        lines.append(f"…and {len(counts) - limit} more")
    return "\n".join(lines)
