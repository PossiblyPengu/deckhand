"""Rasterize the Solstice app tile for Steam and the desktop shortcut."""
from pathlib import Path

from PyQt6.QtGui import QImage, QPainter
from PyQt6.QtSvg import QSvgRenderer

logos = Path(__file__).resolve().parents[1] / "deckhand" / "logos"
svg = QSvgRenderer(str(logos / "solstice.svg"))
if not svg.isValid():
    raise ValueError("Invalid Solstice icon")
image = QImage(512, 512, QImage.Format.Format_ARGB32_Premultiplied)
image.fill(0)
painter = QPainter(image)
svg.render(painter)
painter.end()
if not image.save(str(logos / "solstice.png")):
    raise OSError("Could not write Solstice icon")
