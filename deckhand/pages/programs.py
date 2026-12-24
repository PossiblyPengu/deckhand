"""The pages of the programs you installed from a setup file, of installs that didn't finish, and of Deckhand itself.
Not a launcher: programs are played from Steam."""
from __future__ import annotations

from pathlib import Path

from .. import core, fixes, saves, start, updater, versions
from ..widgets import Sheet
from .common import ago
from .view import Fact, Option, View, sentences, steam_fact, update_words, version_facts, version_words


def installer_files(app: core.App) -> list[Path]:
    """The setup the program was installed from, if it's still on the Deck, and its .bin parts."""
    if not app.installer or not Path(app.installer).is_file():
        return []
    return [f for f in core.installer_files(Path(app.installer)) if f.exists()]


class ProgramActions:
    """What an app's page does with a program. The page has `win`."""

    def program_view(self, app: core.App) -> View:
        mine = self.win.mine
        size, version = mine.sizes.get(app.id), mine.versions.get(app.id)
        state = self.win.deck.steam.get(app.id, core.steam_state(app))
        facts = [*([Fact("Version", version)] if version else []),
                 Fact("Takes", core.human_size(size) if size is not None else "…"),
                 Fact("Runs with", app.runtime_name or "Proton"), steam_fact(state)]
        text, main = "It's in your Steam library: play it from there.", None
        again = lambda: self.win.add_to_steam(app)  # noqa: E731
        options = []
        if state == "sent":
            text = (f"Deckhand sent it to Steam {ago(app.steam_requested_at)}, and Steam hasn't saved its list since. "
                    "Look in your library under Non-Steam.")
            options.append(Option("Send to Steam again", "Only if it isn't there", again, aside=True))
        elif state == "out":
            text, main = "It isn't in your Steam library.", Option("Add to Steam", "", again)
        backups = saves.backups(self.win.paths, app.name)
        proton = app.runtime_name or "Proton"
        options = [Option("Fix it", "Install what it's missing", lambda: self._fix(app)),
                   *([Option("Proton version", f"{proton} now", lambda: self._choose_proton(app))]
                     if app.runtime_kind == "proton" else []),
                   Option("Back up saves", f"Last {ago(saves.created(backups[0]))}" if backups else "No backup yet",
                          lambda: self.win.back_up_saves(app)), *options]
        if backups:
            n = len(backups)
            room = core.human_size(core.files_size(backups))
            options.append(Option("Restore saves", f"{n} backup{'s' * (n != 1)}, {room}",
                                  lambda: self.win.restore_saves(app)))
        files = installer_files(app)
        if files:
            options.append(Option("Delete installer", f"Frees {core.human_size(core.files_size(files))}",
                                  lambda: self._delete_installer(app)))
        pinned = app.id in mine.pins
        options.append(Option("Unpin" if pinned else "Pin to top", "In My apps", lambda: mine.toggle_pin(app)))
        options.append(Option("Uninstall", f"Frees {core.human_size(size)}" if size else "Deletes it from the Deck",
                              lambda: self.win.uninstall(app, size), danger=True))
        return View(app.name, f"Installed {ago(app.installed_at)}", text, facts, main, options)

    def _delete_installer(self, app: core.App) -> None:
        files = installer_files(app)
        if not files:
            return
        names = "\n".join(f"• {f.name}" for f in files[:6]) + ("\n…" if len(files) > 6 else "")
        if Sheet.ask(self, "Delete the installer?", f"{app.name} stays installed. This deletes:\n{names}",
                     ("Delete", "Keep"), primary=1, danger=(0,)) != 0:
            return
        freed = core.delete_files(files)
        self.win.flash(f"Freed {core.human_size(freed)}")
        self.win.changed()

    def _choose_proton(self, app: core.App) -> None:
        """Run the program with another Proton (GE-Proton, Experimental, an older one): its launcher is rewritten."""
        protons = [r for r in core.find_runtimes(include_system_wine=False) if r.is_proton][:8]
        if not protons:
            self.win.tell("Proton version", "No Proton is installed. Install Proton Experimental from Steam, or get "
                          "GE-Proton under Get apps.")
            return
        labels = [f"{r.name}  (now)" if r.path == app.runtime_path else r.name for r in protons]
        now = next((i for i, r in enumerate(protons) if r.path == app.runtime_path), len(protons))
        choice = Sheet.ask(self, f"Proton for {app.name}", f"{app.name} runs with {app.runtime_name or 'Proton'}. "
                           "A newer one usually works better; going back to an older one can upset a program's "
                           "Windows setup.", (*labels, "Cancel"), primary=now)
        if not 0 <= choice < len(protons) or protons[choice].path == app.runtime_path:
            return
        rt = protons[choice]
        app.runtime_name, app.runtime_kind, app.runtime_path = rt.name, rt.kind, rt.path
        roots = core.steam_roots()
        try:
            core.write_launcher(app, self.win.paths, roots[0] if roots else None, roots)
        except OSError as e:
            self.win.tell("Couldn't change it", str(e))
            return
        self.win.library.upsert(app)
        self.win.flash(f"{app.name} now runs with {rt.name}", ms=5000)
        self.win.changed()

    def _fix(self, app: core.App) -> None:
        """Install a runtime the program is missing into its prefix."""
        if self.win.busy_with("uninstall") or self.win.busy_with("fix"):
            return
        available = fixes.available(app)
        done = {o.split(":", 1)[1] for o in app.options if o.startswith("fixed:")}
        text = ("If it won't start, or says a file is missing (MSVCP140.dll, d3dx9_43.dll, a .NET version…), install "
                "what it needs into its own Windows setup. Deckhand downloads Microsoft's installers for it.\n\n"
                + "\n".join(f"•  {f.name}: {f.blurb}" + ("  (installed)" if f.id in done else "") for f in available))
        choice = Sheet.ask(self, f"Fix {app.name}", text, (*(f.name for f in available), "Cancel"),
                           primary=len(available))
        if not 0 <= choice < len(available):
            return
        fix = available[choice]

        def failed(message: str) -> None:
            if message == "NO_RUNTIME":
                message = "No Proton is installed any more. Install Proton Experimental from Steam, then try again."
            head, _, rest = message.partition("\n\n")
            self.win.tell(f"Couldn't install {fix.name}", head, rest)

        self.win.run_job(self.win.deck.id_of(app), f"Installing {fix.name} for {app.name}…",
                         lambda status: fixes.apply(fix, app, self.win.paths, status),
                         lambda _r: self.win.flash(f"{fix.name} installed for {app.name} — try it again from Steam",
                                                   ms=6000), kind="fix", failed=failed)

    # ── installs that didn't finish ──────────────────────────────────

    def leftover_view(self, key: str) -> View:
        """An install Deckhand was closed in the middle of: finish it (find what it installed) or delete it."""
        compat = self.win.deck.leftovers[key]
        size = self.win.mine.sizes.get(key)
        name = self.win.deck.name(key)
        facts = [Fact("Takes", core.human_size(size) if size is not None else "…"), steam_fact("out")]
        if core.prefix_in_use(compat):
            return View(name, "Unfinished install", "Its installer is still running (Deckhand was closed while it ran). "
                        "Let it finish, then come back here to add the program to Steam.", facts)
        return View(name, "Unfinished install", "Deckhand was closed before the program was added to Steam. If the "
                    "installer got far enough, it can still be finished.", facts,
                    Option("Finish setup", "", lambda: self.win.finish_leftover(compat)),
                    [Option("Delete", f"Frees {core.human_size(size)}" if size else "What it left on the Deck",
                            lambda: self._delete_leftover(key, name, compat, size), danger=True)])

    def _delete_leftover(self, key: str, name: str, compat: Path, size: int | None) -> None:
        if Sheet.ask(self, f"Delete {name}?", "Everything this install put on the Deck is deleted.", ("Delete", "Keep"),
                     primary=1, danger=(0,)) == 0:
            self.win.delete_leftover(compat, size)

    # ── Deckhand itself ──────────────────────────────────────────────

    def deckhand_view(self) -> View:
        info = self.win.info("deckhand")
        facts = version_facts(info)
        update = self.win.update_info
        exe = start.self_exe()
        in_steam = exe is not None and bool(core.find_shortcut(str(exe), entries=self.win.deck.entries))
        main = None
        if updater.self_path() is None:
            text = updater.why_no_self_update()
        elif info.state == versions.UPDATE:
            main = Option(update_words(info), "", lambda: self.win.start_updates(["deckhand"]))
            text = update.notes if update is not None and update.notes else "It restarts when it's updated."
        else:
            text = sentences("It looks for updates by itself, for your apps too.", version_words(info))
        options = [Option("Check for updates", self.win.updates_checked_line() or "Not checked yet",
                          self.win.check_updates_again)]
        if exe is not None and not in_steam:
            options.append(Option("Add to Steam", "To open it in Game Mode", self.win.add_self_to_steam))
        options.append(Option("Uninstall Deckhand", "Your apps stay", self.win.uninstall_self, danger=True))
        return View("Deckhand", "This app", text,
                    [*facts, steam_fact("in" if in_steam else "out")], main, options)
