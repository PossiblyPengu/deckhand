"""The front door: how things stand (updates, room, versions) and six big cards, one per section. D-pad to a card, A to
open it, B to come back here."""
from __future__ import annotations

from PyQt6.QtCore import QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QGridLayout, QHBoxLayout, QPushButton, QSizePolicy, QVBoxLayout

from .. import __version__, core, start, theme, updates, versions
from ..widgets import button, draw_glyph, label
from .common import PAGE_MARGINS, Page

# key, title, glyph, what is inside (the first and last lines are replaced by live facts)
SECTIONS = (
    ("start", "Start", "flag", "A checklist for a new Deck"),
    ("install", "Install", "download", "Windows programs and games"),
    ("stores", "Games", "bag", "Arcadia, Heroic, Battle.net"),
    ("stream", "Stream", "signal", "Xbox Cloud, GeForce NOW"),
    ("addons", "Tools", "plus", "GE-Proton, Decky, Discord"),
    ("installed", "Installed", "stack", "Fix, back up or remove"),
)


class SectionCard(QPushButton):
    """A big card that grows with the screen: a coloured glyph at the top, the section's name and one line about it
    at the bottom."""

    MIN_W, MIN_H = 280, 132

    def __init__(self, key: str, title: str, glyph: str, detail: str, tint: QColor):
        super().__init__()
        self.key, self.title, self.glyph, self.detail, self.tint = key, title, glyph, detail, tint
        self.waiting = 0  # updates for what this section lists: a mark in the card's corner
        self.setMinimumSize(self.MIN_W, self.MIN_H)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(title)
        self.setObjectName("card")

    def set_detail(self, text: str) -> None:
        if text != self.detail:
            self.detail = text
            self.update()

    def set_waiting(self, count: int) -> None:
        if count != self.waiting:
            self.waiting = count
            self.update()

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(self.MIN_W, self.MIN_H)

    def fonts(self) -> tuple[QFont, QFont]:
        """The title and detail fonts for the card's current size."""
        h = self.height()
        title = QFont()
        title.setPixelSize(int(max(26, min(36, h * 0.14))))
        title.setBold(True)
        detail = QFont()
        detail.setPixelSize(int(max(16, min(20, h * 0.075))))
        return title, detail

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        focused = self.hasFocus()
        r = QRectF(self.rect()).adjusted(3, 3, -3, -3)
        card = QPainterPath()
        card.addRoundedRect(r, 28, 28)
        p.fillPath(card, QColor(theme.ACCENT_SOFT if focused else theme.SURFACE_HI if self.underMouse()
                                else theme.SURFACE))
        if focused:  # (where the controller is: the soft accent with a clear accent outline)
            p.setPen(QPen(QColor(theme.ACCENT), 4))
            p.drawPath(card)
        pad = max(20.0, min(30.0, r.width() * 0.07))
        title_font, detail_font = self.fonts()
        tm, dm = QFontMetrics(title_font), QFontMetrics(detail_font)
        text_h = tm.height() + 6 + dm.height() * 2
        room = r.height() - text_h - pad * 2 - 12
        compact = room < 56  # (a short card, as in a scaled desktop: the glyph goes beside the words, not above)
        if compact:
            side = max(36.0, min(64.0, r.height() - pad * 2))
            disc = QRectF(r.x() + pad, r.center().y() - side / 2, side, side)
        else:
            side = min(120.0, room)
            disc = QRectF(r.x() + pad, r.y() + pad, side, side)
        p.setBrush(self.tint)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(disc)
        inset = side * 0.24
        draw_glyph(p, disc.adjusted(inset, inset, -inset, -inset), self.glyph, QColor(theme.ON_ACCENT))
        left = disc.right() + 16 if compact else r.x() + pad
        width = r.right() - pad - left
        lines = 1 if dm.horizontalAdvance(self.detail) <= width else 2
        bottom = (r.center().y() + (tm.height() + 6 + dm.height() * lines) / 2) if compact else r.bottom() - pad
        detail_rect = QRectF(left, bottom - dm.height() * lines, width, dm.height() * lines)
        title_rect = QRectF(left, detail_rect.y() - 6 - tm.height(), width, tm.height())
        p.setFont(title_font)
        p.setPen(QColor(theme.TEXT))
        p.drawText(title_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   tm.elidedText(self.title, Qt.TextElideMode.ElideRight, int(width)))
        p.setFont(detail_font)
        p.setPen(QColor(theme.TEXT_DIM))
        text = dm.elidedText(self.detail, Qt.TextElideMode.ElideRight, int(width * 2 - 20))
        p.drawText(detail_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap, text)
        if self.waiting:
            f = QFont()
            f.setPixelSize(14)
            f.setBold(True)
            # (On a short card the words are where the pill would go: just the number, on the glyph's shoulder.)
            mark = f"{self.waiting}" if compact else f"{self.waiting} update{'s' * (self.waiting != 1)}"
            w = max(28, QFontMetrics(f).horizontalAdvance(mark) + (16 if compact else 24))
            top = min(pad, 20.0)
            box = (QRectF(disc.right() - 18, disc.y() - 6, w, 28) if compact else
                   QRectF(r.right() - top - w, r.y() + top, w, 28))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.ACCENT))
            p.drawRoundedRect(box, 14, 14)
            p.setFont(f)
            p.setPen(QColor(theme.ON_ACCENT))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, mark)


class StatusCard(QPushButton):
    """How everything stands, across the top: "3 updates ready" with what goes from which version to which, or
    "Everything is up to date". A opens the Updates page."""

    H = 88

    def __init__(self):
        super().__init__()
        self.title, self.parts, self.checked, self.tone = "", [], "", "ok"
        self.setObjectName("card")
        self.setFixedHeight(self.H)
        self.setMinimumWidth(300)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def show_state(self, title: str, parts: list[str], checked: str, tone: str) -> None:
        """`parts`: what is behind it, as many as fit. `tone`: "new" (updates), "ok", "busy" or "alert" (couldn't
        check)."""
        self.title, self.parts, self.checked, self.tone = title, parts, checked, tone
        self.setAccessibleName(f"{title}. {self.detail} {checked}".strip())
        self.update()

    @property
    def detail(self) -> str:
        return "  ·  ".join(self.parts)

    def fitting(self, metrics: QFontMetrics, width: float) -> str:
        """The detail with as many whole parts as fit: "Arcadia 0.1.8 → 0.2.0  ·  2 more", never one cut in half."""
        for n in range(len(self.parts), 0, -1):
            left = len(self.parts) - n
            text = "  ·  ".join([*self.parts[:n], *([f"{left} more"] if left else [])])
            if metrics.horizontalAdvance(text) <= width:
                return text
        return metrics.elidedText(self.detail, Qt.TextElideMode.ElideRight, int(width))

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        focused = self.hasFocus()
        r = QRectF(self.rect()).adjusted(3, 3, -3, -3)
        card = QPainterPath()
        card.addRoundedRect(r, 26, 26)
        p.fillPath(card, QColor(theme.ACCENT_SOFT if focused else theme.SURFACE if self.underMouse()
                                else theme.BG_RAISED))
        p.setPen(QPen(QColor(theme.ACCENT if focused or self.tone == "new" else theme.LINE), 4 if focused else 2))
        p.drawPath(card)
        tint, glyph = {"new": (theme.ACCENT, "download"), "alert": ("#f6c08f", "alert"),
                       "busy": ("#b9c7f2", "disc")}.get(self.tone, (theme.GREEN, "check"))
        side = 48.0
        disc = QRectF(r.x() + 20, r.center().y() - side / 2, side, side)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(tint))
        p.drawEllipse(disc)
        draw_glyph(p, disc.adjusted(13, 13, -13, -13), glyph, QColor(theme.ON_ACCENT))
        tf, df = QFont(), QFont()
        tf.setPixelSize(22)
        tf.setBold(True)
        df.setPixelSize(16)
        tm, dm = QFontMetrics(tf), QFontMetrics(df)
        left, right = disc.right() + 18, r.right() - 22
        if self.checked:
            w = dm.horizontalAdvance(self.checked) + 2
            p.setFont(df)
            p.setPen(QColor(theme.TEXT_DIM if focused else theme.MUTED))
            p.drawText(QRectF(right - w, r.y(), w, r.height()),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, self.checked)
            right -= w + 24
        width = right - left
        top = r.center().y() - (tm.height() + (dm.height() if self.parts else 0)) / 2
        flags = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        p.setFont(tf)
        p.setPen(QColor(theme.TEXT))
        p.drawText(QRectF(left, top, width, tm.height()), flags,
                   tm.elidedText(self.title, Qt.TextElideMode.ElideRight, int(width)))
        p.setFont(df)
        p.setPen(QColor(theme.TEXT_DIM))
        p.drawText(QRectF(left, top + tm.height(), width, dm.height()), flags, self.fitting(dm, width - 6))
        p.end()


class HubPage(Page):
    """Where Deckhand opens, and where B from any section lands."""

    title = "Deckhand"
    COLUMNS = 3

    def __init__(self, win):
        super().__init__(win)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(*PAGE_MARGINS)
        outer.setSpacing(14)
        head = QHBoxLayout()
        head.setSpacing(10)
        mark = label(f'deckhand<span style="color:{theme.ACCENT}">.</span>', "wordmark", wrap=False)
        head.addWidget(mark)
        head.addStretch(1)
        self.version = label(f"Deckhand {__version__}", "chip", wrap=False)
        self.steamos = label("", "chip", wrap=False)
        self.space = label("", "chip", wrap=False)
        for chip in (self.version, self.steamos, self.space):
            head.addWidget(chip, 0, Qt.AlignmentFlag.AlignVCenter)
        self.menu_btn = button("Menu", "small", slot=lambda: self.win.open_menu())
        head.addSpacing(6)
        head.addWidget(self.menu_btn)
        outer.addLayout(head)
        news = QHBoxLayout()
        news.setSpacing(12)
        self.status = StatusCard()
        self.status.clicked.connect(lambda _x=False: self.win.show_updates())
        news.addWidget(self.status, 1)
        self.update_btn = button("Update all", "primary", lambda: self.win.update_all())
        self.update_btn.hide()
        news.addWidget(self.update_btn)
        outer.addLayout(news)
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(18)
        tints = [QColor(c) for c in theme.HUB_TINTS]
        self.cards: dict[str, SectionCard] = {}
        for i, (key, title, glyph, detail) in enumerate(SECTIONS):
            c = SectionCard(key, title, glyph, detail, tints[i % len(tints)])
            c.clicked.connect(lambda _x=False, k=key: self.win.switch_section(k))
            self.cards[key] = c
            grid.addWidget(c, i // self.COLUMNS, i % self.COLUMNS)
        for col in range(self.COLUMNS):
            grid.setColumnStretch(col, 1)
        for row in range((len(SECTIONS) + self.COLUMNS - 1) // self.COLUMNS):
            grid.setRowStretch(row, 1)
        outer.addLayout(grid, 1)  # the cards take all the room under the status line

    def refresh_space(self) -> None:
        self.space.setText(f"{core.human_size(core.free_space(self.win.paths.root))} free")

    def refresh_status(self) -> None:
        """The line across the top: what is waiting, from which version to which, and when that was looked up."""
        win = self.win
        state = win.paths.state()
        waiting = [win.info(i, state) for i in win.waiting()]
        checked = win.updates_checked_line()
        itself = [i.id for i in waiting if updates.by_itself(i.id)]
        self.update_btn.setVisible(bool(itself))
        self.update_btn.setText("Update all" if len(itself) > 1 else "Update now")
        if win.updates_checking() and not waiting:
            self.status.show_state("Checking for updates…", ["What is on this Deck, and the newest of each"], "", "busy")
            return
        infos = [win.info(i, state) for i in versions.catalog() if i in win.have]
        title, parts, tone = updates.standing(infos, bool(checked))
        self.status.show_state(title, parts, checked, tone)

    def refresh_count(self) -> None:
        count = self.win.installed_count()
        self.cards["installed"].set_detail(f"{count} program{'s' * (count != 1)}" if count else "Nothing installed yet")

    def refresh(self) -> None:
        self.refresh_space()
        self.refresh_status()
        steamos = core.steamos_version()
        self.steamos.setText(f"SteamOS {steamos}")
        self.steamos.setVisible(bool(steamos))
        self.left = left = start.to_go(start.steps(self.win.paths, exe=start.self_exe()))
        self.cards["start"].set_detail(f"{left} step{'s' * (left != 1)} to go" if left else "All set up")
        self.refresh_count()
        # Each card says when something it lists has an update waiting.
        for key in ("stores", "stream", "addons"):
            waiting = [f for f in self.win.addon_updates.values() if f.section == key]
            self.cards[key].set_waiting(len(waiting))
            self.cards[key].set_detail(
                f"New: {waiting[0].name}" if len(waiting) == 1 else f"{len(waiting)} updates waiting" if waiting
                else next(d for k, _t, _g, d in SECTIONS if k == key))

    def enter(self) -> None:
        self.refresh()
        came_from, self.came_from = getattr(self, "came_from", None), None
        if came_from in self.cards or came_from == "updates":
            self.cards.get(came_from, self.status).setFocus()
            return
        (self.cards["start"] if self.left else self.cards["install"]).setFocus()

    def hints(self):
        return [("A", "Open", self.win.nav_activate), ("☰", "Menu", self.win.open_menu)]

    def back(self) -> None:
        pass


__all__ = ["HubPage", "SectionCard", "StatusCard", "SECTIONS"]
