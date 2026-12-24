"""The streaming services' pages, and those of the browsers and the add-on that they open in."""
from __future__ import annotations

from .. import betterxcloud, streaming, versions
from ..widgets import Sheet
from .stores import outside_names
from .view import (Fact, Option, View, busy, sentences, steam_fact, update_words, version_facts, version_words)

BETTER = "a free add-on for a sharper picture, stream stats, Xbox remote play and mouse & keyboard"
LEAVE = "Leave it with STEAM → Exit game."


class StreamActions:
    """What an app's page does with a streaming service, or with a browser one opens in. The page has `win`."""

    def stream_view(self, svc: streaming.Service) -> View:
        deck, info = self.win.deck, self.win.info(svc.id)
        app, steam = deck.apps.get(svc.id), deck.in_steam(svc.id)
        own = svc.app or svc.native  # its own app from Flathub ("" when it's only a website)
        as_app = bool(own) and own in deck.flatpaks
        facts = [*self._runs_in(svc, app, info), steam_fact(steam)]
        update = ([Option(update_words(info), "", lambda: self.win.start_updates([svc.id]))]
                  if info.state == versions.UPDATE else [])
        opens = [Option("Open", "Start it now", lambda: self._open_flatpak(svc.name, own))] if as_app else []
        if app is None and steam == "yours":
            names = outside_names(deck.outside[svc.id], svc.name)
            options = [*opens, Option("Add Deckhand's too", "A second shortcut", lambda: self.win.set_up_stream(svc),
                                      aside=True)]
            options += self._uninstall_own(own) if as_app else []
            return View(svc.name, svc.blurb, f"It's in your Steam library ({names}), added outside Deckhand. Nothing to "
                        "do: play it from there.", facts, update[0] if update else None, options)
        if app is not None and steam != "out":
            return self._stream_in_steam(svc, app, facts, update, opens, info)
        # Not in Steam: adding it is what you came for (an update, when there is one, goes first).
        there = as_app or svc.is_web or deck.here(svc.id)
        add = Option("Add to Steam" if there else "Install", "To play it in Game Mode",
                     (lambda: self.win.add_to_steam(app)) if app is not None else (lambda: self._add_stream(svc)))
        main, *options = [*update, add, *opens]
        if svc.id == "xbox-cloud" and app is None:
            options.append(Option("Add with Better xCloud", "Sharper picture, in Chromium",
                                  lambda: self.win.set_up_stream(svc, better_xcloud=True)))
        if app is not None:
            options.append(self._remove_stream(app))
        elif as_app:
            options += self._uninstall_own(own)
        text = (f"{svc.name} is set up, but it isn't in your Steam library." if app is not None else self._before(svc))
        return View(svc.name, svc.blurb, sentences(text, version_words(info)), facts, main, options)

    def _stream_in_steam(self, svc: streaming.Service, app, facts, update, opens, info) -> View:
        """Set up: you play it from Steam."""
        options = list(opens) if update else []
        text = f"Play it from your Steam library. {LEAVE}"
        if svc.id == "xbox-cloud":
            on = streaming.BETTER_XCLOUD in app.options
            if on:
                note = betterxcloud.summary(streaming.better_xcloud_dir())
                text += f" Better xCloud is on{f' ({note})' if note else ''} and keeps itself up to date."
                options += [Option("Update Better xCloud", "Looks for a newer one", self._update_better_xcloud),
                            Option("Turn Better xCloud off", f"Back to {self._browser_of(svc, False)}",
                                   lambda: self.win.set_up_stream(svc, better_xcloud=False), aside=True)]
            else:
                text += (f" Better xCloud is {BETTER}. It needs {self._browser_state(svc, True)}, as Google Chrome can't "
                         "load it.")
                options.append(Option("Turn Better xCloud on", "Sharper picture, in Chromium",
                                      lambda: self.win.set_up_stream(svc, better_xcloud=True), aside=True))
        options.append(self._remove_stream(app))
        main = update[0] if update else opens[0] if opens else None
        return View(svc.name, svc.blurb, sentences(text, version_words(info)), facts, main, options)

    def _remove_stream(self, app) -> Option:
        word = streaming.remove_word(app)
        return Option(word, "Asks about its browser" if word == "Remove" else "Keeps its sign-in",
                      lambda: self.win.uninstall(app), danger=True)

    def _uninstall_own(self, flatpak: str) -> list[Option]:
        return [Option("Uninstall", "Keeps its settings and sign-in", lambda: self.win.uninstall_flatpak(flatpak),
                       danger=True)]

    def _runs_in(self, svc: streaming.Service, app, info: versions.Info) -> list[Fact]:
        """Its versions when it's an app, else the browser it opens in."""
        deck = self.win.deck
        if info.state != versions.MISSING and versions.tracked(svc.id) is not None:
            if svc.id in self.win.have:
                return version_facts(info)
            return [Fact("On this Deck", "Yes"), Fact("From", "Not Flathub")]
        if not svc.is_web:
            return version_facts(info)
        uses = streaming.uses(svc, deck.flatpaks, bool(app and streaming.BETTER_XCLOUD in app.options))
        if uses in deck.flatpaks:
            return [Fact("Opens in", streaming.app_name(uses))]
        return [Fact("Opens in", "A browser" if app is None else streaming.app_name(uses), "muted")]

    def _before(self, svc: streaming.Service) -> str:
        """What adding it does: what gets installed first, and how it plays."""
        deck = self.win.deck
        need = streaming.needs(svc, deck.flatpaks)
        if svc.id == "xbox-cloud":
            return (f"Opens in {self._browser_state(svc, False)}, full screen, with the controller working. Or with "
                    f"Better xCloud: {BETTER}. That opens in {self._browser_state(svc, True)}, as Google Chrome can't "
                    f"load it. {LEAVE}")
        if need:
            size = streaming.download_note(need)
            first = (f"Deckhand installs {streaming.app_name(need)} from Flathub first" + (
                f" ({size}, once: every cloud service shares it)" if size and svc.is_web else f" ({size})" if size else "")
                + ", the same as Discover would.")
        elif svc.is_web and not (svc.native and svc.native in deck.flatpaks):
            first = f"Opens in {streaming.app_name(streaming.uses(svc, deck.flatpaks))}, which is here already."
        else:
            first = f"{svc.name} is on this Deck, but not in your Steam library."
        how = (f"It plays full screen with the controller working, and keeps its own sign-in. {LEAVE}" if svc.is_web else
               "Then it's in your Steam library with its own artwork.")
        return sentences(first, how)

    def _add_stream(self, svc: streaming.Service) -> None:
        """Into Steam. Without any browser yet, the one question that matters is which."""
        if self.win.busy_with("stream"):
            return
        browser = self._ask_browser(svc)
        if browser is None:
            return
        self.win.set_up_stream(svc, better_xcloud=False if svc.id == "xbox-cloud" else None, browser=browser or None)

    def _ask_browser(self, svc: streaming.Service) -> str | None:
        """Which browser to install for a cloud service, when the Deck has none. "" if nothing needs asking (a browser
        or the service's own app is already there), None if cancelled."""
        installed = self.win.deck.flatpaks
        if not svc.is_web or streaming.browser(installed) or (svc.native and svc.native in installed):
            return ""
        short = {streaming.CHROME: "Chrome", streaming.EDGE: "Edge", streaming.CHROMIUM: "Chromium"}
        labels = [f"{short[b]} · {streaming.download_note(b).replace('about ', '')}" for b in streaming.BROWSERS]
        text = (f"{svc.name} runs in a web browser and this Deck has none yet. Deckhand installs the one you pick from "
                "Flathub, once: every cloud service shares it, but each keeps its own sign-in. Chrome is the smallest; "
                "Chromium takes the most room (about 480 MB installed).")
        choice = Sheet.ask(self, f"Which browser for {svc.name}?", text, (*labels, "Cancel"), primary=0)
        return streaming.BROWSERS[choice] if 0 <= choice < len(streaming.BROWSERS) else None

    def _browser_of(self, svc: streaming.Service, better_xcloud: bool) -> str:
        return streaming.app_name(streaming.uses(svc, self.win.deck.flatpaks, better_xcloud))

    def _browser_state(self, svc: streaming.Service, better_xcloud: bool) -> str:
        """'Chromium (already installed)' / 'Google Chrome (Deckhand installs it first)'."""
        here = streaming.uses(svc, self.win.deck.flatpaks, better_xcloud) in self.win.deck.flatpaks
        return (f"{self._browser_of(svc, better_xcloud)} "
                f"({'already installed' if here else 'Deckhand installs it from Flathub first'})")

    # ── the browsers, and Better xCloud ──────────────────────────────

    def player_view(self, app_id: str) -> View:
        info = self.win.info(app_id)
        main = (Option(update_words(info), "", lambda: self.win.start_updates([app_id]))
                if info.state == versions.UPDATE else None)
        if app_id == streaming.BETTER_XCLOUD:
            again = Option("Look for a newer one" if main is None else "Get it now", "On GitHub",
                           self._update_better_xcloud)
            return View(info.name, "A free add-on for Xbox Cloud Gaming", "A sharper picture, stream stats, Xbox remote "
                        "play and mouse & keyboard, in Chromium. Deckhand gets the newest one before Xbox Cloud Gaming "
                        "starts. To turn it off, open Xbox Cloud Gaming.", version_facts(info), None, [again])
        names = [a.name for a in self.win.deck.users(app_id)]
        text = (f"{' and '.join(names) if len(names) < 3 else ', '.join(names)} open{'s' * (len(names) == 1)} in it, "
                "with a sign-in of its own." if names else "Nothing in Deckhand uses it now.")
        return View(info.name, "A web browser from Flathub", sentences(text, version_words(info)), version_facts(info),
                    main, [Option("Open", "Start it now", lambda: self._open_flatpak(info.name, app_id)),
                           Option("Uninstall", "Keeps its settings and sign-ins",
                                  lambda: self.win.uninstall_flatpak(app_id), danger=True)])

    def _update_better_xcloud(self) -> None:
        if self.win.busy_with("stream"):
            return

        def run(status) -> betterxcloud.Result:
            busy(status, "Looking for a newer Better xCloud…")
            return streaming.update_better_xcloud(force=True)

        self.win.run_job(self.app_id,
                         "Looking for a newer Better xCloud…", run, lambda r: self.win.flash(r.message, 4000),
                         kind="stream", title="Couldn't check for Better xCloud")
