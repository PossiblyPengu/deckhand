"""Colours, fonts and stylesheet: Arcadia's design language (github.com/PossiblyPengu/arcadia, DESIGN.md), so the
sister apps look like one suite. Two schemes: cloud (light pastels, Arcadia's default) and dusk (pastels on deep
violet). Sized for the Deck's 1280×800 screen."""

from pathlib import Path

FONTS = Path(__file__).resolve().parent / "fonts"
BODY_FONT = "Nunito"
TITLE_FONT = "Fraunces"

# Arcadia's console and section pastels, with their dark inks (used by the top bar's tab chips and badges).
PASTELS = {
    "peach": ("#f7c19a", "#4a2a14"),
    "butter": ("#f5dd9b", "#463812"),
    "sage": ("#bcd9b0", "#26391f"),
    "mint": ("#addfcf", "#163a31"),
    "sky": ("#b3cdef", "#1b2c45"),
    "lavender": ("#cdbdf0", "#2f2448"),
    "pink": ("#f2b6cf", "#4a1f33"),
    "rose": ("#f4b0a6", "#4a221c"),
    "cloud": ("#d4cee0", "#2e2a3a"),
}

SCHEMES = {
    "dusk": dict(
        BG="#1f1d2e", BG_RAISED="#2b2940", SURFACE="#37344f", SURFACE_HI="#433f5f", LINE="#3a3752",
        TEXT="#f6f1fa", TEXT_DIM="#dcd5e8", MUTED="#bdb6d0", ACCENT="#f7b2c4", ACCENT_HI="#fac6d3",
        ACCENT_DARK="#d98aa1", ACCENT_SOFT="#4a3752", ON_ACCENT="#3a1f2e", GREEN="#a8d5a2", GREEN_HI="#bfe3ba",
        ON_GREEN="#1d3a1a", DANGER="#f2a39a", RAIL="#1a1827", PILL="#f6f1fa", ON_PILL="#1f1d2e", CONSOLE="#16141f",
    ),
    "cloud": dict(
        BG="#f4eff8", BG_RAISED="#ffffff", SURFACE="#ece4f6", SURFACE_HI="#e2d7f0", LINE="#eee7f4",
        TEXT="#3a3150", TEXT_DIM="#564c6c", MUTED="#7d7394", ACCENT="#f08fae", ACCENT_HI="#f4a8c0",
        ACCENT_DARK="#d9708f", ACCENT_SOFT="#fbe3ec", ON_ACCENT="#3a1f2e", GREEN="#86bf7f", GREEN_HI="#9fd098",
        ON_GREEN="#1d3a1a", DANGER="#c0566a", RAIL="#efe8f6", PILL="#3a3150", ON_PILL="#ffffff", CONSOLE="#faf7fc",
    ),
}
SCHEME = "cloud"


def stylesheet() -> str:
    return f"""
QWidget {{ background: transparent; color: {TEXT}; font-family: "{BODY_FONT}"; font-size: 18px; font-weight: 600; }}
QMainWindow, QDialog#page {{ background: {BG}; }}
QWidget#root {{ background: {BG}; }}
QLabel#h1 {{ font-family: "{TITLE_FONT}"; font-size: 38px; font-weight: 600; }}
QLabel#h2 {{ font-family: "{TITLE_FONT}"; font-size: 28px; font-weight: 600; color: {TEXT}; }}
QLabel#section {{ font-size: 16px; font-weight: 800; color: {MUTED}; }}
QLabel#muted {{ color: {MUTED}; }}
QLabel#dim {{ color: {TEXT_DIM}; }}
QLabel#status {{ font-size: 22px; font-weight: 700; }}
QLabel#ok {{ font-family: "{TITLE_FONT}"; font-size: 30px; font-weight: 600; color: {GREEN_HI if SCHEME == "dusk" else ON_GREEN}; }}
QLabel#chip {{ background: {SURFACE}; color: {TEXT_DIM}; border-radius: 14px; padding: 4px 14px; font-size: 15px;
  font-weight: 800; }}
QLabel#body {{ font-size: 18px; }}
QLabel#name {{ font-family: "{TITLE_FONT}"; font-size: 50px; font-weight: 600; }}
QLabel#group {{ font-family: "{TITLE_FONT}"; font-size: 22px; font-weight: 600; color: {TEXT}; }}
QLabel#wordmark {{ font-family: "{TITLE_FONT}"; font-size: 34px; font-weight: 600; }}

QPushButton {{
  background: {SURFACE}; border: 3px solid {SURFACE}; border-radius: 29px;
  padding: 10px 28px; min-height: 36px; font-size: 19px; font-weight: 700;
}}
QPushButton:hover {{ background: {SURFACE_HI}; border-color: {SURFACE_HI}; }}
QPushButton:pressed {{ background: {ACCENT_DARK}; color: {ON_ACCENT}; }}
QPushButton:disabled {{ color: {MUTED}; }}
QPushButton#primary {{ background: {ACCENT_SOFT}; border-color: {ACCENT}; color: {TEXT}; }}
QPushButton#primary:hover {{ background: {ACCENT_SOFT}; border-color: {ACCENT_HI}; }}
QPushButton#small {{ font-size: 17px; padding: 4px 20px; min-height: 30px; border-radius: 22px; }}
QPushButton#play {{ background: {GREEN}; border-color: {GREEN}; color: {ON_GREEN}; font-size: 22px; font-weight: 800; }}
QPushButton#play:hover {{ background: {GREEN_HI}; border-color: {GREEN_HI}; }}
QPushButton#danger {{ color: {DANGER}; }}
QPushButton#main {{ background: {SURFACE_HI}; border-color: {SURFACE_HI}; color: {TEXT}; border-radius: 22px;
  min-height: 50px; font-size: 22px; font-weight: 800; }}
QPushButton#space {{ background: transparent; border: none; color: {MUTED}; font-size: 17px; font-weight: 700;
  padding: 0; min-height: 40px; }}
QPushButton#key {{ padding: 2px 0; min-height: 40px; min-width: 0; border-radius: 14px; font-size: 22px; font-weight: 700; }}
QPushButton#key:checked {{ background: {ACCENT_SOFT}; border-color: {ACCENT}; color: {TEXT}; }}
QPushButton#flat {{ background: transparent; border-color: transparent; color: {TEXT_DIM}; }}
/* Where the controller is: the one solid accent button on screen, with a ring. The suggested button (#primary) is a
   soft tint with an accent outline until the controller is on it, so the two are never mistaken for each other. */
QPushButton:focus, QPushButton#main:focus, QPushButton#primary:focus, QPushButton#flat:focus, QPushButton#small:focus, QPushButton#key:focus,
QPushButton#key:checked:focus {{ background: {ACCENT}; border-color: {ON_ACCENT}; color: {ON_ACCENT}; }}
QPushButton#danger:focus {{ background: {DANGER}; border-color: {ON_ACCENT}; color: {ON_ACCENT if SCHEME == "dusk" else "#ffffff"}; }}
QPushButton#play:focus {{ background: {GREEN_HI}; border-color: {ON_GREEN}; color: {ON_GREEN}; }}

QListWidget {{
  background: {BG_RAISED}; border: 2px solid {LINE}; border-radius: 22px; padding: 8px; outline: none;
}}
QListWidget::item {{ padding: 12px 14px; border-radius: 16px; margin: 1px 0; border: 3px solid transparent; }}
QListWidget::item:selected {{ background: {SURFACE}; color: {TEXT}; }}
QListWidget::item:selected:focus {{ background: {ACCENT_SOFT}; border: 3px solid {ACCENT}; }}
QLineEdit {{
  background: {BG_RAISED}; border: 2px solid {LINE}; border-radius: 22px; padding: 10px 18px; font-size: 20px;
}}
QLineEdit:focus {{ border-color: {ACCENT}; }}
QPlainTextEdit {{
  background: {CONSOLE}; border: 2px solid {LINE}; border-radius: 16px; padding: 8px;
  font-family: monospace; font-size: 13px; font-weight: 400; color: {TEXT_DIM};
}}
QPlainTextEdit:focus {{ border-color: {ACCENT}; }}
QProgressBar {{ border: none; background: {SURFACE}; border-radius: 5px; max-height: 10px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 5px; }}
QScrollArea {{ border: none; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 4px; }}
QScrollBar::handle:vertical {{ background: {SURFACE_HI}; border-radius: 3px; min-height: 40px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QToolTip {{ background: {BG_RAISED}; color: {TEXT}; border: 1px solid {LINE}; }}
"""


def use(scheme: str) -> None:
    """Switch every colour (and STYLE) to `scheme` ("cloud" or "dusk"; anything else is cloud)."""
    global SCHEME, STYLE
    SCHEME = scheme if scheme in SCHEMES else "cloud"
    globals().update(SCHEMES[SCHEME])
    STYLE = stylesheet()


def load_fonts() -> None:
    """Register the bundled Nunito and Fraunces (needs a Qt application)."""
    from PyQt6.QtGui import QFontDatabase

    for f in sorted(FONTS.glob("*.ttf")):
        QFontDatabase.addApplicationFont(str(f))


BG = BG_RAISED = SURFACE = SURFACE_HI = LINE = TEXT = TEXT_DIM = MUTED = ACCENT = ACCENT_HI = ACCENT_DARK = ""
ACCENT_SOFT = ON_ACCENT = GREEN = GREEN_HI = ON_GREEN = DANGER = RAIL = PILL = ON_PILL = CONSOLE = STYLE = ""
use("cloud")
