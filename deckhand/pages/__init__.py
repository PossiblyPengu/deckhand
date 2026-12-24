"""Deckhand's pages, one module each; MainWindow (in app.py) switches between them."""
from __future__ import annotations

from .app_page import AppPage
from .browser import BrowserPage
from .done import DonePage
from .get import GetPage
from .home import HomePage
from .install import InstallPage
from .mine import MinePage
from .pick import PickPage
from .update import UpdatePage

__all__ = ["AppPage", "BrowserPage", "DonePage", "GetPage", "HomePage", "InstallPage", "MinePage", "PickPage",
           "UpdatePage"]
