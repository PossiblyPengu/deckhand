"""Program icons and Steam library artwork, drawn with Qt.

Non-Steam shortcuts show up as blank tiles in Game Mode. We render simple artwork from the
program's own icon and name and drop it where Steam looks for custom art
(userdata/<user>/config/grid/<appid>p.png etc.), never overwriting art the user added.
"""
from __future__ import annotations

import functools
import hashlib
import zlib
from pathlib import Path

from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt
from PyQt6.QtGui import (QColor, QFont, QFontMetricsF, QImage, QLinearGradient, QPainter, QPainterPath, QPen,
                         QRadialGradient)

from . import core, theme

# Steam's file names for a shortcut's custom artwork, and their sizes.
STEAM_ART = {
    "p": (600, 900),       # library capsule (portrait)
    "": (920, 430),        # wide capsule / recent games
    "_hero": (1920, 620),  # banner at the top of the game page
    "_logo": (1280, 400),  # drawn over the hero
}


def load_exe_icon(exe: Path | str) -> QImage | None:
    data = core.exe_icon_data(Path(exe))
    if not data:
        return None
    img = QImage.fromData(data)
    return None if img.isNull() else img.convertToFormat(QImage.Format.Format_ARGB32)


def save_icon(img: QImage, path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    if img.width() < 256:
        img = img.scaled(256, 256, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    img.save(str(path), "PNG")
    return str(path)


@functools.lru_cache(maxsize=None)
def logo(key: str) -> QImage | None:
    """A streaming service's, game store's or add-on's own logo (core.logo_file)."""
    path = core.logo_file(key)
    return load_icon(str(path)) if path else None


def load_icon(path: str) -> QImage | None:
    if not path:
        return None
    img = QImage(path)
    return None if img.isNull() else img


def accent_color(name: str, icon: QImage | None = None) -> QColor:
    """A pleasant colour for backgrounds: the icon's average hue, or one derived from the name."""
    if icon is not None:
        small = icon.scaled(8, 8, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
        r = g = b = n = 0
        for y in range(small.height()):
            for x in range(small.width()):
                c = small.pixelColor(x, y)
                if c.alpha() > 128:
                    r, g, b, n = r + c.red(), g + c.green(), b + c.blue(), n + 1
        if n:
            c = QColor(r // n, g // n, b // n)
            h, s, _v, _a = c.getHsv()
            if s > 40:
                return QColor.fromHsv(h, min(200, max(120, s)), 150)
    hue = zlib.crc32(name.encode()) % 360
    return QColor.fromHsv(hue, 150, 150)


def initials(name: str) -> str:
    words = [w for w in name.replace("-", " ").split() if w[:1].isalnum()]
    if not words:
        return "?"
    return (words[0][0] + (words[1][0] if len(words) > 1 else "")).upper()


def draw_icon(p: QPainter, rect: QRectF, name: str, icon: QImage | None, color: QColor) -> None:
    """The program's icon, or its initials on a rounded coloured square."""
    if icon is not None:
        scaled = icon.scaled(int(rect.width()), int(rect.height()), Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
        x = rect.x() + (rect.width() - scaled.width()) / 2
        y = rect.y() + (rect.height() - scaled.height()) / 2
        p.drawImage(QPointF(x, y), scaled)
        return
    path = QPainterPath()
    path.addRoundedRect(rect, rect.width() * 0.22, rect.width() * 0.22)
    grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
    grad.setColorAt(0, color.lighter(135))
    grad.setColorAt(1, color.darker(140))
    p.fillPath(path, grad)
    f = QFont()
    f.setBold(True)
    f.setPixelSize(int(rect.height() * 0.42))
    p.setFont(f)
    p.setPen(QColor("white"))
    p.drawText(rect, Qt.AlignmentFlag.AlignCenter, initials(name))


def _background(p: QPainter, w: int, h: int, color: QColor) -> None:
    grad = QLinearGradient(0, 0, w * 0.4, h)
    grad.setColorAt(0, color.darker(110))
    grad.setColorAt(1, QColor("#0e141b"))
    p.fillRect(0, 0, w, h, grad)
    glow = QRadialGradient(QPointF(w * 0.5, h * 0.35), max(w, h) * 0.6)
    c = QColor(color.lighter(160))
    c.setAlpha(90)
    glow.setColorAt(0, c)
    glow.setColorAt(1, QColor(0, 0, 0, 0))
    p.fillRect(0, 0, w, h, glow)


def _title(p: QPainter, rect: QRectF, name: str, px: int) -> None:
    f = QFont()
    f.setBold(True)
    f.setPixelSize(px)
    p.setFont(f)
    flags = Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap
    p.setPen(QColor(0, 0, 0, 150))
    p.drawText(rect.translated(0, px * 0.06), flags, name)
    p.setPen(QColor("white"))
    p.drawText(rect, flags, name)


def render(kind: str, name: str, icon: QImage | None) -> QImage:
    """One piece of Steam artwork: kind is a key of STEAM_ART."""
    w, h = STEAM_ART[kind]
    img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(QColor(0, 0, 0, 0))
    color = accent_color(name, icon)
    p = QPainter(img)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
                     | QPainter.RenderHint.TextAntialiasing)
    if kind == "p":
        _background(p, w, h, color)
        draw_icon(p, QRectF(w * 0.25, h * 0.2, w * 0.5, w * 0.5), name, icon, color)
        _title(p, QRectF(40, h * 0.58, w - 80, h * 0.3), name, 64)
    elif kind == "":
        _background(p, w, h, color)
        draw_icon(p, QRectF(60, h * 0.2, h * 0.6, h * 0.6), name, icon, color)
        _title(p, QRectF(60 + h * 0.6 + 40, 30, w - h * 0.6 - 160, h - 60), name, 54)
    elif kind == "_hero":
        _background(p, w, h, color)
        p.setOpacity(0.18)
        draw_icon(p, QRectF(w - h * 1.1, -h * 0.15, h * 1.3, h * 1.3), name, icon, color)
        p.setOpacity(1.0)
    else:  # logo: transparent, just the name
        _title(p, QRectF(0, 0, w, h), name, 110)
    p.end()
    return img


def write_steam_artwork(appid: int, name: str, icon: QImage | None, grid_dirs: list[Path],
                        downloaded: dict[str, bytes] | None = None, app_art: str = "",
                        replace: set[str] | None = None, if_changed: bool = False) -> list[str]:
    """Save artwork for a shortcut in every Steam user's grid folder. Returns the files written.
    `downloaded`: image files to use instead of drawing (by kind, e.g. from SteamGridDB).
    `app_art`: "deckhand", "arcadia" or "solstice" to use that app's own art set for all four kinds.
    `replace`: images Deckhand wrote before and may replace; any other existing image wins.
    `if_changed`: leave images that already show what would be written (only the rest are written)."""
    written: list[str] = []
    if not appid:
        return written
    downloaded = {} if app_art else (downloaded or {})
    replace = {str(p) for p in replace or ()}
    if app_art:
        images = {kind: render_app(app_art, kind) for kind in STEAM_ART}
    else:
        images = {kind: render(kind, name, icon) for kind in STEAM_ART if kind not in downloaded}
    payload: dict[str, tuple[bytes, str]] = {}
    for kind in STEAM_ART:
        if kind in downloaded:
            data = downloaded[kind]
            payload[kind] = (data, ".jpg" if data[:3] == b"\xff\xd8\xff" else ".png")
        else:
            payload[kind] = (_png_data(images[kind]), ".png")
    for grid in grid_dirs:
        try:
            grid.mkdir(parents=True, exist_ok=True)
        except OSError:
            continue
        for kind in STEAM_ART:
            data, ext = payload[kind]
            target = grid / f"{appid}{kind}{ext}"
            existing = [target.with_suffix(e) for e in (".png", ".jpg", ".jpeg", ".webp")
                        if target.with_suffix(e).exists()]
            if any(str(p) not in replace for p in existing):
                continue  # user's own art (SteamGridDB, Decky…) wins
            for p in existing:
                if p != target:
                    try:
                        p.unlink()
                    except OSError:
                        pass
            if if_changed and target.is_file():
                try:
                    now = target.read_bytes()
                    if now == data or same_picture(QImage.fromData(now), QImage.fromData(data)):
                        continue  # (already the image Deckhand would write)
                except OSError:
                    pass
            try:
                ok = target.write_bytes(data) > 0
            except OSError:
                ok = False
            if ok:
                written.append(str(target))
    return written


def remove_files(files: list[str]) -> None:
    for f in files:
        try:
            Path(f).unlink()
        except OSError:
            pass


# ── Deckhand's own icon: "d." ────────────────────────────────────────────────
#
# Drawn from shapes rather than a font, so it looks the same on every system: a lowercase d (a ring
# and a stem) in warm white, and the wordmark's coral full stop, on a graphite rounded square.

LOGO_BG_TOP, LOGO_BG_BOTTOM = "#26282e", "#111214"
LOGO_INK, LOGO_DOT = "#f4f1ec", "#ff6b4a"


def draw_logo(p: QPainter, r: QRectF, background: bool = True) -> None:
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = min(r.width(), r.height())
    x0, y0 = r.x() + (r.width() - s) / 2, r.y() + (r.height() - s) / 2
    if background:
        g = QLinearGradient(x0, y0, x0, y0 + s)
        g.setColorAt(0, QColor(LOGO_BG_TOP))
        g.setColorAt(1, QColor(LOGO_BG_BOTTOM))
        bg = QPainterPath()
        bg.addRoundedRect(QRectF(x0, y0, s, s), s * 0.22, s * 0.22)
        p.fillPath(bg, g)
    u = s / 100  # design grid: 100 × 100
    t = 11 * u  # stroke weight
    # the bowl: a ring, centred low-left
    cx, cy, ro = x0 + 42 * u, y0 + 60 * u, 20 * u
    bowl = QPainterPath()
    bowl.addEllipse(QPointF(cx, cy), ro, ro)
    hole = QPainterPath()
    hole.addEllipse(QPointF(cx, cy), ro - t, ro - t)
    bowl = bowl.subtracted(hole)
    # the stem: from the ascender down to the baseline, on the bowl's right edge
    stem = QPainterPath()
    stem.addRoundedRect(QRectF(cx + ro - t, y0 + 20 * u, t, cy + ro - (y0 + 20 * u)), t / 2, t / 2)
    p.fillPath(bowl.united(stem), QColor(LOGO_INK))
    # the full stop
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(LOGO_DOT))
    d = 7.5 * u
    p.drawEllipse(QPointF(x0 + 76 * u, cy + ro - d), d, d)
    p.restore()


def logo_image(size: int = 256, background: bool = True) -> QImage:
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    draw_logo(p, QRectF(0, 0, size, size), background)
    p.end()
    return img


# ── Deckhand's, Arcadia's and Solstice's own Steam artwork ──────────────────
#
# The three suite apps get a full art set in their own look, painted from the same shapes as their marks: Deckhand's
# graphite tile with the warm-white "d.", coral full stop and Fraunces wordmark; Arcadia's lilac, deep ink "a." and
# pink full stop; Solstice's night sky with its ring of sun and moon and Fraunces wordmark. Every other shortcut keeps
# the generated art from render().

APP_ART_BG = {"deckhand": ("#23252b", "#0d0e11"), "arcadia": ("#d9cdf7", "#c0aeee"),
              "solstice": ("#1f2536", "#0b0d14")}
ARCADIA_INK, ARCADIA_DOT = "#2b2238", "#f08fae"
SOLSTICE_SUN, SOLSTICE_MOON, SOLSTICE_INK = "#f6b73c", "#c9d6ff", "#f3f6fc"
APP_ART_IDS = {"deckhand": "deckhand", "addon-arcadia": "arcadia", "addon-solstice": "solstice"}


def app_art_key(app_id: str) -> str:
    """Which own Steam art set one of Deckhand's apps uses ("deckhand", "arcadia", "solstice"), or "" for any other
    shortcut."""
    return APP_ART_IDS.get(app_id, "")


def draw_solstice_mark(p: QPainter, r: QRectF) -> None:
    """Solstice's mark (assets/solstice.svg in its project, on a 512 grid): a gold sun and a pale moon lined up as one
    ring, with a thin white edge and five short rays."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = min(r.width(), r.height())
    u = s / 512
    x0, y0 = r.x() + (r.width() - s) / 2, r.y() + (r.height() - s) / 2

    def at(x: float, y: float) -> QPointF:
        return QPointF(x0 + x * u, y0 + y * u)

    def circle(x: float, radius: float) -> QPainterPath:
        path = QPainterPath()
        path.addEllipse(at(x, 256), radius * u, radius * u)
        return path

    ring = circle(256, 168)
    moon = circle(344, 168)
    hole = circle(250, 128)
    p.fillPath(circle(168, 168).intersected(ring).subtracted(moon).subtracted(circle(344, 150)).subtracted(hole),
               QColor(SOLSTICE_SUN))
    p.fillPath(moon.intersected(ring).subtracted(hole), QColor(SOLSTICE_MOON))
    edge = QColor("#ffffff")
    edge.setAlphaF(0.85)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(edge, 10 * u))
    p.drawPath(ring)
    rays = QPen(QColor(SOLSTICE_SUN), 14 * u)
    rays.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(rays)
    for x1, y1, x2, y2 in ((256, 46, 256, 76), (132, 84, 153, 105), (380, 84, 359, 105), (58, 256, 88, 256),
                           (424, 256, 454, 256)):
        p.drawLine(at(x1, y1), at(x2, y2))
    p.restore()


def draw_arcadia_mark(p: QPainter, r: QRectF) -> None:
    """Arcadia's mark: a lowercase "a" (a ring and a stem) in deep ink, with a pink full stop."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = min(r.width(), r.height())
    x0, y0 = r.x() + (r.width() - s) / 2, r.y() + (r.height() - s) / 2
    u = s / 100
    t = 11 * u
    cx, cy, ro = x0 + 40 * u, y0 + 60 * u, 21 * u
    bowl = QPainterPath()
    bowl.addEllipse(QPointF(cx, cy), ro, ro)
    hole = QPainterPath()
    hole.addEllipse(QPointF(cx, cy), ro - t, ro - t)
    bowl = bowl.subtracted(hole)
    stem = QPainterPath()
    stem.addRoundedRect(QRectF(cx + ro - t, y0 + 36 * u, t, cy + ro - (y0 + 36 * u)), t / 2, t / 2)
    p.fillPath(bowl.united(stem), QColor(ARCADIA_INK))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(ARCADIA_DOT))
    d = 7.5 * u
    p.drawEllipse(QPointF(x0 + 76 * u, y0 + 65 * u), d, d)
    p.restore()


def _wordmark(p: QPainter, rect: QRectF, text: str, px: int, color: str, dot: str = "") -> None:
    """`text` in Fraunces, centred in `rect` and shrunk to fit, with a round full stop in `dot` after it."""
    while True:
        f = QFont(theme.TITLE_FONT)
        f.setWeight(QFont.Weight.DemiBold)
        f.setPixelSize(px)
        fm = QFontMetricsF(f)
        dot_r = px * 0.115 if dot else 0.0
        gap = px * 0.07 if dot else 0.0
        width = fm.horizontalAdvance(text) + (gap + dot_r * 2 if dot else 0.0)
        if width <= rect.width() or px <= 16:
            break
        px -= 2
    x = rect.x() + (rect.width() - width) / 2
    baseline = rect.y() + rect.height() / 2 + (fm.ascent() - fm.descent()) / 2
    p.setFont(f)
    p.setPen(QColor(color))
    p.drawText(QPointF(x, baseline), text)
    if dot:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(dot))
        p.drawEllipse(QPointF(x + fm.horizontalAdvance(text) + gap + dot_r, baseline - dot_r), dot_r, dot_r)


def _art_bg(p: QPainter, w: int, h: int, app_art: str) -> None:
    top, bottom = APP_ART_BG[app_art]
    grad = QLinearGradient(0, 0, w * 0.3, h)
    grad.setColorAt(0, QColor(top))
    grad.setColorAt(1, QColor(bottom))
    p.fillRect(0, 0, w, h, grad)


def _glow(p: QPainter, w: int, h: int, cx: float, cy: float, radius: float, color: str, alpha: int) -> None:
    grad = QRadialGradient(QPointF(cx, cy), radius)
    c0 = QColor(color)
    c0.setAlpha(alpha)
    c1 = QColor(color)
    c1.setAlpha(0)
    grad.setColorAt(0, c0)
    grad.setColorAt(1, c1)
    p.fillRect(0, 0, w, h, grad)


def _deckhand_art(p: QPainter, kind: str, w: int, h: int) -> None:
    if kind == "_logo":
        _wordmark(p, QRectF(0, 0, w, h), "Deckhand", 170, LOGO_INK, LOGO_DOT)
        return
    _art_bg(p, w, h, "deckhand")
    if kind == "p":
        _glow(p, w, h, w * 0.5, h * 0.4, w * 0.62, LOGO_INK, 34)
        draw_logo(p, QRectF(w * 0.23, h * 0.23, w * 0.54, w * 0.54), background=False)
        _wordmark(p, QRectF(40, h * 0.64, w - 80, h * 0.16), "Deckhand", 96, LOGO_INK, LOGO_DOT)
    elif kind == "":
        _glow(p, w, h, w * 0.24, h * 0.5, h * 0.9, LOGO_INK, 34)
        draw_logo(p, QRectF(70, h * 0.5 - h * 0.34, h * 0.68, h * 0.68), background=False)
        _wordmark(p, QRectF(380, 60, w - 440, h - 120), "Deckhand", 104, LOGO_INK, LOGO_DOT)
    else:  # hero: a quiet banner with the mark large and faint on the right (Steam draws the logo over it)
        _glow(p, w, h, w * 0.32, h * 0.5, h * 1.15, LOGO_INK, 30)
        _glow(p, w, h, w * 0.9, h * 0.55, h * 0.6, LOGO_DOT, 18)
        p.save()
        p.setOpacity(0.12)
        draw_logo(p, QRectF(w - h * 0.92, h * 0.08, h * 0.84, h * 0.84), background=False)
        p.restore()


ARCADIA_GLOW = ("#f7b2c4", "#b9c7f2")


def _arcadia_art(p: QPainter, kind: str, w: int, h: int) -> None:
    if kind == "_logo":
        _wordmark(p, QRectF(0, 0, w, h), "Arcadia", 170, ARCADIA_INK, ARCADIA_DOT)
        return
    _art_bg(p, w, h, "arcadia")
    if kind == "p":
        _glow(p, w, h, w * 0.28, h * 0.24, w * 0.72, ARCADIA_GLOW[0], 110)
        _glow(p, w, h, w * 0.76, h * 0.7, w * 0.62, ARCADIA_GLOW[1], 90)
        draw_arcadia_mark(p, QRectF(w * 0.23, h * 0.23, w * 0.54, w * 0.54))
        _wordmark(p, QRectF(40, h * 0.64, w - 80, h * 0.16), "Arcadia", 96, ARCADIA_INK, ARCADIA_DOT)
    elif kind == "":
        _glow(p, w, h, w * 0.2, h * 0.3, h * 0.95, ARCADIA_GLOW[0], 110)
        _glow(p, w, h, w * 0.75, h * 0.8, h * 0.8, ARCADIA_GLOW[1], 90)
        draw_arcadia_mark(p, QRectF(70, h * 0.5 - h * 0.34, h * 0.68, h * 0.68))
        _wordmark(p, QRectF(380, 60, w - 440, h - 120), "Arcadia", 104, ARCADIA_INK, ARCADIA_DOT)
    else:
        _glow(p, w, h, w * 0.25, h * 0.3, h * 1.1, ARCADIA_GLOW[0], 110)
        _glow(p, w, h, w * 0.8, h * 0.75, h * 0.9, ARCADIA_GLOW[1], 90)
        p.save()
        p.setOpacity(0.16)
        draw_arcadia_mark(p, QRectF(w - h * 0.92, h * 0.08, h * 0.84, h * 0.84))
        p.restore()


def _solstice_art(p: QPainter, kind: str, w: int, h: int) -> None:
    if kind == "_logo":
        _wordmark(p, QRectF(0, 0, w, h), "Solstice", 170, SOLSTICE_INK)
        return
    _art_bg(p, w, h, "solstice")
    if kind == "p":
        _glow(p, w, h, w * 0.28, h * 0.24, w * 0.72, SOLSTICE_SUN, 65)
        _glow(p, w, h, w * 0.76, h * 0.7, w * 0.62, SOLSTICE_MOON, 45)
        draw_solstice_mark(p, QRectF(w * 0.2, h * 0.17, w * 0.6, w * 0.6))
        _wordmark(p, QRectF(40, h * 0.64, w - 80, h * 0.16), "Solstice", 96, SOLSTICE_INK)
    elif kind == "":
        _glow(p, w, h, w * 0.2, h * 0.3, h * 0.95, SOLSTICE_SUN, 65)
        _glow(p, w, h, w * 0.75, h * 0.8, h * 0.8, SOLSTICE_MOON, 45)
        draw_solstice_mark(p, QRectF(70, h * 0.5 - h * 0.34, h * 0.68, h * 0.68))
        _wordmark(p, QRectF(380, 60, w - 440, h - 120), "Solstice", 104, SOLSTICE_INK)
    else:
        _glow(p, w, h, w * 0.25, h * 0.3, h * 1.1, SOLSTICE_SUN, 60)
        _glow(p, w, h, w * 0.8, h * 0.75, h * 0.9, SOLSTICE_MOON, 45)
        p.save()
        p.setOpacity(0.16)
        draw_solstice_mark(p, QRectF(w - h * 0.92, h * 0.08, h * 0.84, h * 0.84))
        p.restore()


_APP_ART = {"deckhand": _deckhand_art, "arcadia": _arcadia_art, "solstice": _solstice_art}


def render_app(app_art: str, kind: str) -> QImage:
    """One of Deckhand's, Arcadia's or Solstice's own Steam art images: app_art "deckhand", "arcadia" or "solstice",
    kind a STEAM_ART key."""
    if app_art not in APP_ART_BG:
        raise ValueError(f"no own Steam art for {app_art!r}")
    w, h = STEAM_ART[kind]
    img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(QColor(0, 0, 0, 0))
    p = QPainter(img)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
                     | QPainter.RenderHint.TextAntialiasing)
    _APP_ART[app_art](p, kind, w, h)
    p.end()
    return img


def file_digest(path: str | Path) -> str:
    """sha256 of a file ("" if it can't be read): tells Deckhand's own image from what replaced it."""
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return ""


def _png_data(img: QImage) -> bytes:
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    buf.close()
    return data.data()


# Qt doesn't always draw the same text identically: depending on what the process drew before, the edges of the
# letters come out slightly different (up to 40 of 255 seen, on under 1 % of the pixels).
JITTER_LEVEL, JITTER_SHARE = 64, 0.03


def same_picture(a: QImage, b: QImage) -> bool:
    """Whether two images show the same drawing: equal pixels, but for the small differences in how Qt draws text."""
    if a.isNull() or b.isNull() or a.size() != b.size():
        return False
    fmt = QImage.Format.Format_ARGB32_Premultiplied  # (the colour of see-through pixels doesn't count)
    a, b = a.convertToFormat(fmt), b.convertToFormat(fmt)
    x, y = (bytes(i.constBits().asarray(i.sizeInBytes())) for i in (a, b))
    if x == y:
        return True
    left = int(a.width() * a.height() * JITTER_SHARE)  # pixels that may still differ
    line = a.bytesPerLine()
    for at in range(0, len(x), line):
        row, other = x[at:at + line], y[at:at + line]
        if row == other:
            continue
        for i in range(0, line, 4):
            if row[i:i + 4] != other[i:i + 4]:
                left -= 1
                if left < 0 or any(abs(p - q) > JITTER_LEVEL for p, q in zip(row[i:i + 4], other[i:i + 4])):
                    return False
    return True


def old_drawn_art(app_art: str, appid: int, grid_dirs: list[Path]) -> set[str]:
    """Paths holding the generic art older Deckhand versions drew for Deckhand's, Arcadia's or Solstice's
    shortcut (before the own art was tracked): the own art can replace those, while anything else is left alone."""
    if app_art not in APP_ART_BG or not appid:
        return set()
    if not any((grid / f"{appid}{kind}.png").is_file() for grid in grid_dirs for kind in STEAM_ART):
        return set()
    name = {"deckhand": "Deckhand", "arcadia": "Arcadia", "solstice": "Solstice"}[app_art]
    icon = logo_image(512) if app_art == "deckhand" else logo(app_art)
    # Compare decoded pixels rather than PNG bytes: metadata and compression can differ (and see same_picture).
    # Round-trip the reference through PNG too, so any alpha conversion during saving matches.
    drawn = {kind: QImage.fromData(_png_data(render(kind, name, icon)), "PNG") for kind in STEAM_ART}
    out: set[str] = set()
    for grid in grid_dirs:
        for kind, image in drawn.items():
            p = grid / f"{appid}{kind}.png"
            existing = load_icon(str(p)) if p.is_file() else None
            if existing is not None and same_picture(existing, image):
                out.add(str(p))
    return out


ICON_SIZES = (32, 48, 64, 128, 256, 512)


def install_app_icon(data_home: Path | None = None) -> Path | None:
    """Put the icon where the desktop finds it (~/.local/share/icons/hicolor/…/deckhand.png).
    Returns the 256 px file, which Steam shortcuts and the menu entry point at."""
    base = (data_home or Path.home() / ".local/share") / "icons/hicolor"
    out = None
    for n in ICON_SIZES:
        f = base / f"{n}x{n}/apps/deckhand.png"
        try:
            f.parent.mkdir(parents=True, exist_ok=True)
            if logo_image(n).save(str(f), "PNG") and n == 256:
                out = f
        except OSError:
            continue
    return out
