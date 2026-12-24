"""What every page shares: the Page base class, list helpers and icons."""
from __future__ import annotations

import functools
import time
from typing import Callable, TYPE_CHECKING

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap
from PyQt6.QtWidgets import QApplication, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from .. import artwork, core, theme, versions
from ..tiles import Scroller
from ..widgets import PILL_ROLE, TONE_ROLE, draw_glyph, label

if TYPE_CHECKING:
    from ..app import MainWindow

PAGE_MARGINS = (40, 6, 40, 18)  # every page lines up with the bar across the top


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


def set_pill(item: QListWidgetItem, text: str, tone: str = "todo") -> None:
    """The status pill on a card row (see CardDelegate): "done" is green."""
    item.setData(PILL_ROLE, text)
    item.setData(TONE_ROLE, tone)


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


@functools.lru_cache(maxsize=4)
def _deckhand_picture(scheme: str) -> QImage:
    return artwork.logo_image(256)


def app_picture(app_id: str) -> QImage | None:
    """The picture of an app Deckhand looks after, its own too (None: it's drawn with its initials)."""
    return _deckhand_picture(theme.SCHEME) if app_id == "deckhand" else artwork.logo(app_id)


def app_row_icon(app_id: str) -> QIcon:
    """The same, for a row of a list."""
    img, t = app_picture(app_id), versions.tracked(app_id)
    if img is None:
        return badge_icon(t.name if t is not None else app_id, t.color if t is not None else theme.ACCENT)
    return QIcon(pixmap(img, 96, 96))


def pixmap(img: QImage, w: int, h: int) -> QPixmap:
    return QPixmap.fromImage(img.scaled(w, h, Qt.AspectRatioMode.KeepAspectRatio,
                                        Qt.TransformationMode.SmoothTransformation))


class Page(QWidget):
    title = ""  # what the way back to it says ("‹ My apps")

    def __init__(self, win: "MainWindow"):
        super().__init__()
        self.win = win

    def enter(self) -> None:
        """Called every time the page is shown."""

    def refresh(self) -> None:
        """Something about the apps changed while the page is open (MainWindow.changed)."""

    def hints(self) -> list[tuple[str, str, Callable]]:
        return self.with_paging([("A", "Select", self.win.nav_activate), ("B", "Back", self.back),
                                 ("☰", "Menu", self.win.open_menu)])

    def with_paging(self, hints: list[tuple[str, str, Callable]]) -> list[tuple[str, str, Callable]]:
        """`hints`, plus "L2 R2 Page" (before the last one, ☰ Menu) when there is more than a screenful."""
        area = self.findChild(Scroller)
        if not (area is not None and area.verticalScrollBar().maximum() > area.viewport().height() // 3
                or any(lst.isVisible() and lst.count() > 6 for lst in self.findChildren(QListWidget))):
            return hints
        return [*hints[:-1], ("L2 R2", "Page", lambda: self.win.page_down(1)), hints[-1]]

    def back(self) -> None:
        self.win.go_home()

    def x(self) -> None:
        pass

    def y(self) -> None:
        pass


class Searchable(Page):
    """A page whose list can be searched by name: X opens a field above the list (in Game Mode Steam's own
    keyboard comes up, as it does for any text box), typing shows only what matches, and B closes it and clears
    it. A search that finds nothing says so, where the list was, and how many entries are hidden."""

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
        for i in range(self.list.count()):
            it = self.list.item(i)
            total += 1
            match = not text or text.casefold() in it.text().split("\n", 1)[0].casefold()
            it.setHidden(not match)
            # (the D-pad would land on a hidden row otherwise: it can't be picked, so it's passed over)
            it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable if match
                        else Qt.ItemFlag.ItemIsEnabled)
            if match:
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
        self.win.go_home()

    def hints(self):
        if self._search_open:
            return self.with_paging([("A", "Select", self.win.nav_activate), ("B", "Close", self.back),
                                     ("☰", "Menu", self.win.open_menu)])
        return self.with_paging([("A", "Select", self.win.nav_activate), ("B", "Back", self.back),
                                 ("X", "Search", self.x), ("☰", "Menu", self.win.open_menu)])


def close_steam_first(then: str = "My apps → Add to Steam") -> str:
    return ("To add it with Steam closed: in Desktop Mode, exit Steam (Steam menu → Exit), open Deckhand "
            f"from the app menu and use {then}.")


REMOVE_IN_STEAM = "In Steam, open it and choose ⚙ → Manage → Remove non-Steam game from your library."
# After an uninstall while Steam is open (always, in Game Mode): what happens to its shortcut
# (core.queue_shortcut_removal).
LEFT_IN_STEAM = ("Its shortcut stays in your Steam library until Steam is next closed (Steam undoes changes made while "
                 "it's open); Deckhand removes it then, by itself. Opened meanwhile, it says the program was "
                 "uninstalled.\n\nTo remove it now: " + REMOVE_IN_STEAM[0].lower() + REMOVE_IN_STEAM[1:])


def count_names(names: list[str], limit: int = 8) -> str:
    """'• Name — 2 extra copies' lines for a list of duplicate shortcut names."""
    import collections

    counts = collections.Counter(names).most_common()
    lines = [f"•  {n} — {c} extra cop{'y' if c == 1 else 'ies'}" for n, c in counts[:limit]]
    if len(counts) > limit:
        lines.append(f"…and {len(counts) - limit} more")
    return "\n".join(lines)
