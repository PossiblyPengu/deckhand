"""The add-ons' pages: Arcadia, Solstice, Nexus Launcher, Decky Loader, GE-Proton and the tools from Flathub."""
from __future__ import annotations

from .. import addons, core, proton, streaming, versions
from ..widgets import Sheet
from .view import (Option, View, busy, counting, sentences, steam_fact, update_words, version_facts, version_words)

# The apps Deckhand downloads from their own releases: what is said before you install them.
ABOUT = {
    "arcadia": ("Pick a console, then a game, and it starts in the right emulator. Its Setup screen sorts your ROMs, "
                "installs the emulators, checks BIOS files and syncs saves."),
    "nexus": ("Plays your Xbox and Game Pass PC games. It's unofficial and still experimental, so some games run badly "
              "or not at all. You need a Microsoft account and a licence for each game. Once it's here: open it, "
              "install the Nexus Runtime in its Settings, and sign in (a mouse or the touchscreen helps)."),
    "solstice": ("Streams your gaming PC's games to the Deck, with your library, picture quality and the PC's side in "
                 "one app. Install Solstice on the PC too: its Windows installer is in the same releases."),
}
KEEPS = {"arcadia": "Keeps your games and saves", "nexus": "Keeps games and sign-in",
         "solstice": "Keeps your PCs and settings"}
GE_USE = ("Deckhand uses it for new installs straight away. For a Steam game, restart Steam, then pick it under "
          "⚙ → Properties → Compatibility.")


class AddonActions:
    """What an app's page does with an add-on. The page has `win`."""

    def addon_view(self, a: addons.Addon) -> View:
        if a.id == "decky":
            return self._decky_view(a)
        if a.id == "ge-proton":
            return self._ge_view(a)
        deck, info = self.win.deck, self.win.info(a.id)
        if not deck.here(a.id):
            return self._new_view(a)
        steam = deck.in_steam(a.id)
        note = ("You added it to Steam yourself, so Deckhand leaves that shortcut alone." if steam == "yours" else
                "It's in the Desktop Mode app menu." if steam == "out" and a.app else "")
        opens = Option("Open", "Start it now", lambda: self._open_addon(a))
        options = []
        if info.state == versions.UPDATE:
            main = Option(update_words(info), "", lambda: self.win.start_updates([a.id]))
            options.append(opens)
        else:
            main = opens
            if not a.app:
                options.append(Option("Install again", "If something is wrong with it", lambda: self._download(a))
                               if info.state == versions.CURRENT else
                               Option("Get the newest version", "Downloads it again", lambda: self._download(a)))
        if steam in ("in", "sent"):
            options.append(Option("Remove from Steam", "Keeps the app",
                                  lambda: self.win.remove_from_steam(deck.apps[a.id], a.id)))
        elif steam == "out":
            options.append(Option("Add to Steam", "To open it in Game Mode", lambda: self._add_addon(a)))
        options.append(Option("Uninstall", KEEPS.get(a.id, "Keeps its settings"),
                              lambda: self.win.uninstall_addon(a), danger=True))
        return View(a.name, a.blurb, sentences(note, version_words(info)), [*version_facts(info), steam_fact(steam)],
                    main, options)

    def _new_view(self, a: addons.Addon) -> View:
        """One that isn't on the Deck: what it is, where it comes from, and Install."""
        if a.app:
            steam = a.steam or core.in_game_mode()  # (in Game Mode a Desktop tool is only usable from Steam)
            text = ("Comes from Flathub, the same as in Discover, so Discover keeps it up to date too. Then it's in "
                    + ("your Steam library." if steam else "the Desktop Mode app menu."))
            install = Option("Install", "", lambda: self._set_up(a, steam, new=True))
        else:
            text = ABOUT[a.id] + " Deckhand downloads it from GitHub, checks it, and adds it to Steam."
            install = Option("Install", "", lambda: self._download(a))
        return View(a.name, a.blurb, text, version_facts(self.win.info(a.id)), install)

    def _open_addon(self, a: addons.Addon) -> None:
        try:
            if a.app:
                streaming.open_app(a.app)
            else:
                getattr(addons, f"open_{a.id}")()
            self.win.flash(f"{a.name} is opening…")
        except (OSError, core.InstallError) as e:
            Sheet.ask(self, a.name, str(e), ("Close",))

    # ── apps from Flathub ────────────────────────────────────────────

    def _set_up(self, a: addons.Addon, steam: bool, new: bool = False) -> None:
        """Install from Flathub (if needed), and add to Steam if `steam`."""
        if self.win.busy_with("addon"):
            return

        def run(status):
            if steam:
                return streaming.set_up(a.service, self.win.paths, status, kind="addon")
            report = getattr(status, "progress", lambda pct: None)
            busy(status, f"Installing {a.name} from Flathub…")
            streaming.install_app(a.app, status, lambda pct: (status(f"Installing {a.name} from Flathub…  {pct}%"),
                                                              report(pct)))
            return None

        def finished(app: core.App | None) -> None:
            self.win.arrived(a.id, a.app)
            if new:
                self.win.addon_updated(a.id)
            if app is not None:
                self.win.added(app, a.id)
            else:
                self.win.flash(f"{a.name} is installed — it's in the Desktop Mode app menu", ms=5000)

        self.win.run_job(a.id, f"Setting up {a.name}…", run, finished, kind="addon")

    # ── Arcadia, Solstice and Nexus Launcher: from their releases ────

    def _download(self, a: addons.Addon) -> None:
        if self.win.busy_with("addon"):
            return
        info: dict = {}  # what was fetched, for the download log (and whether anything could check it)

        def run(status):
            progress = counting(status, f"Downloading {a.name}…")
            more = {"note": lambda text: info.update(note=text)} if a.id == "nexus" else {}
            version = getattr(addons, f"download_{a.id}")(progress, info=info, **more)
            busy(status, f"Adding {a.name} to Steam…")
            return version, getattr(addons, f"set_up_{a.id}")(self.win.paths)

        def finished(result) -> None:
            version, app = result
            self.win.paths.remember(**{f"{a.id}_version": version})
            self.win.addon_updated(a.id, version)
            core.record_download(self.win.paths, a.name, version, info)
            self.win.added(app, a.id)
            if info.get("note"):  # (a release that publishes no checksum: say so rather than staying quiet)
                Sheet.ask(self, f"{a.name} is installed", info["note"], ("Close",))

        self.win.run_job(a.id, f"Downloading {a.name}…", run, finished, kind="addon")

    def _add_addon(self, a: addons.Addon) -> None:
        """One that's on the Deck, into Steam."""
        if a.app:
            self._set_up(a, True)
        elif not self.win.busy_with("addon"):
            self.win.run_job(a.id, f"Adding {a.name} to Steam…", lambda _s: getattr(addons, f"set_up_{a.id}")(
                self.win.paths), lambda app: self.win.added(app, a.id), kind="addon")

    # ── GE-Proton ────────────────────────────────────────────────────

    def _ge_view(self, a: addons.Addon) -> View:
        have, info = proton.installed(), self.win.info(a.id)
        if not have:
            return View(a.name, a.blurb, "Proton with extra fixes and video codecs, by GloriousEggroll. Deckhand "
                        f"downloads it from GitHub, checks it, and puts it with Steam's compatibility tools. {GE_USE}",
                        version_facts(info), Option("Install", "", self._install_ge))
        options = [Option("Uninstall", "Which one is asked" if len(have) > 1 else "Games on it switch to another",
                          lambda: self._uninstall_ge(have), danger=True)]
        main = None
        if info.state == versions.UPDATE:
            main = Option(update_words(info), "", lambda: self.win.start_updates([a.id]))
        else:
            options.insert(0, Option("Look for a newer one", "On GitHub", self._install_ge))
        also = f"Also on this Deck: {', '.join(have[1:])}." if len(have) > 1 else ""
        return View(a.name, a.blurb, sentences(GE_USE, also, version_words(info)), version_facts(info), main, options)

    def _install_ge(self) -> None:
        """Get the newest GE-Proton (from its releases), unless it's here already."""
        if self.win.busy_with("addon"):
            return

        def run(status):
            busy(status, "Looking for the newest GE-Proton…")
            release = proton.latest()
            if proton.has(release.version, proton.installed()):
                return release, False
            proton.install(release, progress=counting(status, f"Downloading {release.version}…"),
                           status=lambda text: busy(status, text))
            return release, True

        def finished(result) -> None:
            release, new = result
            versions.remember_newest(self.win.paths, {"ge-proton": proton.base_name(release.version)})
            if not new:
                self.win.changed()
                self.win.flash(f"{release.version} is on this Deck: that's the newest", ms=5000)
                return
            core.record_download(self.win.paths, "GE-Proton", release.version,
                                 {"url": release.url, "algo": "sha512", "sha": "(from its .sha512sum file)",
                                  "verified": True})
            # (An older Deckhand installed the ARM build of GE-Proton 11, which can't run here: it goes now.)
            gone = proton.remove_foreign()
            extra = f" (removed {', '.join(gone)}, a build for another kind of processor)" if gone else ""
            self.win.addon_updated("ge-proton", proton.base_name(release.version))
            self.win.flash(f"{release.version} is installed{extra}", ms=7000)

        self.win.run_job("ge-proton", "Looking for the newest GE-Proton…", run, finished, kind="addon")

    def _uninstall_ge(self, have: list[str]) -> None:
        """Remove one GE-Proton version, or all of them."""
        if self.win.busy_with("addon"):
            return
        after = ("Programs Deckhand installed with it switch to the newest Proton left the next time they start. For a "
                 "Steam game set to it, pick another under ⚙ → Properties → Compatibility (restart Steam first).")
        if len(have) > 1:
            options = [*have, "All of them"]
            choice = Sheet.ask(self, "Uninstall GE-Proton", f"Which one?\n\n{after}", (*options, "Cancel"),
                               primary=len(options), danger=tuple(range(len(options))))
            if choice not in range(len(options)):
                return
            names = have if choice == len(have) else [have[choice]]
        else:
            if Sheet.ask(self, f"Uninstall {have[0]}?", f"Removes it from Steam's compatibility tools. {after}",
                         ("Uninstall", "Keep"), primary=1, danger=(0,)) != 0:
                return
            names = list(have)

        def finished(gone: list[str]) -> None:
            left = proton.installed()
            self.win.gone("ge-proton") if not left else self.win.addon_updated("ge-proton", proton.base_name(left[0]))
            self.win.flash(f"{', '.join(gone)} uninstalled" if gone else "Nothing was removed", ms=5000)

        self.win.run_job("ge-proton", "Uninstalling GE-Proton…", lambda _s: [n for n in names if proton.remove(n)],
                         finished, kind="addon", title="Couldn't uninstall GE-Proton")

    # ── Decky Loader ─────────────────────────────────────────────────

    def _decky_view(self, a: addons.Addon) -> View:
        """Decky's own installer, with its questions asked here, so it works in Game Mode as well as on the desktop."""
        how = ("Deckhand runs Decky's own installer (the one decky.xyz links to). It needs your admin password, or can "
               "use a temporary one.")
        info = self.win.info(a.id)
        if addons.decky_version() is None:
            return View(a.name, a.blurb, how, version_facts(info),
                        Option("Install", "", lambda: self._decky("release")),
                        [Option("Install the prerelease", "Only on SteamOS beta", lambda: self._decky("prerelease"))])
        newest = lambda: self._decky("update to latest release")  # noqa: E731
        options = [Option("Get the prerelease", "Only on SteamOS beta",
                          lambda: self._decky("update to latest prerelease")),
                   Option("Uninstall", "Keeps settings and plugins",
                          lambda: self._decky("uninstall decky loader"), danger=True),
                   Option("Wipe it", "Deletes your plugins too", lambda: self._decky("wipe decky loader"), danger=True)]
        main = None
        if info.state == versions.UPDATE:
            main = Option(update_words(info), "", newest)
        else:
            options.insert(0, Option("Install again", "The newest release", newest))
        return View(a.name, a.blurb, sentences("Open it from the Quick Access menu (the ··· button).", how,
                                               version_words(info)), version_facts(info), main, options)

    def _decky(self, option: str) -> None:
        if self.win.busy_with("addon"):
            return
        if option == "wipe decky loader" and Sheet.ask(
                self, "Wipe Decky Loader?", "This deletes Decky Loader together with its settings and every plugin.",
                ("Wipe it", "Keep it"), primary=1, danger=(0,)) != 0:
            return
        password, temporary = self._decky_password()
        if password is None:
            return
        removing = option in ("uninstall decky loader", "wipe decky loader")

        def run(status):
            report = getattr(status, "progress", lambda pct: None)
            script = addons.fetch_decky_installer(self.win.paths.downloads)

            def event(kind: str, value: str) -> None:
                if kind == "progress":
                    report(int(value))
                else:
                    status(f"Decky Loader: {value}")
            status("Running Decky's installer…")
            try:
                return addons.run_decky(script, option, password, temporary, event)
            except core.InstallError as e:
                if str(e) != "DECKY_CHANGED":
                    raise
                if core.in_game_mode():
                    raise core.InstallError("Decky's installer has changed since this version of Deckhand, so it "
                                            "can't run it here. Update Deckhand, or open Deckhand in Desktop Mode "
                                            "and pick Decky Loader there.") from None
                status("Decky's installer is open: follow its windows.")  # (Desktop Mode: its own windows still work)
                return addons.run_decky_installer(script), []

        def finished(result) -> None:
            nonlocal password
            password = ""  # (no longer needed)
            rc, messages = result
            version = addons.decky_version()
            ok = (version is None) if removing else (version is not None)
            if ok and removing:
                self.win.gone("decky")
                self.win.flash("Decky Loader is removed", ms=5000)
            elif ok:
                shown = version if version and version != "installed" else ""
                self.win.addon_updated("decky", core.strip_v(shown))
                Sheet.ask(self, "Decky Loader is ready", f"Decky Loader{f' {shown}' if shown else ''} is installed. "
                          "Restart Steam so it shows up: STEAM button → Power → Restart Steam. Then open it from the "
                          "Quick Access menu (the ··· button).", ("Close",))
            else:
                why = "\n".join(messages) or f"Decky's installer stopped (code {rc})."
                Sheet.ask(self, "Decky Loader wasn't changed", why, ("Close",))

        self.win.run_job("decky", "Downloading Decky's installer…", run, finished, kind="addon")

    def _decky_password(self) -> tuple[str | None, bool]:
        """(the admin password to use, whether it is the temporary one), or (None, False) if they backed out."""
        if addons.admin_password_unset():
            if Sheet.ask(self, "No admin password yet",
                         "Your Deck has no admin password, and Decky needs one to install. Deckhand can set the "
                         f"temporary password \"{addons.DECKY_TEMP_PASSWORD}\" for the install and remove it again "
                         "when it is done, which is what Decky's own installer offers. Continue?",
                         ("Continue", "Cancel"), primary=0) != 0:
                return None, False
            return addons.DECKY_TEMP_PASSWORD, True
        text = "Decky's installer needs your admin password." + (
            "  (Steam's keyboard opens by itself; if it doesn't, press STEAM + X.)" if core.in_game_mode() else "")
        for _attempt in range(3):
            choice, password = Sheet.ask_text(self, "Admin password", text, ("Continue", "Cancel"),
                                              placeholder="Password", secret=True)
            if choice != 0 or not password:
                return None, False
            if addons.sudo_accepts(password):
                return password, False
            text = "That password wasn't accepted. Try again."
        Sheet.ask(self, "Admin password", "That password wasn't accepted three times, so nothing was changed.",
                  ("Close",))
        return None, False
