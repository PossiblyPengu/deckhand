"""What the main pages are made of: the bar with the tabs, app tiles in a grid, filter pills, an app page's buttons, and
the area they scroll in. They take their colours from the theme when they are painted."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Iterable, Sequence

from PyQt6.QtCore import QEasingCurve, QPoint, QPropertyAnimation, QRectF, QSize, Qt, QVariantAnimation, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QProgressBar, QPushButton, QScrollArea,
                             QSizePolicy, QVBoxLayout, QWidget)

from . import artwork, theme
from .widgets import draw_glyph, label

HINTS = (QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing
         | QPainter.RenderHint.SmoothPixmapTransform)
LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter


def font(size: int, bold: bool = False, family: str = "") -> QFont:
    f = QFont(family or theme.BODY_FONT)
    f.setPixelSize(size)
    f.setWeight(QFont.Weight.ExtraBold if bold else QFont.Weight.DemiBold)
    return f


def new_color() -> QColor:
    """Words that stand out: a newer version (the accent, dark enough to read on the light look)."""
    return QColor(theme.ACCENT if theme.SCHEME == "dusk" else theme.ACCENT_DARK)


def ok_color() -> QColor:
    return QColor(theme.GREEN if theme.SCHEME == "dusk" else "#4d8a47")


class Pressable(QPushButton):
    """A button that draws itself: focusable with the D-pad, and repainted when the pointer or the focus comes by."""

    def __init__(self, slot: Callable[[], None] | None = None):
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._bare("min-height: 0;")
        if slot is not None:
            self.clicked.connect(lambda _on=False: slot())

    def _bare(self, height: str) -> None:
        """Nothing of how the stylesheet draws buttons, nor of how high it makes them."""
        self.setStyleSheet(f"QPushButton {{ border: none; background: transparent; padding: 0; {height} }}")

    def setFixedHeight(self, h: int) -> None:  # noqa: N802
        self._bare(f"min-height: {h}px; max-height: {h}px;")
        super().setFixedHeight(h)


# ── Tiles ────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class TileData:
    """What one tile shows."""
    key: str
    name: str
    line: str = ""  # what it is, or its version, under the name
    picture: QImage | None = field(default=None, compare=False)
    glyph: str = ""  # a drawing on a soft disc, for something that has no picture of its own
    mark: str = ""  # top right: "Update", "On this Deck"
    tone: str = ""  # of the mark: "new" (a pink pill), "ok" (green, with a tick) or "" (quiet)
    progress: int | None = None  # percent, or -1 for busy: something is being done with it
    new: bool = False  # the line is a newer version


class AppTile(Pressable):
    """One app: its picture, name and one short line, and at the top right whether it's here or has an update."""

    H = 158
    PAD = 20
    PICTURE = 58

    def __init__(self, data: TileData):
        super().__init__()
        self.data = data
        self._pixmap: QPixmap | None = None
        self._busy = QVariantAnimation(self)
        self._busy.setStartValue(0.0)
        self._busy.setEndValue(1.0)
        self._busy.setDuration(1300)
        self._busy.setLoopCount(-1)
        self._busy.valueChanged.connect(lambda _v: self.update())
        self.show_data(data)

    @property
    def key(self) -> str:
        return self.data.key

    def show_data(self, data: TileData) -> None:
        if data.picture is None or self.data.picture is None or data.picture.cacheKey() != self.data.picture.cacheKey():
            self._pixmap = None
        self.data = data
        self.setAccessibleName(". ".join(t for t in (data.name, data.line, data.mark) if t))
        if data.progress == -1 and self._busy.state() != QVariantAnimation.State.Running:
            self._busy.start()
        elif data.progress != -1:
            self._busy.stop()
        self.update()

    def _picture(self) -> QPixmap | None:
        """The picture at the size it's drawn at, scaled once."""
        ratio = self.devicePixelRatioF()
        if self.data.picture is not None and (self._pixmap is None or self._pixmap.devicePixelRatio() != ratio):
            side = int(self.PICTURE * ratio)
            pm = QPixmap.fromImage(self.data.picture.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatio,
                                                            Qt.TransformationMode.SmoothTransformation))
            pm.setDevicePixelRatio(ratio)
            self._pixmap = pm
        return self._pixmap

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHints(HINTS)
        focused, d = self.hasFocus(), self.data
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        p.setPen(QPen(QColor(theme.ACCENT), 4) if focused else Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.ACCENT_SOFT if focused else theme.BG_RAISED if not self.underMouse() else theme.SURFACE))
        p.drawRoundedRect(r, 26, 26)

        art = QRectF(r.x() + self.PAD - 2, r.y() + self.PAD - 2, self.PICTURE, self.PICTURE)
        picture = self._picture()
        if d.glyph:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.SURFACE_HI if focused else theme.SURFACE))
            p.drawRoundedRect(art, 18, 18)
            draw_glyph(p, art.adjusted(15, 15, -15, -15), d.glyph, new_color())
        elif picture is not None:
            w, h = picture.width() / picture.devicePixelRatio(), picture.height() / picture.devicePixelRatio()
            p.drawPixmap(QRectF(art.center().x() - w / 2, art.center().y() - h / 2, w, h).topLeft(), picture)
        else:
            artwork.draw_icon(p, art, d.name, None, artwork.accent_color(d.name))
        self._paint_mark(p, r, art.right() + 8)

        left, width = r.x() + self.PAD - 2, r.width() - 2 * self.PAD + 4
        nf, lf = font(18, True), font(15)
        nm, lm = QFontMetrics(nf), QFontMetrics(lf)
        if nm.horizontalAdvance(d.name) > width:  # (a long name on a narrow tile)
            nf = font(16, True)
            nm = QFontMetrics(nf)
        bottom = r.bottom() - 18
        p.setFont(lf)
        p.setPen(new_color() if d.new else QColor(theme.TEXT_DIM if focused else theme.MUTED))
        p.drawText(QRectF(left, bottom - lm.height(), width, lm.height()), LEFT,
                   lm.elidedText(d.line, Qt.TextElideMode.ElideRight, int(width)))
        p.setFont(nf)
        p.setPen(QColor(theme.TEXT))
        p.drawText(QRectF(left, bottom - lm.height() - nm.height(), width, nm.height()), LEFT,
                   nm.elidedText(d.name, Qt.TextElideMode.ElideRight, int(width)))
        if d.progress is not None:
            self._paint_progress(p, QRectF(left, r.bottom() - 13, width, 5))
        p.end()

    def _paint_mark(self, p: QPainter, r: QRectF, from_x: float) -> None:
        d = self.data
        if not d.mark:
            return
        f = font(14, True)
        fm = QFontMetrics(f)
        w = fm.horizontalAdvance(d.mark) + 2
        right, y = r.right() - self.PAD + 2, r.y() + self.PAD - 2
        p.setFont(f)
        if d.tone == "new":
            box = QRectF(right - w - 20, y - 2, w + 20, 26)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.ACCENT))
            p.drawRoundedRect(box, 13, 13)
            p.setPen(QColor(theme.ON_ACCENT))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, d.mark)
            return
        color = ok_color() if d.tone == "ok" else QColor(theme.TEXT_DIM if self.hasFocus() else theme.MUTED)
        tick = 16 if d.tone == "ok" else 0
        room = right - from_x - tick
        if d.tone == "ok" and w > room:  # (a narrow tile: the tick says it by itself)
            draw_glyph(p, QRectF(right - 16, y + 2, 16, 16), "check", color)
            return
        w = min(w, room)
        if tick:
            draw_glyph(p, QRectF(right - w - 17, y + 4, 12, 12), "check", color)
        p.setPen(color)
        p.drawText(QRectF(right - w, y, w, 20), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                   fm.elidedText(d.mark, Qt.TextElideMode.ElideRight, int(w)))

    def _paint_progress(self, p: QPainter, r: QRectF) -> None:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.SURFACE_HI))
        p.drawRoundedRect(r, 2.5, 2.5)
        p.setBrush(QColor(theme.ACCENT))
        if self.data.progress == -1:
            at = float(self._busy.currentValue() or 0.0) * 1.3 - 0.3
            box = QRectF(r.x() + r.width() * at, r.y(), r.width() * 0.3, r.height()) & r
        else:
            box = QRectF(r.x(), r.y(), max(5.0, r.width() * min(100, self.data.progress) / 100), r.height())
        if box.width() > 0:
            p.drawRoundedRect(box, 2.5, 2.5)


class TileGrid(QWidget):
    """Tiles in as many columns as fit (five on the Deck's screen). They are changed in place: the tile the controller
    is on keeps the focus while the others change around it."""

    chosen = pyqtSignal(str)
    GAP = 14
    LEAST = 196  # how narrow a tile may get

    def __init__(self):
        super().__init__()
        self.tiles: dict[str, AppTile] = {}
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def __len__(self) -> int:
        return len(self.tiles)

    def set_tiles(self, items: Iterable[TileData]) -> None:
        items = list(items)
        had = next((k for k, t in self.tiles.items() if t.hasFocus()), None)
        at = list(self.tiles).index(had) if had is not None else 0
        old, self.tiles = self.tiles, {}
        for d in items:
            tile = old.pop(d.key, None)
            if tile is None:
                tile = AppTile(d)
                tile.setParent(self)
                tile.clicked.connect(lambda _on=False, k=d.key: self.chosen.emit(k))
                tile.show()
            else:
                tile.show_data(d)
            self.tiles[d.key] = tile
        self._place()
        if had is not None and had not in self.tiles and self.tiles:
            list(self.tiles.values())[min(at, len(self.tiles) - 1)].setFocus()
        for tile in old.values():
            tile.hide()
            tile.deleteLater()
        self.setVisible(bool(self.tiles))

    def columns(self, width: int | None = None) -> int:
        return max(1, ((self.width() if width is None else width) + self.GAP) // (self.LEAST + self.GAP))

    def _place(self) -> None:
        cols = self.columns()
        w = (self.width() - (cols - 1) * self.GAP) / cols
        for i, tile in enumerate(self.tiles.values()):
            x = round((i % cols) * (w + self.GAP))
            right = round((i % cols) * (w + self.GAP) + w)
            tile.setGeometry(x, (i // cols) * (AppTile.H + self.GAP), right - x, AppTile.H)
        rows = -(-len(self.tiles) // cols)
        self.setFixedHeight(max(0, rows * (AppTile.H + self.GAP) - self.GAP))

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._place()

    def focus(self, key: str = "") -> bool:
        """Put the controller on that tile (the first one without a key). False when there is none."""
        tile = self.tiles.get(key) if key else next(iter(self.tiles.values()), None)
        if tile is None:
            return False
        tile.setFocus()
        return True


class Section(QWidget):
    """A heading over a grid of tiles; gone while it has none."""

    def __init__(self, title: str, chosen: Callable[[str], None]):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 14)
        lay.setSpacing(10)
        self.title = label(title, "group", wrap=False)
        lay.addWidget(self.title)
        self.grid = TileGrid()
        self.grid.chosen.connect(chosen)
        lay.addWidget(self.grid)

    def show_tiles(self, items: Iterable[TileData], title: str | None = None) -> None:
        if title is not None:
            self.title.setText(title)
        self.title.setVisible(bool(self.title.text()))
        self.grid.set_tiles(items)
        self.setVisible(bool(self.grid.tiles))


class Where(QWidget):
    """How far a page is scrolled: a thin mark at the window's edge, over the page so that it takes no room."""

    W = 5

    def __init__(self, area: QScrollArea):
        super().__init__(area)
        self.bar = area.verticalScrollBar()
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.bar.valueChanged.connect(lambda _v: self.update())
        self.bar.rangeChanged.connect(lambda _a, _b: self.update())

    def paintEvent(self, _event) -> None:  # noqa: N802
        if self.bar.maximum() <= 0:
            return
        p = QPainter(self)
        p.setRenderHints(HINTS)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.SURFACE_HI))
        h = max(40.0, self.height() * self.bar.pageStep() / (self.bar.maximum() + self.bar.pageStep()))
        p.drawRoundedRect(QRectF(0, (self.height() - h) * self.bar.value() / self.bar.maximum(), self.W, h), 2.5, 2.5)
        p.end()


class Scroller(QScrollArea):
    """A page's scrolling part. It glides to what the controller moves to, with a little of what comes next in view."""

    MS = 130
    ABOVE, BELOW = 58, 30  # what stays in view over and under it (over it: a group's heading)

    def __init__(self, content: QWidget):
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)  # (Where shows it, beside the page)
        self.setWidget(content)
        self.where = Where(self)
        self._glide = QPropertyAnimation(self.verticalScrollBar(), b"value", self)
        self._glide.setDuration(self.MS)
        self._glide.setEasingCurve(QEasingCurve.Type.OutCubic)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.where.setGeometry(self.width() - 14, 8, Where.W, self.height() - 16)
        self.where.raise_()

    def goal(self) -> int:
        """Where it is, or will be when it stops."""
        gliding = self._glide.state() == QPropertyAnimation.State.Running
        return int(self._glide.endValue()) if gliding else self.verticalScrollBar().value()

    def glide_to(self, y: int) -> None:
        bar = self.verticalScrollBar()
        y = max(0, min(bar.maximum(), y))
        if y == self.goal():
            return
        self._glide.stop()
        self._glide.setStartValue(bar.value())
        self._glide.setEndValue(y)
        self._glide.start()

    def reveal(self, w: QWidget) -> None:
        top = w.mapTo(self.widget(), QPoint(0, 0)).y()
        at, room = self.goal(), self.viewport().height()
        above = min(self.ABOVE, max(0, (room - w.height()) // 2))
        if top - above < at:
            self.glide_to(0 if top - above < 60 else top - above)
        elif top + w.height() + self.BELOW > at + room:
            self.glide_to(top + w.height() + self.BELOW - room)

    def wheelEvent(self, event) -> None:  # noqa: N802
        self._glide.stop()
        super().wheelEvent(event)


# ── The bar across the top ───────────────────────────────────────────────────


class Pill(Pressable):
    """A rounded button with words: a tab, a filter, "Back". `on`: the one that's chosen."""

    def __init__(self, text: str, height: int = 44, size: int = 19, pad: int = 20, slot=None, quiet: bool = False):
        super().__init__(slot)
        self.text_, self.count, self.on, self.quiet = text, 0, False, quiet
        self._size, self._pad = size, pad
        self.glyph, self.chip = "", ("", "")
        self.setFixedHeight(height)
        self._fit()

    def set_icon(self, glyph: str, chip: tuple[str, str]) -> None:
        """A pastel chip with a glyph before the words, as Arcadia's settings rail has."""
        self.glyph, self.chip = glyph, chip
        self._fit()

    def _chip_size(self) -> int:
        return self.height() - 16

    def _fit(self) -> None:
        text_w = QFontMetrics(font(self._size, True)).horizontalAdvance(self.text_)
        if self.glyph:
            chip = self._chip_size()
            w = 5 + chip + 10 + text_w + self._pad + 2
        else:
            w = text_w + 2 * self._pad + 2
        self.setFixedWidth(w + (self._count_width() + 8 if self.count else 0))
        self.setAccessibleName(f"{self.text_}, {self.count}" if self.count else self.text_)
        self.update()

    def _count_width(self) -> int:
        return max(22, QFontMetrics(font(14, True)).horizontalAdvance(str(self.count)) + 12)

    def set_text(self, text: str) -> None:
        if text != self.text_:
            self.text_ = text
            self._fit()

    def set_count(self, count: int) -> None:
        if count != self.count:
            self.count = count
            self._fit()

    def set_on(self, on: bool) -> None:
        if on != self.on:
            self.on = on
            self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHints(HINTS)
        r = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        focused = self.hasFocus()
        fill = (theme.ACCENT if focused else theme.PILL if self.on else theme.SURFACE_HI if self.underMouse()
                else "" if self.quiet else theme.BG_RAISED)
        p.setPen(QPen(QColor(theme.ON_ACCENT), 3) if focused else Qt.PenStyle.NoPen)
        p.setBrush(QColor(fill) if fill else Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        ink = QColor(theme.ON_ACCENT if focused else theme.ON_PILL if self.on else theme.TEXT_DIM)
        x = self._pad
        if self.glyph:
            cs = self._chip_size()
            box = QRectF(r.x() + 5, r.center().y() - cs / 2, cs, cs)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(self.chip[0]))
            p.drawRoundedRect(box, cs * 0.30, cs * 0.30)
            draw_glyph(p, box.adjusted(cs * 0.24, cs * 0.24, -cs * 0.24, -cs * 0.24), self.glyph, QColor(self.chip[1]))
            x = box.right() + 10
        p.setFont(font(self._size, True))
        p.setPen(ink)
        p.drawText(QRectF(x, 0, self.width() - x - self._pad + 2, self.height()), LEFT, self.text_)
        if self.count:
            w = self._count_width()
            box = QRectF(self.width() - self._pad - w + 4, (self.height() - 22) / 2, w, 22)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.ON_ACCENT if focused else theme.ACCENT))
            p.drawRoundedRect(box, 11, 11)
            p.setPen(QColor(theme.ACCENT if focused else theme.ON_ACCENT))
            p.setFont(font(14, True))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, str(self.count))
        p.end()


class PillRow(QWidget):
    """Pills side by side, one of them chosen. The D-pad comes into the row at the chosen one."""

    chosen = pyqtSignal(str)

    def __init__(self, items: Sequence[tuple[str, str]], spacing: int = 10, **look):
        super().__init__()
        self.lay = QHBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(spacing)
        self.pills: dict[str, Pill] = {}
        self.current = items[0][0]
        for key, text in items:
            pill = Pill(text, slot=lambda k=key: self.chosen.emit(k), **look)
            self.pills[key] = pill
            self.lay.addWidget(pill)
        self.choose(self.current)

    def choose(self, key: str) -> None:
        self.current = key
        for k, pill in self.pills.items():
            pill.set_on(k == key)

    def nav_entry(self) -> QWidget:
        """Where the D-pad lands when it comes from outside the row."""
        return self.pills.get(self.current) or next(iter(self.pills.values()))


class KeyCap(Pressable):
    """A controller button beside the tabs ("L1"). It can be tapped, but the D-pad passes it by."""

    def __init__(self, text: str, slot: Callable[[], None]):
        super().__init__(slot)
        self.text_ = text
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setFixedSize(35, 27)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHints(HINTS)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.SURFACE_HI))
        p.drawRoundedRect(QRectF(self.rect()), 9, 9)
        p.setFont(font(14, True))
        p.setPen(QColor(theme.TEXT_DIM))
        p.drawText(QRectF(self.rect()), Qt.AlignmentFlag.AlignCenter, self.text_)
        p.end()


class TopBar(QWidget):
    """Where you are, on every page: the wordmark, the tabs, or the way back from an app's page. On the right the
    room left on the Deck, or what is being set up."""

    H = 96

    def __init__(self, tabs: Sequence[tuple[str, str]], choose: Callable[[str], None], step: Callable[[int], None],
                 back: Callable[[], None], job: Callable[[], None]):
        super().__init__()
        self.setFixedHeight(self.H)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(40, 0, 40, 0)
        lay.setSpacing(0)
        self.back_btn = Pill("Back", slot=back)
        self.back_btn.set_on(True)
        lay.addWidget(self.back_btn)
        self.wordmark = label("", "wordmark", wrap=False)
        lay.addWidget(self.wordmark)
        self.tab_box = QWidget()
        row = QHBoxLayout(self.tab_box)
        row.setContentsMargins(24, 0, 0, 0)
        row.setSpacing(12)
        row.addWidget(KeyCap("L1", lambda: step(-1)))
        self.tabs = PillRow(tabs, 8, pad=16, quiet=True)
        for key, (glyph, pastel) in {"home": ("home", "sage"), "get": ("bag", "sky"),
                                     "mine": ("stack", "lavender")}.items():
            if key in self.tabs.pills:
                self.tabs.pills[key].set_icon(glyph, theme.PASTELS[pastel])
        self.tabs.chosen.connect(choose)
        row.addWidget(self.tabs)
        row.addWidget(KeyCap("R1", lambda: step(1)))
        lay.addWidget(self.tab_box)
        lay.addStretch(1)
        self.right = QPushButton()
        self.right.setObjectName("space")
        self.right.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.right.clicked.connect(lambda _on=False: job())
        lay.addWidget(self.right)
        self.restyle()

    def restyle(self) -> None:
        """After the look was switched."""
        self.wordmark.setText(f'deckhand<span style="color:{theme.ACCENT}">.</span>')

    def show_tabs(self, current: str) -> None:
        self.tabs.choose(current)
        self.back_btn.hide()
        self.wordmark.show()
        self.tab_box.show()

    def show_back(self, to: str) -> None:
        self.back_btn.set_text(f"‹  {to}")
        self.wordmark.hide()
        self.tab_box.hide()
        self.back_btn.show()

    def show_nothing(self) -> None:
        """While something runs that can't be left: no tabs, no way back."""
        self.back_btn.hide()
        self.tab_box.hide()
        self.wordmark.show()


# ── An app's page ────────────────────────────────────────────────────────────


class OptionCard(Pressable):
    """One thing to do with an app: what it's called, and in a few words what that means."""

    H = 78

    def __init__(self, text: str, sub: str, danger: bool, slot: Callable[[], None]):
        super().__init__(slot)
        self.text_, self.sub, self.danger = text, sub, danger
        self.setFixedHeight(self.H)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(f"{text}. {sub}" if sub else text)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHints(HINTS)
        focused = self.hasFocus()
        ink = QColor(theme.DANGER if self.danger else theme.TEXT)
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        p.setPen(QPen(QColor(theme.DANGER if self.danger else theme.ACCENT), 4) if focused else Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.ACCENT_SOFT if focused else theme.SURFACE_HI if self.underMouse() else theme.SURFACE))
        p.drawRoundedRect(r, 24, 24)
        tf, sf = font(18, True), font(15)
        tm, sm = QFontMetrics(tf), QFontMetrics(sf)
        x, w = r.x() + 20, r.width() - 32
        y = r.center().y() - (tm.height() + (sm.height() if self.sub else 0)) / 2
        p.setFont(tf)
        p.setPen(ink)
        p.drawText(QRectF(x, y, w, tm.height()), LEFT, tm.elidedText(self.text_, Qt.TextElideMode.ElideRight, int(w)))
        p.setFont(sf)
        p.setPen(QColor(theme.TEXT_DIM if focused else theme.MUTED))
        p.drawText(QRectF(x, y + tm.height(), w, sm.height()), LEFT,
                   sm.elidedText(self.sub, Qt.TextElideMode.ElideRight, int(w)))
        p.end()


class FactRow(QWidget):
    """Plain facts side by side: what it is over its value ("On this Deck", "0.1.7")."""

    def __init__(self):
        super().__init__()
        self.lay = QHBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(38)
        self.facts: list[tuple[str, str, str]] = []

    def show_facts(self, facts: Sequence[tuple[str, str, str]]) -> None:
        self.facts = list(facts)
        while self.lay.count():
            w = self.lay.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        for what, value, tone in self.facts:
            color = new_color().name() if tone == "new" else theme.MUTED if tone == "muted" else theme.TEXT
            box = QWidget()
            col = QVBoxLayout(box)
            col.setContentsMargins(0, 0, 0, 0)
            col.setSpacing(0)
            top, words = label(what, wrap=False), label(value, wrap=False)
            top.setStyleSheet(f"font-size: 15px; color: {theme.MUTED};")
            words.setStyleSheet(f"font-size: 21px; font-weight: 800; color: {color};")
            col.addWidget(top)
            col.addWidget(words)
            self.lay.addWidget(box)
        self.lay.addStretch(1)
        self.setVisible(bool(self.facts))


class BigPicture(QWidget):
    """An app's picture on a card, at the left of its page."""

    def __init__(self):
        super().__init__()
        self.name, self.picture = "", None
        self.setFixedSize(QSize(300, 300))

    def show_picture(self, name: str, picture: QImage | None) -> None:
        self.name, self.picture = name, picture
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHints(HINTS)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.BG_RAISED))
        r = QRectF(self.rect())
        p.drawRoundedRect(r, 30, 30)
        side = r.width() * 0.63
        box = QRectF(r.center().x() - side / 2, r.center().y() - side / 2, side, side)
        if self.picture is not None:
            ratio = self.devicePixelRatioF()
            pm = QPixmap.fromImage(self.picture.scaled(int(side * ratio), int(side * ratio),
                                                       Qt.AspectRatioMode.KeepAspectRatio,
                                                       Qt.TransformationMode.SmoothTransformation))
            pm.setDevicePixelRatio(ratio)
            w, h = pm.width() / ratio, pm.height() / ratio
            p.drawPixmap(QRectF(box.center().x() - w / 2, box.center().y() - h / 2, w, h).topLeft(), pm)
        else:
            artwork.draw_icon(p, box, self.name, None, artwork.accent_color(self.name))
        p.end()


class JobLine(QWidget):
    """What is being done with an app, in the place of its buttons: words over a bar."""

    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 6, 0, 6)
        lay.setSpacing(12)
        self.words = QLabel()
        self.words.setObjectName("status")
        self.words.setWordWrap(True)
        lay.addWidget(self.words)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        lay.addWidget(self.bar)

    def show_job(self, text: str, pct: int) -> None:
        self.words.setText(text)
        self.bar.setRange(0, 0 if pct < 0 else 100)
        if pct >= 0:
            self.bar.setValue(pct)


class OptionGrid(QWidget):
    """An app page's options, as many beside each other as there's room for."""

    GAP = 14
    LEAST = 216

    def __init__(self):
        super().__init__()
        self.lay = QGridLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(self.GAP)
        self.cards: list[OptionCard] = []
        self._cols = 0

    def set_cards(self, cards: list[OptionCard]) -> None:
        for c in self.cards:
            self.lay.removeWidget(c)
            c.hide()
            c.deleteLater()
        self.cards, self._cols = cards, 0
        self._place()
        for c in cards:
            c.show()
        self.setVisible(bool(cards))

    def _place(self) -> None:
        fits = max(1, min(3, (self.width() + self.GAP) // (self.LEAST + self.GAP)))
        if fits == self._cols:
            return
        for col in range(3):
            self.lay.setColumnStretch(col, 1 if col < fits else 0)
        for i, c in enumerate(self.cards):
            self.lay.addWidget(c, i // fits, i % fits)
        self._cols = fits

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._place()
