"""Cloud gaming and home streaming, set up as Steam shortcuts."""
from __future__ import annotations

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtWidgets import QListWidget, QListWidgetItem, QProgressBar, QVBoxLayout

from .. import addons, betterxcloud, core, streaming, versions
from ..widgets import SUB_ROLE, Sheet, StatusLine
from .common import (page_header, PAGE_MARGINS, Searchable, STEAM_STATE, add_heading, ago, app_picture, app_row_icon, facts,
                     keep_row, logo_icon, on_choose, set_pill, set_versions, steam_fact, update_words)


class StreamingPage(Searchable):
    """Cloud gaming and home streaming, set up as Steam shortcuts."""

    title = "Game streaming"

    def __init__(self, win):
        super().__init__(win)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*PAGE_MARGINS)
        lay.setSpacing(12)
        page_header(lay, "stream", "Game streaming",
                    "Add a service to Steam and sign in the first time you open it. Leave with STEAM → Exit game.")
        self.list = QListWidget()
        self.list.setIconSize(QSize(44, 44))
        on_choose(self.list, self._activate)
        lay.addWidget(self.list, 1)
        self.add_search(lay)
        self.status = StatusLine()
        lay.addWidget(self.status)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.hide()
        lay.addWidget(self.bar)
        self.installed: set[str] | None = None  # Flatpak apps; read in the background
        self.steam: dict[str, str] = {}
        self.outside: dict[str, list[dict]] = {}  # service id → its Steam shortcuts made outside this app

    def refresh(self) -> None:
        apps = {a.id: a for a in self.win.library.load() if a.kind == "stream"}
        roots, running = core.steam_roots(), core.steam_is_running()
        entries = core.steam_shortcuts(roots)
        self.steam = {i: core.steam_state(a, roots, running, entries) for i, a in apps.items()}
        self.outside = {svc.id: streaming.spots(svc, entries, self.win.paths.launchers) for svc in streaming.SERVICES}
        row = max(0, self.list.currentRow())
        self.list.clear()
        for svc in streaming.SERVICES:
            app = apps.get(f"stream-{svc.id}")
            it = QListWidgetItem(logo_icon(svc.id, svc.name, svc.color), self._text(svc, app))
            it.setData(Qt.ItemDataRole.UserRole, svc.id)
            info = self.win.info(svc.id)
            if not svc.is_web or info.state != versions.MISSING:  # (a website has no version: its browser's is below)
                set_versions(it, info, svc.blurb)
            else:
                it.setData(SUB_ROLE, f"{svc.blurb}  ·  {self._opens_in(svc, app)}")
            if info.state == versions.UPDATE:
                set_pill(it, "Update", "busy")
            elif app is not None:
                state = self.steam.get(app.id, "out")
                set_pill(it, STEAM_STATE[state], "done" if state == "in" else "todo")
            else:
                set_pill(it, "In Steam", "done") if self.outside.get(svc.id) else set_pill(it, "Not added yet")
            self.list.addItem(it)
        players = [i for i in (*streaming.BROWSERS, streaming.BETTER_XCLOUD) if i in self.win.have]
        if players:  # what the cloud services open in: apps too, with versions of their own
            add_heading(self.list, "What they open in")
        for i in players:
            info = self.win.info(i)
            it = QListWidgetItem(app_row_icon(i), f"{info.name}\n{self._used_by(i, apps)}")
            it.setData(Qt.ItemDataRole.UserRole, i)
            set_versions(it, info, self._used_by(i, apps))
            set_pill(it, "Update", "busy") if info.state == versions.UPDATE else set_pill(it, "Installed", "done")
            self.list.addItem(it)
        keep_row(self.list, row)
        self._apply_search()
        if self.installed is None and not self.win.busy_with_quietly("flatpaks"):
            self.win.run_worker(lambda _s: streaming.detect(streaming.installed_apps()), self._got_installed, lambda _m: None,
                                kind="flatpaks")

    def _got_installed(self, apps: set[str]) -> None:
        self.installed = apps
        if self.win.stack.currentWidget() is self:
            self.refresh()

    def _text(self, svc: streaming.Service, app: core.App | None) -> str:
        if app is not None:
            steam = STEAM_STATE[self.steam.get(app.id, "out")]
        elif self.outside.get(svc.id):
            steam = "In Steam (added outside Deckhand)"
        else:
            steam = "Not added yet"
        parts = [svc.blurb, steam]
        if app is not None:
            ts = addons.updated_at(self.win.paths, svc.id)
            if ts:
                parts.append(f"Updated {ago(ts)}")
        bx = bool(app and streaming.BETTER_XCLOUD in app.options)
        if self.installed is not None:
            uses = streaming.uses(svc, self.installed, bx)
            if uses.startswith("local:") or uses == svc.native:
                parts.append(f"uses {streaming.app_name(uses)}")
            elif uses in self.installed:
                parts.append(f"{streaming.app_name(uses)} ✓" if svc.is_web else "app installed ✓")
            else:
                parts.append(f"installs {streaming.app_name(uses)}" if svc.is_web else "installs the app")
        if bx:
            note = betterxcloud.summary(streaming.better_xcloud_dir())
            parts.append(f"Better xCloud on ({note})" if note else "Better xCloud on (Chromium)")
        elif svc.id == "xbox-cloud" and app is None:
            parts.append("or Chromium with Better xCloud")
        return f"{svc.name}\n" + "  ·  ".join(parts)

    def _opens_in(self, svc: streaming.Service, app: core.App | None) -> str:
        """"opens in Google Chrome", or what it would install first."""
        if self.installed is None:
            return "…"
        uses = streaming.uses(svc, self.installed, bool(app and streaming.BETTER_XCLOUD in app.options))
        return f"{'opens in' if uses in self.installed else 'installs'} {streaming.app_name(uses)}"

    def _used_by(self, app_id: str, apps: dict[str, core.App]) -> str:
        """Which of your streaming services open in this browser."""
        if app_id == streaming.BETTER_XCLOUD:
            return "Add-on for Xbox Cloud Gaming"
        have = self.installed or {i for i in self.win.have if i in streaming.BROWSERS}
        names = [a.name for a in streaming.used_by(app_id, list(apps.values()), have)]
        return f"For {', '.join(names)}" if names else "Web browser, for the cloud services"

    def _player(self, app_id: str) -> None:
        """A browser the services open in, or Better xCloud."""
        info = self.win.info(app_id)
        actions = []
        if info.state == versions.UPDATE:
            actions.append((update_words(info), lambda: self.win.start_updates([app_id])))
        if app_id == streaming.BETTER_XCLOUD:
            text = "A free add-on for Xbox Cloud Gaming in Chromium. Deckhand keeps it up to date by itself."
            actions.append(("Look for a newer one", self._update_better_xcloud))
        else:
            text = "From Flathub. The cloud services open in it, each with its own sign-in."
            actions.append(("Uninstall", lambda: self.win.uninstall_flatpak(app_id)))
        actions.append(("Close", None))
        danger = tuple(i for i, (t, _f) in enumerate(actions) if t == "Uninstall")
        choice = Sheet.ask(self, info.name, text, tuple(t for t, _f in actions),
                           primary=0 if 0 not in danger else len(actions) - 1, danger=danger, icon=app_picture(app_id),
                           facts=facts(info))
        if 0 <= choice < len(actions) and actions[choice][1] is not None:
            actions[choice][1]()

    def _look(self, svc: streaming.Service, state: str = "out") -> dict:
        """How a service's dialog looks: its picture, and its versions when it's an app of its own."""
        info = self.win.info(svc.id)
        tiles = facts(info, steam_fact(state)) if info.state != versions.MISSING else ()
        return {"icon": app_picture(svc.id) if versions.tracked(svc.id) else
                logo_icon(svc.id, svc.name, svc.color).pixmap(128, 128).toImage(), "facts": tiles}

    def _activate(self, item: QListWidgetItem) -> None:
        key = item.data(Qt.ItemDataRole.UserRole)
        svc = streaming.service(key)
        if self.win.busy_with("stream"):
            return
        if svc is None:
            if versions.tracked(key or "") is not None:
                self._player(key)
            return
        info = self.win.info(svc.id)
        update = info.state == versions.UPDATE
        app = streaming.app_for(svc, self.win.paths)
        state = self.steam.get(app.id, "out") if app else "out"
        installed = self.installed or set()
        xbox = svc.id == "xbox-cloud"
        remove = streaming.remove_word(app) if app else ""
        if app is not None and state in ("in", "sent"):
            where = "is in your Steam library" if state == "in" else "was sent to Steam"
            text = f"{svc.name} {where}. Play it from there."
            if not xbox:
                buttons = ((update_words(info),) if update else ()) + (remove, "Close")
                choice = Sheet.ask(self, svc.name, text, buttons, primary=0 if update else 1,
                                   danger=(buttons.index(remove),), **self._look(svc, state))
                if update and choice == 0:
                    self.win.start_updates([svc.id])
                elif choice == buttons.index(remove):
                    self.win.uninstall(app)
                return
            bx = streaming.BETTER_XCLOUD in app.options
            toggle = "Turn Better xCloud off" if bx else "Turn Better xCloud on"
            buttons = [toggle, *(["Update Better xCloud now"] if bx else []), remove, "Close"]
            note = betterxcloud.summary(streaming.better_xcloud_dir()) if bx else ""
            choice = Sheet.ask(self, svc.name,
                               text + "\n\n" + self._bx_note(svc, installed, not bx)
                               + (f"\n\nBetter xCloud: {note}." if note else ""),
                               tuple(buttons), primary=len(buttons) - 1, danger=(buttons.index(remove),),
                               **self._look(svc, state))
            picked = buttons[choice] if 0 <= choice < len(buttons) else ""
            if picked == toggle:
                self.win.set_up_stream(svc, better_xcloud=not bx)
            elif picked == "Update Better xCloud now":
                self._update_better_xcloud()
            elif picked == remove:
                self.win.uninstall(app)
            return
        outside = self.outside.get(svc.id) if app is None else None
        if outside:
            names = ", ".join(sorted({str(e.get("AppName", e.get("appname", svc.name))) for e in outside}))
            if Sheet.ask(self, svc.name, f"{svc.name} is already in your Steam library ({names}), added outside "
                         "Deckhand. Nothing to do — play it from there.\n\nAdding it here as well would give you a "
                         "second shortcut.", ("Keep what I have", "Add Deckhand's too"), primary=0) != 1:
                return
        need = streaming.needs(svc, installed)
        if need:
            size = streaming.download_note(need)
            once = (f" ({size}, once: every cloud service shares it)" if size and svc.is_web else
                    f" ({size})" if size else "")
            what = (f"Deckhand installs {streaming.app_name(need)} from Flathub first{once}, the same as Discover "
                    "would, so Discover keeps it up to date. ")
        elif svc.is_web:
            what = f"It opens in {streaming.app_name(streaming.uses(svc, installed))}, which is already installed. "
        else:
            what = f"{svc.name} is already installed. "
        desktop_note = ("\n\nIn Desktop Mode it opens as a window you can close; STEAM + X opens the keyboard."
                        if svc.is_web else "")
        text = what + f"Then {svc.name} is in your Steam library with its own artwork" + (
            ", full screen with the controller working. It keeps its own sign-in, separate from any browser you "
            "use yourself." if svc.is_web else ".") + desktop_note
        if xbox:  # two ways, each saying exactly which browser it uses and whether that gets installed
            text = (f"• Add to Steam: opens in {self._browser_state(svc, installed, False)}.\n"
                    f"• Add with Better xCloud: opens in {self._browser_state(svc, installed, True)}, with Better "
                    "xCloud — a free add-on for a sharper picture, stream stats, Xbox remote play and mouse & "
                    "keyboard. It needs Chromium because Google Chrome can't load it.\n\n"
                    f"Either way {svc.name} is in your Steam library, full screen with the controller working."
                    + desktop_note)
            choice = Sheet.ask(self, f"Add {svc.name} to Steam?", text,
                               ("Add to Steam", "Add with Better xCloud", "Cancel"))
            if choice == 1:  # (Better xCloud only works in Chromium: nothing to choose)
                self.win.set_up_stream(svc, better_xcloud=True)
            elif choice == 0:
                browser = self._ask_browser(svc, installed)
                if browser is not None:
                    self.win.set_up_stream(svc, better_xcloud=False, browser=browser or None)
            return
        if svc.is_web and need:  # no browser yet: the one question that matters is which
            browser = self._ask_browser(svc, installed)
            if browser:
                self.win.set_up_stream(svc, browser=browser)
            return
        own = svc.app or svc.native  # its own app, from Flathub: Deckhand can uninstall it
        removable = bool(own) and own in installed
        if removable:
            text += f"\n\nOr uninstall {streaming.app_name(own)} from the Deck."
        buttons = (((update_words(info),) if update else ()) + ("Add to Steam", "Uninstall", "Cancel") if removable
                   else ("Add to Steam", "Cancel"))
        choice = Sheet.ask(self, svc.name if removable else f"Add {svc.name} to Steam?", text, buttons, primary=0,
                           danger=(buttons.index("Uninstall"),) if removable else (), **self._look(svc))
        picked = buttons[choice] if 0 <= choice < len(buttons) else ""
        if picked == "Add to Steam":
            self.win.set_up_stream(svc)
        elif picked == "Uninstall":
            self.win.uninstall_flatpak(own)
        elif picked and picked != "Cancel":
            self.win.start_updates([svc.id])

    def _ask_browser(self, svc: streaming.Service, installed: set[str], intro: str = "") -> str | None:
        """Which browser to install for a cloud service, when the Deck has none. "" if nothing needs asking (a browser
        or the service's own app is already there), None if cancelled."""
        if not svc.is_web or streaming.browser(installed) or (svc.native and svc.native in installed):
            return ""
        short = {streaming.CHROME: "Chrome", streaming.EDGE: "Edge", streaming.CHROMIUM: "Chromium"}
        labels = [f"{short[b]} · {streaming.download_note(b).replace('about ', '')}" for b in streaming.BROWSERS]
        text = (intro + f"{svc.name} runs in a web browser and this Deck has none yet. Deckhand installs the one you pick "
                "from Flathub, once: every cloud service shares it, but each keeps its own sign-in. Then "
                f"{svc.name} is in your Steam library, full screen with the controller working. Chrome is the "
                "smallest; Chromium takes the most room (about 480 MB installed).")
        choice = Sheet.ask(self, f"Which browser for {svc.name}?", text, (*labels, "Cancel"), primary=0)
        return streaming.BROWSERS[choice] if 0 <= choice < len(streaming.BROWSERS) else None

    def _update_better_xcloud(self) -> None:
        self.status.setText("Looking for a newer Better xCloud…")

        def finished(result: betterxcloud.Result) -> None:
            self.status.setText("")
            self.win.flash(result.message, 4000)
            self.refresh()

        def failed(message: str) -> None:
            self.status.setText("")
            self.win.flash(f"Couldn't check for Better xCloud: {message}", 4000)

        self.win.run_worker(lambda _s: streaming.update_better_xcloud(force=True), finished, failed, kind="stream")

    @staticmethod
    def _browser_state(svc: streaming.Service, installed: set[str], better_xcloud: bool) -> str:
        """'Chromium (already installed)' / 'Google Chrome (Deckhand installs it first)'."""
        b = streaming.uses(svc, installed, better_xcloud)
        state = "already installed" if b in installed else "Deckhand installs it from Flathub first"
        return f"{streaming.app_name(b)} ({state})"

    def _bx_note(self, svc: streaming.Service, installed: set[str], turning_on: bool) -> str:
        if turning_on:
            return ("Better xCloud is a free add-on for a sharper picture, stream stats, Xbox remote play and mouse & "
                    f"keyboard. Turning it on switches to {self._browser_state(svc, installed, True)}, because "
                    "Google Chrome can't load it. It keeps itself up to date.")
        return (f"Better xCloud is on (it runs in Chromium). Turning it off switches to "
                f"{self._browser_state(svc, installed, False)}.")
