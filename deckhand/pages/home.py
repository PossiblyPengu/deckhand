"""Home: how things stand, what is waiting (setup files, installs that didn't finish), what is good to start with."""
from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QFontMetrics, QImage, QPainter, QPen
from PyQt6.QtWidgets import QHBoxLayout, QSizePolicy

from .. import artwork, core, start, theme, updates, versions
from ..tiles import HINTS, LEFT, Pressable, TileData, font
from ..widgets import button, draw_glyph
from .common import PAGE_MARGINS, ago
from .tab import TabPage

MAX_FOUND = 9  # setup files shown: two rows, with "Browse files" in front


class Banner(Pressable):
    """How everything stands: "3 updates ready" with what goes from which version to which, or "Everything is up to
    date". A opens My apps."""

    H = 92

    def __init__(self, slot):
        super().__init__(slot)
        self.title, self.parts, self.checked, self.tone = "", [], "", "ok"
        self.setFixedHeight(self.H)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def show_state(self, title: str, parts: list[str], checked: str, tone: str) -> None:
        """`parts`: what is behind it, as many as fit. `tone`: "new" (updates), "ok", "busy" or "alert" (couldn't
        check)."""
        self.title, self.parts, self.checked, self.tone = title, parts, checked, tone
        self.setAccessibleName(f"{title}. {'  ·  '.join(parts)} {checked}".strip())
        self.update()

    def fitting(self, metrics: QFontMetrics, width: float) -> str:
        """The parts, as many as fit whole: "Arcadia 0.1.8 → 0.2.0  ·  2 more", never one cut in half."""
        for n in range(len(self.parts), 0, -1):
            left = len(self.parts) - n
            text = "  ·  ".join([*self.parts[:n], *([f"{left} more"] if left else [])])
            if metrics.horizontalAdvance(text) <= width:
                return text
        return metrics.elidedText("  ·  ".join(self.parts), Qt.TextElideMode.ElideRight, int(width))

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHints(HINTS)
        focused = self.hasFocus()
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        p.setPen(QPen(QColor(theme.ACCENT), 4) if focused else Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.ACCENT_SOFT if focused else theme.SURFACE if self.underMouse() else theme.BG_RAISED))
        p.drawRoundedRect(r, 24, 24)
        tint, glyph = {"new": (theme.ACCENT, "download"), "alert": ("#f6c08f", "alert"),
                       "busy": ("#b9c7f2", "disc")}.get(self.tone, (theme.GREEN, "check"))
        disc = QRectF(r.x() + 20, r.center().y() - 24, 48, 48)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(tint))
        p.drawEllipse(disc)
        draw_glyph(p, disc.adjusted(13, 13, -13, -13), glyph, QColor(theme.ON_ACCENT))
        tf, df = font(22, True), font(16)
        tm, dm = QFontMetrics(tf), QFontMetrics(df)
        left, right = disc.right() + 18, r.right() - 22
        p.setFont(df)
        if self.checked and width_left(right - left, self.title, tm) > dm.horizontalAdvance(self.checked) + 30:
            w = dm.horizontalAdvance(self.checked) + 2
            p.setPen(QColor(theme.TEXT_DIM if focused else theme.MUTED))
            p.drawText(QRectF(right - w, r.y(), w, r.height()), LEFT, self.checked)
            right -= w + 24
        width = right - left
        top = r.center().y() - (tm.height() + (dm.height() if self.parts else 0)) / 2
        p.setPen(QColor(theme.TEXT_DIM))
        p.drawText(QRectF(left, top + tm.height(), width, dm.height()), LEFT, self.fitting(dm, width - 4))
        p.setFont(tf)
        p.setPen(QColor(theme.TEXT))
        p.drawText(QRectF(left, top, width, tm.height()), LEFT,
                   tm.elidedText(self.title, Qt.TextElideMode.ElideRight, int(width)))
        p.end()


def width_left(width: float, text: str, metrics: QFontMetrics) -> float:
    return width - metrics.horizontalAdvance(text)


class HomePage(TabPage):
    title = "Home"
    key = "home"
    # What to suggest while a kind of thing isn't there yet (start.steps, the ones you pick from).
    SUGGEST = {"stores": ("heroic",), "arcadia": ("arcadia",), "stream": ("xbox-cloud", "solstice"),
               "decky": ("decky",)}
    ORDER = ("arcadia", "heroic", "xbox-cloud", "solstice", "decky")

    def __init__(self, win):
        super().__init__(win)
        self.head.hide()
        news = QHBoxLayout()
        news.setContentsMargins(0, PAGE_MARGINS[1], 0, 20)
        news.setSpacing(14)
        self.banner = Banner(lambda: self.win.open_tab("mine"))
        news.addWidget(self.banner, 1)
        self.update_btn = button("Update all", "main", lambda: self.win.update_all())
        self.update_btn.setStyleSheet("min-height: 68px;")  # (as high as the banner)
        self.update_btn.hide()
        news.addWidget(self.update_btn)
        self.body.addLayout(news)
        self.needed = self.add_section("")  # what this Deck still needs, and installs that didn't finish
        self.files = self.add_section("Setup files")
        self.suggested = self.add_section("Good to start with")
        self.body.addStretch(1)
        self.icons: dict[tuple[str, float], QImage | None] = {}
        self.found: dict[str, core.FoundInstaller] = {}  # tile key → the setup file

    def refresh(self) -> None:
        win = self.win
        state = win.paths.state()
        self._show_standing(state)
        steps = start.steps(win.paths, exe=start.self_exe(), entries=win.deck.entries)
        needed = [TileData(f"step:{st.id}", {"proton": "Get Proton", "steam": "Add to Steam"}[st.id],
                           {"proton": "Windows games run on it", "steam": "For Game Mode"}[st.id],
                           glyph=st.glyph, mark="To do", tone="new") for st in steps if not st.optional and not st.done]
        unfinished = [self.app_tile(k, state) for k in win.deck.leftovers]
        self.needed.show_tiles([*needed, *unfinished], "Needs you" if needed and unfinished else
                               "Set up your Deck" if needed else "Didn't finish")
        self._show_files()
        wanted = {i for st in steps if st.optional and not st.done for i in self.SUGGEST.get(st.id, ())}
        self.suggested.show_tiles(self.app_tile(i, state) for i in self.ORDER if i in wanted and not win.deck.here(i))

    def _show_standing(self, state: dict) -> None:
        """What is waiting, from which version to which, and when that was looked up."""
        win = self.win
        waiting = [win.info(i, state) for i in win.waiting()]
        itself = [i.id for i in waiting if updates.by_itself(i.id)]
        self.update_btn.setVisible(bool(itself))
        self.update_btn.setText("Update all" if len(itself) > 1 else "Update now")
        checked = win.updates_checked_line()
        if win.updates_checking() and not waiting:
            self.banner.show_state("Checking for updates…", ["What is on this Deck, and the newest of each"], "",
                                   "busy")
            return
        infos = [win.info(i, state) for i in versions.catalog() if i in win.have]
        title, parts, tone = updates.standing(infos, bool(checked))
        self.banner.show_state(title, parts, checked, tone)

    def _show_files(self) -> None:
        """The setup files on the Deck, the newest first, behind "Browse files"."""
        installed = {a.installer for a in self.win.deck.library if a.installer}
        found = core.find_installers(self.win.installer_dirs)
        self.found = {f"file:{f.path}": f for f in found[:MAX_FOUND]}
        tiles = [TileData("browse", "Browse files", "Any folder or drive", glyph="folder")]
        for key, f in self.found.items():
            icon = self.icon_of(f.path)
            tiles.append(TileData(key, core.guess_name(f.path), f"{core.human_size(f.size)}, {ago(f.mtime)}", icon,
                                  "" if icon is not None else "download",
                                  "Installed" if str(f.path) in installed else ""))
        more = f"  ·  {len(found)} found, the newest {MAX_FOUND} here" if len(found) > MAX_FOUND else ""
        self.files.show_tiles(tiles, f"Setup files{more}" if found else "Install a Windows program from its setup file")

    def icon_of(self, path: Path) -> QImage | None:
        """The installer's own icon (cached: installers can be big)."""
        try:
            key = (str(path), path.stat().st_mtime)
        except OSError:
            return None
        if key not in self.icons:
            try:
                self.icons[key] = artwork.load_exe_icon(path)
            except Exception:  # noqa: BLE001 — a damaged file just gets the plain tile
                self.icons[key] = None
        return self.icons[key]

    def chosen(self, key: str) -> None:
        self.at = key
        if key == "browse":
            self.win.browse_installers()
        elif key in self.found:
            self.win.confirm_install(self.found[key].path)
        elif key == "step:proton":
            self.win.open_app("ge-proton")
        elif key == "step:steam":
            self.win.add_self_to_steam()
        else:
            self.win.open_app(key)

    def first(self):
        if self.needed.grid.tiles:
            return super().first()
        if self.update_btn.isVisible():
            return self.update_btn
        tiles = list(self.files.grid.tiles.values())
        return tiles[1] if len(tiles) > 1 else tiles[0]

    def x(self) -> None:
        self.win.browse_installers()

    def more_hints(self):
        return [("X", "Browse files", self.x)]
