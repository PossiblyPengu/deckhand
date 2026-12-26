"""Program icons and Steam library artwork, drawn with Qt.

Non-Steam shortcuts show up as blank tiles in Game Mode. We render simple artwork from the
program's own icon and name and drop it where Steam looks for custom art
(userdata/<user>/config/grid/<appid>p.png etc.), never overwriting art the user added.
"""
from __future__ import annotations

import functools
import hashlib
import random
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
SOLSTICE_SUN, SOLSTICE_MOON, SOLSTICE_INK = "#ffb938", "#dbe4ff", "#f3f6fc"
SOLSTICE_QUIET, SOLSTICE_MOON_LOW = "#c7d1ef", "#93a8e0"
APP_ART_IDS = {"deckhand": "deckhand", "addon-arcadia": "arcadia", "addon-solstice": "solstice"}


def app_art_key(app_id: str) -> str:
    """Which own Steam art set one of Deckhand's apps uses ("deckhand", "arcadia", "solstice"), or "" for any other
    shortcut."""
    return APP_ART_IDS.get(app_id, "")


# ── Solstice's sky: the drawings shared by the mark and its Steam artwork ─────


def _sparkle(p: QPainter, cx: float, cy: float, r: float, color: QColor) -> None:
    path = QPainterPath(QPointF(cx, cy - r))
    path.quadTo(QPointF(cx + r * 0.16, cy - r * 0.16), QPointF(cx + r, cy))
    path.quadTo(QPointF(cx + r * 0.16, cy + r * 0.16), QPointF(cx, cy + r))
    path.quadTo(QPointF(cx - r * 0.16, cy + r * 0.16), QPointF(cx - r, cy))
    path.quadTo(QPointF(cx - r * 0.16, cy - r * 0.16), QPointF(cx, cy - r))
    p.save()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    p.drawPath(path)
    p.restore()


def _solstice_sky(p: QPainter, w: int, h: int, horizon: float) -> None:
    """A night sky that warms into sunset at `horizon` (a fraction of the height)."""
    grad = QLinearGradient(0, 0, 0, h)
    for at, color in ((0.0, "#04081a"), (horizon * 0.42, "#0a1740"), (horizon * 0.68, "#1a2163"),
                      (horizon * 0.84, "#3d2a70"), (horizon * 0.94, "#8c3a66"),
                      (min(1.0, horizon), "#f07a4c"), (1.0, "#2a1834")):
        grad.setColorAt(at, QColor(color))
    p.save()
    p.fillRect(0, 0, w, h, grad)
    p.restore()


def _solstice_stars(p: QPainter, w: int, h: int, seed: int, top: float = 0.68) -> None:
    rng = random.Random(seed)
    count = max(18, min(210, int(w * h / 7000)))
    s = min(w, h)
    p.save()
    for _ in range(count):
        x, y = rng.uniform(0, w), rng.uniform(0, h * top)
        r = max(0.7, s * rng.uniform(0.0008, 0.0026))
        c = QColor("#e8eeff")
        c.setAlpha(rng.randint(45, 190))
        roll = rng.random()
        if roll < 0.08:
            _sparkle(p, x, y, r * 4.2, c)
        else:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(c)
            p.drawEllipse(QPointF(x, y), r, r)
    p.restore()


def _solstice_band(p: QPainter, w: int, h: int) -> None:
    """A faint diagonal river of starlight behind the sky."""
    p.save()
    p.translate(w * 0.48, h * 0.36)
    p.rotate(-14)
    grad = QLinearGradient(0, -h * 0.2, 0, h * 0.2)
    grad.setColorAt(0, QColor(150, 170, 255, 0))
    grad.setColorAt(0.5, QColor(150, 170, 255, 26))
    grad.setColorAt(1, QColor(150, 170, 255, 0))
    p.setPen(Qt.PenStyle.NoPen)
    p.fillRect(QRectF(-w * 0.75, -h * 0.2, w * 1.5, h * 0.4), grad)
    p.restore()


def _solstice_ray(p: QPainter, cx: float, cy: float, angle: float, r_in: float, r_out: float,
                  half_w: float, color: QColor) -> None:
    p.save()
    p.translate(cx, cy)
    p.rotate(-angle)
    span = r_out - r_in
    path = QPainterPath(QPointF(r_in, -half_w))
    path.cubicTo(QPointF(r_in + span * 0.34, -half_w * 0.95), QPointF(r_in + span * 0.74, -half_w * 0.42),
                 QPointF(r_out, 0))
    path.cubicTo(QPointF(r_in + span * 0.74, half_w * 0.42), QPointF(r_in + span * 0.34, half_w * 0.95),
                 QPointF(r_in, half_w))
    path.closeSubpath()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    p.drawPath(path)
    p.restore()


def _solstice_sun(p: QPainter, cx: float, cy: float, r: float, rays: list[float] | None = None,
                  ray_len: float = 0.36, ray_in: float = 1.18) -> None:
    """A glowing sun disc with tapered rays. `rays` are angles in degrees (positive is up)."""
    halo = QRadialGradient(cx, cy, r * 1.9)
    for at, alpha in ((0.0, 75), (0.48, 24), (1.0, 0)):
        c = QColor("#ffa23d")
        c.setAlpha(alpha)
        halo.setColorAt(at, c)
    p.save()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(halo)
    p.drawEllipse(QPointF(cx, cy), r * 1.9, r * 1.9)
    p.restore()
    if rays:
        for i, angle in enumerate(rays):
            length = r * (ray_len if i % 2 == 0 else ray_len * 0.66)
            color = QColor("#ffc44d") if i % 2 == 0 else QColor("#ffd166")
            _solstice_ray(p, cx, cy, angle, r * ray_in, r * ray_in + length, r * 0.085, color)
    disc = QRadialGradient(cx, cy, r * 1.25, cx - r * 0.36, cy - r * 0.42)
    for at, color in ((0.0, "#fff4b8"), (0.40, "#ffd463"), (0.78, "#ffb938"), (1.0, "#ef8a30")):
        disc.setColorAt(at, QColor(color))
    p.save()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(disc)
    p.drawEllipse(QPointF(cx, cy), r, r)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(255, 246, 216, 90), max(1.2, r * 0.02)))
    p.drawEllipse(QPointF(cx, cy), r - 1, r - 1)
    p.restore()


def _solstice_moon(p: QPainter, cx: float, cy: float, r: float) -> None:
    """A silver crescent with a cool halo and the faintest craters."""
    halo = QRadialGradient(cx, cy, r * 1.55)
    for at, alpha in ((0.0, 55), (0.5, 18), (1.0, 0)):
        c = QColor("#9db8ff")
        c.setAlpha(alpha)
        halo.setColorAt(at, c)
    p.save()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(halo)
    p.drawEllipse(QPointF(cx, cy), r * 1.55, r * 1.55)
    p.restore()
    outer = QPainterPath()
    outer.addEllipse(QPointF(cx, cy), r, r)
    cut = QPainterPath()
    cut.addEllipse(QPointF(cx - r * 0.42, cy - r * 0.13), r * 0.92, r * 0.92)
    crescent = outer.subtracted(cut)
    grad = QLinearGradient(cx - r * 0.4, cy - r, cx + r * 0.8, cy + r)
    for at, color in ((0.0, "#ffffff"), (0.42, "#e6edff"), (0.78, "#c2d0f4"), (1.0, SOLSTICE_MOON_LOW)):
        grad.setColorAt(at, QColor(color))
    p.save()
    p.fillPath(crescent, grad)
    p.setClipPath(crescent)
    p.setPen(Qt.PenStyle.NoPen)
    for fx, fy, fr, alpha in ((0.46, -0.34, 0.11, 18), (0.56, -0.02, 0.16, 14), (0.38, -0.52, 0.06, 16)):
        p.setBrush(QColor(95, 115, 170, alpha))
        p.drawEllipse(QPointF(cx + r * fx, cy + r * fy), r * fr, r * fr)
    p.restore()
    p.save()
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(255, 255, 255, 60), max(1.0, r * 0.012)))
    p.drawPath(crescent)
    p.restore()


def draw_solstice_mark(p: QPainter, r: QRectF) -> None:
    """Solstice's ring mark: a gold sun half and a silver moon half in one ring, with tapered sun rays."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = min(r.width(), r.height())
    u = s / 512.0
    x0 = r.x() + (r.width() - s) / 2
    y0 = r.y() + (r.height() - s) / 2

    def at(x: float, y: float) -> QPointF:
        return QPointF(x0 + x * u, y0 + y * u)

    center = at(256, 256)
    rays = ((96, 28), (124, 36), (152, 42), (180, 48), (208, 42), (236, 36), (264, 28))
    for i, (deg, length) in enumerate(rays):
        p.save()
        p.translate(center)
        p.rotate(deg)
        r0 = 188.0 * u
        tip = (188.0 + length) * u
        half = (7.5 if length <= 30 else 8.7) * u
        span = tip - r0
        path = QPainterPath(QPointF(r0, -half))
        path.cubicTo(QPointF(r0 + span * 0.36, -half * 0.9), QPointF(r0 + span * 0.74, -half * 0.35),
                     QPointF(tip, 0))
        path.cubicTo(QPointF(r0 + span * 0.74, half * 0.35), QPointF(r0 + span * 0.36, half * 0.9),
                     QPointF(r0, half))
        path.closeSubpath()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#ffc44d") if i % 2 == 0 else QColor("#ffd166"))
        p.drawPath(path)
        p.restore()
    outer = QPainterPath()
    outer.addEllipse(center, 172 * u, 172 * u)
    inner_rect = QRectF(x0 + 130 * u, y0 + 130 * u, 252 * u, 252 * u)
    outer_rect = QRectF(x0 + 84 * u, y0 + 84 * u, 344 * u, 344 * u)
    # The sun half is traced with two arcs rather than cut from the ring with intersected(): a boolean cut at the
    # center line leaves a hairline down the middle of the hole in the Steam art's sizes.
    sun_half = QPainterPath()
    sun_half.arcMoveTo(outer_rect, 90)
    sun_half.arcTo(outer_rect, 90, 180)
    sun_half.arcTo(inner_rect, 270, -180)
    sun_half.closeSubpath()
    cut = QPainterPath()
    cut.addEllipse(at(66, 256), 256.29 * u, 256.29 * u)
    moon_crescent = outer.subtracted(cut)
    sun_grad = QLinearGradient(at(80, 80), at(256, 432))
    for offset, color in ((0.0, "#fff0b0"), (0.28, "#ffd463"), (0.62, SOLSTICE_SUN), (1.0, "#ef862d")):
        sun_grad.setColorAt(offset, QColor(color))
    moon_grad = QLinearGradient(at(256, 80), at(432, 432))
    for offset, color in ((0.0, "#ffffff"), (0.45, "#dce5ff"), (0.8, "#b7c8ee"), (1.0, "#93a7dc")):
        moon_grad.setColorAt(offset, QColor(color))
    p.fillPath(sun_half, sun_grad)
    p.fillPath(moon_crescent, moon_grad)
    p.save()
    p.setClipPath(moon_crescent)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(95, 119, 184, 34))
    for cx, cy, radius in ((386, 208, 13), (410, 286, 9), (372, 340, 10)):
        p.drawEllipse(at(cx, cy), radius * u, radius * u)
    p.restore()
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(255, 255, 255, 190), max(1.0, 6.5 * u)))
    p.drawEllipse(center, 172 * u, 172 * u)
    p.setPen(QPen(QColor(5, 8, 16, 115), max(0.8, 5.0 * u)))
    p.drawArc(inner_rect, 90 * 16, 180 * 16)
    cut_rect = QRectF(x0 - 190.29 * u, y0 - 0.29 * u, 512.58 * u, 512.58 * u)
    p.drawArc(cut_rect, round(-42.2 * 16), round(84.4 * 16))
    p.restore()


def _smooth_path(points: list[QPointF]) -> QPainterPath:
    path = QPainterPath(points[0])
    for i in range(len(points) - 1):
        p0 = points[i - 1] if i > 0 else points[i]
        p1 = points[i]
        p2 = points[i + 1]
        p3 = points[i + 2] if i + 2 < len(points) else p2
        c1 = QPointF(p1.x() + (p2.x() - p0.x()) / 6.0, p1.y() + (p2.y() - p0.y()) / 6.0)
        c2 = QPointF(p2.x() - (p3.x() - p1.x()) / 6.0, p2.y() - (p3.y() - p1.y()) / 6.0)
        path.cubicTo(c1, c2, p2)
    return path


def _solstice_ridge(p: QPainter, w: int, h: int, anchors: list[tuple[float, float]],
                    top: str, bottom: str, rim: str = "", rim_alpha: int = 70) -> None:
    points = [QPointF(x * w, y * h) for x, y in anchors]
    crest = _smooth_path(points)
    area = QPainterPath(crest)
    area.lineTo(w, h)
    area.lineTo(0, h)
    area.closeSubpath()
    grad = QLinearGradient(0, min(y for _, y in anchors) * h, 0, h)
    grad.setColorAt(0, QColor(top))
    grad.setColorAt(1, QColor(bottom))
    p.save()
    p.setPen(Qt.PenStyle.NoPen)
    p.fillPath(area, grad)
    if rim:
        c = QColor(rim)
        c.setAlpha(rim_alpha)
        pen = QPen(c, max(1.5, h * 0.0035))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(crest)
    p.restore()


def _solstice_pine(p: QPainter, x: float, base: float, height: float) -> None:
    half = height * 0.26
    path = QPainterPath(QPointF(x, base - height))
    for px, py in ((0.55, 0.60), (0.26, 0.60), (0.82, 0.28), (0.46, 0.28), (1.10, 0.0)):
        path.lineTo(x + half * px, base - height * py)
    for px, py in ((1.10, 0.0), (0.46, 0.28), (0.82, 0.28), (0.26, 0.60), (0.55, 0.60)):
        path.lineTo(x - half * px, base - height * py)
    path.closeSubpath()
    p.drawPath(path)


def _solstice_pines(p: QPainter, w: int, h: int, anchors: list[tuple[float, float]],
                    trees: list[tuple[float, float]], color: str) -> None:
    def crest_y(xf: float) -> float:
        for (x0, y0), (x1, y1) in zip(anchors, anchors[1:]):
            if x0 <= xf <= x1:
                t = (xf - x0) / (x1 - x0) if x1 != x0 else 0.0
                return y0 + (y1 - y0) * t
        return anchors[-1][1]

    p.save()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    for xf, size in trees:
        _solstice_pine(p, xf * w, crest_y(xf) * h + h * 0.006, size * h)
    p.restore()


def _solstice_vignette(p: QPainter, w: int, h: int) -> None:
    grad = QRadialGradient(w * 0.5, h * 0.46, max(w, h) * 0.72)
    grad.setColorAt(0, QColor(2, 5, 14, 0))
    grad.setColorAt(0.62, QColor(2, 5, 14, 0))
    grad.setColorAt(1, QColor(2, 5, 14, 150))
    p.save()
    p.setPen(Qt.PenStyle.NoPen)
    p.fillRect(0, 0, w, h, grad)
    p.restore()


def _tagline(p: QPainter, rect: QRectF, text: str, px: int, color: str, spacing: float = 0.22) -> None:
    while True:
        f = QFont(theme.BODY_FONT)
        f.setBold(True)
        f.setPixelSize(px)
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, px * spacing)
        fm = QFontMetricsF(f)
        width = fm.horizontalAdvance(text)
        if width <= rect.width() or px <= 10:
            break
        px -= 1
    x = rect.x() + (rect.width() - width) / 2
    baseline = rect.y() + rect.height() / 2 + (fm.ascent() - fm.descent()) / 2
    p.save()
    p.setFont(f)
    p.setPen(QColor(color))
    p.drawText(QPointF(x, baseline), text)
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


def _wordmark(p: QPainter, rect: QRectF, text: str, px: int, color: str, dot: str = "",
              shadow: bool = False) -> None:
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
    if shadow:
        p.setPen(QColor(3, 6, 16, 125))
        p.drawText(QPointF(x, baseline + px * 0.045), text)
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


def _solstice_portrait(p: QPainter, w: int, h: int) -> None:
    horizon = 0.70
    _solstice_sky(p, w, h, horizon)
    _glow(p, w, h, w * 0.28, h * 0.42, w * 0.48, SOLSTICE_SUN, 34)
    _glow(p, w, h, w * 0.72, h * 0.38, w * 0.48, SOLSTICE_MOON, 32)
    _solstice_stars(p, w, h, 11, top=0.66)
    draw_solstice_mark(p, QRectF(w * 0.075, h * 0.225, w * 0.85, w * 0.85))
    _glow(p, w, h, w * 0.40, h * horizon, w * 0.68, "#ff8f45", 55)
    back = [(0, 0.706), (0.14, 0.688), (0.32, 0.700), (0.52, 0.684), (0.72, 0.698), (0.88, 0.686), (1, 0.694)]
    _solstice_ridge(p, w, h, back, "#16204a", "#0d1430", rim="#ffb667", rim_alpha=70)
    _solstice_pines(p, w, h, back, [(0.08, 0.045), (0.14, 0.065), (0.20, 0.038), (0.84, 0.05), (0.90, 0.07)],
                    "#0a1226")
    front = [(0, 0.78), (0.18, 0.762), (0.38, 0.775), (0.60, 0.756), (0.80, 0.77), (1, 0.758)]
    _solstice_ridge(p, w, h, front, "#0c1229", "#050811")
    _solstice_pines(p, w, h, front, [(0.07, 0.075), (0.16, 0.05), (0.88, 0.08), (0.94, 0.055)], "#040812")
    _solstice_vignette(p, w, h)
    _sparkle(p, w * 0.50, h * 0.786, w * 0.018, QColor(SOLSTICE_SUN))
    _wordmark(p, QRectF(w * 0.08, h * 0.798, w * 0.84, h * 0.12), "Solstice", 100, SOLSTICE_INK, shadow=True)
    _tagline(p, QRectF(w * 0.10, h * 0.922, w * 0.80, h * 0.035), "STREAM YOUR PC GAMES", 21, SOLSTICE_QUIET)


def _solstice_wide(p: QPainter, w: int, h: int) -> None:
    horizon = 0.78
    _solstice_sky(p, w, h, horizon)
    _glow(p, w, h, w * 0.22, h * 0.46, h * 0.62, SOLSTICE_SUN, 34)
    _glow(p, w, h, w * 0.28, h * 0.42, h * 0.62, SOLSTICE_MOON, 28)
    _solstice_stars(p, w, h, 23, top=0.72)
    size = h * 0.94
    draw_solstice_mark(p, QRectF(w * 0.22 - size / 2, h * 0.46 - size / 2, size, size))
    _glow(p, w, h, w * 0.22, h * horizon, w * 0.36, "#ff8f45", 55)
    back = [(0, 0.79), (0.20, 0.765), (0.45, 0.780), (0.70, 0.762), (0.88, 0.776), (1, 0.766)]
    _solstice_ridge(p, w, h, back, "#16204a", "#0d1430", rim="#ffb667", rim_alpha=65)
    _solstice_pines(p, w, h, back, [(0.05, 0.085), (0.10, 0.115), (0.16, 0.075), (0.83, 0.08), (0.90, 0.11)],
                    "#0a1226")
    front = [(0, 0.86), (0.25, 0.84), (0.50, 0.855), (0.75, 0.835), (1, 0.848)]
    _solstice_ridge(p, w, h, front, "#0c1229", "#050811")
    _solstice_pines(p, w, h, front, [(0.04, 0.11), (0.13, 0.075), (0.92, 0.115)], "#040812")
    _solstice_vignette(p, w, h)
    _wordmark(p, QRectF(w * 0.43, h * 0.175, w * 0.52, h * 0.46), "Solstice", 132, SOLSTICE_INK, shadow=True)
    _sparkle(p, w * 0.69, h * 0.655, h * 0.022, QColor(SOLSTICE_SUN))
    _tagline(p, QRectF(w * 0.43, h * 0.69, w * 0.52, h * 0.075), "STREAM YOUR PC GAMES", 24, SOLSTICE_QUIET)


def _solstice_hero(p: QPainter, w: int, h: int) -> None:
    horizon = 0.77
    _solstice_sky(p, w, h, horizon)
    _solstice_band(p, w, h)
    _glow(p, w, h, w * 0.675, h * 0.70, h * 0.95, "#ff9443", 58)
    _glow(p, w, h, w * 0.235, h * 0.30, h * 0.65, "#9db8ff", 38)
    _solstice_stars(p, w, h, 37, top=0.72)
    _solstice_moon(p, w * 0.235, h * 0.275, h * 0.245)
    sun_cx, sun_cy, sun_r = w * 0.675, h * 0.74, h * 0.285
    _solstice_sun(p, sun_cx, sun_cy, sun_r, rays=[20, 42, 64, 86, 108, 130, 150, 170], ray_len=0.36, ray_in=1.16)
    _glow(p, w, h, sun_cx, h * horizon, w * 0.34, "#ff8f45", 60)
    far = [(0, 0.79), (0.12, 0.765), (0.26, 0.782), (0.42, 0.758), (0.58, 0.780), (0.74, 0.756), (0.88, 0.776),
           (1, 0.764)]
    _solstice_ridge(p, w, h, far, "#1a2452", "#0e1533", rim="#ffc07a", rim_alpha=60)
    _solstice_pines(p, w, h, far, [(0.06, 0.055), (0.10, 0.075), (0.15, 0.05), (0.51, 0.05), (0.56, 0.07),
                                   (0.62, 0.045), (0.90, 0.06), (0.95, 0.045)], "#0b1228")
    mid = [(0, 0.855), (0.16, 0.828), (0.32, 0.845), (0.48, 0.82), (0.64, 0.842), (0.80, 0.816), (1, 0.84)]
    _solstice_ridge(p, w, h, mid, "#0e1630", "#070b1b")
    _solstice_pines(p, w, h, mid, [(0.04, 0.085), (0.09, 0.06), (0.34, 0.05), (0.70, 0.06), (0.77, 0.09),
                                   (0.86, 0.055), (0.93, 0.08)], "#070c18")
    front = [(0, 0.92), (0.22, 0.895), (0.45, 0.915), (0.68, 0.89), (0.86, 0.908), (1, 0.898)]
    _solstice_ridge(p, w, h, front, "#070b18", "#03060e")
    _solstice_vignette(p, w, h)


def _solstice_logo(p: QPainter, w: int, h: int) -> None:
    px = int(h * 0.42)
    while True:
        f = QFont(theme.TITLE_FONT)
        f.setWeight(QFont.Weight.DemiBold)
        f.setPixelSize(px)
        fm = QFontMetricsF(f)
        text_w = fm.horizontalAdvance("Solstice")
        mark_s = px * 1.55
        gap = px * 0.2
        total = mark_s + gap + text_w
        if total <= w * 0.86 or px <= 24:
            break
        px -= 4
    x = (w - total) / 2
    cy = h / 2
    draw_solstice_mark(p, QRectF(x, cy - mark_s * 0.5, mark_s, mark_s))
    baseline = cy + (fm.ascent() - fm.descent()) / 2
    path = QPainterPath()
    path.addText(QPointF(x + mark_s + gap, baseline), f, "Solstice")
    grad = QLinearGradient(x + mark_s + gap, 0, x + mark_s + gap + text_w, 0)
    grad.setColorAt(0, QColor("#ffffff"))
    grad.setColorAt(0.55, QColor(SOLSTICE_INK))
    grad.setColorAt(1, QColor("#c8d6fa"))
    p.save()
    p.translate(0, px * 0.03)
    p.fillPath(path, QColor(3, 6, 16, 95))
    p.restore()
    p.fillPath(path, grad)
    _sparkle(p, x + mark_s + gap + text_w + px * 0.14, cy - px * 0.36, px * 0.09, QColor(SOLSTICE_SUN))


def _solstice_art(p: QPainter, kind: str, w: int, h: int) -> None:
    if kind == "_logo":
        _solstice_logo(p, w, h)
    elif kind == "p":
        _solstice_portrait(p, w, h)
    elif kind == "":
        _solstice_wide(p, w, h)
    else:
        _solstice_hero(p, w, h)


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
