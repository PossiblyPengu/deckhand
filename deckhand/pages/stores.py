"""The game stores' pages: Linux apps from Flathub (Heroic, itch…) and Windows apps that run with Proton."""
from __future__ import annotations

from pathlib import Path

from .. import core, stores, streaming, versions
from .view import Fact, Option, View, counting, sentences, steam_fact, update_words, version_facts, version_words

ANTI_CHEAT = "Games whose anti-cheat blocks Linux won't run."


def outside_names(entries: list[dict], name: str) -> str:
    """What the Steam shortcuts made outside Deckhand are called."""
    return ", ".join(sorted({str(e.get("AppName", e.get("appname", name))) for e in entries}))


class StoreActions:
    """What an app's page does with a game store. The page has `win`, and ProgramActions for the Windows ones."""

    def store_view(self, s: stores.Store) -> View:
        if s.id not in self.win.deck.apps and self.win.deck.in_steam(s.id) == "yours":
            return self._store_of_yours(s)
        return self._windows_store_view(s) if s.is_windows else self._linux_store_view(s)

    def _store_of_yours(self, s: stores.Store) -> View:
        """In Steam already, through a shortcut Deckhand didn't make: nothing to do."""
        names = outside_names(self.win.deck.outside[s.id], s.name)
        info = self.win.info(s.id)
        add = Option("Add Deckhand's too", "A second copy" if s.is_windows else "A second shortcut",
                     (lambda: self._install_store(s)) if s.is_windows else (lambda: self.win.set_up_store(s)),
                     aside=True)
        facts = version_facts(info) if info.state != versions.MISSING else []
        options, main = [add], None
        if info.state == versions.UPDATE:
            main = Option(update_words(info), "", lambda: self.win.start_updates([s.id]))
        if not s.is_windows and s.app in self.win.deck.flatpaks:
            options.append(Option("Uninstall", "Keeps its settings", lambda: self.win.uninstall_flatpak(s.app),
                                  danger=True))
        return View(s.name, s.blurb, f"It's in your Steam library ({names}), added outside Deckhand. Nothing to do: "
                    "open it from there.", [*facts, steam_fact("yours")], main, options)

    # ── Linux apps, from Flathub ─────────────────────────────────────

    def _linux_store_view(self, s: stores.Store) -> View:
        deck, info, steam = self.win.deck, self.win.info(s.id), self.win.deck.in_steam(s.id)
        app = deck.apps.get(s.id)
        if not deck.here(s.id):
            return View(s.name, s.blurb, sentences(
                "Comes from Flathub, the same as in Discover, so Discover keeps it up to date too. Then it's in your "
                "Steam library with its own artwork.", s.note),
                version_facts(info), Option("Install", "", lambda: self.win.set_up_store(s)))
        flathub = s.app in deck.flatpaks
        facts = version_facts(info) if flathub else [Fact("On this Deck", "Yes"), Fact("From", "Not Flathub")]
        opens = [Option("Open", "Start it now", lambda: self._open_flatpak(s.name, s.app))] if flathub else []
        add = Option("Add to Steam", "To open it in Game Mode",
                     (lambda: self.win.add_to_steam(app)) if app is not None else (lambda: self.win.set_up_store(s)))
        options = []
        if info.state == versions.UPDATE:
            main = Option(update_words(info), "", lambda: self.win.start_updates([s.id]))
            options += [add] if steam == "out" else []
            options += opens
        elif steam == "out":
            main = Option(add.text, "", add.run)
            options += opens
        else:
            main = opens[0] if opens else None
        if app is not None:
            options.append(Option("Uninstall", "Keeps its settings and games", lambda: self.win.uninstall(app),
                                  danger=True))
        elif flathub:
            options.append(Option("Uninstall", "Keeps its settings and games",
                                  lambda: self.win.uninstall_flatpak(s.app), danger=True))
        return View(s.name, s.blurb, sentences(s.note, version_words(info)), [*facts, steam_fact(steam)], main, options)

    def _open_flatpak(self, name: str, flatpak: str) -> None:
        try:
            streaming.open_app(flatpak)
            self.win.flash(f"{name} is opening…")
        except (OSError, core.InstallError) as e:
            self.win.tell(name, str(e))

    # ── Windows apps, with Proton ────────────────────────────────────

    def _windows_store_view(self, s: stores.Store) -> View:
        app = self.win.deck.apps.get(s.id)
        info = self.win.info(s.id)
        if app is None:
            return View(s.name, s.blurb, sentences(
                f"Deckhand downloads the official installer (from {s.site}): click through it as usual. If {s.name} "
                "opens by itself at the end, close it or pick “Installer is done — continue”. Sign in the first time you "
                "open it; you install and play its games from inside it.", s.note, ANTI_CHEAT),
                [Fact("On this Deck", "Not yet", "muted"), Fact("Kind", "Windows app")],
                Option("Install", "", lambda: self._install_store(s)))
        view = self.program_view(app)
        view.name, view.line, view.facts = s.name, s.blurb, [*version_facts(info), *view.facts]
        view.text = sentences("You install and play its games from inside it.", view.text)
        for o in view.options:
            if o.danger:
                o.sub = "Deletes its games too"
        return view

    def _install_store(self, s: stores.Store) -> None:
        """Download its official installer, then install it like any setup file."""
        if self.win.busy_with("store") or self.win.must_stay():
            return
        self.win.run_job(s.id, f"Downloading {s.name}…", lambda status: stores.download(
            s, self.win.paths, counting(status, f"Downloading {s.name}…")), lambda file: self._downloaded(s, file),
            kind="store")

    def _downloaded(self, s: stores.Store, installer: Path) -> None:
        if self.win.thread is not None or self.win.pending is not None or self.win.update_thread is not None:
            self.win.drop_download(installer)
            self.win.tell(s.name, "Something else was being installed when its download was ready. Start it again when "
                          "that's done.")
            return
        self.win.start_install(installer, name=s.name, app_id=s.id)
