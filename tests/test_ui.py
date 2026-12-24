"""Drive the real window headless through installs (with a fake Proton), incl. keyboard navigation."""
import os
import sys
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["DECKHAND_NO_GAMEPAD"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QApplication
except ImportError:  # pragma: no cover
    QApplication = None

from deckhand import core  # noqa: E402
from tests.test_core import Env, bmp_icon, make_lnk, make_pe  # noqa: E402


@unittest.skipIf(QApplication is None, "PyQt6 not installed")
def core_version() -> str:
    """Deckhand's own version."""
    from deckhand import __version__
    return __version__


class TestWindow(Env):
    @classmethod
    def setUpClass(cls):
        from deckhand import theme
        cls.qapp = QApplication.instance() or QApplication([])
        cls.qapp.setStyle("Fusion")
        cls.qapp.setStyleSheet(theme.STYLE)

    def setUp(self):
        super().setUp()
        from deckhand import app as app_mod
        from deckhand.widgets import Sheet
        self._orig_roots = core.steam_roots
        core.steam_roots = lambda home=None: [self.steam]
        # Sheets are modal; answer them from a queue instead.
        self.answers: list[int] = []
        self.asked: list[str] = []
        self._orig_ask = Sheet.ask
        Sheet.ask = staticmethod(lambda parent, title, *a, **k: (self.asked.append(title),
                                                                 self.answers.pop(0) if self.answers else -1)[1])
        self.downloads = self.home / "Downloads"
        self.win = app_mod.MainWindow(self.paths)
        for timer in self.win.startup_timers:  # (quiet startup jobs: tests call them directly, never by chance)
            timer.stop()
        self.win.installer_dirs = [self.downloads]
        self.win.show()
        self.win.activateWindow()
        self.shots = os.environ.get("DECKHAND_SCREENSHOTS")

    def tearDown(self):
        from deckhand.widgets import Sheet
        core.steam_roots = self._orig_roots
        self.win.nav and self.win.nav.stop()
        self.win.pending = None  # (closing would otherwise ask about an unfinished pick)
        self.win.close()
        self.win.deleteLater()
        self.pump()
        # Really delete it now (deleteLater alone waits for an event loop that tests don't run): closed windows piling
        # up over the suite, with their busy progress bars' style animations, made restyling crash in a later test.
        from PyQt6.QtCore import QEvent
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        self.pump()
        Sheet.ask = self._orig_ask  # (after pending callbacks ran: none opens a real dialog)
        super().tearDown()

    @staticmethod
    def delete_later(widget) -> None:
        """deleteLater, unless it went already (with the window it belongs to, in tearDown)."""
        from PyQt6 import sip
        if not sip.isdeleted(widget):
            widget.deleteLater()

    def item(self, page, key):
        """The row for `key` (a store, service or add-on id) on a page: lists have headings, so not by position."""
        for i in range(page.list.count()):
            if page.list.item(i).data(Qt.ItemDataRole.UserRole) == key:
                return page.list.item(i)
        raise AssertionError(f"no row for {key!r} on {type(page).__name__}")

    def pump(self, n=5):
        for _ in range(n):
            self.qapp.processEvents()

    def wait_for(self, cond, timeout=20):
        end = time.time() + timeout
        while not cond():
            self.qapp.processEvents()
            if time.time() > end:
                focus = QApplication.focusWidget()
                self.fail(f"timed out (dialogs asked: {self.asked}; on screen: "
                          f"{type(self.win.stack.currentWidget()).__name__}; focus: {type(focus).__name__ if focus else None})")
            time.sleep(0.02)

    def shot(self, name, widget=None):
        if self.shots:
            self.pump()
            Path(self.shots).mkdir(parents=True, exist_ok=True)
            (widget or self.win).grab().save(str(Path(self.shots) / f"{name}.png"))

    def add_installer(self, name="Cool Game Setup.exe", size=4_000_000):
        p = self.downloads / name
        p.write_bytes(b"MZ" + b"\0" * size)
        return p

    def _protondb_offline(self):
        """ProtonDB can't be reached in this test: confirming an installer needs no network (nor waits for it)."""
        from deckhand import updater
        orig = updater._open

        def offline(url, timeout=8.0, headers=None):
            raise updater.UpdateError(f"offline: {url}")

        updater._open = offline
        self.addCleanup(setattr, updater, "_open", orig)

    def _protondb_api(self, items=None, summaries=None):
        """Steam's store search and ProtonDB's summaries, faked; returns the URLs it was asked for."""
        import json
        from deckhand import updater
        from tests.test_addons import FakeResponse
        calls = []
        items = [{"type": "app", "id": 620, "name": "Cool Game"}] if items is None else items
        summaries = {620: {"tier": "gold", "score": 0.78, "total": 1204}} if summaries is None else summaries
        orig = updater._open

        def open_(url, timeout=8.0, headers=None):
            calls.append(url)
            if "storesearch" in url:
                return FakeResponse(json.dumps({"total": len(items), "items": items}).encode())
            appid = int(url.rsplit("/", 1)[-1].removesuffix(".json"))
            if appid not in summaries:
                raise updater.UpdateError(f"HTTP 404 for {url}")
            return FakeResponse(json.dumps(summaries[appid]).encode())

        updater._open = open_
        self.addCleanup(setattr, updater, "_open", orig)
        return calls

    def key(self, k):
        QTest.keyClick(QApplication.focusWidget(), k)
        self.pump()

    def test_deckhand_opens_on_the_hub(self):
        self.assertIs(self.win.stack.currentWidget(), self.win.hub)
        self.win.switch_section("start")
        self.assertIs(self.win.stack.currentWidget(), self.win.start)
        ids = [self.win.start.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.win.start.list.count())]
        # First what every Deck needs, then what you can pick from.
        self.assertEqual(ids, [None, "steam", "proton", None, "stores", "program", "arcadia", "stream", "decky"])
        before = {st.id: st.done for st in self.win.start.steps}
        self.assertFalse(before["arcadia"] or before["program"] or before["stores"])
        self.assertEqual(self.win.start.ring.total, 2)
        self.shot("0-start", self.win)

        apps = self.home / "Applications"
        apps.mkdir(exist_ok=True)
        (apps / "Arcadia_x64_SteamDeck.AppImage").write_bytes(b"\x7fELF")
        self.win.start.refresh()
        self.assertTrue(next(st for st in self.win.start.steps if st.id == "arcadia").done)
        self.assertEqual(self.win.start.ring.done, before["steam"] + before["proton"])  # (extra: not counted)

        from deckhand.app import select_row

        def pick(step: str) -> None:
            self.win.show_start()
            select_row(self.win.start.list, step)
            self.win.start._activate(self.win.start.list.currentItem())

        pick("arcadia")  # goes to Games, Arcadia picked
        self.assertIs(self.win.stack.currentWidget(), self.win.stores)
        self.assertEqual(self.win.stores.list.currentItem().data(Qt.ItemDataRole.UserRole), "arcadia")
        pick("stores")
        self.assertIs(self.win.stack.currentWidget(), self.win.stores)
        pick("program")
        self.assertIs(self.win.stack.currentWidget(), self.win.home)
        self.win.switch_section("start")
        self.assertIs(self.win.stack.currentWidget(), self.win.start)

    def test_start_counts_only_what_matters_and_opens_on_the_first_thing_left(self):
        from deckhand import start
        page = self.win.start
        self.win.switch_section("start")
        self.pump()
        from deckhand.widgets import PILL_ROLE
        pills = {page.list.item(i).data(Qt.ItemDataRole.UserRole): page.list.item(i).data(PILL_ROLE)
                 for i in range(page.list.count())}
        self.assertEqual((pills["steam"], pills["decky"]), ("To do", None))  # (what is yours to pick is no chore)
        left = start.to_go(page.steps)
        self.assertEqual(left, sum(not st.done for st in page.steps if st.id in ("steam", "proton")))
        self.assertIn(f"{left} step", page.summary.text())
        first_left = next(st.id for st in page.steps if not st.done and not st.optional)
        self.assertEqual(page.list.currentItem().data(Qt.ItemDataRole.UserRole), first_left)
        self.win.go_hub()
        self.pump()
        self.assertIn(f"{left} step", self.win.hub.cards["start"].detail)  # the home screen agrees

    def test_start_is_finished_with_what_every_deck_needs(self):
        from deckhand import start
        exe = self.home / ".local/bin/deckhand"
        exe.parent.mkdir(parents=True, exist_ok=True)
        exe.write_text("")
        self.addCleanup(setattr, start, "self_exe", start.self_exe)
        start.self_exe = lambda: exe
        core.add_steam_shortcut("Deckhand", str(exe), str(exe.parent), roots=[self.steam])
        self.win.go_hub()
        self.pump()
        self.assertEqual(self.win.hub.cards["start"].detail, "All set up")
        self.assertIs(QApplication.focusWidget(), self.win.hub.cards["install"])
        page = self.win.start
        self.win.switch_section("start")
        self.assertEqual((page.ring.done, page.ring.total), (2, 2))
        self.assertIn("Your Deck is ready", page.summary.text())
        self.assertEqual(page.list.currentItem().data(Qt.ItemDataRole.UserRole), "stores")
        # Installing something and uninstalling it again leaves the Deck as finished as it was.
        lib = core.Library(self.paths)
        lib.upsert(core.App(id="p1", name="Game", exe="x", prefix="", runtime_name="", runtime_kind="",
                            runtime_path="", kind="program"))
        page.refresh()
        self.assertEqual(start.to_go(page.steps), 0)
        lib.remove("p1")
        page.refresh()
        self.assertEqual(start.to_go(page.steps), 0)

    def test_deckhand_open_in_game_mode_is_in_steam(self):
        from deckhand import start
        exe = self.tmp / "deckhand"
        exe.write_text("")
        self.assertFalse(start.steps(self.paths, roots=[], exe=exe, entries=[], running=True)[0].done)
        os.environ["XDG_CURRENT_DESKTOP"] = "gamescope"
        self.assertTrue(start.steps(self.paths, roots=[], exe=exe, entries=[], running=True)[0].done)

    def test_solstice_and_nexus_count_for_streaming_and_stores(self):
        from deckhand import start

        def done():
            return {st.id for st in start.steps(self.paths, roots=[], exe=None, entries=[]) if st.done}
        self.assertFalse({"stream", "stores"} & done())
        apps = self.home / "Applications"
        apps.mkdir(exist_ok=True)
        (apps / "Solstice.AppImage").write_bytes(b"solstice")
        self.assertIn("stream", done())
        (apps / "Nexus-Launcher.AppImage").write_bytes(b"nexus")
        self.assertIn("stores", done())

    def test_without_proton_the_program_step_says_to_do_proton_first(self):
        from deckhand import start
        steps = {st.id: st for st in start.steps(self.paths, roots=[], exe=None, entries=[])}
        self.assertFalse(steps["proton"].done)
        self.assertIn("Proton first", steps["program"].detail)

    def test_deckhand_sent_to_a_running_steam_counts_as_in_game_mode(self):
        from deckhand import start
        exe = self.tmp / "deckhand"
        exe.write_text("")
        out = {st.id: st for st in start.steps(self.paths, roots=[], exe=exe, entries=[], running=True)}["steam"]
        self.assertFalse(out.done)
        self.paths.remember(self_steam_requested_at=time.time() + 60)  # (Steam hasn't saved its list since)
        sent = {st.id: st for st in start.steps(self.paths, roots=[], exe=exe, entries=[], running=True)}["steam"]
        self.assertTrue(sent.done)
        self.assertIn("Sent to Steam", sent.detail)
        closed = {st.id: st for st in start.steps(self.paths, roots=[], exe=exe, entries=[], running=False)}["steam"]
        self.assertFalse(closed.done)  # (Steam closed without saving it: it's to do again)

    def test_an_add_on_update_shows_on_the_home_card_and_its_row_and_is_told_once(self):
        from deckhand import addons, updates
        from deckhand.widgets import PILL_ROLE
        apps = Path(os.environ["HOME"]) / "Applications"
        apps.mkdir(parents=True, exist_ok=True)
        (apps / addons.ARCADIA_APPIMAGE).write_bytes(b"arcadia")
        flashes = []
        self.win.flash = lambda text, ms=0, tone="": flashes.append(text)
        self.win.got_addon_updates([updates.Found("arcadia", "Arcadia", "0.1.6")])
        self.assertEqual(self.win.hub.cards["stores"].detail, "New: Arcadia")  # (Arcadia is under Games)
        self.assertEqual(self.win.hub.cards["stores"].waiting, 1)
        self.assertEqual(self.win.hub.cards["addons"].detail, "GE-Proton, Decky, Discord")
        self.assertEqual(flashes, ["Arcadia 0.1.6 is out · see Updates on the home screen"])
        self.win.go(self.win.stores)
        self.pump()
        rows = {self.win.stores.list.item(i).data(Qt.ItemDataRole.UserRole): self.win.stores.list.item(i)
                for i in range(self.win.stores.list.count())}
        self.assertEqual(rows["arcadia"].data(PILL_ROLE), "Update")
        self.assertIn("0.1.6 (update ready)", rows["arcadia"].text())
        self.win.got_addon_updates([updates.Found("arcadia", "Arcadia", "0.1.6")])
        self.assertEqual(len(flashes), 1)  # (told once)
        self.win.addon_updated("arcadia")
        self.assertEqual(self.win.hub.cards["stores"].detail, "Arcadia, Heroic, Battle.net")
        self.assertEqual(updates.available(self.paths), [])

    def test_back_on_the_home_screen_picks_the_section_you_left(self):
        self.win.switch_section("stream")
        self.pump()
        self.win.stack.currentWidget().back()
        self.pump()
        self.assertIs(self.win.stack.currentWidget(), self.win.hub)
        self.assertTrue(self.win.hub.cards["stream"].hasFocus() or
                        self.win.focusWidget() is self.win.hub.cards["stream"])

    def test_a_missing_steam_runtime_is_waited_for_then_the_install_carries_on(self):
        from PyQt6.QtGui import QDesktopServices
        installer = self.add_installer("EAappInstaller.exe", 10)
        opened, started, ready = [], [], []
        orig_open, orig_ready, orig_start = QDesktopServices.openUrl, core.container_installed, self.win.start_install
        QDesktopServices.openUrl = staticmethod(lambda url: opened.append(url.toString()) or True)
        core.container_installed = lambda appid, roots=None: (self.tmp / "entry") if ready else None
        self.win.start_install = lambda inst, **kw: started.append((inst, kw))
        try:
            self.win.current_installer, self.win.current_name = installer, "EA app"
            self.answers = [0]  # Install it
            self.win.on_failed("NO_CONTAINER:3810310")
            self.assertEqual(opened, ["steam://install/3810310"])
            self.assertIs(self.win.stack.currentWidget(), self.win.progress)
            self.assertIn("Waiting for Steam", self.win.progress.status.text())
            self.assertTrue(installer.exists())  # (kept for when the runtime is there)
            self.win.runtime_wait.timeout.emit()
            self.assertEqual(started, [])
            ready.append(True)
            self.win.runtime_wait.timeout.emit()
            self.assertEqual([i for i, _kw in started], [installer])
            self.assertEqual(started[0][1]["name"], "EA app")
            self.assertIsNone(self.win.runtime_wait)
        finally:
            QDesktopServices.openUrl, core.container_installed = orig_open, orig_ready
            self.win.start_install = orig_start

    def test_waiting_for_the_steam_runtime_can_be_cancelled(self):
        from PyQt6.QtGui import QDesktopServices
        installer = self.win.paths.downloads / "EAappInstaller.exe"
        installer.parent.mkdir(parents=True, exist_ok=True)
        installer.write_bytes(b"MZ")
        orig_open = QDesktopServices.openUrl
        QDesktopServices.openUrl = staticmethod(lambda url: True)
        try:
            self.win.current_installer, self.win.current_name = installer, "EA app"
            self.answers = [0]
            self.win.on_failed("NO_CONTAINER:3810310")
            self.win.cancel_install()
            self.assertIsNone(self.win.runtime_wait)
            self.assertIs(self.win.stack.currentWidget(), self.win.home)
            self.assertFalse(installer.exists())  # (Deckhand's own download goes)
        finally:
            QDesktopServices.openUrl = orig_open

    def test_home_shows_found_installers(self):
        self.shot("1-home-empty")
        self.add_installer("setup_the_witcher_3_goty_1.32_(10709).exe")
        self.add_installer("Firefox Setup 120.0.exe", 1000)
        self.win.go_home()
        titles = [t.title for t in self.win.home.tiles]
        self.assertEqual(titles[0], "Browse files")
        self.assertEqual(sorted(titles[1:]), ["Firefox", "The Witcher 3 Goty"])
        self.shot("2-home-found")

    def test_install_from_tile_ends_in_steam_with_icon_and_art(self):
        self._protondb_offline()
        lnk = self.tmp / "x.lnk"
        lnk.write_bytes(make_lnk(r"C:\Program Files\Cool Game\bin\CoolGame.exe"))
        pe = self.tmp / "real.exe"
        pe.write_bytes(make_pe(bmp_icon(32), width=32))
        os.environ.update(FAKE_LNK=str(lnk), FAKE_EXE_SRC=str(pe), FAKE_SLEEP="1")
        inst = self.add_installer()
        (self.downloads / "Cool Game Setup-1.bin").write_bytes(b"x" * 1000)
        self.win.go_home()
        self.answers = [0]  # "Install"
        self.win.home.tiles[1].click()
        self.assertEqual(self.asked, ["Install Cool Game?"])
        self.wait_for(lambda: "installer" in self.win.progress.status.text())
        self.shot("3-installing")
        self.wait_for(lambda: self.win.stack.currentWidget() is self.win.done)
        self.shot("4-done")
        self.assertIn("Cool Game Deluxe is in your Steam library", self.win.done.heading.text())

        app = core.Library(self.paths).load()[0]
        self.assertTrue(Path(app.icon).is_file())
        grid = self.steam / "userdata/12345/config/grid"
        for suffix in ("p", "", "_hero", "_logo"):
            self.assertTrue((grid / f"{app.steam_appid}{suffix}.png").is_file(), suffix)
        sc = core.vdf_loads((self.steam / "userdata/12345/config/shortcuts.vdf").read_bytes())["shortcuts"]["0"]
        self.assertEqual(sc["icon"], app.icon)

        # Delete the installer (and its .bin part) from the done page.
        self.assertIn("Delete installer", self.win.done.delete_btn.text())
        self.answers = [0]
        self.win.done.delete_btn.click()
        self.assertFalse(inst.exists())
        self.assertFalse((self.downloads / "Cool Game Setup-1.bin").exists())
        self.assertFalse(self.win.done.delete_btn.isVisible())

        # Uninstalling cleans up the generated art and icon too.
        core.uninstall(app, self.paths, roots=[self.steam])
        self.assertFalse(any(grid.iterdir()))
        self.assertFalse(Path(app.icon).exists())

    def test_user_artwork_is_never_overwritten(self):
        from deckhand import artwork
        grid = self.steam / "userdata/12345/config/grid"
        grid.mkdir(parents=True)
        (grid / "123p.jpg").write_bytes(b"mine")
        written = artwork.write_steam_artwork(123, "X", None, [grid])
        self.assertNotIn(str(grid / "123p.png"), written)
        self.assertEqual(len(written), 3)

    def test_deckhand_arcadia_and_solstice_have_their_own_steam_art(self):
        from deckhand import artwork
        art = {app: {kind: artwork.render_app(app, kind) for kind in artwork.STEAM_ART}
               for app in ("deckhand", "arcadia", "solstice")}
        for app in ("deckhand", "arcadia", "solstice"):
            for kind, (w, h) in artwork.STEAM_ART.items():
                img = art[app][kind]
                self.assertEqual((img.width(), img.height()), (w, h), (app, kind))
                alpha = img.pixelColor(0, 0).alpha()
                self.assertEqual(alpha, 0 if kind == "_logo" else 255, (app, kind))  # (logo is transparent)
            lit = [art[app]["_logo"].pixelColor(x, y).alpha()
                   for x in range(0, 1280, 12) for y in range(0, 400, 6)]
            self.assertTrue(any(a > 0 for a in lit), app)  # (the wordmark is drawn on it)
        # Deckhand's art is graphite, Arcadia's pastel, Solstice's night blue, and none is the generic capsule.
        deck = art["deckhand"]["p"].pixelColor(8, 8)
        arc = art["arcadia"]["p"].pixelColor(8, 8)
        sol = art["solstice"]["p"].pixelColor(8, 8)
        self.assertLess(deck.lightness(), 80)
        self.assertGreater(arc.lightness(), 170)
        self.assertLess(sol.lightness(), 80)
        generic = artwork.render("p", "Deckhand", artwork.logo_image(512)).pixelColor(8, 8)
        self.assertNotEqual(deck, generic)
        self.assertNotEqual(arc, generic)
        self.assertNotEqual(sol, generic)
        self.assertNotEqual(sol, deck)

    def test_own_art_is_written_for_deckhand_arcadia_and_solstice(self):
        from deckhand import artwork
        grid = self.steam / "userdata/12345/config/grid"
        grid.mkdir(parents=True, exist_ok=True)
        written = artwork.write_steam_artwork(321, "Deckhand", artwork.logo_image(512), [grid],
                                              app_art="deckhand")
        self.assertEqual(sorted(Path(f).name for f in written),
                         sorted(f"321{kind}.png" for kind in artwork.STEAM_ART))
        # Arcadia's shortcut (written when Deckhand sets it up) gets the Arcadia set.
        app = core.App(id="addon-arcadia", name="Arcadia", exe="", prefix="", runtime_name="", runtime_kind="",
                       runtime_path="", kind="addon", steam_appid=654)
        self.win._write_art(app, None)
        for kind in artwork.STEAM_ART:
            self.assertTrue((grid / f"654{kind}.png").is_file(), kind)
        # Solstice's gets its own set too.
        sol_app = core.App(id="addon-solstice", name="Solstice", exe="", prefix="", runtime_name="",
                           runtime_kind="", runtime_path="", kind="addon", steam_appid=656)
        self.win._write_art(sol_app, None)
        for kind in artwork.STEAM_ART:
            self.assertTrue((grid / f"656{kind}.png").is_file(), kind)
        deck = artwork.load_icon(str(grid / "321p.png"))
        arc = artwork.load_icon(str(grid / "654p.png"))
        sol = artwork.load_icon(str(grid / "656p.png"))
        self.assertLess(deck.pixelColor(8, 8).lightness(), 80)
        self.assertGreater(arc.pixelColor(8, 8).lightness(), 170)
        self.assertLess(sol.pixelColor(8, 8).lightness(), 80)
        # Art the user added themselves still wins.
        user = grid / "655_hero.jpg"
        user.write_bytes(b"mine")
        written = artwork.write_steam_artwork(655, "Arcadia", None, [grid], app_art="arcadia")
        self.assertNotIn(str(grid / "655_hero.png"), written)
        self.assertEqual(user.read_bytes(), b"mine")
        self.assertEqual(len(written), 3)
        # Every other program keeps the generated art.
        written = artwork.write_steam_artwork(790, "Cool Game", None, [grid])
        self.assertEqual(len(written), 4)
        other = artwork.load_icon(str(grid / "790p.png")).pixelColor(8, 8)
        self.assertNotEqual(other, deck.pixelColor(8, 8))
        self.assertNotEqual(other, arc.pixelColor(8, 8))
        self.assertNotEqual(other, sol.pixelColor(8, 8))

    def test_deckhand_writes_its_own_art_when_it_adds_itself_to_steam(self):
        from deckhand import artwork
        self._auto_add_fakes()
        self.win.auto_add_self_to_steam()
        self.wait_for(lambda: self.paths.state().get("self_auto_added"))
        self._let_it_finish()
        grid = self.steam / "userdata/12345/config/grid"
        for kind in artwork.STEAM_ART:
            self.assertTrue((grid / f"123456{kind}.png").is_file(), kind)
        self.assertLess(artwork.load_icon(str(grid / "123456p.png")).pixelColor(8, 8).lightness(), 80)

    def test_solstice_art_is_written_when_it_is_installed(self):
        from deckhand import addons, artwork
        apps = self.home / "Applications"
        apps.mkdir(parents=True, exist_ok=True)
        (apps / addons.SOLSTICE_APPIMAGE).write_bytes(b"\x7fELF" + b"\0" * 20)
        app = addons.set_up_solstice(self.paths, roots=[self.steam])
        self.win._write_art(app, None)
        grid = self.steam / "userdata/12345/config/grid"
        for kind in artwork.STEAM_ART:
            got = artwork.load_icon(str(grid / f"{app.steam_appid}{kind}.png"))
            want = artwork.render_app("solstice", kind)
            self.assertEqual(got.pixelColor(8, 8).rgba(), want.pixelColor(8, 8).rgba(), kind)
        # Refresh app art writes Solstice's images again if they went missing.
        for kind in artwork.STEAM_ART:
            (grid / f"{app.steam_appid}{kind}.png").unlink()
        self.win.refresh_app_art_now()
        for kind in artwork.STEAM_ART:
            self.assertTrue((grid / f"{app.steam_appid}{kind}.png").is_file(), kind)

    def test_refresh_app_art_adds_deckhand_back_and_applies_it_once_a_version(self):
        from unittest import mock
        from deckhand import app as app_mod
        from deckhand import artwork
        calls = self._auto_add_fakes()
        self.paths.remember(self_auto_added=True)  # (it was added before, and removed since)
        self.win.refresh_app_art()
        self.wait_for(lambda: self.paths.state().get("app_art_version") == app_mod.__version__)
        self._let_it_finish()
        self.assertEqual(len(calls), 1)  # Deckhand is put back in Steam
        self.assertEqual(calls[0][0], "Deckhand")
        grid = self.steam / "userdata/12345/config/grid"
        for kind in artwork.STEAM_ART:
            self.assertTrue((grid / f"123456{kind}.png").is_file(), kind)
        self.assertLess(artwork.load_icon(str(grid / "123456p.png")).pixelColor(8, 8).lightness(), 80)
        self.assertEqual(self.win.toast.text(), "")  # (silent)
        # Once per version: later starts in the same version leave it alone.
        self.win.refresh_app_art()
        self._let_it_finish()
        self.assertEqual(len(calls), 1)
        # A new Deckhand version puts it back again and applies the art again.
        with mock.patch.object(app_mod, "__version__", "9.9.9"):
            self.win.refresh_app_art()
            self.wait_for(lambda: len(calls) == 2)
            self._let_it_finish()
        self.assertEqual(self.paths.state().get("app_art_version"), "9.9.9")

    def test_refresh_app_art_writes_the_images_when_steam_takes_a_handoff(self):
        from deckhand import app as app_mod
        from deckhand import artwork
        calls = self._auto_add_fakes(result=(123456, "requested"))
        self.win.refresh_app_art()
        self.wait_for(lambda: self.paths.state().get("app_art_version") == app_mod.__version__)
        self._let_it_finish()
        self.assertEqual(len(calls), 1)
        self.assertTrue(self.paths.state().get("self_steam_requested_at"))
        grid = self.steam / "userdata/12345/config/grid"
        for kind in artwork.STEAM_ART:
            self.assertTrue((grid / f"123456{kind}.png").is_file(), kind)

    def test_refresh_app_art_replaces_only_deckhands_images_and_refreshes_arcadia(self):
        from unittest import mock
        from deckhand import app as app_mod
        from deckhand import artwork
        fake_exe = self.tmp / "deckhand-bin"
        fake_exe.write_text("")
        patcher = mock.patch.object(app_mod.start, "self_exe", lambda: fake_exe)
        patcher.start()
        self.addCleanup(patcher.stop)
        # A second Steam user: every user's grid folder gets the art.
        self.steam_user2 = self.steam / "userdata/67890/config"
        self.steam_user2.mkdir(parents=True)
        grid = self.steam / "userdata/12345/config/grid"
        grid2 = self.steam_user2 / "grid"
        grid.mkdir(parents=True, exist_ok=True)
        # Deckhand's shortcut, and an Arcadia shortcut the user made themselves (running the AppImage).
        apps_dir = self.home / "Applications"
        apps_dir.mkdir(parents=True, exist_ok=True)
        appimage = apps_dir / "Arcadia_x64_SteamDeck.AppImage"
        appimage.write_bytes(b"MZ")
        vdf = self.steam / "userdata/12345/config/shortcuts.vdf"
        vdf.write_bytes(core.vdf_dumps({"shortcuts": {
            "0": {"appid": -111, "AppName": "Deckhand", "Exe": f'"{fake_exe}"'},
            "1": {"appid": -222, "AppName": "Arcadia", "Exe": f'"{appimage}"'},
        }}))
        deck_id = core.find_shortcut(str(fake_exe))
        arc_id = core.find_shortcut(str(appimage))
        self.assertTrue(deck_id and arc_id and deck_id != arc_id)
        # The generic art older Deckhand drew for both, plus a user's image and a SteamGridDB one.
        artwork.write_steam_artwork(deck_id, "Deckhand", artwork.logo_image(512), [grid, grid2])
        artwork.write_steam_artwork(arc_id, "Arcadia", artwork.logo("arcadia"), [grid, grid2])
        user_art = grid / f"{deck_id}p.png"
        user_art.write_bytes(b"my own art")
        (grid / f"{deck_id}_logo.png").unlink()
        sgdb_art = grid / f"{deck_id}_logo.jpg"
        sgdb_art.write_bytes(b"from steamgriddb")
        self.win.refresh_app_art()
        # Deckhand's own old art is replaced in every user's grid folder...
        for kind in ("", "_hero"):
            for g in (grid, grid2):
                got = artwork.load_icon(str(g / f"{deck_id}{kind}.png"))
                want = artwork.render_app("deckhand", kind)
                self.assertEqual(got.pixelColor(8, 8).rgba(), want.pixelColor(8, 8).rgba(), (g, kind))
        # ...while the user's own image and the SteamGridDB one are left alone.
        self.assertEqual(user_art.read_bytes(), b"my own art")
        self.assertEqual(sgdb_art.read_bytes(), b"from steamgriddb")
        self.assertFalse((grid / f"{deck_id}_logo.png").exists())
        # Arcadia's old art is replaced too, for the shortcut the user made themselves.
        for kind in artwork.STEAM_ART:
            for g in (grid, grid2):
                got = artwork.load_icon(str(g / f"{arc_id}{kind}.png"))
                want = artwork.render_app("arcadia", kind)
                self.assertEqual(got.pixelColor(8, 8).rgba(), want.pixelColor(8, 8).rgba(), (g, kind))
        files = self.paths.state().get("app_art_files")
        self.assertIn(str(grid / f"{deck_id}.png"), files)
        self.assertNotIn(str(user_art), files)
        self.assertNotIn(str(sgdb_art), files)
        self.assertEqual(files[str(grid / f"{arc_id}p.png")], artwork.file_digest(grid / f"{arc_id}p.png"))
        # Setting up or updating Arcadia through Deckhand writes its art again.
        app = core.App(id="addon-arcadia", name="Arcadia", exe=str(appimage), prefix="", runtime_name="",
                       runtime_kind="", runtime_path="", kind="addon", steam_appid=arc_id)
        (grid / f"{arc_id}p.png").unlink()
        self.win._write_art(app, None)
        got = artwork.load_icon(str(grid / f"{arc_id}p.png"))
        want = artwork.render_app("arcadia", "p")
        self.assertEqual(got.pixelColor(8, 8).rgba(), want.pixelColor(8, 8).rgba())
        # If the user replaces even a Deckhand-written image, a later version leaves it alone.
        changed = grid / f"{deck_id}.png"
        changed.write_bytes(b"replaced by user")
        with mock.patch.object(app_mod, "__version__", "9.9.9"):
            self.win.refresh_app_art()
        self.assertEqual(changed.read_bytes(), b"replaced by user")

    def test_refresh_app_art_from_the_menu_restores_missing_and_deckhands_images(self):
        from unittest import mock
        from PyQt6.QtGui import QImage
        from deckhand import app as app_mod
        from deckhand import artwork
        fake_exe = self.tmp / "deckhand-bin"
        fake_exe.write_text("")
        patcher = mock.patch.object(app_mod.start, "self_exe", lambda: fake_exe)
        patcher.start()
        self.addCleanup(patcher.stop)
        # With no shortcut of Deckhand's or Arcadia's, there is no Refresh app art.
        offered = self._sheet_buttons(-1)
        self.win.open_menu()
        self.assertNotIn("Refresh app art", offered[0])
        # A second Steam user, both shortcuts, and the generic art older Deckhand versions drew.
        self.steam_user2 = self.steam / "userdata/67890/config"
        self.steam_user2.mkdir(parents=True)
        grid = self.steam / "userdata/12345/config/grid"
        grid2 = self.steam_user2 / "grid"
        grid.mkdir(parents=True, exist_ok=True)
        apps_dir = self.home / "Applications"
        apps_dir.mkdir(parents=True, exist_ok=True)
        appimage = apps_dir / "Arcadia_x64_SteamDeck.AppImage"
        appimage.write_bytes(b"MZ")
        vdf = self.steam / "userdata/12345/config/shortcuts.vdf"
        vdf.write_bytes(core.vdf_dumps({"shortcuts": {
            "0": {"appid": -111, "AppName": "Deckhand", "Exe": f'"{fake_exe}"'},
            "1": {"appid": -222, "AppName": "Arcadia", "Exe": f'"{appimage}"'},
        }}))
        deck_id = core.find_shortcut(str(fake_exe))
        arc_id = core.find_shortcut(str(appimage))
        artwork.write_steam_artwork(deck_id, "Deckhand", artwork.logo_image(512), [grid, grid2])
        artwork.write_steam_artwork(arc_id, "Arcadia", artwork.logo("arcadia"), [grid, grid2])
        # Include a legacy logo stored with different PNG metadata. It is still Deckhand's drawing.
        old_logo = grid2 / f"{arc_id}_logo.png"
        original = old_logo.read_bytes()
        image = QImage(str(old_logo))
        image.setText("Description", "Legacy Arcadia logo")
        self.assertTrue(image.save(str(old_logo), "PNG"))
        self.assertNotEqual(old_logo.read_bytes(), original)
        (grid / f"{deck_id}_hero.png").unlink()  # (missing)
        mine = grid / f"{deck_id}p.png"
        mine.write_bytes(b"my own art")  # (replaced by the user)
        offered = self._sheet_buttons(-1)
        self.win.open_menu()
        self.assertIn("Refresh app art", offered[0])
        self._sheet_buttons(offered[0].index("Refresh app art"))
        self.win.open_menu()
        # Deckhand's old art is replaced (and its missing hero drawn) in every user's grid...
        for g in (grid, grid2):
            for kind in artwork.STEAM_ART:
                if g == grid and kind == "p":
                    continue  # (the user's own image)
                got = artwork.load_icon(str(g / f"{deck_id}{kind}.png"))
                want = artwork.render_app("deckhand", kind)
                self.assertEqual(got.pixelColor(8, 8).rgba(), want.pixelColor(8, 8).rgba(), (g, kind))
        # ...while the user's own image stays, and so does Arcadia's art being refreshed too.
        self.assertEqual(mine.read_bytes(), b"my own art")
        for g in (grid, grid2):
            for kind in artwork.STEAM_ART:
                got = artwork.load_icon(str(g / f"{arc_id}{kind}.png"))
                want = artwork.render_app("arcadia", kind)
                self.assertEqual(got.pixelColor(8, 8).rgba(), want.pixelColor(8, 8).rgba(), (g, kind))
        expected = {str(g / f"{appid}{kind}.png") for g in (grid, grid2)
                    for appid in (deck_id, arc_id) for kind in artwork.STEAM_ART} - {str(mine)}
        self.assertEqual(set(self.paths.state().get("app_art_files", {})), expected)
        self.assertEqual(self.win.toast.text(), "Refreshed 15 images")
        self.assertEqual(len(core.steam_shortcuts([self.steam])), 2)  # (no duplicate shortcuts)

    def test_refresh_app_art_says_when_the_art_is_already_up_to_date(self):
        from unittest import mock
        from deckhand import app as app_mod
        from deckhand import artwork
        fake_exe = self.tmp / "deckhand-bin"
        fake_exe.write_text("")
        patcher = mock.patch.object(app_mod.start, "self_exe", lambda: fake_exe)
        patcher.start()
        self.addCleanup(patcher.stop)
        grid = self.steam / "userdata/12345/config/grid"
        grid.mkdir(parents=True, exist_ok=True)
        vdf = self.steam / "userdata/12345/config/shortcuts.vdf"
        vdf.write_bytes(core.vdf_dumps({"shortcuts": {
            "0": {"appid": -111, "AppName": "Deckhand", "Exe": f'"{fake_exe}"'},
        }}))
        deck_id = core.find_shortcut(str(fake_exe))
        self.win._write_app_art(deck_id, "deckhand")
        before = {kind: (grid / f"{deck_id}{kind}.png").read_bytes() for kind in artwork.STEAM_ART}
        offered = self._sheet_buttons(-1)
        self.win.open_menu()
        self.assertIn("Refresh app art", offered[0])
        self._sheet_buttons(offered[0].index("Refresh app art"))
        self.win.open_menu()
        self.assertEqual(self.win.toast.text(), "The art is already up to date")
        self.assertEqual({kind: (grid / f"{deck_id}{kind}.png").read_bytes() for kind in artwork.STEAM_ART},
                         before)

    def test_the_same_drawing_is_known_despite_how_qt_draws_text(self):
        from PyQt6.QtGui import QColor
        from deckhand import artwork
        drawn = artwork.render_app("deckhand", "p")
        self.assertTrue(artwork.same_picture(drawn, drawn.copy()))

        def changed(level, pixels):
            img = drawn.copy()
            for i in range(pixels):
                x, y = i % img.width(), i // img.width()
                c = img.pixelColor(x, y)
                img.setPixelColor(x, y, QColor(c.red() + level, c.green(), c.blue()))
            return img

        self.assertTrue(artwork.same_picture(drawn, changed(40, 2000)))  # (letters' edges, a little different)
        self.assertFalse(artwork.same_picture(drawn, changed(150, 1)))  # (something else drawn on it)
        self.assertFalse(artwork.same_picture(drawn, changed(5, 60_000)))  # (a tint over a good part of it)
        self.assertFalse(artwork.same_picture(drawn, artwork.render_app("deckhand", "")))  # (another size)
        self.assertFalse(artwork.same_picture(artwork.render_app("deckhand", "_logo"),
                                              artwork.render_app("solstice", "_logo")))

    def test_add_deckhand_to_steam_when_already_in_steam_refreshes_its_art(self):
        from unittest import mock
        from deckhand import app as app_mod
        from deckhand import artwork
        fake_exe = self.tmp / "deckhand-bin"
        fake_exe.write_text("")
        patcher = mock.patch.object(app_mod.updater, "app_file", lambda: fake_exe)
        patcher.start()
        self.addCleanup(patcher.stop)
        grid = self.steam / "userdata/12345/config/grid"
        grid.mkdir(parents=True, exist_ok=True)
        vdf = self.steam / "userdata/12345/config/shortcuts.vdf"
        vdf.write_bytes(core.vdf_dumps({"shortcuts": {
            "0": {"appid": -111, "AppName": "Deckhand", "Exe": f'"{fake_exe}"'},
        }}))
        deck_id = core.find_shortcut(str(fake_exe))
        artwork.write_steam_artwork(deck_id, "Deckhand", artwork.logo_image(512), [grid])
        (grid / f"{deck_id}_hero.png").unlink()
        self.win.add_self_to_steam()
        self.assertEqual(self.asked, [])  # (no "already in your Steam library" sheet)
        for kind in artwork.STEAM_ART:
            got = artwork.load_icon(str(grid / f"{deck_id}{kind}.png"))
            want = artwork.render_app("deckhand", kind)
            self.assertEqual(got.pixelColor(8, 8).rgba(), want.pixelColor(8, 8).rgba(), kind)
        self.assertEqual(self.win.toast.text(), "Refreshed 4 images")
        self.assertEqual(len(core.steam_shortcuts([self.steam])), 1)  # (no duplicate shortcut)
        # Once its art is in place, it says so instead of putting a second shortcut in Steam.
        self.win.add_self_to_steam()
        self.assertEqual(self.win.toast.text(), "The art is already up to date")
        self.assertEqual(self.asked, [])
        self.assertEqual(len(core.steam_shortcuts([self.steam])), 1)

    def test_keyboard_and_controller_style_navigation(self):
        for n in ("a.exe", "b.exe", "c.exe"):
            self.add_installer(n, 10)
        self.win.go_home()
        tiles = self.win.home.tiles
        self.wait_for(lambda: QApplication.focusWidget() is tiles[1])
        self.key(Qt.Key.Key_Right)
        self.assertIs(QApplication.focusWidget(), tiles[2])
        self.key(Qt.Key.Key_Left)
        self.key(Qt.Key.Key_Left)
        self.assertIs(QApplication.focusWidget(), tiles[0])
        self.key(Qt.Key.Key_Left)  # nothing further left: stays on the page
        self.assertIs(QApplication.focusWidget(), tiles[0])
        self.key(Qt.Key.Key_Right)
        self.assertIsInstance(QApplication.focusWidget(), __import__("deckhand.widgets", fromlist=["Tile"]).Tile)
        while QApplication.focusWidget() is not tiles[0]:
            self.key(Qt.Key.Key_Left)
        self.key(Qt.Key.Key_Return)  # A on "Browse files"
        self.wait_for(lambda: self.win.stack.currentWidget() is self.win.browser)
        self.assertEqual(self.win.browser.cwd, self.downloads)
        self.key(Qt.Key.Key_Escape)  # B at a top-level place goes back home
        self.assertIs(self.win.stack.currentWidget(), self.win.home)

    def test_an_install_starts_while_deckhand_checks_things_in_the_background(self):
        # (On a slow machine the background checks are still running when you pick an installer: no "Finish what's
        # running first" for those. A job that would clash, like an uninstall, still makes it wait.)
        self._protondb_offline()
        installer = self.add_installer("a.exe", 10)

        class Job:
            def __init__(self, kind):
                self.kind = kind

            def wait(self, _ms=0):
                return True
        for kind in ("flatpaks", "addon-updates", "launchers"):
            self.win.workers.add(Job(kind))
        self.answers = [1]  # Cancel
        self.assertFalse(self.win.confirm_install(installer))
        self.assertEqual(self.asked[-1:], ["Install A?"])
        clash = Job("uninstall")
        self.win.workers.add(clash)
        self.asked.clear()
        self.assertFalse(self.win.confirm_install(installer))
        self.assertEqual(self.asked, [])
        self.win.workers.clear()

    def test_gamepad_actions(self):
        self._protondb_offline()
        for age, n in ((60, "a.exe"), (0, "b.exe")):  # (b is the newer: first, then a)
            p = self.add_installer(n, 10)
            os.utime(p, (time.time() - age, time.time() - age))
        self.win.go_home()
        tiles = self.win.home.tiles
        self.wait_for(lambda: QApplication.focusWidget() is tiles[1])
        nav = self.win.nav
        nav.on_pad("right", True)
        nav.on_pad("right", False)
        self.pump()
        self.assertIs(QApplication.focusWidget(), tiles[2])
        self.answers = [1]  # A opens the confirm sheet; answer Cancel
        nav.on_pad("a", True)
        self.wait_for(lambda: "Install A?" in self.asked)
        nav.on_pad("a", False)
        nav.on_pad("x", True)  # X = Browse
        self.pump()
        self.assertIs(self.win.stack.currentWidget(), self.win.browser)
        nav.on_pad("x", False)
        nav.on_pad("b", True)
        self.pump()
        self.assertIs(self.win.stack.currentWidget(), self.win.home)

    def test_browser_folders_and_back(self):
        self._protondb_offline()
        sub = self.downloads / "Some Game"
        sub.mkdir()
        (sub / "setup.exe").write_bytes(b"MZ")
        (sub / "notes.txt").write_text("x")
        self.win.browse_installers()
        rows = [self.win.browser.list.item(i).text() for i in range(self.win.browser.list.count())]
        self.assertEqual(rows, ["Some Game"])
        self.win.browser._activate(self.win.browser.list.item(0))
        rows = [self.win.browser.list.item(i).text().split()[0] for i in range(self.win.browser.list.count())]
        self.assertEqual(rows, ["Up", "setup.exe"])
        self.assertEqual(self.win.browser.list.currentRow(), 1)
        self.shot("5-browse")
        self.answers = [1]  # Cancel on the confirm sheet
        self.win.browser._activate(self.win.browser.list.item(1))
        self.assertEqual(self.asked, ["Install Some Game?"])
        self.win.browser.back()
        self.assertEqual(self.win.browser.cwd, self.downloads)

    def test_browse_files_opens_in_the_last_folder_used(self):
        self._protondb_offline()
        sub = self.downloads / "Some Game"
        sub.mkdir()
        (sub / "setup.exe").write_bytes(b"MZ")
        self.win.browse_installers()
        page = self.win.browser
        self.assertEqual(page.cwd, self.downloads)
        self.assertEqual([page.places.itemAt(i).widget().text() for i in range(page.places.count())
                          if page.places.itemAt(i).widget()], ["Downloads", "Home"])
        # Picking a setup remembers the folder it was picked from: Browse files opens there again.
        page.show_dir(sub)
        self.answers = [1]  # Cancel on the confirm sheet
        page._activate(page.list.item(1))  # setup.exe (after "Up one folder")
        self.assertEqual(self.asked[-1], "Install Some Game?")
        self.win.go_home()
        self.win.browse_installers()
        self.assertEqual(page.cwd, sub)
        # Backing out at a top-level place remembers it too.
        page.show_dir(self.home)
        page.back()
        self.assertIs(self.win.stack.currentWidget(), self.win.home)
        self.win.browse_installers()
        self.assertEqual(page.cwd, self.home)

    def test_browse_files_falls_back_to_downloads_when_the_last_folder_is_gone(self):
        gone = self.tmp / "sd/Setups"
        gone.mkdir(parents=True)
        self.paths.remember(browse_dir=str(gone))
        gone.rmdir()  # e.g. the SD card was taken out, or the folder deleted
        self.win.browse_installers()
        self.assertEqual(self.win.browser.cwd, self.downloads)
        # One that is still there (even outside the top-level places) is opened again.
        custom = self.home / "My Setups"
        custom.mkdir()
        self.paths.remember(browse_dir=str(custom))
        self.win.browse_installers()
        self.assertEqual(self.win.browser.cwd, custom)

    def test_choose_the_program_still_starts_in_its_c_drive(self):
        custom = self.home / "My Setups"
        custom.mkdir()
        self.paths.remember(browse_dir=str(custom))
        os.environ["FAKE_NOTHING"] = "1"
        self.win.start_install(self.add_installer("Tool.exe", 10))
        self.wait_for(lambda: self.win.stack.currentWidget() is self.win.pick)
        self.win.browse_program_for_pending()
        self.assertIs(self.win.stack.currentWidget(), self.win.browser)
        self.assertEqual(self.win.browser.cwd, self.win.pending.pfx / "drive_c")

    def test_browse_files_can_be_searched(self):
        self._protondb_offline()
        sub = self.downloads / "Cool Game"
        sub.mkdir()
        (sub / "setup.exe").write_bytes(b"MZ")
        (self.downloads / "Other Setup.exe").write_bytes(b"MZ" * 200)
        (self.downloads / "Empty").mkdir()
        self.win.browse_installers()
        page = self.win.browser
        opened = []
        self.win.edit_text_with_keyboard = lambda field: opened.append(field)  # (no keyboard here)

        def rows():
            return [page.list.item(i) for i in range(page.list.count())]

        def names():
            return [it.text().split("     ")[0] for it in rows()]

        self.assertFalse(page.search.isVisible())  # (closed: every folder and file is listed)
        self.assertEqual(names(), ["Cool Game", "Empty", "Other Setup.exe"])
        self.assertIn("X", [h[0] for h in page.hints()])
        page.x()  # X opens the field (with Steam's keyboard, as any text box)
        self.pump()
        self.assertEqual(opened, [page.search])
        self.assertTrue(page.search.isVisible())
        self.assertIs(QApplication.focusWidget(), page.search)
        self.assertIn("Close", [h[1] for h in page.hints()])
        self.assertNotIn("X", [h[0] for h in page.hints()])
        self.assertLess(page.layout().indexOf(page.search), page.layout().indexOf(page.list))  # (above the list)

        # It filters the folders and files by name, ignoring case (the size beside a file isn't its name).
        page.search.setText("COOL")
        self.pump()
        self.assertEqual([it.text().split("     ")[0] for it in rows() if not it.isHidden()], ["Cool Game"])
        self.assertEqual(sum(it.isHidden() for it in rows()), 2)
        self.assertFalse(page.list.isHidden())
        page.search.setText("400 b")
        self.pump()
        self.assertTrue(page.list.isHidden())
        self.assertTrue(page.none.isVisible())
        self.assertIn("Nothing matches “400 b”", page.none_text.text())
        self.assertIn("3 entries hidden", page.none_text.text())

        # A on a match opens it as it does today; in a folder below, "Up one folder" stays first when searching.
        page.search.setText("cool")
        self.pump()
        page._activate(next(it for it in rows() if not it.isHidden()))
        self.assertEqual(page.cwd, sub)
        page.search.setText("setup")
        self.pump()
        self.assertEqual([it.text().split("     ")[0] for it in rows() if not it.isHidden()],
                         ["Up one folder", "setup.exe"])
        self.assertEqual(page.list.item(0).text(), "Up one folder")
        self.assertFalse(page.list.item(0).isHidden())
        self.assertEqual(sum(it.isHidden() for it in rows()), 0)

        # The field stays open while the D-pad moves to the list, and A on the match picks it as today.
        page.search.setFocus()
        self.pump()
        self.win.nav.move("down")
        self.assertIs(QApplication.focusWidget(), page.list)
        self.assertTrue(page.search.isVisible())
        self.answers = [1]  # Cancel on the confirm sheet
        self.win.nav_activate()
        self.assertEqual(self.asked, ["Install Cool Game?"])

        # An empty folder still says "Nothing to pick in this folder", even while searching.
        page.show_dir(self.downloads / "Empty")
        self.pump()
        self.assertEqual([it.text() for it in rows()], ["Up one folder", "Nothing to pick in this folder"])
        self.assertFalse(page.list.isHidden())
        self.assertTrue(page.none.isHidden())
        page.search.setText("xyz")
        self.pump()
        self.assertFalse(page.list.isHidden())
        self.assertIn("Nothing to pick in this folder", [it.text() for it in rows()])
        self.assertTrue(page.none.isHidden())

        # B closes the field and clears it: every entry is listed again, and the page stays.
        page.search.setFocus()
        self.pump()
        page.back()
        self.pump()
        self.assertFalse(page.search.isVisible())
        self.assertEqual(page.search.text(), "")
        self.assertFalse(page.list.isHidden())
        self.assertTrue(page.none.isHidden())
        self.assertIs(self.win.stack.currentWidget(), page)
        self.assertIs(QApplication.focusWidget(), page.list)

        # Reopening remembers the folder the setup was picked from, but not the active search.
        page.show_dir(sub)
        page.x()
        page.search.setText("xyz")
        self.pump()
        self.assertTrue(page.list.isHidden())
        self.win.browse_installers()
        self.assertFalse(page.search.isVisible())
        self.assertEqual(page.search.text(), "")
        self.assertEqual(page.cwd, sub)
        self.assertFalse(page.list.isHidden())
        self.assertEqual([it.isHidden() for it in rows()], [False, False])
        self.assertEqual(names(), ["Up one folder", "setup.exe"])
        page.back()
        self.assertEqual(page.cwd, self.downloads)
        self.assertEqual(names(), ["Cool Game", "Empty", "Other Setup.exe"])
        page.back()  # (with the field closed, B at a top-level place goes back)
        self.assertIs(self.win.stack.currentWidget(), self.win.home)

    def test_browse_files_can_be_sorted(self):
        from deckhand import app as app_mod
        sub = self.downloads / "Some Game"
        sub.mkdir()
        for name in ("Zebra", "Alpha"):
            (sub / name).mkdir()
        (sub / "notes.txt").write_text("not a setup")
        now = time.time()
        for name, size, age in (("Big Setup.exe", 5000, 1000), ("New Setup.exe", 100, 10),
                                ("Old Setup.exe", 1000, 100)):
            p = sub / name
            p.write_bytes(b"MZ" * (size // 2))
            os.utime(p, (now - age, now - age))
        self.win.browse_installers()
        page = self.win.browser
        page.show_dir(sub)
        self.pump()

        def names():
            return [page.list.item(i).text().split("     ")[0] for i in range(page.list.count())]

        self.assertEqual(names(), ["Up one folder", "Alpha", "Zebra",
                                   "Big Setup.exe", "New Setup.exe", "Old Setup.exe"])
        self.assertEqual(page.order_line.text(), "A to Z")
        self.assertIn("Y", [h[0] for h in page.hints()])
        self.assertIn("Sort", [h[1] for h in page.hints()])
        page.list.setCurrentRow(5)  # Old Setup.exe
        page.y()  # newest first
        self.pump()
        self.assertEqual(names(), ["Up one folder", "Alpha", "Zebra",
                                   "New Setup.exe", "Old Setup.exe", "Big Setup.exe"])
        self.assertEqual(page.order_line.text(), "Newest first")
        self.assertEqual(page.list.currentItem().text().split("     ")[0], "Old Setup.exe")  # (stays picked)
        self.assertEqual(self.paths.state().get("browse_order"), "newest")
        # A search still filters by name, and the matches keep the chosen order.
        page.x()
        self.pump()
        page.search.setText("setup")
        self.pump()
        shown = [page.list.item(i).text().split("     ")[0] for i in range(page.list.count())
                 if not page.list.item(i).isHidden()]
        self.assertEqual(shown, ["Up one folder", "New Setup.exe", "Old Setup.exe", "Big Setup.exe"])
        self.assertIn("Y", [h[0] for h in page.hints()])
        page.back()  # (B closes the search)
        self.pump()
        page.y()  # largest first, by the size shown beside each file
        self.pump()
        self.assertEqual(names(), ["Up one folder", "Alpha", "Zebra",
                                   "Big Setup.exe", "Old Setup.exe", "New Setup.exe"])
        self.assertEqual(page.order_line.text(), "Largest first")
        self.assertEqual(page.list.currentItem().text().split("     ")[0], "Old Setup.exe")
        self.assertEqual(self.paths.state().get("browse_order"), "size")
        page.y()  # A to Z again
        self.pump()
        self.assertEqual(names(), ["Up one folder", "Alpha", "Zebra",
                                   "Big Setup.exe", "New Setup.exe", "Old Setup.exe"])
        self.assertEqual(page.order_line.text(), "A to Z")
        self.assertEqual(self.paths.state().get("browse_order"), "name")
        # The order is remembered for the next visit (a new window).
        page.y()  # newest first
        self.pump()
        win = app_mod.MainWindow(self.paths, use_nav=False, check_updates=False)
        try:
            for timer in win.startup_timers:
                timer.stop()
            win.show()
            win.browse_installers()
            again = win.browser
            again.show_dir(sub)
            self.pump()
            self.assertEqual(again.order_line.text(), "Newest first")
            self.assertEqual([again.list.item(i).text().split("     ")[0] for i in range(again.list.count())],
                             ["Up one folder", "Alpha", "Zebra",
                              "New Setup.exe", "Old Setup.exe", "Big Setup.exe"])
        finally:
            win.pending = None
            win.close()

    def test_choose_the_program_uses_the_browse_order(self):
        (self.downloads / "Dummy Setup.exe").write_bytes(b"MZ")
        self.win.browse_installers()
        page = self.win.browser
        page.y()  # newest first
        page.y()  # largest first
        self.assertEqual(page.order_line.text(), "Largest first")
        self.win.go_home()
        os.environ["FAKE_NOTHING"] = "1"
        self.win.start_install(self.add_installer("Tool.exe", 10))
        self.wait_for(lambda: self.win.stack.currentWidget() is self.win.pick)
        drive_c = self.win.pending.pfx / "drive_c"
        drive_c.mkdir(parents=True, exist_ok=True)
        for name, size in (("Small.exe", 100), ("Big.exe", 5000), ("Medium.exe", 1000)):
            (drive_c / name).write_bytes(b"MZ" * (size // 2))
        self.win.browse_program_for_pending()
        self.assertEqual(page.order_line.text(), "Largest first")
        names = [page.list.item(i).text().split("     ")[0] for i in range(page.list.count())]
        self.assertEqual([n for n in names if n.endswith(".exe")],
                         ["Big.exe", "Medium.exe", "Small.exe"])

    def test_browse_files_show_when_setup_files_were_downloaded(self):
        sub = self.downloads / "Some Game"
        sub.mkdir()
        now = time.time()
        old = sub / "Old Setup.exe"
        old.write_bytes(b"MZ" * 50)
        os.utime(old, (now - 2 * 86400 - 3600, now - 2 * 86400 - 3600))
        new = sub / "New Setup.exe"
        new.write_bytes(b"MZ" * 50)
        self.win.browse_installers()
        page = self.win.browser
        page.show_dir(sub)
        self.pump()

        def rows():
            return {page.list.item(i).text().split("     ")[0]: page.list.item(i) for i in range(page.list.count())}

        size = core.human_size(100)
        self.assertIn(f"Old Setup.exe     {size} · 2 days ago", rows()["Old Setup.exe"].text())
        self.assertIn(f"New Setup.exe     {size} · today", rows()["New Setup.exe"].text())
        self.assertIn("2 days ago", rows()["Old Setup.exe"].toolTip())  # (hints at it on a narrow row)
        self.assertIn("today", rows()["New Setup.exe"].toolTip())
        page.y()  # newest first: the date stays with its file
        self.assertIn("· today", rows()["New Setup.exe"].text())
        self.assertIn("· 2 days ago", rows()["Old Setup.exe"].text())
        page.y()  # largest first: the date stays with its file too
        self.assertIn("· today", rows()["New Setup.exe"].text())
        self.assertIn("· 2 days ago", rows()["Old Setup.exe"].text())
        # Folders keep their rows as they are.
        (sub / "Folder").mkdir()
        page.show_dir(sub)
        self.assertEqual(rows()["Folder"].text(), "Folder")
        self.assertEqual(rows()["Folder"].toolTip(), "")

    def test_nothing_installed_offers_portable(self):
        os.environ["FAKE_NOTHING"] = "1"
        inst = self.add_installer("PortableTool.exe", 10)
        self.win.start_install(inst)
        self.wait_for(lambda: self.win.stack.currentWidget() is self.win.pick)
        self.assertEqual(self.win.pick.heading.text(), "Nothing was installed")
        self.shot("6-pick-nothing")
        self.win.use_portable()
        self.wait_for(lambda: self.win.stack.currentWidget() is self.win.done)

    def test_failure_is_explained(self):
        os.environ["FAKE_BROKEN"] = "1"
        self.win.start_install(self.add_installer())
        self.wait_for(lambda: "Install failed" in self.asked)
        self.assertIs(self.win.stack.currentWidget(), self.win.home)

    def test_deckhands_own_update_from_the_home_screen(self):
        import hashlib
        import json
        from deckhand import app as app_mod
        from deckhand import updater
        from tests.test_update import NEW_APP, Server
        web = self.tmp / "web" / "bin"
        web.mkdir(parents=True)
        (web / updater.ASSET).write_bytes(NEW_APP)
        (web / updater.MANIFEST).write_text(json.dumps(
            {"version": "9.0.0", "sha256": hashlib.sha256(NEW_APP).hexdigest(), "notes": "Shiny new things."}))
        server = Server(self.tmp / "web")
        target = self.tmp / "installed" / "deckhand"
        target.parent.mkdir()
        target.write_bytes(b"old app")
        restarted = []
        orig = (updater.self_path, updater.restart)
        updater.self_path = lambda: target
        updater.restart = lambda t, args=None: restarted.append(t)
        os.environ["DECKHAND_UPDATE_BASE"] = f"{server.url}/bin"
        try:
            win = app_mod.MainWindow(self.paths, check_updates=True)  # checks in the background at start
            win.installer_dirs = [self.downloads]
            win.show()
            for timer in win.startup_timers:  # (only Deckhand's own update here)
                timer.stop()
            self.wait_for(lambda: win.hub.update_btn.isVisible())  # on the hub, where Deckhand opens
            self.assertEqual(win.hub.status.title, "1 update ready")
            self.assertEqual(win.hub.status.detail, f"Deckhand {app_mod.__version__} → 9.0.0")
            self.assertEqual(win.hub.update_btn.text(), "Update now")
            self.shot("8-update-ready", win)
            win.hub.update_btn.click()
            self.assertIs(win.stack.currentWidget(), win.updating)
            self.assertEqual(win.updating.notes.text(), "Shiny new things.")
            self.wait_for(lambda: win.updating.restart_btn.isVisible())
            self.shot("9-update-done", win)
            self.assertEqual(target.read_bytes(), NEW_APP)
            self.assertFalse(win.waiting())
            win.updating.restart_btn.click()
            self.assertEqual(restarted, [target])
            win.close()
        finally:
            updater.self_path, updater.restart = orig
            del os.environ["DECKHAND_UPDATE_BASE"]
            server.close()

    def test_uninstall_from_installed_programs(self):
        os.environ["FAKE_TO_D"] = "1"
        inst = self.add_installer("Cool Game Setup.exe", 10)
        self.win.start_install(inst)
        self.wait_for(lambda: self.win.stack.currentWidget() is self.win.done)
        self.win.go_home()
        self.assertTrue(self.win.home.manage_btn.isVisible())
        self.assertIn("(1)", self.win.home.manage_btn.text())
        self.win.home.manage_btn.click()
        page = self.win.installed
        self.assertIs(self.win.stack.currentWidget(), page)
        self.assertEqual(page.list.count(), 1)
        self.wait_for(lambda: "MB" in page.list.item(0).text())  # size filled in from a background thread
        self.assertIn("In Steam", page.list.item(0).text())
        self.shot("10-installed", self.win)
        app = core.Library(self.paths).load()[0]
        self.answers = [0, 2]  # Uninstall; Keep
        page._activate(page.list.item(0))
        self.assertTrue(Path(app.prefix).exists())
        self.answers = [0, 0]  # Uninstall; Uninstall
        page._activate(page.list.item(0))
        self.assertIn("Uninstall Cool Game?", self.asked)
        self.wait_for(lambda: not Path(app.prefix).exists())  # deleted in the background
        self.wait_for(lambda: self.win.stack.currentWidget() is self.win.home)
        self.assertFalse(Path(app.extra_dirs[0]).exists())
        self.assertEqual(core.Library(self.paths).load(), [])
        self.assertIs(self.win.stack.currentWidget(), self.win.home)
        self.assertFalse(self.win.home.manage_btn.isVisible())

    def _library_apps(self, *names):
        """Library entries without a real install, for a page that only lists them (newest first)."""
        lib = core.Library(self.paths)
        apps = lib.load()
        for i, name in enumerate(names):
            apps.append(core.App(id=f"program-{name.lower().replace(' ', '-')}", name=name,
                                 exe=str(self.tmp / f"{name}.exe"), prefix=str(self.tmp / f"prefix-{i}"),
                                 runtime_name="", runtime_kind="", runtime_path="",
                                 installed_at=time.time() - i * 60))
        lib.save(apps)

    def test_installed_programs_can_be_searched(self):
        from PyQt6.QtWidgets import QApplication
        from deckhand.widgets import PILL_ROLE
        self._library_apps("Cool Game", "Steam App", "Other Program")
        opened = []
        self.win.edit_text_with_keyboard = lambda field: opened.append(field)  # (no keyboard here)
        self.win.show_installed()
        page = self.win.installed
        self.assertEqual(page.list.count(), 3)
        self.assertFalse(page.search.isVisible())  # (closed: every entry is listed)
        self.assertIn("X", [h[0] for h in page.hints()])
        page.x()  # X opens the field (with Steam's keyboard, as any text box)
        self.pump()
        self.assertEqual(opened, [page.search])
        self.assertTrue(page.search.isVisible())
        self.assertIs(QApplication.focusWidget(), page.search)
        self.assertIn("Close", [h[1] for h in page.hints()])
        self.assertNotIn("X", [h[0] for h in page.hints()])
        self.wait_for(lambda: page.thread is None)  # (the sizes are in before the rows are compared)
        pills = {page.list.item(i).text().split("\n")[0]: page.list.item(i).data(PILL_ROLE) for i in range(3)}
        texts = {page.list.item(i).text().split("\n")[0]: page.list.item(i).text() for i in range(3)}
        page.search.setText("o")  # (ignoring case, and only the name: "Steam App" has no "o")
        self.pump()
        shown = [page.list.item(i).text().split("\n")[0] for i in range(3) if not page.list.item(i).isHidden()]
        self.assertEqual(shown, ["Cool Game", "Other Program"])
        self.assertFalse(page.list.isHidden())
        self.assertEqual(page.list.item(0).data(PILL_ROLE), pills["Cool Game"])  # (its pill and size stay)
        self.assertEqual(page.list.item(0).text(), texts["Cool Game"])
        self.assertEqual(page.list.currentItem().text().split("\n")[0], "Cool Game")
        # The D-pad passes over the hidden row: down from the first match lands on the second.
        page.list.setFocus()
        self.pump()
        self.win.nav.move("down")
        self.assertEqual(page.list.currentItem().text().split("\n")[0], "Other Program")
        page._on_size("program-cool-game", 1234)  # a size that arrives while the search is on
        self.assertIn("1 KB", page.list.item(0).text())
        # Nothing matches: say so, and how many entries are hidden.
        page.search.setText("zzz")
        self.pump()
        self.assertTrue(page.list.isHidden())
        self.assertTrue(page.none.isVisible())
        self.assertTrue(page.empty.isHidden())  # (that page is only for nothing installed)
        self.assertIn("Nothing matches “zzz”", page.none_text.text())
        self.assertIn("3 entries hidden", page.none_text.text())
        # B closes the field and clears it: every entry is back, and the page stays.
        page.back()
        self.pump()
        self.assertFalse(page.search.isVisible())
        self.assertEqual(page.search.text(), "")
        self.assertFalse(page.list.isHidden())
        self.assertTrue(page.none.isHidden())
        self.assertIs(self.win.stack.currentWidget(), page)
        self.assertEqual(sum(page.list.item(i).isHidden() for i in range(3)), 0)
        self.assertIs(QApplication.focusWidget(), page.list)
        page.back()  # (with the field closed, B goes back)
        self.assertIs(self.win.stack.currentWidget(), self.win.hub)

    def test_with_nothing_installed_there_is_nothing_to_search(self):
        self.win.show_installed()
        page = self.win.installed
        self.assertEqual(page.list.count(), 0)
        page.x()
        self.pump()
        self.assertFalse(page.search.isVisible())
        self.assertFalse(page.empty.isHidden())  # (the "Nothing installed yet" page)

    def _sized_apps(self, *apps):
        """Library programs with their own folder and size each: (name, minutes ago, bytes)."""
        lib = core.Library(self.paths)
        now = time.time()
        entries = []
        for name, minutes, size in apps:
            pfx = self.paths.prefixes / core.slugify(name)
            folder = pfx / "pfx/drive_c/Program Files" / name
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "game.exe").write_bytes(b"x" * size)
            entries.append(core.App(id=f"program-{core.slugify(name)}", name=name, exe=str(folder / "game.exe"),
                                    prefix=str(pfx), runtime_name="", runtime_kind="", runtime_path="",
                                    installed_at=now - minutes * 60))
        lib.save(entries)

    def test_installed_programs_can_be_sorted(self):
        from deckhand import app as app_mod
        self._sized_apps(("Cool Game", 10, 1000), ("Arcadia", 20, 4000), ("7-Zip", 30, 2000))
        lib = core.Library(self.paths)
        apps = lib.load()
        apps.append(core.App(id="stream-amazon-luna", name="Amazon Luna", exe=str(self.tmp / "luna"), prefix="",
                             runtime_name="", runtime_kind="", runtime_path="", kind="stream",
                             installed_at=time.time() - 40 * 60))
        lib.save(apps)
        opened = []
        self.win.edit_text_with_keyboard = lambda field: opened.append(field)  # (no keyboard here)
        self.win.show_installed()
        page = self.win.installed
        names = lambda: [page.list.item(i).text().split("\n")[0] for i in range(page.list.count())]  # noqa: E731
        self.assertEqual(names(), ["Cool Game", "Arcadia", "7-Zip", "Amazon Luna"])  # (newest first)
        self.assertIn("Newest first", page.subtitle.text())
        self.assertIn("Y", [h[0] for h in page.hints()])
        self.wait_for(lambda: page.thread is None)  # (the sizes are in)
        page.list.setCurrentRow(1)  # Arcadia
        page.y()  # by name: digits first, then A to Z
        self.pump()
        self.assertEqual(names(), ["7-Zip", "Amazon Luna", "Arcadia", "Cool Game"])
        self.assertEqual(page.list.currentItem().text().split("\n")[0], "Arcadia")  # (it stays picked)
        self.assertIn("A to Z", page.subtitle.text())
        # A search still filters by name, and the matches keep the chosen order.
        page.x()
        self.pump()
        page.search.setText("a")
        self.pump()
        shown = [page.list.item(i).text().split("\n")[0] for i in range(page.list.count())
                 if not page.list.item(i).isHidden()]
        self.assertEqual(shown, ["Amazon Luna", "Arcadia", "Cool Game"])
        page.search.setText("")
        page.back()  # (B closes the search)
        self.pump()
        page.y()  # by size: largest first, the one without a size last
        self.pump()
        self.assertEqual(names(), ["Arcadia", "7-Zip", "Cool Game", "Amazon Luna"])
        self.assertEqual(page.list.currentItem().text().split("\n")[0], "Arcadia")
        self.assertIn("Largest first", page.subtitle.text())
        page.y()  # and back to newest first
        self.pump()
        self.assertEqual(names(), ["Cool Game", "Arcadia", "7-Zip", "Amazon Luna"])
        self.assertEqual(page.list.currentItem().text().split("\n")[0], "Arcadia")
        self.assertIn("Newest first", page.subtitle.text())
        self.assertEqual(self.paths.state().get("installed_order"), "newest")
        page.y()  # A to Z again: the next visit uses it (a new window)
        self.pump()
        self.assertEqual(self.paths.state().get("installed_order"), "name")
        win = app_mod.MainWindow(self.paths, use_nav=False, check_updates=False)
        try:
            for timer in win.startup_timers:
                timer.stop()
            win.show()
            win.show_installed()
            again = win.installed
            self.assertIn("A to Z", again.subtitle.text())
            self.wait_for(lambda: again.thread is None)
            self.assertEqual([again.list.item(i).text().split("\n")[0] for i in range(again.list.count())],
                             ["7-Zip", "Amazon Luna", "Arcadia", "Cool Game"])
        finally:
            win.close()
            win.deleteLater()

    def test_a_program_can_be_pinned_to_the_top_of_installed_programs(self):
        from deckhand.widgets import Sheet
        self._sized_apps(("Cool Game", 10, 1000), ("Arcadia", 20, 3000), ("Nova", 30, 8000),
                         ("7-Zip", 40, 6000), ("Zeta", 50, 4000))
        opened = []
        self.win.edit_text_with_keyboard = lambda field: opened.append(field)  # (no keyboard here)
        self.win.show_installed()
        page = self.win.installed
        self.wait_for(lambda: page.thread is None)  # (the sizes are in)

        def names():
            return [page.list.item(i).text().split("\n")[0] for i in range(page.list.count())]

        def row(name):
            return next(page.list.item(i) for i in range(page.list.count())
                        if page._name(page.list.item(i)) == name)

        self.assertEqual(names(), ["Cool Game", "Arcadia", "Nova", "7-Zip", "Zeta"])  # (newest first)
        offered, pick = [], {"label": "Pin to top"}

        def ask(parent, title, text="", buttons=(), **k):
            offered.append((title, tuple(buttons)))
            return list(buttons).index(pick["label"]) if pick["label"] in buttons else -1

        Sheet.ask = staticmethod(ask)
        cool, zeta = f"program-{core.slugify('Cool Game')}", f"program-{core.slugify('Zeta')}"
        # Pinning Zeta moves it to the top, marks its row and remembers its id.
        page._activate(row("Zeta"))
        self.wait_for(lambda: page.thread is None)
        self.assertIn("Pin to top", offered[-1][1])
        self.assertEqual(self.paths.state().get("installed_pins"), [zeta])
        self.assertEqual(names(), ["Zeta", "Cool Game", "Arcadia", "Nova", "7-Zip"])
        self.assertIn("Pinned", row("Zeta").text())
        self.assertNotIn("Pinned", row("Cool Game").text())
        # A pinned program's sheet offers Unpin instead.
        pick["label"] = "Close"
        page._activate(row("Zeta"))
        self.assertIn("Unpin", offered[-1][1])
        self.assertNotIn("Pin to top", offered[-1][1])
        # Pinned programs come first A to Z, whichever order is chosen: pin Cool Game too.
        pick["label"] = "Pin to top"
        page._activate(row("Cool Game"))
        self.wait_for(lambda: page.thread is None)
        self.assertEqual(self.paths.state().get("installed_pins"), [cool, zeta])
        self.assertEqual(names(), ["Cool Game", "Zeta", "Arcadia", "Nova", "7-Zip"])
        self.assertIn("Pinned", row("Cool Game").text())
        self.assertIn("Pinned", row("Zeta").text())
        page.y()  # A to Z: pinned first, then the rest by name
        self.wait_for(lambda: page.thread is None)
        self.assertEqual(names(), ["Cool Game", "Zeta", "7-Zip", "Arcadia", "Nova"])
        page.y()  # largest first: pinned first, then the rest by size
        self.wait_for(lambda: page.thread is None)
        self.assertEqual(names(), ["Cool Game", "Zeta", "Nova", "7-Zip", "Arcadia"])
        # A search still lists the pinned programs first, and the rest in the chosen order.
        page.x()
        self.pump()
        self.assertEqual(opened, [page.search])
        page.search.setText("a")
        self.pump()
        shown = [page._name(page.list.item(i)) for i in range(page.list.count())
                 if not page.list.item(i).isHidden()]
        self.assertEqual(shown, ["Cool Game", "Zeta", "Nova", "Arcadia"])  # (7-Zip has no "a")
        self.assertIn("Pinned", row("Cool Game").text())
        page.back()  # B closes the search
        self.pump()
        self.assertEqual(sum(page.list.item(i).isHidden() for i in range(page.list.count())), 0)
        page.y()  # and back to newest first
        self.wait_for(lambda: page.thread is None)
        self.assertEqual(names(), ["Cool Game", "Zeta", "Arcadia", "Nova", "7-Zip"])
        # Unpinning Zeta drops its marker and pin; Cool Game stays pinned.
        pick["label"] = "Unpin"
        page._activate(row("Zeta"))
        self.wait_for(lambda: page.thread is None)
        self.assertIn("Unpin", offered[-1][1])
        self.assertEqual(self.paths.state().get("installed_pins"), [cool])
        self.assertEqual(names(), ["Cool Game", "Arcadia", "Nova", "7-Zip", "Zeta"])
        self.assertNotIn("Pinned", row("Zeta").text())
        self.assertIn("Pinned", row("Cool Game").text())

    def test_pinned_programs_stay_pinned_for_the_next_visit(self):
        from deckhand import app as app_mod
        self._sized_apps(("Cool Game", 10, 1000), ("Arcadia", 20, 3000), ("Zeta", 30, 2000))
        self.paths.remember(installed_pins=[f"program-{core.slugify('Zeta')}",
                                            f"program-{core.slugify('Cool Game')}"])
        win = app_mod.MainWindow(self.paths, use_nav=False, check_updates=False)
        try:
            for timer in win.startup_timers:
                timer.stop()
            win.show()
            win.show_installed()
            page = win.installed
            self.wait_for(lambda: page.thread is None)
            rows = [page.list.item(i) for i in range(page.list.count())]
            self.assertEqual([it.text().split("\n")[0] for it in rows], ["Cool Game", "Zeta", "Arcadia"])
            self.assertIn("Pinned", rows[0].text())
            self.assertIn("Pinned", rows[1].text())
            self.assertNotIn("Pinned", rows[2].text())
        finally:
            win.close()
            win.deleteLater()

    def test_uninstalling_a_pinned_program_forgets_its_pin(self):
        from deckhand.widgets import Sheet
        self._sized_apps(("Cool Game", 10, 1000), ("Arcadia", 20, 3000))
        self.win.show_installed()
        page = self.win.installed
        self.wait_for(lambda: page.thread is None)
        app_id = f"program-{core.slugify('Cool Game')}"

        def row(name):
            return next(page.list.item(i) for i in range(page.list.count())
                        if page._name(page.list.item(i)) == name)

        pick = {"label": "Pin to top"}

        def ask(parent, title, text="", buttons=(), **k):
            return list(buttons).index(pick["label"]) if pick["label"] in buttons else -1

        Sheet.ask = staticmethod(ask)
        page._activate(row("Cool Game"))
        self.wait_for(lambda: page.thread is None)
        self.assertEqual(self.paths.state().get("installed_pins"), [app_id])
        self.assertIn("Pinned", row("Cool Game").text())
        pick["label"] = "Uninstall"  # the program's sheet, then the uninstall question
        page._activate(row("Cool Game"))
        self.wait_for(lambda: [a.name for a in core.Library(self.paths).load()] == ["Arcadia"]
                      and page.list.count() == 1 and page._name(page.list.item(0)) == "Arcadia"
                      and page.thread is None)
        self.assertNotIn(app_id, page.pins)
        self.assertEqual(self.paths.state().get("installed_pins"), [])
        self.assertNotIn("Pinned", page.list.item(0).text())

    def test_with_size_chosen_the_sizes_list_largest_first_when_they_come_in(self):
        from deckhand import app as app_mod
        self._sized_apps(("Small", 10, 1000), ("Big", 20, 4000))
        self.paths.remember(installed_order="size")
        win = app_mod.MainWindow(self.paths, use_nav=False, check_updates=False)
        try:
            for timer in win.startup_timers:
                timer.stop()
            win.show()
            win.show_installed()
            page = win.installed
            self.wait_for(lambda: page.thread is None)  # (the sizes come in: largest first again then)
            self.assertEqual([page.list.item(i).text().split("\n")[0] for i in range(page.list.count())],
                             ["Big", "Small"])
        finally:
            win.close()
            win.deleteLater()

    def test_installed_programs_show_how_many_entries_and_their_total_size(self):
        self._sized_apps(("Cool Game", 10, 1000), ("Arcadia", 20, 4000), ("7-Zip", 30, 2000))
        lib = core.Library(self.paths)
        apps = lib.load()
        apps.append(core.App(id="stream-amazon-luna", name="Amazon Luna", exe=str(self.tmp / "luna"), prefix="",
                             runtime_name="", runtime_kind="", runtime_path="", kind="stream",
                             installed_at=time.time() - 40 * 60))
        lib.save(apps)
        self.win.edit_text_with_keyboard = lambda field: None  # (no keyboard here)
        self.win.show_installed()
        page = self.win.installed
        tail = "Pick one to fix it, back up its saves, uninstall it or add it back to Steam."
        self.assertIn("Newest first  ·  4 entries  ·  …  ·  ", page.subtitle.text())  # (sizes not counted yet)
        self.wait_for(lambda: page.thread is None)  # (the sizes are in)
        room = core.human_size(1000 + 4000 + 2000)
        self.assertEqual(page.subtitle.text(), f"Newest first  ·  4 entries  ·  {room}  ·  {tail}")
        # A search counts only the entries it shows.
        page.x()
        page.search.setText("cool")
        self.pump()
        self.assertEqual(page.subtitle.text(),
                         f"Newest first  ·  1 entry  ·  {core.human_size(1000)}  ·  {tail}")
        page.search.setText("amazon")
        self.pump()
        self.assertEqual(page.subtitle.text(), f"Newest first  ·  1 entry  ·  0 B  ·  {tail}")
        page.search.setText("zzz")
        self.pump()
        self.assertEqual(page.subtitle.text(), f"Newest first  ·  0 entries  ·  0 B  ·  {tail}")
        page.back()  # (B closes the search)
        self.pump()
        self.assertEqual(page.subtitle.text(), f"Newest first  ·  4 entries  ·  {room}  ·  {tail}")

    def test_installed_programs_totals_follow_an_uninstall(self):
        self._sized_apps(("Cool Game", 10, 1000), ("Arcadia", 20, 4000))
        self.win.show_installed()
        page = self.win.installed
        tail = "Pick one to fix it, back up its saves, uninstall it or add it back to Steam."
        self.wait_for(lambda: page.thread is None)
        self.assertEqual(page.subtitle.text(),
                         f"Newest first  ·  2 entries  ·  {core.human_size(5000)}  ·  {tail}")
        row = next(page.list.item(i) for i in range(page.list.count())
                   if page._name(page.list.item(i)) == "Cool Game")
        self.answers = [1, 0]  # Uninstall (it's not in Steam); Uninstall (confirm)
        page._activate(row)
        self.wait_for(lambda: "1 entry" in page.subtitle.text())
        self.assertEqual(page.subtitle.text(),
                         f"Newest first  ·  1 entry  ·  {core.human_size(4000)}  ·  {tail}")

    def test_delete_installer_from_installed_programs(self):
        from deckhand.widgets import Sheet
        self._protondb_offline()
        inst = self.add_installer("Cool Game Setup.exe", 10)
        spare = self.downloads / "Cool Game Setup-1.bin"
        spare.write_bytes(b"x" * 1000)
        self.win.start_install(inst)
        self.wait_for(lambda: self.win.stack.currentWidget() is self.win.done)
        self.win.show_installed()
        page = self.win.installed
        offered = []

        def ask(parent, title, text="", buttons=(), **k):
            self.asked.append(title)
            offered.append((title, text, buttons))
            if title == "Delete the installer?":
                return 0  # Delete
            return next((i for i, b in enumerate(buttons) if b.startswith("Delete installer")), -1)

        Sheet.ask = staticmethod(ask)
        size = core.files_size([inst, spare])
        page._activate(page.list.item(0))
        self.assertEqual(offered[0][0], "Cool Game")
        self.assertIn(f"Delete installer  ({core.human_size(size)})", offered[0][2])
        self.assertEqual(offered[1][0], "Delete the installer?")
        self.assertIn("Cool Game stays installed", offered[1][1])
        self.assertIn("Cool Game Setup-1.bin", offered[1][1])
        self.assertFalse(inst.exists())
        self.assertFalse(spare.exists())
        self.assertEqual(self.win.toast.text(), f"Freed {core.human_size(size)}")
        self.assertEqual(page.list.count(), 1)  # (the program stays in the list)
        self.assertEqual(core.Library(self.paths).load()[0].name, "Cool Game")
        # Its installer is gone now: picking the program again offers no Delete installer.
        page._activate(page.list.item(0))
        self.assertNotIn("Delete installer", " ".join(offered[-1][2]))

    def test_installed_programs_shows_save_backup_count_date_and_size(self):
        import time as _time
        from deckhand import saves
        from deckhand.widgets import Sheet
        self._protondb_offline()
        inst = self.add_installer("Cool Game Setup.exe", 10)
        self.win.start_install(inst)
        self.wait_for(lambda: self.win.stack.currentWidget() is self.win.done)
        self.win.show_installed()
        page = self.win.installed
        seen = []

        def ask(parent, title, text="", buttons=(), **k):
            seen.append((title, text, buttons))
            return -1

        Sheet.ask = staticmethod(ask)
        page._activate(page.list.item(0))
        self.assertNotIn("save backup", seen[-1][1])  # (none yet)
        app = core.Library(self.paths).load()[0]
        save = Path(app.prefix) / "pfx/drive_c/users/steamuser/Documents/Cool/slot1.sav"
        save.parent.mkdir(parents=True)
        save.write_text("level 9")
        now = _time.time()
        made = [saves.backup(app, self.paths, now=now - 2 * 86400 - 3600 + i * 60) for i in range(3)]
        page._activate(page.list.item(0))
        self.assertIn("3 save backups", seen[-1][1])
        self.assertIn("newest 2 days ago", seen[-1][1])
        self.assertIn(core.human_size(core.files_size(made)), seen[-1][1])
        # Back up saves updates the line straight away (pick it from the sheet).
        Sheet.ask = staticmethod(lambda parent, title, text="", buttons=(), **k: (
            seen.append((title, text, buttons)), list(buttons).index("Back up saves"))[1])
        page._activate(page.list.item(0))
        self.wait_for(lambda: not self.win.workers)
        self.assertEqual(len(saves.backups(self.paths, app.name)), 4)
        Sheet.ask = staticmethod(ask)
        page._activate(page.list.item(0))
        self.assertIn("4 save backups", seen[-1][1])
        # Deleting the older backups updates it too.
        saves.delete_backups(saves.old_backups(self.paths))
        page._activate(page.list.item(0))
        self.assertIn("1 save backup", seen[-1][1])

    def test_installed_programs_rows_show_save_backup_count_date_and_size(self):
        from deckhand import saves
        self._sized_apps(("Cool Game", 10, 1000), ("Arcadia", 20, 3000))
        app = next(a for a in core.Library(self.paths).load() if a.name == "Cool Game")
        save = Path(app.prefix) / "pfx/drive_c/users/steamuser/Documents/Cool/slot1.sav"
        save.parent.mkdir(parents=True)
        save.write_text("level 9")
        now = time.time()
        made = [saves.backup(app, self.paths, now=now - 2 * 86400 - 3600 + i * 60) for i in range(3)]
        self.win.edit_text_with_keyboard = lambda field: None  # (no keyboard here)
        self.win.show_installed()
        page = self.win.installed
        self.wait_for(lambda: page.thread is None)  # (the sizes are in)

        def row(name):
            return next(page.list.item(i) for i in range(page.list.count())
                        if page._name(page.list.item(i)) == name)

        line = f"3 save backups  ·  newest 2 days ago  ·  {core.human_size(core.files_size(made))}"
        lines = row("Cool Game").text().split("\n")
        self.assertEqual(len(lines), 3)
        self.assertEqual(lines[0], "Cool Game")
        self.assertIn("Installed ", lines[1])
        self.assertEqual(lines[2], line)
        self.assertEqual(len(row("Arcadia").text().split("\n")), 2)  # (no backups: the row stays as it is)
        self.assertNotIn("save backup", row("Arcadia").text())
        # The line stays in every order and while a search filters.
        page.y()  # A to Z
        self.wait_for(lambda: page.thread is None)
        self.assertEqual(row("Cool Game").text().split("\n")[2], line)
        page.y()  # largest first
        self.wait_for(lambda: page.thread is None)
        self.assertEqual(row("Cool Game").text().split("\n")[2], line)
        page.x()
        self.pump()
        page.search.setText("cool")
        self.pump()
        self.assertFalse(row("Cool Game").isHidden())
        self.assertTrue(row("Arcadia").isHidden())
        self.assertEqual(row("Cool Game").text().split("\n")[2], line)
        page.back()
        self.pump()
        self.assertEqual(len(row("Arcadia").text().split("\n")), 2)

    def test_save_backup_row_line_follows_back_up_restore_delete_and_uninstall(self):
        from deckhand import saves
        from deckhand.widgets import Sheet
        self._sized_apps(("Cool Game", 10, 1000), ("Arcadia", 20, 3000))
        app = next(a for a in core.Library(self.paths).load() if a.name == "Cool Game")
        save = Path(app.prefix) / "pfx/drive_c/users/steamuser/Documents/Cool/slot1.sav"
        save.parent.mkdir(parents=True)
        save.write_text("level 9")
        self.win.show_installed()
        page = self.win.installed
        self.wait_for(lambda: page.thread is None)

        def row(name):
            return next(page.list.item(i) for i in range(page.list.count())
                        if page._name(page.list.item(i)) == name)

        pick = {"label": "Back up saves"}
        offered = []

        def ask(parent, title, text="", buttons=(), **k):
            offered.append((title, tuple(buttons)))
            if title == f"Restore {app.name}'s saves?":
                return 0  # the newest backup
            if title == f"Uninstall {app.name}?":
                return list(buttons).index("Back up saves, then uninstall")
            if title == "Free up space":
                return list(buttons).index(next(b for b in buttons if "older save backups" in b))
            return list(buttons).index(pick["label"]) if pick["label"] in buttons else -1

        Sheet.ask = staticmethod(ask)
        self.assertEqual(len(row("Cool Game").text().split("\n")), 2)  # (no backups yet)
        # Back up saves updates the row straight away.
        page._activate(row("Cool Game"))
        self.wait_for(lambda: "1 save backup" in row("Cool Game").text().split("\n")[-1])
        self.wait_for(lambda: not self.win.workers)
        lines = row("Cool Game").text().split("\n")
        self.assertEqual(len(lines), 3)
        self.assertTrue(lines[2].startswith("1 save backup  ·  newest just now  ·  "))
        self.assertEqual(len(saves.backups(self.paths, app.name)), 1)
        # More backups: Restore saves updates the row straight away too.
        now = time.time()
        for i in range(2):
            saves.backup(app, self.paths, now=now - 2 * 86400 - 3600 + i * 60)
        save.write_text("changed")
        pick["label"] = "Restore saves"
        page._activate(row("Cool Game"))
        self.assertIn("Restore Cool Game's saves?", [title for title, _b in offered])
        self.wait_for(lambda: save.read_text() == "level 9" and not self.win.workers)
        lines = row("Cool Game").text().split("\n")
        self.assertEqual(len(lines), 3)
        self.assertTrue(lines[2].startswith("3 save backups  ·  newest just now  ·  "))
        # Deleting older save backups updates the row straight away.
        self.win.free_up_space()
        self.wait_for(lambda: len(row("Cool Game").text().split("\n")) == 3
                       and row("Cool Game").text().split("\n")[2].startswith("1 save backup  ·  "))
        self.wait_for(lambda: not self.win.workers)
        self.assertEqual(len(saves.backups(self.paths, app.name)), 1)
        # The backup made before uninstalling gets a newer name than the one there already.
        backup = saves.backups(self.paths, app.name)[0]
        backup.rename(saves.backup_dir(self.paths, app.name) / "2000-01-01 10.00.00.zip")
        # Uninstalling with a backup removes the row straight away; the other program stays.
        pick["label"] = "Uninstall"  # the program's sheet, then the uninstall question (answered in ask)
        page._activate(row("Cool Game"))
        self.wait_for(lambda: page.list.count() == 1 and page._name(page.list.item(0)) == "Arcadia"
                       and page.thread is None)
        self.assertNotIn("Cool Game", [page._name(page.list.item(i)) for i in range(page.list.count())])
        self.assertEqual(len(saves.backups(self.paths, app.name)), 2)
        self.assertEqual(len(row("Arcadia").text().split("\n")), 2)

    def _search_page(self, page, text, shown, hidden):
        """X opens the search on a page with headings: `text` keeps only `shown` and hides `hidden` entries."""
        from PyQt6.QtWidgets import QApplication
        from deckhand.widgets import HEADING_ROLE, PILL_ROLE
        self.wait_for(lambda: not self.win.workers)  # (the pages re-check what's installed in the background)
        self.pump()
        opened = []
        self.win.edit_text_with_keyboard = lambda field: opened.append(field)  # (no keyboard here)
        self.assertFalse(page.search.isVisible())  # (closed: every entry is listed)
        items = [page.list.item(i) for i in range(page.list.count())]
        entries = [it for it in items if not it.data(HEADING_ROLE)]
        self.assertFalse([it for it in items if it.isHidden()])
        self.assertIn("X", [h[0] for h in page.hints()])
        page.x()  # X opens the field (with Steam's keyboard, as any text box)
        self.pump()
        self.assertEqual(opened, [page.search])
        self.assertTrue(page.search.isVisible())
        self.assertIs(QApplication.focusWidget(), page.search)
        self.assertIn("Close", [h[1] for h in page.hints()])
        self.assertNotIn("X", [h[0] for h in page.hints()])
        pills = {it.text().split("\n")[0]: it.data(PILL_ROLE) for it in entries}
        page.search.setText(text)
        self.pump()
        self.assertEqual(sorted(it.text().split("\n")[0] for it in entries if not it.isHidden()), sorted(shown))
        self.assertEqual(sum(it.isHidden() for it in entries), hidden)
        self.assertFalse(page.list.isHidden())
        for it in entries:  # (each keeps its pill and status: the rows aren't rebuilt)
            self.assertEqual(it.data(PILL_ROLE), pills[it.text().split("\n")[0]])
        # A heading stays while one of its entries matches, and goes with them when none does.
        heading, under = None, False
        for it in [*items, None]:
            if it is None or it.data(HEADING_ROLE):
                if heading is not None:
                    self.assertEqual(heading.isHidden(), not under, heading.text())
                heading, under = it, False
                continue
            under = under or not it.isHidden()
        # The field stays open while the D-pad moves to the list.
        page.search.setFocus()
        self.pump()
        self.win.nav.move("down")
        self.assertIs(QApplication.focusWidget(), page.list)
        self.assertTrue(page.search.isVisible())
        # Nothing matches: say so, and how many entries are hidden.
        page.search.setText("zzz")
        self.pump()
        self.assertTrue(page.list.isHidden())
        self.assertTrue(page.none.isVisible())
        self.assertIn("Nothing matches “zzz”", page.none_text.text())
        self.assertIn(f"{len(entries)} entries hidden", page.none_text.text())
        # B closes the field and clears it: every entry and heading is back, and the page stays.
        page.back()
        self.pump()
        self.assertFalse(page.search.isVisible())
        self.assertEqual(page.search.text(), "")
        self.assertFalse(page.list.isHidden())
        self.assertTrue(page.none.isHidden())
        self.assertFalse([it for it in items if it.isHidden()])
        self.assertIs(self.win.stack.currentWidget(), page)
        self.assertIs(QApplication.focusWidget(), page.list)
        page.back()  # (with the field closed, B goes back)
        self.assertIs(self.win.stack.currentWidget(), self.win.hub)

    def test_games_can_be_searched(self):
        self.win.show_stores()
        page = self.win.stores
        # By name only: Lutris, itch, Arcadia and the rest don't say "launcher" in their name.
        shown = ["Heroic Games Launcher", "Prism Launcher", "Nexus Launcher", "Epic Games Launcher",
                 "Rockstar Games Launcher"]
        self._search_page(page, "launcher", shown, 8)

    def test_game_streaming_can_be_searched(self):
        self.win.show_streaming()
        page = self.win.streaming
        self._search_page(page, "cloud", ["Xbox Cloud Gaming"], 6)

    def test_tools_can_be_searched(self):
        self.win.show_addons()
        page = self.win.addons
        self._search_page(page, "deck", ["Decky Loader"], 7)

    def test_a_program_can_run_with_another_proton(self):
        import shutil
        inst = self.add_installer("Cool Game Setup.exe", 10)
        self.win.start_install(inst)
        self.wait_for(lambda: self.win.stack.currentWidget() is self.win.done)
        newer = self.steam / "compatibilitytools.d/GE-Proton10-25"
        shutil.copytree(self.proton.parent, newer)
        self.win.show_installed()
        page = self.win.installed
        app = core.Library(self.paths).load()[0]
        self.assertEqual(app.runtime_name, "GE-Proton9-20")
        self.assertIn("  ·  GE-Proton9-20  ·  ", page.list.item(0).text())
        self.answers = [2, 0]  # Proton version; GE-Proton10-25 (the newest, listed first)
        page._activate(page.list.item(0))
        self.assertEqual(self.asked[-1], "Proton for Cool Game")
        app = core.Library(self.paths).load()[0]
        self.assertEqual((app.runtime_name, app.runtime_path), ("GE-Proton10-25", str(newer / "proton")))
        self.assertIn(str(newer / "proton"), Path(app.launcher).read_text())
        row = page.list.item(0).text()
        self.assertIn("  ·  GE-Proton10-25  ·  ", row)  # (the line changes as soon as it's picked)
        self.assertNotIn("GE-Proton9-20", row)

    def test_installed_programs_show_each_programs_proton(self):
        now = time.time()
        lib = core.Library(self.paths)
        entries = []
        for i, (name, kind, proton) in enumerate((("Cool Game", "program", "GE-Proton9-20"),
                                                  ("Story Game", "program", "Proton 9.0"),
                                                  ("Amazon Luna", "stream", ""))):
            pfx = self.paths.prefixes / core.slugify(name) if kind == "program" else None
            exe = ""
            if pfx is not None:
                path = pfx / "pfx/drive_c/Program Files" / name / "game.exe"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"MZ")
                exe = str(path)
            entries.append(core.App(id=f"{kind}-{core.slugify(name)}", name=name, exe=exe,
                                    prefix=str(pfx) if pfx is not None else "", runtime_name=proton,
                                    runtime_kind="proton" if proton else "", runtime_path="",
                                    kind=kind, installed_at=now - 2 * 3600 - i))
        lib.save(entries)
        self.win.show_installed()
        page = self.win.installed
        rows = {page._name(page.list.item(i)): page.list.item(i).text() for i in range(page.list.count())}
        self.assertIn("Installed 2 h ago  ·  …  ·  GE-Proton9-20  ·  Not in Steam", rows["Cool Game"])
        self.assertIn("Installed 2 h ago  ·  …  ·  Proton 9.0  ·  Not in Steam", rows["Story Game"])
        self.assertEqual(rows["Amazon Luna"], "Amazon Luna\nStreaming service  ·  Added 2 h ago  ·  Not in Steam")
        self.wait_for(lambda: page.thread is None)  # (the sizes are in)
        rows = {page._name(page.list.item(i)): page.list.item(i).text() for i in range(page.list.count())}
        self.assertIn("  ·  GE-Proton9-20  ·  Not in Steam", rows["Cool Game"])
        self.assertNotIn("  ·  …  ·  ", rows["Cool Game"])
        self.assertIn("  ·  Proton 9.0  ·  Not in Steam", rows["Story Game"])
        self.assertEqual(rows["Amazon Luna"], "Amazon Luna\nStreaming service  ·  Added 2 h ago  ·  Not in Steam")

    def test_fix_it_installs_a_runtime_into_the_program(self):
        from deckhand import updater
        from tests.test_addons import FakeResponse
        self.win.start_install(self.add_installer("Cool Game Setup.exe", 10))
        self.wait_for(lambda: self.win.stack.currentWidget() is self.win.done)
        self.win.show_installed()
        page = self.win.installed
        orig = updater._open
        updater._open = lambda url, timeout, headers=None: FakeResponse(b"MZ" + b"\0" * 64)
        try:
            self.answers = [1, 0]  # Fix it; Visual C++ runtimes
            page._activate(page.list.item(0))
            self.assertEqual(self.asked[-2:], ["Cool Game", "Fix Cool Game"])
            self.wait_for(lambda: not self.win.busy_with_quietly("fix"))
        finally:
            updater._open = orig
        app = core.Library(self.paths).load()[0]
        self.assertIn("fixed:vcrun", app.options)
        self.assertIn("vc_redist.x64.exe /install", (Path(app.prefix) / "proton-args.txt").read_text())

    def test_saves_backed_up_on_uninstall_come_back_after_reinstalling(self):
        from deckhand import saves
        inst = self.add_installer("Cool Game Setup.exe", 10)
        self.win.start_install(inst)
        self.wait_for(lambda: self.win.stack.currentWidget() is self.win.done)
        self.assertFalse(self.win.done.restore_btn.isVisible())  # no backups yet
        app = core.Library(self.paths).load()[0]
        save = Path(app.prefix) / "pfx/drive_c/users/steamuser/Saved Games/Cool/slot1.sav"
        save.parent.mkdir(parents=True)
        save.write_text("level 9")
        self.win.show_installed()
        self.answers = [0, 1]  # Uninstall; Back up saves, then uninstall
        self.win.installed._activate(self.win.installed.list.item(0))
        self.wait_for(lambda: core.Library(self.paths).load() == [])
        self.assertEqual(len(saves.backups(self.paths, "Cool Game")), 1)
        # Installed again: the Done page offers them back.
        self.win.start_install(inst)
        self.wait_for(lambda: self.win.stack.currentWidget() is self.win.done)
        self.assertTrue(self.win.done.restore_btn.isVisible())
        self.answers = [0]  # the newest backup
        self.win.done.restore_btn.click()
        app = core.Library(self.paths).load()[0]
        restored = Path(app.prefix) / "pfx/drive_c/users/steamuser/Saved Games/Cool/slot1.sav"
        self.wait_for(lambda: restored.is_file())
        self.assertEqual(restored.read_text(), "level 9")
        self.wait_for(lambda: not self.win.done.restore_btn.isVisible())

    def test_back_up_all_saves_from_the_menu(self):
        from deckhand import saves
        lib = core.Library(self.paths)
        apps = []
        for i, (name, has_saves) in enumerate((("Cool Game", True), ("Other Game", True), ("No Saves", False))):
            pfx = self.paths.prefixes / core.slugify(name)
            exe = pfx / "pfx/drive_c/Program Files" / name / "game.exe"
            exe.parent.mkdir(parents=True, exist_ok=True)
            exe.write_bytes(b"MZ")
            if has_saves:
                save = pfx / "pfx/drive_c/users/steamuser/Saved Games" / name / "slot1.sav"
                save.parent.mkdir(parents=True, exist_ok=True)
                save.write_text("level 9")
            apps.append(core.App(id=f"program-{core.slugify(name)}", name=name, exe=str(exe), prefix=str(pfx),
                                 runtime_name="", runtime_kind="", runtime_path="",
                                 installed_at=time.time() - i * 60))
        lib.save(apps)
        said: list[str] = []
        flash = self.win.flash
        self.win.flash = lambda text, *a, **k: (said.append(text), flash(text, *a, **k))[1]
        offered = self._sheet_buttons(-1)
        self.win.open_menu()
        items = offered[0]
        self.assertIn("Back up all saves", items)
        offered = self._sheet_buttons(items.index("Back up all saves"))
        self.win.open_menu()
        self.wait_for(lambda: not self.win.workers)
        self.assertEqual(len(saves.backups(self.paths, "Cool Game")), 1)
        self.assertEqual(len(saves.backups(self.paths, "Other Game")), 1)
        self.assertEqual(saves.backups(self.paths, "No Saves"), [])
        self.assertIn("Backing up saves…  1 of 2: Cool Game", said)
        self.assertIn("Backing up saves…  2 of 2: Other Game", said)
        sized = sum(saves.backups(self.paths, name)[0].stat().st_size for name in ("Cool Game", "Other Game"))
        self.assertEqual(self.win.toast.text(), f"Backed up saves for 2 programs — {core.human_size(sized)}")

    def test_back_up_all_saves_says_when_none_has_saves(self):
        from deckhand import saves
        self._library_apps("No Saves")
        offered = self._sheet_buttons(-1)
        self.win.open_menu()
        self.assertNotIn("Back up all saves", offered[0])
        self.win.back_up_all_saves()
        self.wait_for(lambda: not self.win.workers)
        self.assertEqual(self.win.toast.text(), "No installed program has saves to back up")
        self.assertEqual(saves.backups(self.paths, "No Saves"), [])

    def test_back_up_all_saves_is_unavailable_while_a_backup_is_going(self):
        import threading
        from deckhand import saves
        self._library_apps("Cool Game")
        app = core.Library(self.paths).load()[0]
        save = Path(app.prefix) / "pfx/drive_c/users/steamuser/Documents/Cool/slot1.sav"
        save.parent.mkdir(parents=True)
        save.write_text("level 9")
        started, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        real = saves.backup

        def slow(a, paths, now=None):
            started.set()
            release.wait(10)
            return real(a, paths, now)

        saves.backup = slow
        self.addCleanup(setattr, saves, "backup", real)
        self.win.back_up_all_saves()
        self.wait_for(started.is_set)
        offered = self._sheet_buttons(-1)
        self.win.open_menu()
        self.assertNotIn("Back up all saves", offered[0])
        release.set()
        self.wait_for(lambda: not self.win.workers)
        self.assertEqual(len(saves.backups(self.paths, "Cool Game")), 1)

    def test_add_back_to_steam_from_installed_programs(self):
        inst = self.add_installer("Cool Game Setup.exe", 10)
        self.win.start_install(inst)
        self.wait_for(lambda: self.win.stack.currentWidget() is self.win.done)
        app = core.Library(self.paths).load()[0]
        core.remove_steam_shortcut(app.steam_appid, [self.steam])  # e.g. Steam dropped it on restart
        self.win.show_installed()
        page = self.win.installed
        self.assertIn("Not in Steam", page.list.item(0).text())
        self.answers = [0]  # "Add to Steam"
        page._activate(page.list.item(0))
        self.assertEqual(self.asked[-1], "Cool Game")
        self.wait_for(lambda: "In Steam" in page.list.item(0).text() and "Not in" not in page.list.item(0).text())
        self.assertTrue(core.in_steam(core.Library(self.paths).load()[0], [self.steam]))

    def test_with_steam_running_the_program_is_sent_once_and_followed(self):
        sent = []
        orig_request, orig_wait = core.request_steam_add, core.STEAM_ADD_WAIT
        core.request_steam_add = lambda f: (sent.append(f), True)[1]  # Steam takes it, saves its list later
        core.STEAM_ADD_WAIT = 0.3
        core.steam_is_running = lambda: True
        vdf = self.steam / "userdata/12345/config/shortcuts.vdf"
        try:
            self.win.start_install(self.add_installer("Cool Game Setup.exe", 10))
            self.wait_for(lambda: self.win.stack.currentWidget() is self.win.done)
            self.assertIn("sent to Steam", self.win.done.heading.text())
            self.assertEqual(len(sent), 1)
            self.assertFalse(vdf.exists())  # Steam's own list is never edited while it runs
            self.win.show_installed()
            page = self.win.installed
            self.assertIn("Sent to Steam", page.list.item(0).text())
            self.answers = [-1]  # Back: it's probably there already
            page._activate(page.list.item(0))
            self.assertEqual(self.asked[-1], "Cool Game")
            self.pump(10)
            self.assertEqual(len(sent), 1)
            # Steam saves its list, with the shortcut under an id of its own: Deckhand follows it.
            app = core.Library(self.paths).load()[0]
            vdf.write_bytes(core.vdf_dumps({"shortcuts": {"0": {
                "appid": -1234, "AppName": "Cool Game", "Exe": f'"{app.launcher}"'}}}))
            self.win.sync_steam_ids()
            app = core.Library(self.paths).load()[0]
            self.assertEqual((app.steam_appid, app.steam_added), (-1234 & 0xFFFFFFFF, "live"))
            self.assertTrue(app.artwork)
            self.assertTrue(all(Path(a).name.startswith(str(app.steam_appid)) for a in app.artwork))
            page.refresh()
            self.assertIn("In Steam", page.list.item(0).text())
        finally:
            core.request_steam_add, core.STEAM_ADD_WAIT = orig_request, orig_wait

    def test_leftovers_from_interrupted_installs_are_offered_for_deletion(self):
        keep, gone = self.paths.prefixes / "kept-one", self.paths.prefixes / "cool-game"
        for d in (keep, gone):
            (d / "pfx").mkdir(parents=True)
            (d / "pfx/big").write_bytes(b"x" * 1000)
        self.answers = [1]  # Keep: never asked about these again
        self.win.check_leftovers()
        self.wait_for(lambda: "Unfinished installs" in self.asked)
        self.assertTrue(keep.exists() and gone.exists())
        self.asked.clear()
        self.win.check_leftovers()
        self.pump(20)
        self.assertEqual(self.asked, [])
        self.paths.remember(kept_leftovers=["kept-one"])
        self.answers = [0]  # Delete
        self.win.check_leftovers()
        self.wait_for(lambda: not gone.exists())
        self.assertTrue(keep.exists())

    def test_unfinished_install_is_finished_from_installed_programs(self):
        job = core.Installer(self.add_installer("Cool Game Setup.exe", 10), self.paths,
                             steam_roots_override=[self.steam])
        pending = job.run()
        job.close()  # Deckhand was closed on the pick screen
        self.win.go_home()
        self.assertTrue(self.win.home.manage_btn.isVisible())
        self.assertIn("1 unfinished", self.win.home.manage_btn.text())
        self.win.show_installed()
        page = self.win.installed
        self.assertEqual(page.list.count(), 1)
        self.assertIn("Unfinished install", page.list.item(0).text())
        self.answers = [0]  # Finish setup
        page._activate(page.list.item(0))
        self.wait_for(lambda: self.win.stack.currentWidget() in (self.win.done, self.win.pick))
        if self.win.stack.currentWidget() is self.win.pick:
            self.win.pick.use()
            self.wait_for(lambda: self.win.stack.currentWidget() is self.win.done)
        app = core.Library(self.paths).load()[0]
        self.assertEqual(app.prefix, str(pending.compat_dir))
        self.assertTrue(core.in_steam(app, [self.steam]))

    def test_streaming_service_added_from_its_page_and_removed_again(self):
        from deckhand.widgets import SUB_ROLE
        from tests.test_streaming import FAKE_FLATPAK
        bindir = self.tmp / "flatpak-bin"
        bindir.mkdir()
        (bindir / "flatpak").write_text(FAKE_FLATPAK)
        (bindir / "flatpak").chmod(0o755)
        os.environ.update(PATH=f"{bindir}:{os.environ['PATH']}", FAKE_FLATPAK_LOG=str(self.tmp / "fp.log"),
                          FAKE_FLATPAK_DB=str(self.tmp / "fp.db"))
        self.win.go_home()
        self.win.switch_section("stream")
        self.assertIs(self.win.stack.currentWidget(), self.win.streaming)
        page = self.win.streaming
        self.wait_for(lambda: page.installed is not None)
        self.assertIn("installs Google Chrome", page.list.item(0).text())
        self.assertEqual(page.list.item(0).data(SUB_ROLE).split("  ·  ")[1], "installs Google Chrome")
        self.answers = [0, 0]  # Add to Steam; then Chrome, the first browser offered
        page._activate(page.list.item(0))
        self.assertEqual(self.asked[-2:], ["Add Xbox Cloud Gaming to Steam?", "Which browser for Xbox Cloud Gaming?"])
        self.wait_for(lambda: "In Steam" in page.list.item(0).text())
        self.wait_for(lambda: "Google Chrome ✓" in page.list.item(0).text())  # re-checked after
        self.wait_for(lambda: self.win.have.get("com.google.Chrome") is not None)
        # Chrome is listed too, under what they open in.
        self.wait_for(lambda: "For Xbox Cloud Gaming" in
                      page.list.item(self._row(page, "com.google.Chrome")).text())
        app = core.Library(self.paths).load()[0]
        self.assertTrue(app.artwork)
        self.win.go_home()
        self.assertTrue(self.win.home.manage_btn.isVisible())
        self.win.show_installed()
        self.assertEqual(self.win.installed.list.count(), 1)
        item = self.win.installed.list.item(0).text()
        self.assertIn("Xbox Cloud Gaming", item)
        self.assertIn("Streaming service", item)
        self.assertIn("In Steam", item)
        self.answers = [0, 0]  # Remove; Remove from Steam (Chrome stays)
        self.win.installed._activate(self.win.installed.list.item(0))
        self.wait_for(lambda: core.Library(self.paths).load() == [])
        self.assertEqual(core.steam_shortcuts([self.steam]), [])
        # Chrome, which Deckhand installed for it, is left with nothing using it: listed, to uninstall.
        self.wait_for(lambda: self.win.installed.list.count() == 1
                      and "Google Chrome" in self.win.installed.list.item(0).text())

    def _fake_flatpak(self, installed=()):
        from tests.test_streaming import FAKE_FLATPAK
        bindir = self.tmp / "flatpak-bin"
        bindir.mkdir(exist_ok=True)
        (bindir / "flatpak").write_text(FAKE_FLATPAK)
        (bindir / "flatpak").chmod(0o755)
        db = self.tmp / "fp.db"
        db.write_text("".join(f"{a}\n" for a in installed))
        os.environ.update(PATH=f"{bindir}:{os.environ['PATH']}", FAKE_FLATPAK_LOG=str(self.tmp / "fp.log"),
                          FAKE_FLATPAK_DB=str(db))
        return db

    def _streaming_page(self):
        self.win.show_streaming()
        page = self.win.streaming
        self.wait_for(lambda: page.installed is not None)
        return page

    def _keys(self, page):
        return [page.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(page.list.count())]

    def _row(self, page, svc_id):
        return next(i for i in range(page.list.count()) if page.list.item(i).data(Qt.ItemDataRole.UserRole) == svc_id)

    def test_with_no_browser_the_dialog_asks_which_one_to_install(self):
        db = self._fake_flatpak()
        page = self._streaming_page()
        self.answers = [1]  # the second browser offered: Edge
        page._activate(page.list.item(self._row(page, "amazon-luna")))
        self.assertEqual(self.asked[-1], "Which browser for Amazon Luna?")
        self.wait_for(lambda: "com.microsoft.Edge" in db.read_text())
        self.wait_for(lambda: core.Library(self.paths).load() != [])
        self.assertNotIn("com.google.Chrome", db.read_text())
        self.assertIn("B=com.microsoft.Edge", Path(core.Library(self.paths).load()[0].launcher).read_text())

    def test_cancelling_the_browser_question_installs_and_adds_nothing(self):
        db = self._fake_flatpak()
        page = self._streaming_page()
        self.answers = [3]  # Cancel
        page._activate(page.list.item(self._row(page, "amazon-luna")))
        self.pump(10)
        self.assertEqual(db.read_text(), "")
        self.assertEqual(core.Library(self.paths).load(), [])
        self.assertEqual(core.steam_shortcuts([self.steam]), [])

    def test_with_a_browser_already_there_nothing_is_asked(self):
        self._fake_flatpak(["com.microsoft.Edge"])
        page = self._streaming_page()
        self.answers = [0]  # Add to Steam
        page._activate(page.list.item(self._row(page, "amazon-luna")))
        self.assertEqual(self.asked[-1], "Add Amazon Luna to Steam?")
        self.assertNotIn("Which browser for Amazon Luna?", self.asked)
        self.wait_for(lambda: core.Library(self.paths).load() != [])

    def test_a_home_streaming_app_never_asks_for_a_browser(self):
        self._fake_flatpak()
        page = self._streaming_page()
        self.answers = [0]
        page._activate(page.list.item(self._row(page, "moonlight")))
        self.assertFalse([t for t in self.asked if t.startswith("Which browser")])
        self.wait_for(lambda: core.Library(self.paths).load() != [])  # (let the set-up finish before the window goes)
        self.wait_for(lambda: not self.win.workers)

    # ── Everything Deckhand installs can be uninstalled from Deckhand ──

    def test_removing_a_store_can_uninstall_its_app_too(self):
        from deckhand import stores
        db = self._fake_flatpak()
        stores.set_up(stores.store("heroic"), self.paths, roots=[self.steam])
        self.assertIn("com.heroicgameslauncher.hgl", db.read_text())
        self.win.show_stores()
        page = self.win.stores
        self.answers = [0, 0]  # (the store's sheet) Uninstall; Uninstall
        page._activate(self.item(page, "heroic"))
        self.assertEqual(self.asked[-1], "Uninstall Heroic Games Launcher?")
        self.wait_for(lambda: "com.heroicgameslauncher.hgl" not in db.read_text())
        self.wait_for(lambda: core.Library(self.paths).load() == [])
        self.wait_for(lambda: not self.win.workers)  # (the job is over: it forgets the app last)
        self.assertEqual(core.steam_shortcuts([self.steam]), [])
        self.assertNotIn("com.heroicgameslauncher.hgl", self.paths.state().get("flathub_apps", []))

    def test_removing_only_the_shortcut_keeps_the_app_and_it_can_be_uninstalled_later(self):
        from deckhand import stores
        db = self._fake_flatpak()
        stores.set_up(stores.store("heroic"), self.paths, roots=[self.steam])
        self.win.show_stores()
        page = self.win.stores
        self.answers = [0, 1]  # Uninstall; Only the shortcut
        page._activate(self.item(page, "heroic"))
        self.wait_for(lambda: core.Library(self.paths).load() == [])
        self.assertIn("com.heroicgameslauncher.hgl", db.read_text())
        self.wait_for(lambda: not self.win.workers)
        page.installed = None
        page.refresh()
        self.wait_for(lambda: page.installed is not None)
        self.answers = [1, 0]  # Uninstall; Uninstall (confirm)
        page._activate(self.item(page, "heroic"))
        self.assertEqual(self.asked[-2:], ["Heroic Games Launcher", "Uninstall Heroic Games Launcher?"])
        self.wait_for(lambda: "com.heroicgameslauncher.hgl" not in db.read_text())

    def test_uninstalling_from_installed_programs_uninstalls_the_app_itself(self):
        """Not only its Steam shortcut: Discord (Flathub), Solstice (an AppImage) and Moonlight (a streaming app)."""
        from deckhand import addons, streaming
        db = self._fake_flatpak()
        streaming.set_up(addons.addon("discord").service, self.paths, roots=[self.steam], kind="addon")
        streaming.set_up(streaming.service("moonlight"), self.paths, roots=[self.steam])
        apps = self.home / "Applications"
        apps.mkdir(exist_ok=True)
        for name in ("Solstice.AppImage", "Solstice.AppImage.previous"):
            (apps / name).write_bytes(b"solstice")
        addons.set_up_solstice(self.paths, roots=[self.steam])
        self.win.show_installed()
        page = self.win.installed
        for key, name in (("addon-discord", "Discord"), ("addon-solstice", "Solstice"), ("stream-moonlight", "Moonlight")):
            self.answers = [0, 0]  # Uninstall; Uninstall (confirm)
            page._activate(self.item(page, key))
            self.assertEqual(self.asked[-2:], [name, f"Uninstall {name}?"])
            self.wait_for(lambda: not self.win.workers)
            self.assertNotIn(key, self._keys(page))
        self.assertEqual(db.read_text(), "")
        self.assertEqual(list(apps.iterdir()), [])
        self.assertEqual((core.Library(self.paths).load(), core.steam_shortcuts([self.steam])), ([], []))
        self.assertEqual(page.list.count(), 0)

    def test_an_app_without_a_steam_shortcut_is_listed_and_can_be_uninstalled(self):
        """A Desktop Mode tool, an app taken out of Steam and an AppImage: installed, so they're under Installed."""
        from deckhand import addons, streaming
        from deckhand.widgets import PILL_ROLE
        db = self._fake_flatpak(["com.github.tchx84.Flatseal", "com.heroicgameslauncher.hgl", "org.mozilla.firefox"])
        app = streaming.set_up(addons.addon("discord").service, self.paths, roots=[self.steam], kind="addon")
        apps = self.home / "Applications"
        apps.mkdir(exist_ok=True)
        (apps / addons.ARCADIA_APPIMAGE).write_bytes(b"arcadia")
        self.answers = [0]  # Remove from Steam
        self.win.remove_from_steam(app)
        self.assertEqual(self.asked[-1], "Remove Discord from Steam?")
        self.wait_for(lambda: not self.win.workers)
        self.assertIn("com.discordapp.Discord", db.read_text())
        self.win.show_installed()
        page = self.win.installed
        names = [page.list.item(i).text().splitlines()[0] for i in range(page.list.count())]
        self.assertEqual(sorted(names), ["Arcadia", "Discord", "Flatseal", "Heroic Games Launcher"])
        self.assertEqual(self.item(page, "flatpak:com.discordapp.Discord").data(PILL_ROLE), "Not in Steam")
        self.wait_for(lambda: not self.win.workers)
        self.win.go_hub()
        self.assertEqual(self.win.hub.cards["installed"].detail, "4 programs")  # (the home screen agrees)
        self.win.show_installed()
        for key in ("flatpak:com.discordapp.Discord", "flatpak:com.github.tchx84.Flatseal",
                    "flatpak:com.heroicgameslauncher.hgl", "addon:arcadia"):
            self.answers = [0]  # Uninstall
            page._activate(self.item(page, key))
            self.wait_for(lambda: not self.win.workers)
            self.assertNotIn(key, self._keys(page))
        self.assertEqual(db.read_text().split(), ["org.mozilla.firefox"])  # (not one of Deckhand's: left alone)
        self.assertEqual(list(apps.iterdir()), [])

    def test_an_app_that_couldnt_be_uninstalled_keeps_its_shortcut_and_says_so(self):
        from deckhand import addons, stores, streaming
        db = self._fake_flatpak()
        streaming.set_up(addons.addon("discord").service, self.paths, roots=[self.steam], kind="addon")
        stores.set_up(stores.store("heroic"), self.paths, roots=[self.steam])
        os.environ["FAKE_FLATPAK_STUCK"] = "1"
        self.win.show_installed()
        page = self.win.installed
        for key, name in (("addon-discord", "Discord"), ("store-heroic", "Heroic Games Launcher")):
            self.answers = [0, 0]  # Uninstall; Uninstall (confirm)
            page._activate(self.item(page, key))
            self.wait_for(lambda: not self.win.workers)
            self.assertEqual(self.asked[-1], f"Couldn't uninstall {name}")
            self.assertIn(key, self._keys(page))
        self.assertEqual(len(core.steam_shortcuts([self.steam])), 2)
        self.assertEqual(len(db.read_text().split()), 2)

    def test_a_running_program_is_closed_before_it_is_uninstalled(self):
        import subprocess
        self.win.start_install(self.add_installer("Cool Game Setup.exe", 10))
        self.wait_for(lambda: self.win.stack.currentWidget() is self.win.done)
        app = core.Library(self.paths).load()[0]
        game = Path(app.prefix) / "pfx/drive_c/game"
        busy = subprocess.Popen(["bash", "-c", f"while true; do mkdir -p '{game}'; date > '{game}/log'; sleep .02; done"],
                                env={**os.environ, "WINEPREFIX": f"{app.prefix}/pfx"}, start_new_session=True)
        self.addCleanup(busy.wait)
        self.addCleanup(busy.kill)
        self.wait_for(lambda: core.prefix_in_use(Path(app.prefix)))
        said = []
        from deckhand.widgets import Sheet
        Sheet.ask = staticmethod(lambda parent, title, text="", b=(), **k: (said.append((title, text)), 0)[1])
        self.win.uninstall(app)
        self.assertIn("Cool Game is running: it's closed first.", said[0][1])
        self.wait_for(lambda: not self.win.workers)
        self.pump(10)
        self.assertIsNotNone(busy.poll())
        self.assertFalse(Path(app.prefix).exists())
        self.assertEqual(core.Library(self.paths).load(), [])

    def test_a_streaming_apps_own_app_can_be_uninstalled(self):
        db = self._fake_flatpak(["com.moonlight_stream.Moonlight"])
        page = self._streaming_page()
        self.answers = [1, 0]  # Uninstall; Uninstall (confirm)
        page._activate(page.list.item(self._row(page, "moonlight")))
        self.assertEqual(self.asked[-2:], ["Moonlight", "Uninstall Moonlight?"])
        self.wait_for(lambda: "com.moonlight_stream.Moonlight" not in db.read_text())

    def test_a_browser_another_service_uses_is_kept_and_a_leftover_one_is_listed(self):
        from deckhand import streaming
        db = self._fake_flatpak(["com.google.Chrome"])
        luna = streaming.set_up(streaming.service("amazon-luna"), self.paths, roots=[self.steam])
        streaming.set_up(streaming.service("boosteroid"), self.paths, roots=[self.steam])
        self.answers = [0]  # Remove (Chrome stays: Boosteroid uses it)
        self.win.uninstall(luna)
        self.assertEqual(self.asked[-1], "Remove Amazon Luna?")
        self.wait_for(lambda: len(core.Library(self.paths).load()) == 1)
        self.assertIn("com.google.Chrome", db.read_text())
        boost = core.Library(self.paths).load()[0]
        self.answers = [0]  # Remove from Steam (Chrome is kept)
        self.win.uninstall(boost)
        self.wait_for(lambda: core.Library(self.paths).load() == [])
        self.wait_for(lambda: not self.win.workers)
        self.win.show_installed()
        page = self.win.installed
        self.assertEqual(page.list.count(), 1)
        self.assertIn("Google Chrome", page.list.item(0).text())
        self.assertIn("Nothing in Deckhand uses it now", page.list.item(0).text())
        self.answers = [0]  # Uninstall
        page._activate(page.list.item(0))
        self.assertEqual(self.asked[-1], "Uninstall Google Chrome?")
        self.wait_for(lambda: "com.google.Chrome" not in db.read_text())
        self.wait_for(lambda: page.list.count() == 0)

    def test_a_browser_the_user_installed_themselves_is_never_listed(self):
        self._fake_flatpak(["com.google.Chrome", "org.mozilla.firefox"])
        self.win.show_installed()
        self.assertEqual(self.win.installed.list.count(), 0)

    def test_ge_proton_can_be_uninstalled(self):
        from deckhand import proton
        tools = self.steam / "compatibilitytools.d"
        for v in ("GE-Proton11-12-x86_64", "GE-Proton10-25"):
            (tools / v).mkdir(parents=True)
            (tools / v / "proton").write_text("#!/bin/sh\n")
            (tools / v / "compatibilitytool.vdf").write_text(f'"compatibilitytools" {{ "compat_tools" {{ "{v}" {{}} }} }}\n')
        have = proton.installed([self.steam])
        self.assertEqual(have[:2], ["GE-Proton11-12-x86_64", "GE-Proton10-25"])
        self.win.show_addons()
        self.answers = [0]  # the first one listed
        self.win.addons._uninstall_ge(have)
        self.assertEqual(self.asked[-1], "Uninstall GE-Proton")
        self.wait_for(lambda: not (tools / have[0]).exists())
        self.assertTrue((tools / have[1]).exists())
        self.wait_for(lambda: not self.win.workers)
        self.answers = [0]
        self.win.addons._uninstall_ge(["GE-Proton10-25"])  # (just one: asked once, then gone)
        self.assertEqual(self.asked[-1], "Uninstall GE-Proton10-25?")
        self.wait_for(lambda: not (tools / "GE-Proton10-25").exists())
        self.wait_for(lambda: not self.win.workers)
        rest = proton.installed([self.steam])
        self.answers = [len(rest)]  # "All of them"
        self.win.addons._uninstall_ge(rest) if len(rest) > 1 else None
        self.wait_for(lambda: len(rest) < 2 or proton.installed([self.steam]) == [])

    def test_a_services_own_sign_in_survives_deckhand_restarting(self):
        # Deckhand rewrites streaming launchers every time it starts: that must not drop the profile folder.
        from deckhand import streaming
        self._fake_flatpak(["com.google.Chrome"])
        app = streaming.set_up(streaming.service("amazon-luna"), self.paths, roots=[self.steam])
        launcher = Path(app.launcher)
        self.assertIn("--user-data-dir", launcher.read_text())
        launcher.write_text("#!/bin/bash\n# stale\n")
        self.win.refresh_launchers()
        self.wait_for(lambda: "# stale" not in launcher.read_text())
        self.assertIn('"--user-data-dir=$HOME/.var/app/$B/data/deckhand/amazon-luna"', launcher.read_text())

    def test_old_streaming_launchers_are_rewritten_on_start(self):
        from tests.test_streaming import FAKE_FLATPAK
        bindir = self.tmp / "flatpak-bin"
        bindir.mkdir()
        (bindir / "flatpak").write_text(FAKE_FLATPAK)
        (bindir / "flatpak").chmod(0o755)
        db = self.tmp / "fp.db"
        db.write_text("com.google.Chrome\n")
        os.environ.update(PATH=f"{bindir}:{os.environ['PATH']}", FAKE_FLATPAK_LOG=str(self.tmp / "fp.log"),
                          FAKE_FLATPAK_DB=str(db))
        self.paths.launchers.mkdir(parents=True, exist_ok=True)
        launcher = self.paths.launchers / "stream-xbox-cloud.sh"
        old_args = ("exec flatpak run com.google.Chrome --kiosk --start-fullscreen --window-size=1280,800"
                    " --force-device-scale-factor=1.25 https://www.xbox.com/play")
        launcher.write_text(f"#!/bin/bash\n{old_args}\n")
        app = core.App(id="stream-xbox-cloud", name="Xbox Cloud Gaming", kind="stream", exe=str(launcher),
                       launcher=str(launcher), prefix="", runtime_name="", runtime_kind="", runtime_path="")
        core.Library(self.paths).upsert(app)
        self.win.refresh_launchers()
        self.wait_for(lambda: "1024,640" in launcher.read_text())
        self.assertIn("--window-size=1024,640", launcher.read_text())
        self.assertNotIn("1280,800", launcher.read_text())
        # flatpak listing nothing must not downgrade a working launcher to Chrome.
        db.write_text("")
        launcher.write_text(f"#!/bin/bash\n{old_args}\n")
        self.win.refresh_launchers()
        self.wait_for(lambda: not self.win.workers)
        self.assertIn("1280,800", launcher.read_text())

    def test_xbox_dialog_says_which_browser_each_choice_installs(self):
        from tests.test_streaming import FAKE_FLATPAK
        from deckhand import streaming
        from deckhand.widgets import Sheet
        bindir = self.tmp / "flatpak-bin"
        bindir.mkdir()
        (bindir / "flatpak").write_text(FAKE_FLATPAK)
        (bindir / "flatpak").chmod(0o755)
        log = self.tmp / "fp.log"
        os.environ.update(PATH=f"{bindir}:{os.environ['PATH']}", FAKE_FLATPAK_LOG=str(log),
                          FAKE_FLATPAK_DB=str(self.tmp / "fp.db"))
        orig = streaming.install_better_xcloud
        streaming.install_better_xcloud = lambda dest=None, fetch=None: "1.0"
        texts = []
        Sheet.ask = staticmethod(lambda parent, title, text="", *a, **k: (texts.append(text), 1)[1])
        try:
            self.win.show_streaming()
            page = self.win.streaming
            self.wait_for(lambda: page.installed is not None)
            self.assertIn("or Chromium with Better xCloud", page.list.item(0).text())
            page._activate(page.list.item(0))  # answers 1: Add with Better xCloud
            self.assertIn("Add to Steam: opens in Google Chrome (Deckhand installs it", texts[-1])
            self.assertIn("Add with Better xCloud: opens in Chromium (Deckhand installs it", texts[-1])
            self.assertIn("In Desktop Mode it opens as a window you can close; STEAM + X opens the keyboard.",
                          texts[-1])
            self.wait_for(lambda: "Better xCloud on (Chromium)" in page.list.item(0).text())
            installs = [c for c in log.read_text().splitlines() if c.startswith("install")]
            self.assertEqual(installs, ["install --system -y flathub org.chromium.Chromium"])
        finally:
            streaming.install_better_xcloud = orig

    def test_services_stores_and_add_ons_show_their_logos(self):
        from deckhand import app as app_mod, artwork
        for page in (self.win.stores, self.win.streaming, self.win.addons):
            self.win.go(page)
            for i in range(page.list.count()):
                it = page.list.item(i)
                if it.data(Qt.ItemDataRole.UserRole) is None:
                    continue  # (a heading)
                self.assertIsNotNone(artwork.logo(it.data(Qt.ItemDataRole.UserRole)), it.text())
        # (a key without a logo still gets its initials)
        self.assertFalse(app_mod.logo_icon("nope", "No Logo", "#123456").isNull())
        self.shot("streaming")

    def test_a_service_added_before_logos_gets_its_logo(self):
        from deckhand import app as app_mod, streaming
        svc = streaming.service("moonlight")
        installed = {svc.app}
        launcher = streaming.write_launcher(svc, self.paths, installed)
        old = core.App(id="stream-moonlight", name="Moonlight", exe=str(launcher), prefix="", runtime_name="",
                       runtime_kind="", runtime_path="", launcher=str(launcher), kind="stream")
        core.add_to_steam(old, [self.steam])
        core.Library(self.paths).upsert(old)
        win = app_mod.MainWindow(self.paths, use_nav=False, check_updates=False)
        try:
            app = core.Library(self.paths).load()[0]
            self.assertEqual(Path(app.icon), self.paths.icons / "stream-moonlight.png")
            self.assertTrue(app.artwork and all(Path(f).is_file() for f in app.artwork))
            self.assertIn(f"Icon={app.icon}", core.desktop_entry_path(app).read_text())
        finally:
            win.close()
            win.deleteLater()

    def test_a_logo_that_changed_replaces_the_one_an_older_deckhand_gave_the_app(self):
        """Solstice got a new icon: a Deck that has it already shows it too, in the app menu and in Steam."""
        from deckhand import addons, app as app_mod, artwork
        apps = self.home / "Applications"
        apps.mkdir(exist_ok=True)
        (apps / addons.SOLSTICE_APPIMAGE).write_bytes(b"\x7fELF")
        app = addons.set_up_solstice(self.paths, [self.steam])
        self.win._write_art(core.Library(self.paths).load()[0], None)
        grid = self.steam / "userdata/12345/config/grid"
        cover, hero = grid / f"{app.steam_appid}p.png", grid / f"{app.steam_appid}_hero.png"
        now = cover.read_bytes()
        icon = Path(app.icon)
        # As an older Deckhand left it: its old picture, and a cover it drew. The banner is one of your own.
        icon.write_bytes(b"the old one")
        cover.write_bytes(b"drawn from the old one")
        hero.write_bytes(b"yours")
        self.paths.remember(app_art_files={str(cover): artwork.file_digest(str(cover))})
        win = app_mod.MainWindow(self.paths, use_nav=False, check_updates=False)
        try:
            self.assertEqual(icon.read_bytes(), core.logo_file("solstice").read_bytes())
            self.assertEqual(artwork.load_icon(str(cover)), artwork.QImage.fromData(now))
            self.assertEqual(hero.read_bytes(), b"yours")
            # An icon that isn't Deckhand's copy is left alone.
            mine = self.home / "mine.png"
            mine.write_bytes(b"mine")
            app.icon = str(mine)
            self.assertFalse(core.logo_is_old(app, self.paths, "solstice"))
        finally:
            win.close()
            win.deleteLater()

    def test_solstices_steam_art_shows_the_icon_it_has(self):
        """The mark drawn into its Steam art is the one in its icon: gold on the left, pale blue on the right, and
        nothing in the middle."""
        from PyQt6.QtCore import QRectF
        from PyQt6.QtGui import QColor, QImage, QPainter
        from deckhand import artwork
        icon = artwork.logo("solstice").scaled(512, 512)
        drawn = QImage(512, 512, QImage.Format.Format_ARGB32)
        drawn.fill(QColor("#12151d"))
        p = QPainter(drawn)
        artwork.draw_solstice_mark(p, QRectF(0, 0, 512, 512))
        p.end()
        for x, y in ((108, 256), (404, 256), (256, 256), (256, 60), (180, 372), (332, 372), (256, 480)):
            a, b = icon.pixelColor(x, y), drawn.pixelColor(x, y)
            self.assertLess(max(abs(a.red() - b.red()), abs(a.green() - b.green()), abs(a.blue() - b.blue())), 12,
                            f"at {x}, {y}: {a.name()} in the icon, {b.name()} in the art")

    def test_menu_entries_get_their_real_description_at_startup(self):
        from deckhand import app as app_mod, streaming
        svc = streaming.service("amazon-luna")  # a browser service: Deckhand's own entry stays
        launcher = streaming.write_launcher(svc, self.paths, set())
        app = core.App(id="stream-amazon-luna", name=svc.name, exe=str(launcher), prefix="", runtime_name="",
                       runtime_kind="", runtime_path="", launcher=str(launcher), kind="stream")
        core.Library(self.paths).upsert(app)
        entry = core.desktop_entry_path(app)
        entry.parent.mkdir(parents=True, exist_ok=True)
        entry.write_text('[Desktop Entry]\nType=Application\nName=Amazon Luna\n'
                         'Comment=Windows program installed with Deckhand\nExec=x\n')
        win = app_mod.MainWindow(self.paths, use_nav=False, check_updates=False)
        try:
            self.assertIn(f"Comment={svc.blurb}", entry.read_text())
        finally:
            win.close()
            win.deleteLater()

    def test_a_service_already_in_steam_is_shown_and_not_added_twice(self):
        vdf = self.steam / "userdata/12345/config/shortcuts.vdf"
        vdf.write_bytes(core.vdf_dumps({"shortcuts": {"0": {
            "appid": 7, "AppName": "Xbox Cloud Gaming", "Exe": '"flatpak"',
            "LaunchOptions": "run com.microsoft.Edge --kiosk https://www.xbox.com/play"}}}))
        self.win.show_streaming()
        page = self.win.streaming
        self.assertIn("added outside Deckhand", page.list.item(0).text())
        self.answers = [0]  # Keep what I have
        page._activate(page.list.item(0))
        self.pump(10)
        self.assertEqual(self.asked[-1], "Xbox Cloud Gaming")
        self.assertEqual(len(core.steam_shortcuts([self.steam])), 1)
        self.assertEqual(core.Library(self.paths).load(), [])

    def test_installing_something_steam_already_has_warns(self):
        self._protondb_offline()
        vdf = self.steam / "userdata/12345/config/shortcuts.vdf"
        vdf.write_bytes(core.vdf_dumps({"shortcuts": {"0": {"appid": 7, "AppName": "Cool Game", "Exe": '"/x.exe"'}}}))
        texts = []
        from deckhand.widgets import Sheet
        Sheet.ask = staticmethod(lambda parent, title, text="", *a, **k: (texts.append(text), 1)[1])
        self.win.confirm_install(self.add_installer("Cool Game Setup.exe", 10))
        self.assertIn("already has “Cool Game”", texts[-1])

    def test_addons_page_lists_the_add_ons_with_their_status(self):
        from deckhand import addons
        self.win.go_home()
        self.win.switch_section("addons")
        page = self.win.addons
        self.assertIs(self.win.stack.currentWidget(), page)
        ids = [a.id for a in addons.ADDONS]
        self.assertNotIn("emudeck", ids)  # (Arcadia replaces both)
        self.assertNotIn("retrodeck", ids)
        self.assertEqual(page.list.item(0).text(), "Make games run")  # (a heading, then its tools)
        self.assertIn("Decky Loader", self.item(page, "decky").text())
        self.assertIn("Not installed", self.item(page, "decky").text())
        # Ways to get games are under Games, the sister app first.
        self.win.switch_section("stores")
        games = self.win.stores
        self.assertEqual(games.list.item(0).text(), "Retro games")
        self.assertIn("Arcadia", games.list.item(1).text())
        self.assertEqual(games.list.currentRow(), 1)  # (the first row you can pick, never a heading)
        for a in addons.ADDONS:  # each add-on is listed once, in its own section
            page_of = games if a.section == "stores" else page
            self.assertIn(a.name, self.item(page_of, a.id).text())

    # ── installing everything from Game Mode ─────────────────────────

    def _decky_fakes(self, password_unset=False, accepts="right", installed=False, removes=False):
        """Decky's installer and the checks around it replaced; returns the list of run_decky() calls."""
        from unittest import mock
        from deckhand import addons
        from deckhand.widgets import Sheet
        os.environ["XDG_CURRENT_DESKTOP"] = "gamescope"  # Game Mode
        loader = self.home / "homebrew/services/PluginLoader"
        if installed:
            loader.parent.mkdir(parents=True)
            loader.write_text("")
        calls = []

        def fake_run(script, option, password, temporary, on_event=None, log=None):
            calls.append((option, password, temporary))
            if removes:
                loader.unlink()
            else:
                loader.parent.mkdir(parents=True, exist_ok=True)
                loader.write_text("")
            return 0, []

        for target, value in ((addons, {"admin_password_unset": lambda user="deck": password_unset,
                                        "sudo_accepts": lambda pw: pw == accepts,
                                        "fetch_decky_installer": lambda d, fetch=None: Path("decky.sh"),
                                        "run_decky": fake_run}),):
            for name, fn in value.items():
                patcher = mock.patch.object(target, name, fn)
                patcher.start()
                self.addCleanup(patcher.stop)
        orig = Sheet.ask_text
        self.passwords = []
        Sheet.ask_text = staticmethod(lambda parent, title, *a, **k: (
            self.asked.append(title), (0, self.passwords.pop(0)) if self.passwords else (1, ""))[1])
        self.addCleanup(lambda: setattr(Sheet, "ask_text", orig))
        return calls

    def _decky_text(self, page):
        return self.item(page, "decky").text()  # (the rows are rebuilt on refresh)

    def _let_it_finish(self):
        self.wait_for(lambda: not self.win.workers)  # (a window must not go away under a running install)

    def _decky_row(self):
        self.win.go_home()
        self.win.switch_section("addons")
        page = self.win.addons
        return page, self.item(page, "decky")

    def test_decky_installs_from_game_mode_with_the_admin_password(self):
        calls = self._decky_fakes()
        page, row = self._decky_row()
        self.passwords = ["wrong", "right"]  # the first is refused, the second taken
        self.answers = [0]  # Install
        page._activate(row)
        self.wait_for(lambda: calls)
        self.assertEqual(calls, [("release", "right", False)])
        self.assertEqual(self.asked.count("Admin password"), 2)
        self.assertNotIn("Switch to Desktop Mode", self.asked)
        self.wait_for(lambda: "Decky Loader is ready" in self.asked)
        self._let_it_finish()
        self.assertIn("Installed", self._decky_text(page))

    def test_with_no_admin_password_the_temporary_one_is_offered(self):
        calls = self._decky_fakes(password_unset=True)
        page, row = self._decky_row()
        self.answers = [0, 0]  # Install; Continue (use the temporary password)
        page._activate(row)
        self.wait_for(lambda: calls)
        self.assertEqual(calls, [("release", "Decky!", True)])
        self.assertIn("No admin password yet", self.asked)
        self.assertNotIn("Admin password", self.asked)  # (nothing to type)
        self._let_it_finish()

    def test_declining_the_temporary_password_stops_before_anything_runs(self):
        calls = self._decky_fakes(password_unset=True)
        page, row = self._decky_row()
        self.answers = [0, 1]  # Install; Cancel
        page._activate(row)
        self.pump(10)
        self.assertEqual(calls, [])

    def test_cancelling_the_password_runs_nothing(self):
        calls = self._decky_fakes()
        page, row = self._decky_row()
        self.passwords = []  # (the stand-in answers "Cancel" when it is asked)
        self.answers = [0]
        page._activate(row)
        self.pump(10)
        self.assertEqual(calls, [])

    def test_three_wrong_passwords_give_up(self):
        calls = self._decky_fakes()
        page, row = self._decky_row()
        self.passwords = ["a", "b", "c"]
        self.answers = [0]
        page._activate(row)
        self.pump(10)
        self.assertEqual(calls, [])
        self.assertEqual(self.asked.count("Admin password"), 4)  # three tries, then the closing message

    def test_the_prerelease_can_be_chosen(self):
        calls = self._decky_fakes(password_unset=True)
        page, row = self._decky_row()
        self.answers = [1, 0]  # Install the prerelease; Continue
        page._activate(row)
        self.wait_for(lambda: calls)
        self.assertEqual(calls[0][0], "prerelease")
        self._let_it_finish()

    def test_decky_can_be_updated_and_uninstalled_from_game_mode(self):
        calls = self._decky_fakes(password_unset=True, installed=True, removes=True)
        page, row = self._decky_row()
        self.assertIn("Installed", row.text())
        self.answers = [2, 0]  # Uninstall; Continue
        page._activate(row)
        self.wait_for(lambda: calls)
        self.assertEqual(calls[0][0], "uninstall decky loader")
        self._let_it_finish()
        self.assertIn("Not installed", self._decky_text(page))

    def test_wiping_decky_asks_again_first(self):
        calls = self._decky_fakes(password_unset=True, installed=True)
        page, row = self._decky_row()
        self.answers = [3, 1]  # Wipe it; Keep it
        page._activate(row)
        self.pump(10)
        self.assertEqual(calls, [])
        self.assertIn("Wipe Decky Loader?", self.asked)

    def test_a_desktop_tool_installed_in_game_mode_is_added_to_steam(self):
        self._fake_flatpak()
        os.environ["XDG_CURRENT_DESKTOP"] = "gamescope"
        self.win.go_home()
        self.win.switch_section("addons")
        page = self.win.addons
        page.installed = set()  # (what the background check found: nothing)
        self.answers = [0]  # Install
        page._activate(self.item(page, "protonup-qt"))
        self.wait_for(lambda: any(a.id == "addon-protonup-qt" for a in core.Library(self.paths).load()))
        self.assertTrue(core.steam_shortcuts([self.steam]))  # openable from Game Mode

    def test_a_desktop_tool_installed_on_the_desktop_stays_in_the_app_menu(self):
        self._fake_flatpak()
        for key in ("SteamGamepadUI", "XDG_CURRENT_DESKTOP", "GAMESCOPE_WAYLAND_DISPLAY"):
            os.environ.pop(key, None)
        self.win.go_home()
        self.win.switch_section("addons")
        page = self.win.addons
        page.installed = set()
        self.answers = [0]
        page._activate(self.item(page, "protonup-qt"))
        self.wait_for(lambda: "net.davidotek.pupgui2" in (self.tmp / "fp.db").read_text())
        self.wait_for(lambda: not self.win.workers)
        self.assertEqual(core.steam_shortcuts([self.steam]), [])

    # ── Deckhand puts itself in Steam, once ──────────────────────────

    def _auto_add_fakes(self, exe=True, result=(123456, "live"), already=0):
        from unittest import mock
        from deckhand import app as app_mod
        fake_exe = self.tmp / "deckhand-bin"
        fake_exe.write_text("")
        calls = []
        for target, name, value in ((app_mod.start, "self_exe", lambda: fake_exe if exe else None),
                                    (core, "add_shortcut", lambda *a, **k: (calls.append(a), result)[1]),
                                    (core, "find_shortcut", lambda *a, **k: already)):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        return calls

    def test_deckhand_adds_itself_to_steam_the_first_time_and_only_then(self):
        calls = self._auto_add_fakes()
        self.win.auto_add_self_to_steam()
        self.wait_for(lambda: self.paths.state().get("self_auto_added"))
        self._let_it_finish()
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], "Deckhand")
        self.win.auto_add_self_to_steam()  # (the next start: it was added once; if removed since, it stays removed)
        self._let_it_finish()
        self.assertEqual(len(calls), 1)

    def test_it_does_nothing_when_deckhand_is_already_in_steam(self):
        calls = self._auto_add_fakes(already=777)
        self.win.auto_add_self_to_steam()
        self.pump(10)
        self.assertEqual(calls, [])
        self.assertTrue(self.paths.state().get("self_auto_added"))  # (so it never tries later either)

    def test_it_does_nothing_when_run_from_source(self):
        calls = self._auto_add_fakes(exe=False)
        self.win.auto_add_self_to_steam()
        self.pump(10)
        self.assertEqual(calls, [])
        self.assertFalse(self.paths.state().get("self_auto_added"))

    def test_if_steam_does_not_answer_it_tries_again_next_time(self):
        calls = self._auto_add_fakes(result=(0, "unavailable"))
        self.win.auto_add_self_to_steam()
        self.wait_for(lambda: calls)
        self._let_it_finish()
        self.assertFalse(self.paths.state().get("self_auto_added"))
        calls.clear()
        self.win.auto_add_self_to_steam()
        self.wait_for(lambda: calls)  # asked again
        self._let_it_finish()

    def test_a_hand_off_to_a_running_steam_is_remembered_so_it_is_not_sent_twice(self):
        calls = self._auto_add_fakes(result=(123456, "requested"))
        self.win.auto_add_self_to_steam()
        self.wait_for(lambda: self.paths.state().get("self_auto_added"))
        self._let_it_finish()
        self.assertTrue(self.paths.state().get("self_steam_requested_at"))
        self.win.auto_add_self_to_steam()
        self._let_it_finish()
        self.assertEqual(len(calls), 1)

    def test_the_quiet_startup_jobs_are_scheduled_in_a_normal_window(self):
        from deckhand import app as app_mod
        w = app_mod.MainWindow(self.paths)
        try:
            self.assertEqual(len(w.startup_timers), 5)
            self.assertTrue(all(t.isActive() and t.isSingleShot() for t in w.startup_timers))
            self.assertEqual(sorted(t.interval() for t in w.startup_timers), [1200, 2000, 2500, 3500, 4000])
        finally:
            for t in w.startup_timers:
                t.stop()
            w.close()

    # ── the on-screen keyboard (Game Mode has no other) ──────────────

    def _game_mode(self):
        os.environ["XDG_CURRENT_DESKTOP"] = "gamescope"

    def _own_keyboard(self):
        os.environ["DECKHAND_OSK"] = "1"  # Deckhand's own keyboard instead of Steam's (the fallback)

    def _keyboard(self):
        from PyQt6.QtWidgets import QLineEdit
        from deckhand.osk import OnScreenKeyboard
        field = QLineEdit()
        kb = OnScreenKeyboard(field)
        kb.show()
        self.addCleanup(kb.close)
        return kb, field

    def test_the_keyboard_types_deletes_and_spaces(self):
        kb, field = self._keyboard()
        for ch in "ab1":
            kb.type(ch)
        kb.space()
        kb.type("c")
        self.assertEqual(field.text(), "ab1 c")
        kb.backspace()
        kb.backspace()
        self.assertEqual(field.text(), "ab1")

    def test_shift_is_for_one_letter_and_leaves_digits_and_symbols_alone(self):
        kb, field = self._keyboard()
        kb.toggle_shift()
        self.assertTrue(kb.shift_key.isChecked())
        self.assertEqual(next(b for b in kb.keys if b.accessibleName() == "q").text(), "Q")  # (the keys show it)
        kb.type("q")
        kb.type("w")
        kb.toggle_shift()
        kb.type("5")
        self.assertEqual(field.text(), "Qw5")
        self.assertEqual(next(b for b in kb.keys if b.accessibleName() == "q").text(), "q")

    def test_every_symbol_has_a_key_that_shows_it(self):
        from deckhand.osk import ROWS
        kb, _field = self._keyboard()
        shown = {b.text().replace("&&", "&") for b in kb.keys}
        for ch in "".join(ROWS):
            self.assertIn(ch, shown, f"no key shows {ch!r}")
        # Qt reads a lone "&" in a button's text as a shortcut marker and draws nothing: the key must hold "&&".
        amp = next(b for b in kb.keys if b.accessibleName() == "&")
        self.assertEqual(amp.text(), "&&")

    def test_the_controller_buttons_work_the_keyboard(self):
        kb, field = self._keyboard()
        kb.type("a")
        kb.type("b")
        done = []
        kb.done.connect(lambda: done.append(1))
        self.assertTrue(kb.handle("b"))      # B deletes
        self.assertEqual(field.text(), "a")
        self.assertTrue(kb.handle("x"))      # X is space
        self.assertEqual(field.text(), "a ")
        self.assertTrue(kb.handle("y"))      # Y is shift
        self.assertTrue(kb.shift)
        self.assertTrue(kb.handle("start"))  # ☰ is done
        self.assertTrue(kb.handle("select"))
        self.assertEqual(len(done), 2)
        self.assertFalse(kb.handle("a"))     # A is the focused key's own press; the d-pad is the navigation's
        self.assertFalse(kb.handle("lb"))

    def test_every_key_can_be_reached_with_the_dpad_alone(self):
        from deckhand import nav
        kb, _field = self._keyboard()
        self.pump()
        rects = {b: nav._grect(b) for b in kb.keys}
        seen, stack = {kb.keys[0]}, [kb.keys[0]]
        while stack:
            cur = stack.pop()
            for d in ("up", "down", "left", "right"):
                tgt = nav.nearest(rects[cur], [(b, r) for b, r in rects.items() if b is not cur], d)
                if tgt is not None and tgt not in seen:
                    seen.add(tgt)
                    stack.append(tgt)
        self.assertEqual(len(seen), len(kb.keys), [b.text() for b in kb.keys if b not in seen])

    def test_a_text_dialog_shows_deckhands_own_keyboard_only_when_asked_for(self):
        from deckhand.widgets import Sheet
        self._game_mode()
        plain = Sheet(self.win, "Password", "", ("OK", "Cancel"), field="Password", secret=True)
        self.addCleanup(self.delete_later, plain)
        self.assertIsNone(plain.osk)  # (in Game Mode Steam's own keyboard is used: see below)
        self.assertEqual(plain.field.echoMode().name, "Password")
        self._own_keyboard()
        own = Sheet(self.win, "Password", "", ("OK", "Cancel"), field="Password", secret=True)
        self.addCleanup(self.delete_later, own)
        self.assertIsNotNone(own.osk)
        self.assertIsNone(Sheet(self.win, "No field", "", ("OK",)).osk)

    def test_in_a_text_dialog_b_deletes_instead_of_closing_and_start_confirms(self):
        from deckhand.widgets import Sheet
        self._game_mode()
        self._own_keyboard()
        s = Sheet(self.win, "Key", "", ("Save", "Cancel"), field="API key")
        self.addCleanup(self.delete_later, s)
        s.osk.type("a")
        s.osk.type("b")
        Sheet.current = s
        self.addCleanup(lambda: setattr(Sheet, "current", None))
        s._loop = None
        self.win.on_action("b")
        self.assertEqual(s.field.text(), "a")  # B deleted a letter ...
        self.assertEqual(s.choice, -1)         # ... and did not close the dialog
        self.win.on_action("start")
        self.assertEqual(s.choice, 0)          # ☰ chose the main button
        self.assertEqual(s.value, "a")

    def test_a_on_a_text_box_opens_deckhands_own_keyboard_when_asked_for(self):
        from deckhand.widgets import Sheet
        self._game_mode()
        self._own_keyboard()
        field = self.win.pick.name
        field.setText("Old name")
        orig = Sheet.ask_text
        seen = []
        Sheet.ask_text = staticmethod(lambda parent, title, text="", buttons=(), **k: (
            seen.append((title, k.get("value"))), (0, "New name"))[1])
        self.addCleanup(lambda: setattr(Sheet, "ask_text", orig))
        self.win.go(self.win.pick)
        self.pump()
        field.setFocus()
        self.pump()
        self.win.nav.activate()
        self.assertEqual(seen, [("Name in Steam", "Old name")])
        self.assertEqual(field.text(), "New name")

    def test_a_on_a_text_box_just_means_enter_on_the_desktop(self):
        from deckhand.widgets import Sheet
        for key in ("SteamGamepadUI", "XDG_CURRENT_DESKTOP", "GAMESCOPE_WAYLAND_DISPLAY"):
            os.environ.pop(key, None)
        field = self.win.pick.name
        entered = []
        field.returnPressed.connect(lambda: entered.append(1))
        steam_asked = []
        from unittest import mock
        patcher = mock.patch.object(core, "show_steam_keyboard", lambda: steam_asked.append(1))
        patcher.start()
        self.addCleanup(patcher.stop)
        orig = Sheet.ask_text
        Sheet.ask_text = staticmethod(lambda *a, **k: (_ for _ in ()).throw(AssertionError("no keyboard on the desktop")))
        self.addCleanup(lambda: setattr(Sheet, "ask_text", orig))
        self.win.go(self.win.pick)
        self.pump()
        field.setFocus()
        self.pump()
        self.win.nav.activate()
        self.assertEqual(entered, [1])
        self.assertEqual(steam_asked, [])  # (Steam's keyboard is for Game Mode)

    # ── Steam's own keyboard (what Game Mode uses) ───────────────────

    def _steam_keyboard_calls(self):
        from unittest import mock
        calls = []
        patcher = mock.patch.object(core, "open_steam_keyboard", lambda: calls.append(1) or True)
        patcher.start()
        self.addCleanup(patcher.stop)
        return calls

    def test_a_on_a_text_box_asks_steam_for_its_keyboard_in_game_mode(self):
        from PyQt6.QtWidgets import QApplication
        from deckhand.widgets import Sheet
        self._game_mode()
        calls = self._steam_keyboard_calls()
        orig = Sheet.ask_text
        Sheet.ask_text = staticmethod(lambda *a, **k: (_ for _ in ()).throw(AssertionError("no custom keyboard")))
        self.addCleanup(lambda: setattr(Sheet, "ask_text", orig))
        field = self.win.pick.name
        self.win.go(self.win.pick)
        self.pump()
        field.setFocus()
        self.pump()
        self.win.nav.activate()
        self.wait_for(lambda: calls)  # (it is asked for on a thread, so Steam can never hold up the screen)
        self.assertEqual(len(calls), 1)
        self.assertIs(QApplication.focusWidget(), field)  # the keys Steam sends arrive in this box

    def test_a_text_dialog_asks_steam_for_its_keyboard_in_game_mode_but_not_on_the_desktop(self):
        from PyQt6.QtCore import QTimer
        from deckhand.widgets import Sheet
        self._game_mode()
        calls = self._steam_keyboard_calls()
        s = Sheet(self.win, "Admin password", "", ("Continue", "Cancel"), field="Password", secret=True)
        QTimer.singleShot(800, s.reject)
        s.exec()
        self.wait_for(lambda: calls)
        self.assertEqual(len(calls), 1)
        for key in ("SteamGamepadUI", "XDG_CURRENT_DESKTOP", "GAMESCOPE_WAYLAND_DISPLAY"):
            os.environ.pop(key, None)
        calls.clear()
        d = Sheet(self.win, "Admin password", "", ("Continue", "Cancel"), field="Password")
        QTimer.singleShot(800, d.reject)
        d.exec()
        self.pump(10)
        self.assertEqual(calls, [])

    def test_a_dialog_without_a_text_box_never_asks_for_a_keyboard(self):
        from PyQt6.QtCore import QTimer
        from deckhand.widgets import Sheet
        self._game_mode()
        calls = self._steam_keyboard_calls()
        s = Sheet(self.win, "Install?", "", ("Install", "Cancel"))
        QTimer.singleShot(600, s.reject)
        s.exec()
        self.pump(10)
        self.assertEqual(calls, [])

    # ── paging, hints and focus memory ───────────────────────────────

    def _addons_list(self):
        self.win.go_home()
        self.win.switch_section("addons")
        page = self.win.addons
        self.pump()
        return page, page.list

    def test_a_long_menu_fits_any_screen_without_buttons_overlapping(self):
        from deckhand.widgets import Sheet
        labels = tuple(f"Choice number {i}" for i in range(11)) + ("Close",)
        for size in ((1280, 763), (949, 556)):  # (a Deck; a desktop scaled 1.35x)
            self.win.resize(*size)
            self.pump()
            sheet = Sheet(self.win, "Menu", "", labels)
            sheet.show()
            self.pump(20)
            rects = [b.geometry().translated(b.parentWidget().mapTo(sheet, b.parentWidget().rect().topLeft()))
                     for b in sheet.buttons]
            for i, a in enumerate(rects):
                for b in rects[i + 1:]:
                    self.assertFalse(a.intersects(b), f"buttons overlap at {size}")
            self.assertTrue(all(sheet.rect().contains(r) for r in rects), f"a button is cut off at {size}")
            sheet.close()
            self.delete_later(sheet)

    def test_the_d_pad_passes_over_headings(self):
        page, lst = self._addons_list()
        lst.setFocus()
        lst.setCurrentItem(self.item(page, "bottles"))  # the last of "Make games run"
        self.pump()
        self.win.nav.move("down")
        self.assertIs(lst.currentItem(), self.item(page, "decky"))  # the first of "Deck tools", over its heading
        self.win.nav.move("up")
        self.assertIs(lst.currentItem(), self.item(page, "bottles"))
        lst.setCurrentRow(1)  # the first row (row 0 is a heading)
        self.win.nav.move("up")
        self.assertEqual(lst.currentRow(), 1)  # (it never lands on the heading: up leaves the list)

    def test_l1_and_r1_page_through_a_long_list_and_stop_at_the_ends(self):
        page, lst = self._addons_list()
        self.assertGreater(lst.count(), 6)
        lst.setCurrentRow(0)
        lst.setFocus()
        self.pump()
        self.win.on_action("rb")
        first = lst.currentRow()
        self.assertGreaterEqual(first, 3)  # more than one row: that is the point
        self.assertLess(first, lst.count())
        self.win.on_action("rb")
        self.assertGreater(lst.currentRow(), first)
        for _ in range(10):
            self.win.on_action("rb")
        self.assertEqual(lst.currentRow(), lst.count() - 1)  # stops at the bottom
        for _ in range(10):
            self.win.on_action("lb")
        self.assertEqual(lst.currentRow(), 1)  # and the top (its first row: row 0 is a heading)

    def test_l1_and_r1_still_page_the_list_when_the_focus_is_elsewhere(self):
        page, lst = self._addons_list()
        lst.setCurrentRow(0)
        self.win.hub.menu_btn.setFocus()  # (not on the list)
        self.pump()
        self.win.on_action("rb")
        self.assertGreaterEqual(lst.currentRow(), 3)

    def test_l1_and_r1_never_change_the_page(self):
        self.win.go_home()
        self.win.switch_section("installed")
        page_before = self.win.stack.currentWidget()
        self.win.on_action("rb")
        self.win.on_action("lb")
        self.assertIs(self.win.stack.currentWidget(), page_before)

    def test_every_screen_advertises_what_works(self):
        pages = {"start": self.win.start, "addons": self.win.addons, "stores": self.win.stores,
                 "streaming": self.win.streaming, "installed": self.win.installed, "browser": self.win.browser}
        for name, page in pages.items():
            self.win.go(page)
            self.pump()
            glyphs = [h[0] for h in page.hints()]
            self.assertEqual(glyphs[0], "A", name)
            self.assertIn("☰", glyphs, f"{name} doesn't mention the menu")
            self.assertTrue(all(callable(h[2]) for h in page.hints()), name)
        self.win.go(self.win.addons)  # long lists say how to page; a page with nothing to page doesn't
        self.pump()
        self.assertIn("LR", [h[0] for h in self.win.addons.hints()])
        self.assertEqual([h[0] for h in self.win.addons.hints()][-1], "☰")  # (☰ stays last)
        self.win.go(self.win.installed)
        self.pump()
        self.assertNotIn("LR", [h[0] for h in self.win.installed.hints()])

    def test_the_menu_button_is_not_offered_in_the_middle_of_an_install_or_update(self):
        self.assertNotIn("☰", [h[0] for h in self.win.progress.hints()])
        self.assertNotIn("☰", [h[0] for h in self.win.updating.hints()])

    def test_it_can_be_switched_off(self):
        calls = self._auto_add_fakes()
        os.environ["DECKHAND_NO_AUTO_STEAM"] = "1"
        self.win.auto_add_self_to_steam()
        self.pump(10)
        self.assertEqual(calls, [])

    def test_stores_page_installs_a_windows_store_under_its_own_name(self):
        from deckhand import stores
        from tests.test_addons import FakeResponse
        self.win.go_home()
        self.win.switch_section("stores")
        page = self.win.stores
        self.assertIs(self.win.stack.currentWidget(), page)
        from deckhand import addons
        rows = [page.list.item(i).text().split("\n")[0] for i in range(page.list.count())]
        expected = []
        for heading, keys in addons.GAMES_LAYOUT:  # every store, under its heading, with the game add-ons
            expected.append(heading)
            for key in keys:
                kind, key_id = key.split(":", 1)
                expected.append(stores.store(key_id).name if kind == "store" else addons.addon(key_id).name)
        self.assertEqual(rows, expected)
        self.assertEqual(sorted(k for _h, ks in addons.GAMES_LAYOUT for k in ks if k.startswith("store:")),
                         sorted(f"store:{s.id}" for s in stores.STORES))
        row = rows.index("Battle.net")
        self.assertIn("Not installed", page.list.item(row).text())
        self.shot("stores")
        orig = stores.updater._open
        stores.updater._open = lambda url, timeout, headers=None: FakeResponse(b"MZ" + b"\0" * 100)
        try:
            self.answers = [0]  # Download and install
            page._activate(page.list.item(row))
            self.assertEqual(self.asked[-1], "Install Battle.net?")
            self.wait_for(lambda: self.win.stack.currentWidget() is self.win.done)
        finally:
            stores.updater._open = orig
        self.assertEqual(self.win.progress.heading.text(), "Installing Battle.net")
        self.assertIn("Battle.net is in your Steam library", self.win.done.heading.text())
        app = core.Library(self.paths).load()[0]
        installer = stores.download_path(stores.store("battlenet"), self.paths)
        self.assertEqual((app.kind, app.name, app.installer), ("program", "Battle.net", str(installer)))
        self.assertTrue(core.in_steam(app, [self.steam]))
        self.assertFalse(installer.exists())  # Deckhand's own download: deleted once installed
        self.assertFalse(self.win.done.delete_btn.isVisible())
        self.win.show_stores()
        self.assertIn("Installed  ·  In Steam", page.list.item(row).text())
        self.answers = [1]  # Close (the other choice: Uninstall)
        page._activate(page.list.item(row))
        self.assertEqual(self.asked[-1], "Battle.net")
        self.assertEqual(len(core.Library(self.paths).load()), 1)

    def test_a_cancelled_store_install_leaves_no_download(self):
        from deckhand import stores
        from tests.test_addons import FakeResponse
        os.environ["FAKE_SLEEP"] = "3"
        orig = stores.updater._open
        stores.updater._open = lambda url, timeout, headers=None: FakeResponse(b"MZ" + b"\0" * 100)
        try:
            self.win.show_stores()
            self.answers = [0]  # Download and install
            self.win.stores._activate(self.item(self.win.stores, "ea"))  # EA app
            self.wait_for(lambda: "installer" in self.win.progress.status.text())
        finally:
            stores.updater._open = orig
        self.assertEqual(self.win.progress.heading.text(), "Installing EA app")
        installer = stores.download_path(stores.store("ea"), self.paths)
        self.assertTrue(installer.exists())
        self.answers = [1]  # Cancel install
        self.win.cancel_install()
        self.wait_for(lambda: self.win.thread is None)
        self.assertFalse(installer.exists())
        self.assertEqual(core.Library(self.paths).load(), [])

    def test_a_failed_store_download_is_explained(self):
        from deckhand import stores

        def unreachable(url, timeout, headers=None):
            raise stores.updater.UpdateError("HTTP 503 for " + url)

        orig = stores.updater._open
        stores.updater._open = unreachable
        try:
            self.win.show_stores()
            page = self.win.stores
            self.answers = [0, 0]  # Download and install; Close
            page._activate(self.item(page, "battlenet"))
            self.wait_for(lambda: self.asked[-1] == "Couldn't set up Battle.net")
        finally:
            stores.updater._open = orig
        self.assertIs(self.win.stack.currentWidget(), page)
        self.assertEqual(core.Library(self.paths).load(), [])

    def test_stores_page_adds_heroic_and_removes_it_again(self):
        from tests.test_streaming import FAKE_FLATPAK
        bindir = self.tmp / "flatpak-bin"
        bindir.mkdir()
        (bindir / "flatpak").write_text(FAKE_FLATPAK)
        (bindir / "flatpak").chmod(0o755)
        os.environ.update(PATH=f"{bindir}:{os.environ['PATH']}", FAKE_FLATPAK_LOG=str(self.tmp / "fp.log"),
                          FAKE_FLATPAK_DB=str(self.tmp / "fp.db"))
        self.win.show_stores()
        page = self.win.stores
        self.wait_for(lambda: page.installed is not None)
        self.assertIn("Not added yet  ·  installs from Flathub", self.item(page, "heroic").text())
        self.answers = [0]  # Add to Steam
        page._activate(self.item(page, "heroic"))
        self.assertEqual(self.asked[-1], "Add Heroic Games Launcher to Steam?")
        self.wait_for(lambda: "In Steam  ·  app installed ✓" in self.item(page, "heroic").text())
        app = core.Library(self.paths).load()[0]
        self.assertEqual(app.kind, "store")
        self.assertTrue(app.artwork)
        self.win.go_home()
        self.assertTrue(self.win.home.manage_btn.isVisible())
        self.win.show_stores()
        self.answers = [0, 0]  # Uninstall; Uninstall (confirm)
        page._activate(self.item(page, "heroic"))
        self.assertEqual(self.asked[-1], "Uninstall Heroic Games Launcher?")
        self.wait_for(lambda: core.Library(self.paths).load() == [])
        self.assertEqual(core.steam_shortcuts([self.steam]), [])
        self.wait_for(lambda: "Not added yet" in self.item(page, "heroic").text())

    def use_fake_flatpak(self):
        from tests.test_streaming import FAKE_FLATPAK
        bindir = self.tmp / "flatpak-bin"
        bindir.mkdir()
        (bindir / "flatpak").write_text(FAKE_FLATPAK)
        (bindir / "flatpak").chmod(0o755)
        os.environ.update(PATH=f"{bindir}:{os.environ['PATH']}", FAKE_FLATPAK_LOG=str(self.tmp / "fp.log"),
                          FAKE_FLATPAK_DB=str(self.tmp / "fp.db"))

    def test_addons_page_installs_flathub_apps_and_ge_proton(self):
        import hashlib
        import json
        from deckhand import proton, updater
        from tests.test_addons import FakeResponse
        from tests.test_proton import ge_tarball
        self.use_fake_flatpak()
        self.win.show_addons()
        page = self.win.addons
        self.wait_for(lambda: page.installed is not None)

        def item(key):  # (looked up again each time: the rows are rebuilt when the page refreshes)
            return self.item(page, key)
        discord, flatseal, ge = "discord", "flatseal", "ge-proton"
        self.assertIn("Not installed", item(discord).text())
        # A Game Mode app: installed and added to Steam.
        self.answers = [0]  # Install
        page._activate(item(discord))
        self.assertEqual(self.asked[-1], "Install Discord?")
        self.wait_for(lambda: "Installed  ·  Updated just now  ·  In Steam" in item(discord).text())
        # A Desktop Mode tool: installed only.
        self.answers = [0]
        page._activate(item(flatseal))
        self.wait_for(lambda: not self.win.busy_with_quietly("addon") and page.installed is not None
                      and "Not installed" not in item(flatseal).text())
        self.assertEqual([a.id for a in core.Library(self.paths).load()], ["addon-discord"])
        # Uninstalling Discord removes its shortcut and the app.
        self.answers = [2, 0]  # Uninstall; Uninstall (confirm)
        page._activate(item(discord))
        self.assertEqual(self.asked[-1], "Uninstall Discord?")
        self.wait_for(lambda: page.installed is not None and "Not installed" in item(discord).text())
        self.assertEqual(core.Library(self.paths).load(), [])
        self.assertEqual(core.steam_shortcuts([self.steam]), [])
        # GE-Proton, from (a faked) GitHub.
        tar = ge_tarball()
        files = {proton.RELEASES_API: json.dumps({"assets": [
                     {"name": "GE-Proton10-99.tar.gz", "browser_download_url": "https://x.invalid/t", "size": len(tar)},
                     {"name": "GE-Proton10-99.sha512sum", "browser_download_url": "https://x.invalid/s"}]}).encode(),
                 "https://x.invalid/t": tar, "https://x.invalid/s": hashlib.sha512(tar).hexdigest().encode()}
        orig = updater._open
        updater._open = lambda url, timeout, headers=None: FakeResponse(files[url])
        try:
            self.assertIn("Installed (GE-Proton9-20)", item(ge).text())
            self.answers = [0]  # Download and install
            page._activate(item(ge))
            self.wait_for(lambda: "Installed (GE-Proton10-99)" in item(ge).text())
            self.assertEqual(self.asked[-1], "Install GE-Proton10-99?")
        finally:
            updater._open = orig

    def test_steamgriddb_key_is_asked_once_and_art_replaces_deckhands(self):
        from deckhand import steamgriddb
        from deckhand.widgets import Sheet
        png = b"\x89PNG\r\n\x1a\nfrom-sgdb"
        looked_up, keys = [], []
        orig_art, orig_check, orig_ask_text = steamgriddb.art, steamgriddb.check_key, Sheet.ask_text
        steamgriddb.art = lambda name, key: (looked_up.append((name, key)), {"p": png, "_hero": png})[1]
        steamgriddb.check_key = lambda key: keys.append(key)
        Sheet.ask_text = staticmethod(lambda parent, title, *a, **k: (self.asked.append(title), (0, "  abc123  "))[1])
        try:
            self.win.start_install(self.add_installer("Cool Game Setup.exe", 10))
            self.wait_for(lambda: self.win.stack.currentWidget() is self.win.done)
            app = core.Library(self.paths).load()[0]
            grid = self.steam / "userdata/12345/config/grid"
            self.assertNotEqual((grid / f"{app.steam_appid}p.png").read_bytes(), png)  # drawn by Deckhand
            self.win.steamgriddb_menu()  # no key yet: asks for one, checks it, then gets art for everything
            self.assertEqual(self.asked[-1], "SteamGridDB art")
            self.wait_for(lambda: keys == ["abc123"])
            self.wait_for(lambda: (grid / f"{app.steam_appid}p.png").read_bytes() == png)
            self.assertEqual(self.paths.state()["steamgriddb_key"], "abc123")
            self.assertEqual(looked_up, [("Cool Game", "abc123")])
            self.assertEqual((grid / f"{app.steam_appid}_hero.png").read_bytes(), png)
            self.assertNotEqual((grid / f"{app.steam_appid}_logo.png").read_bytes(), png)  # none on SGDB: drawn
            self.wait_for(lambda: not self.win.busy_with_quietly("art"))
            app = core.Library(self.paths).load()[0]
            self.assertEqual(len(app.artwork), 4)
            core.uninstall(app, self.paths, roots=[self.steam])
            self.assertEqual(list(grid.iterdir()), [])  # it's ours: removed with the program
        finally:
            steamgriddb.art, steamgriddb.check_key = orig_art, orig_check
            Sheet.ask_text = staticmethod(orig_ask_text)

    def test_free_up_space_deletes_the_safe_leftovers_first(self):
        from deckhand import cleanup
        apps = self.steam / "steamapps"
        (apps / "libraryfolders.vdf").write_text(f'"libraryfolders" {{ "0" {{ "path" "{self.steam}" '
                                                 '"apps" { "100" "1" } } }')
        for kind in ("shadercache", "compatdata"):
            for appid in (100, 555):
                (apps / kind / str(appid)).mkdir(parents=True)
                (apps / kind / str(appid) / "f").write_bytes(b"x" * 2048)
        orig = cleanup.name_games
        cleanup.name_games = lambda items, fetch=None, limit=6: [setattr(i, "name", "Old Game") for i in items]
        texts = []
        from deckhand.widgets import Sheet
        Sheet.ask = staticmethod(lambda parent, title, text="", *a, **k: (texts.append(text), 0)[1])
        try:
            self.win.free_up_space()
            self.wait_for(lambda: not (apps / "shadercache/555").exists())
        finally:
            cleanup.name_games = orig
        self.assertIn("Old Game (2 KB)", texts[0])
        self.assertTrue((apps / "compatdata/555").exists())  # may hold saves: only with "Delete all of it"
        self.assertTrue((apps / "shadercache/100").exists() and (apps / "compatdata/100").exists())

    def test_free_up_space_deletes_only_older_save_backups(self):
        from deckhand import saves
        from deckhand.widgets import Sheet
        folder = saves.backup_dir(self.paths, "Cool Game")
        folder.mkdir(parents=True)
        old1 = folder / "2024-01-01 10.00.00.zip"
        old2 = folder / "2024-01-02 10.00.00.zip"
        newest = folder / "2024-01-03 10.00.00.zip"
        other = saves.backup_dir(self.paths, "Other Game")
        other.mkdir(parents=True)
        single = other / "2024-01-01 10.00.00.zip"
        for p, size in ((old1, 1000), (old2, 1000), (newest, 1000), (single, 200)):
            p.write_bytes(b"x" * size)
        keep = self.paths.prefixes / "cool-game/pfx/keep.sav"
        keep.parent.mkdir(parents=True)
        keep.write_text("saves")
        lib = core.Library(self.paths)
        lib.save([core.App(id="program-cool-game", name="Cool Game", exe=str(self.tmp / "game.exe"),
                           prefix=str(self.paths.prefixes / "cool-game"), runtime_name="", runtime_kind="",
                           runtime_path="", installed_at=time.time())])
        seen = []

        def ask(parent, title, text="", buttons=(), **k):
            seen.append((title, text, buttons, k))
            if title == "Free up space" and any("older save backups" in b for b in buttons):
                return list(buttons).index(next(b for b in buttons if "older save backups" in b))
            return -1

        Sheet.ask = staticmethod(ask)
        self.win.free_up_space()
        self.wait_for(lambda: seen)
        self.wait_for(lambda: not self.win.workers)
        title, text, buttons, _k = seen[0]
        self.assertEqual(title, "Free up space")
        self.assertIn("Deckhand's save backups", text)
        self.assertIn(f"4 backups of 2 programs: {core.human_size(3200)}", text)
        self.assertIn(f"2 backups of 1 program: {core.human_size(2000)}", text)
        self.assertIn("Delete older save backups", buttons[0])
        self.assertEqual(buttons[0], f"Delete older save backups (2 files · {core.human_size(2000)})")
        self.assertEqual(buttons[-1], "Close")
        self.assertEqual(self.win.toast.text(), f"Deleted 2 files — freed {core.human_size(2000)}")
        self.assertFalse(old1.exists())
        self.assertFalse(old2.exists())
        self.assertTrue(newest.exists())
        self.assertTrue(single.exists())  # (a program with one backup is never touched)
        self.assertEqual(keep.read_text(), "saves")  # (saves games keep in their folders stay)
        # Once no older backup is left, the line and its choice go.
        seen.clear()
        self.win.free_up_space()
        self.wait_for(lambda: seen)
        self.wait_for(lambda: not self.win.workers)
        title, text, buttons, _k = seen[0]
        self.assertEqual(title, "Free up space")
        self.assertEqual(buttons, ("Close",))
        self.assertNotIn("save backups", text)
        self.assertTrue(newest.exists() and single.exists())

    def test_remove_duplicate_shortcuts_only_with_steam_closed(self):
        vdf = self.steam / "userdata/12345/config/shortcuts.vdf"
        e = {"appid": 1, "AppName": "Emu", "Exe": '"/emu"', "StartDir": '"/"', "LaunchOptions": ""}
        vdf.write_bytes(core.vdf_dumps({"shortcuts": {"0": e, "1": dict(e), "2": dict(e)}}))
        core.steam_is_running = lambda: True
        self.win.remove_duplicates()
        self.assertEqual(self.asked[-1], "Close Steam first")
        self.assertEqual(len(core.steam_shortcuts([self.steam])), 3)
        core.steam_is_running = lambda: False
        self.answers = [0]  # Remove duplicates
        self.win.remove_duplicates()
        self.assertEqual(self.asked[-1], "Remove duplicate shortcuts?")
        self.assertEqual(len(core.steam_shortcuts([self.steam])), 1)
        self.win.remove_duplicates()
        self.assertEqual(self.asked[-1], "No duplicates")

    def test_install_screen_shows_what_has_been_written(self):
        page = self.win.progress
        inst = self.add_installer("Big Game Setup.exe", 10)
        page.reset(inst)
        page.expected = 4 << 30  # a 4 GB installer
        page.on_status("Running the installer", "installer")
        self.assertIsNotNone(page.meter)
        free = {"v": 100 << 30}
        page.meter = core.WriteMeter([self.home], now=0.0, free=lambda p: free["v"])
        free["v"] -= 1 << 30
        page._show_written(*page.meter.sample(now=10.0))
        self.assertIn("1.0 GB written", page.written.text())
        self.assertIn("about 25%", page.written.text())
        self.assertEqual((page.bar.maximum(), page.bar.value()), (100, 25))
        page.meter.last_growth -= 120  # nothing written for two minutes: probably waiting for the user
        page._show_written(*page.meter.sample(now=11.0))
        self.assertFalse(page.idle.isHidden())
        self.assertIn("waiting for you", page.idle.text())
        page.on_status("Finding the installed program…", "scan")
        self.assertIn("installed", page.written.text())
        self.assertTrue(page.idle.isHidden())
        self.assertEqual(page.bar.maximum(), 0)  # busy again
        page.stop()

    def test_app_icon_is_installed(self):
        from deckhand import app as app_mod
        app_mod.ensure_app_icon()
        for n in (32, 256, 512):
            self.assertTrue((self.home / f".local/share/icons/hicolor/{n}x{n}/apps/deckhand.png").exists(), n)
        self.assertFalse(app_mod.app_icon().isNull())

    def test_long_paths_never_widen_the_window(self):
        deep = self.downloads.joinpath(*[f"A Rather Long Folder Name Number {i}" for i in range(8)])
        deep.mkdir(parents=True)
        inst = deep / "setup.exe"
        inst.write_bytes(b"MZ")
        os.environ["FAKE_SLEEP"] = "1"
        self.win.start_install(inst)
        self.wait_for(lambda: "installer" in self.win.progress.status.text())
        self.pump(10)
        self.assertLessEqual(self.win.width(), 1280)
        cancel = self.win.progress.cancel_btn
        self.assertLessEqual(cancel.mapTo(self.win, cancel.rect().bottomRight()).x(), self.win.width())
        self.assertEqual(self.win.progress.source.text(), str(inst))  # full path kept (and in tooltip)
        self.shot("11-long-path", self.win)
        self.wait_for(lambda: self.win.stack.currentWidget() is self.win.done)

    def test_reinstall_and_low_space_are_mentioned(self):
        self._protondb_offline()
        inst = self.add_installer("Cool Game Setup.exe", 10)
        self.win.start_install(inst)
        self.wait_for(lambda: self.win.stack.currentWidget() is self.win.done)
        texts = []
        from deckhand.widgets import Sheet
        Sheet.ask = staticmethod(lambda parent, title, text="", *a, **k: (texts.append(text), 1)[1])
        self.win.confirm_install(inst)
        self.assertIn("already installed this as Cool Game", texts[-1])
        orig = core.free_space
        core.free_space = lambda p: 5  # bytes
        try:
            self.win.confirm_install(inst)
        finally:
            core.free_space = orig
        self.assertIn("Free space looks tight", texts[-1])

    def test_confirm_install_shows_the_protondb_rating(self):
        from deckhand.widgets import Sheet
        inst = self.add_installer("Cool Game Setup.exe", 10)
        calls = self._protondb_api()
        texts = []
        Sheet.ask = staticmethod(lambda parent, title, text="", *a, **k: (texts.append(text), 1)[1])
        self.assertFalse(self.win.confirm_install(inst))
        self.assertEqual(len(calls), 2)  # (the store search, then ProtonDB's summary)
        self.assertIn("ProtonDB: Gold · 78% of 1,204 reports say it runs well", texts[-1])
        self.assertLess(texts[-1].index("Free space:"), texts[-1].index("ProtonDB:"))  # (under the size)
        # The same installer again: the answer is kept for a week per name, so nothing is looked up twice.
        self.assertFalse(self.win.confirm_install(inst))
        self.assertEqual(len(calls), 2)
        self.assertIn("ProtonDB: Gold · 78% of 1,204 reports say it runs well", texts[-1])

    def test_confirm_install_says_when_protondb_has_no_reports(self):
        from deckhand.widgets import Sheet
        inst = self.add_installer("Quiet Game Setup.exe", 10)
        self._protondb_api(items=[{"type": "app", "id": 7, "name": "Quiet Game"}], summaries={})
        texts = []
        Sheet.ask = staticmethod(lambda parent, title, text="", *a, **k: (texts.append(text), 1)[1])
        self.win.confirm_install(inst)
        self.assertIn("ProtonDB: no reports for this name", texts[-1])

    def test_confirm_install_with_no_store_match_or_offline_shows_no_protondb_line(self):
        from deckhand import updater
        from deckhand.widgets import Sheet
        texts = []
        Sheet.ask = staticmethod(lambda parent, title, text="", *a, **k: (texts.append(text), 1)[1])
        # A store search that matches nothing: no line, and that answer is kept (nothing asked again).
        calls = self._protondb_api(items=[{"type": "app", "id": 1, "name": "Other Game"}])
        inst = self.add_installer("Hidden Gem Setup.exe", 10)
        self.win.confirm_install(inst)
        self.assertNotIn("ProtonDB", texts[-1])
        self.assertEqual(len(calls), 1)
        self.win.confirm_install(inst)
        self.assertEqual(len(calls), 1)
        # Offline: no line and no error, and nothing is kept (it can be looked up again when online).
        orig = updater._open
        updater._open = lambda url, timeout=8.0, headers=None: (_ for _ in ()).throw(
            updater.UpdateError("offline"))
        try:
            self.win.confirm_install(self.add_installer("Another Game Setup.exe", 10))
        finally:
            updater._open = orig
        self.assertNotIn("ProtonDB", texts[-1])
        self.assertEqual(self.paths.state().get("protondb", {}).get("another game"), None)  # (not kept)

    def test_the_sheet_waits_no_more_than_about_two_seconds_for_protondb(self):
        import threading
        from deckhand import updater
        from deckhand.widgets import Sheet
        texts = []
        Sheet.ask = staticmethod(lambda parent, title, text="", *a, **k: (texts.append(text), 1)[1])
        release = threading.Event()
        orig = updater.fetch
        updater.fetch = lambda url, *a, **k: (release.wait(10), b'{"total": 0, "items": []}')[1]
        try:
            started = time.monotonic()
            self.win.confirm_install(self.add_installer("Slow Game Setup.exe", 10))
            waited = time.monotonic() - started
        finally:
            updater.fetch = orig
            release.set()
        self.assertLess(waited, 3.0)  # (about two seconds, not the whole lookup)
        self.assertNotIn("ProtonDB", texts[-1])
        self.wait_for(lambda: not self.win.workers)  # (the lookup finishes in the background)

    def test_leaving_the_pick_screen_asks_first(self):
        os.environ["FAKE_NOTHING"] = "1"
        self.win.start_install(self.add_installer("Tool.exe", 10))
        self.wait_for(lambda: self.win.stack.currentWidget() is self.win.pick)
        prefix = self.win.pending.compat_dir
        self.answers = [1]  # Keep
        self.win.pick.back()
        self.assertTrue(prefix.exists())
        self.assertIs(self.win.stack.currentWidget(), self.win.pick)
        self.answers = [0]  # Delete it
        self.win.pick.back()
        self.assertFalse(prefix.exists())
        self.assertIs(self.win.stack.currentWidget(), self.win.home)

    def test_the_menu_never_leaves_an_install_behind(self):
        from deckhand import updater
        look_again = 2  # ☰ Menu → Look for installers again
        os.environ.update(FAKE_NOTHING="1", FAKE_SLEEP="1")
        self.win.start_install(self.add_installer("Tool.exe", 10))
        self.answers = [look_again]
        self.win.open_menu()  # while the installer runs: Cancel and "Installer is done" must stay in reach
        during = self.win.stack.currentWidget()
        self.wait_for(lambda: self.win.pending is not None)
        self.assertIs(during, self.win.progress)
        self.assertIs(self.win.stack.currentWidget(), self.win.pick)
        pending = self.win.pending
        self.answers = [look_again]
        self.win.open_menu()
        self.assertIs(self.win.stack.currentWidget(), self.win.pick)
        # An update, or another installer handed over by Open With, waits until this one is finished.
        orig = updater.self_path
        updater.self_path = lambda: self.tmp / "deckhand"
        try:
            self.win.update_info = updater.Update("9.0.0", "http://localhost:9/x", "0" * 64)
            self.win.start_updates(["deckhand"])
        finally:
            updater.self_path = orig
        self.win.open_files([str(self.add_installer("Other Setup.exe", 10))])
        self.assertIs(self.win.stack.currentWidget(), self.win.pick)
        self.assertIsNone(self.win.update_thread)
        self.assertIsNone(self.win.thread)
        self.assertIs(self.win.pending, pending)

    def test_the_look_switches_between_dusk_and_cloud_and_is_remembered(self):
        from deckhand import theme
        self.assertEqual(theme.SCHEME, "dusk")
        try:
            self.win.switch_look()
            self.assertEqual((theme.SCHEME, theme.BG), ("cloud", theme.SCHEMES["cloud"]["BG"]))
            self.assertEqual(self.win.paths.state()["look"], "cloud")
            self.assertIn(theme.SCHEMES["cloud"]["ACCENT"], self.qapp.styleSheet())
        finally:
            theme.use("dusk")
            self.qapp.setStyleSheet(theme.STYLE)

    def test_a_program_picked_outside_the_install_keeps_its_folder(self):
        os.environ["FAKE_NOTHING"] = "1"
        own = self.home / "Emulation/roms/windows/Portable Game"  # the user's, from before the install
        own.mkdir(parents=True)
        (own / "game.exe").write_bytes(b"MZ")
        self.win.start_install(self.add_installer("Tool.exe", 10))
        self.wait_for(lambda: self.win.stack.currentWidget() is self.win.pick)
        self.win.finish_install(own / "game.exe", "Portable Game")  # Browse… → Home
        self.wait_for(lambda: self.win.stack.currentWidget() is self.win.done)
        self.win.refresh_launchers()  # (what every start does)
        app = core.Library(self.paths).load()[0]
        self.assertEqual(app.extra_dirs, [])
        core.uninstall(app, self.paths, roots=[self.steam])
        self.assertTrue((own / "game.exe").is_file())

    def test_sheet_is_an_overlay_that_confines_focus(self):
        from deckhand.widgets import Sheet
        self.win.go_home()
        results = []

        def answer():
            sheet = Sheet.current
            results.append(sheet is not None and sheet.parent() is self.win)
            results.append(self.win.centralWidget().isEnabled())  # everything behind is disabled
            if sheet is None:
                return
            sheet.buttons[0].setFocus()
            self.pump()
            QTest.keyClick(sheet.buttons[0], Qt.Key.Key_Right)  # D-pad moves between the sheet's buttons
            self.pump()
            results.append(QApplication.focusWidget() is sheet.buttons[1])
            QTest.keyClick(sheet.buttons[1], Qt.Key.Key_Escape)  # B closes it
            if Sheet.current is sheet:  # safety net so a failure can't hang the test
                sheet.reject()

        from PyQt6.QtCore import QTimer
        QTimer.singleShot(50, answer)
        choice = self._orig_ask(self.win, "Question", "?", ("One", "Two"))
        self.assertEqual(results, [True, False, True])
        self.assertEqual(choice, -1)
        self.assertIsNone(Sheet.current)
        self.assertTrue(self.win.centralWidget().isEnabled())

    def test_second_launch_hands_installer_to_the_open_window(self):
        from deckhand.app import SingleInstance
        name = f"deckhand-test-{os.getpid()}"
        got = []
        inst = SingleInstance()
        inst.listen(got.append, name=name)
        self.assertTrue(SingleInstance.hand_off(["/home/deck/Downloads/setup.exe"], name=name))
        self.wait_for(lambda: got)
        self.assertEqual(got, [["/home/deck/Downloads/setup.exe"]])
        inst.server.close()
        self.assertFalse(SingleInstance.hand_off(["x"], name=f"{name}-nobody"))

    def test_double_click_picks_once(self):
        from PyQt6.QtTest import QTest
        sub = self.downloads / "Folder"
        sub.mkdir()
        (sub / "inner").mkdir()
        self.win.browse_installers()
        lst = self.win.browser.list
        r = lst.visualItemRect(lst.item(0)).center()
        b, v = Qt.MouseButton.LeftButton, lst.viewport()
        QTest.mousePress(v, b, pos=r)
        QTest.mouseRelease(v, b, pos=r)  # click: opens "Folder"
        QTest.mouseDClick(v, b, pos=r)   # the double-click lands on "Up one folder" now
        QTest.mouseRelease(v, b, pos=r)
        self.pump()
        self.assertEqual(self.win.browser.cwd, sub)  # not bounced back up (or into "inner")

    def test_the_hub_reaches_every_section_with_the_dpad_and_a_and_b_comes_back(self):
        from deckhand import nav
        from deckhand.pages.hub import SECTIONS
        win = self.win
        win.go_hub()
        self.pump()
        self.assertEqual(list(win.hub.cards), [k for k, *_ in SECTIONS])
        pages = {"start": win.start, "install": win.home, "stores": win.stores, "stream": win.streaming,
                 "addons": win.addons, "installed": win.installed}
        for key, card in win.hub.cards.items():
            win.go_hub()
            self.pump()
            card.setFocus()
            self.pump()
            win.nav_activate()
            self.wait_for(lambda: win.stack.currentWidget() is pages[key])
            win.on_action("b")
            self.assertIs(win.stack.currentWidget(), win.hub, f"B from {key}")
        # every card can be reached from the first one by D-pad alone
        win.go_hub()
        self.pump()
        seen = {QApplication.focusWidget()}
        for d in ("right", "right", "down", "left", "left", "down"):
            win.nav.move(d)
            seen.add(QApplication.focusWidget())
        self.assertTrue(set(win.hub.cards.values()) <= seen | {win.hub.cards["start"]}, "a card is out of reach")
        for d in ("up", "up", "up", "up"):  # what is above the cards: the versions, then the menu
            win.nav.move(d)
            seen.add(QApplication.focusWidget())
        self.assertIn(win.hub.status, seen)
        self.assertIs(QApplication.focusWidget(), win.hub.menu_btn)
        self.assertGreater(len(nav.focusable(win)), 6)

    def test_the_hub_says_what_is_left_and_starts_where_you_are_needed(self):
        win = self.win
        win.go_hub()
        self.pump()
        self.assertIs(QApplication.focusWidget(), win.hub.cards["start"])  # a new Deck: the checklist first
        self.assertIn("to go", win.hub.cards["start"].detail)
        self.assertIn("free", win.hub.space.text())
        self.assertEqual(win.hub.cards["installed"].detail, "Nothing installed yet")

    def test_no_page_makes_the_window_wider_than_the_deck(self):
        for page in [self.win.stack.widget(i) for i in range(self.win.stack.count())]:
            self.win.go(page)
            self.pump()
            self.assertLessEqual(self.win.minimumSizeHint().width(), 1280, type(page).__name__)
            self.assertLessEqual(self.win.width(), 1280, type(page).__name__)

    def test_each_section_page_wears_its_home_screen_badge(self):
        from deckhand import theme
        from deckhand.pages.hub import SECTIONS
        from deckhand.widgets import Badge
        pages = {"start": self.win.start, "install": self.win.home, "stores": self.win.stores,
                 "stream": self.win.streaming, "addons": self.win.addons, "installed": self.win.installed}
        for i, (key, _title, glyph, _detail) in enumerate(SECTIONS):
            badge = pages[key].findChild(Badge, f"badge-{key}")
            self.assertIsNotNone(badge, key)
            self.assertEqual((badge.glyph, badge.color), (glyph, theme.HUB_TINTS[i]), key)  # same as its card

    def test_there_is_no_sidebar(self):
        from PyQt6.QtWidgets import QFrame
        self.assertIsNone(self.win.findChild(QFrame, "rail"))
        self.assertFalse(hasattr(self.win, "stations"))

    def test_the_hub_cards_fill_the_screen_and_their_words_fit(self):
        from deckhand.pages.hub import SectionCard
        from PyQt6.QtGui import QFontMetrics
        win = self.win
        win.resize(1280, 800)
        win.go_hub()
        self.pump()
        cards = list(win.hub.cards.values())
        page = win.hub
        left = min(c.mapTo(page, c.rect().topLeft()).x() for c in cards)
        right = max(c.mapTo(page, c.rect().topRight()).x() for c in cards)
        bottom = max(c.mapTo(page, c.rect().bottomLeft()).y() for c in cards)
        m = page.layout().contentsMargins()
        self.assertLessEqual(left - m.left(), 2)  # edge to edge across the page
        self.assertGreaterEqual(right, page.width() - m.right() - 3)
        self.assertGreaterEqual(bottom, page.height() - m.bottom() - 3)  # down to the edge: no empty band under them
        for size in (lambda c: c.width(), lambda c: c.height()):  # all the same size (give or take a rounding pixel)
            self.assertLessEqual(max(map(size, cards)) - min(map(size, cards)), 2)
        for card in win.hub.findChildren(SectionCard):
            title, detail = card.fonts()
            room = card.width() - 2 * 30
            self.assertLessEqual(QFontMetrics(title).horizontalAdvance(card.title), room, card.title)
            self.assertLessEqual(QFontMetrics(detail).horizontalAdvance(card.detail), room * 2 - 20, card.detail)

    def test_dialogs_say_what_they_are_about_at_a_glance(self):
        from deckhand.widgets import Sheet, tone_for
        cases = {"Couldn't reach Steam": "warning", "Install failed": "warning", "Close Steam first": "warning",
                 "Install Cool Game?": "question", "Arcadia uninstalled": "success", "You're up to date": "success",
                 "Decky Loader is ready": "success", "Deckhand 9.0 is available": "update", "Menu": "menu",
                 "Nexus Launcher isn't installed": "info", "SteamGridDB art": "info"}
        for title, tone in cases.items():
            self.assertEqual(tone_for(title, ("OK",)), tone, title)
        self.assertEqual(tone_for("Uninstall Arcadia?", ("Uninstall", "Keep"), (0,)), "danger")  # a destructive choice
        s = Sheet(self.win, "Uninstall Arcadia?", "", ("Uninstall", "Keep"), primary=1, danger=(0,))
        self.assertEqual((s.badge.tone, s.badge.glyph), ("danger", "trash"))
        self.assertEqual(Sheet(self.win, "Hello", "", ("OK",), tone="success").badge.tone, "success")  # (or as told)
        s.deleteLater()

    def test_a_dialog_shows_the_controller_buttons_and_they_work(self):
        from deckhand.widgets import Hint, Sheet
        for buttons in (("Install", "Cancel"), ("One", "Two", "Three", "Four", "Five")):  # a question and a menu
            s = Sheet(self.win, "Pick", "", buttons)
            hints = {h.glyph: h for h in s.findChildren(Hint)}
            self.assertEqual(set(hints), {"A", "B"})
            picked = []
            s._pick = lambda i, picked=picked: picked.append(i)
            s.setGeometry(self.win.rect())
            s.show()
            s.buttons[1].setFocus()
            self.pump()
            hints["A"].click()  # A chooses the button the cursor is on
            hints["B"].click()  # B backs out
            self.assertEqual(picked, [1, -1])
            s.hide()
            s.deleteLater()

    def test_notifications_stack_newest_at_the_bottom_three_at_most(self):
        toast = self.win.toast
        for i in range(5):  # a little apart, as they come in real use (each one's slide still running)
            self.win.flash(f"Message {i}", ms=60000)
            end = time.time() + 0.06
            while time.time() < end:
                self.pump()
        end = time.time() + 0.5  # (let the slides finish)
        while time.time() < end:
            self.pump()
        self.assertEqual([n.title.text() for n, _ in toast.notices], ["Message 2", "Message 3", "Message 4"])
        ys = [n.y() for n, _ in toast.notices]
        self.assertEqual(ys, sorted(ys))  # the newest is lowest…
        tops = [n.geometry() for n, _ in toast.notices]
        for a, b in zip(tops, tops[1:]):
            self.assertLessEqual(a.bottom(), b.top())  # …and none covers another
        self.assertLessEqual(tops[-1].bottom(), self.win.height() - self.win.hint_bar.height())  # above the hint bar
        self.win.flash("Couldn't reach Steam — Close Steam and try again", ms=60000)
        n = toast.notices[-1][0]
        self.assertEqual((n.title.text(), n.more.text(), n.badge.tone),
                         ("Couldn't reach Steam", "Close Steam and try again", "warning"))
        self.assertEqual(toast.text(), "Couldn't reach Steam — Close Steam and try again")

    def test_a_notification_goes_away_by_itself(self):
        self.win.flash("Done", ms=50)
        self.wait_for(lambda: not self.win.toast.notices)
        self.assertFalse(self.win.toast.isVisible())

    def test_there_is_no_shoulder_button_section_switching(self):
        before = self.win.stack.currentWidget()
        self.win.on_action("rb")
        self.win.on_action("lb")
        self.assertIs(self.win.stack.currentWidget(), before)

    def test_a_zip_is_unpacked_asked_about_and_cleaned_up(self):
        self._protondb_offline()
        import zipfile
        z = self.downloads / "Cool Game.zip"
        with zipfile.ZipFile(z, "w") as zf:
            zf.writestr("Cool Game/setup.exe", "MZ")
        unpacked = self.paths.downloads / "unpacked"
        self.answers = [2]  # "Cancel" in the install question
        self.assertFalse(self.win.confirm_install(z))
        self.wait_for(lambda: any(t.startswith("Install ") for t in self.asked))
        self.pump()
        self.assertIn("Install Cool Game?", self.asked)
        self.assertEqual(list(unpacked.iterdir()), [])  # cancelled: the unpacked copy is deleted again
        self.assertTrue(z.exists())  # (the archive itself is never touched)

    def test_an_archive_without_a_setup_file_is_explained(self):
        import zipfile
        z = self.downloads / "docs.zip"
        with zipfile.ZipFile(z, "w") as zf:
            zf.writestr("readme.txt", "x")
        self.win.confirm_install(z)
        self.wait_for(lambda: "Couldn't open it" in self.asked)

    def test_drop_download_removes_only_the_unpacked_folder_of_that_archive(self):
        base = self.paths.downloads / "unpacked"
        (base / "A" / "sub").mkdir(parents=True)
        (base / "B").mkdir()
        (base / "A/sub/setup.exe").write_text("MZ")
        self.win.drop_download(base / "A/sub/setup.exe")
        self.assertEqual([p.name for p in base.iterdir()], ["B"])

    def test_sheet_screenshot(self):
        if not self.shots:
            self.skipTest("screenshots only")
        from deckhand.widgets import Sheet
        s = Sheet(self.win, "Install Cool Game?", "/home/deck/Downloads/Cool Game Setup.exe\n\nInstaller: 3.8 GB"
                  "   ·   Free space: 200.1 GB", ("Install", "Cancel"))
        s.show()
        self.pump(10)
        self.shot("7-sheet", self.win)  # the overlay composited over the window
        s.close()

    # ── The Add-ons page's actions for Arcadia and Nexus Launcher: download, open, update, add to Steam, uninstall.
    # Downloads come from faked GitHub releases (tests/test_addons.py).

    def _addons_page(self):
        from deckhand import addons
        from tests.test_addons import (ARCADIA_BODY, NEXUS_BODY, SOLSTICE_BODY, FakeResponse, arcadia_release,
                                       nexus_fetch, solstice_release)
        self.addons = addons
        self._orig = (addons.download_arcadia, addons.download_nexus, addons.download_solstice, addons.open_arcadia,
                      addons.open_nexus, addons.open_solstice)
        self.opened = []
        real_arcadia, real_nexus, real_solstice = (addons.download_arcadia, addons.download_nexus,
                                                   addons.download_solstice)
        addons.download_arcadia = lambda progress=lambda d, t: None, **kw: real_arcadia(
            progress, fetch=lambda url: arcadia_release(), opener=lambda url: FakeResponse(ARCADIA_BODY),
            info=kw.get("info"))
        addons.download_nexus = lambda progress=lambda d, t: None, **kw: real_nexus(
            progress, fetch=nexus_fetch(), opener=lambda url: FakeResponse(NEXUS_BODY), info=kw.get("info"),
            note=kw.get("note", lambda s: None))
        addons.download_solstice = lambda progress=lambda d, t: None, **kw: real_solstice(
            progress, fetch=lambda url: solstice_release(), opener=lambda url: FakeResponse(SOLSTICE_BODY),
            info=kw.get("info"))
        addons.open_arcadia = lambda home=None: self.opened.append("arcadia")
        addons.open_nexus = lambda home=None: self.opened.append("nexus")
        addons.open_solstice = lambda home=None: self.opened.append("solstice")

        def restore():
            (addons.download_arcadia, addons.download_nexus, addons.download_solstice, addons.open_arcadia,
             addons.open_nexus, addons.open_solstice) = self._orig
        self.addCleanup(restore)
        self.win.show_stores()  # (Arcadia, Nexus Launcher and Solstice are ways to get games: listed under Games)
        self.page = self.win.stores

    def _addon_row(self, addon_id):
        return next(self.page.list.item(i) for i in range(self.page.list.count())
                    if self.page.list.item(i).data(Qt.ItemDataRole.UserRole) == addon_id)

    def _choose(self, addon_id, *answers):
        self.answers = list(answers)
        self.page._activate(self._addon_row(addon_id))

    def test_arcadia_download_open_and_uninstall(self):
        self._addons_page()
        self._choose("arcadia", 0)  # Download Arcadia
        self.assertEqual(self.asked[-1], "Arcadia")
        self.wait_for(lambda: self.addons.arcadia_app() is not None and not self.win.workers)
        self.assertTrue(any(a.id == "addon-arcadia" for a in core.Library(self.paths).load()))
        self.assertIn("Installed (0.1.0)", self._addon_row("arcadia").text())
        self._choose("arcadia", 0)  # Open Arcadia
        self.assertEqual(self.opened, ["arcadia"])
        sheet_actions = []
        from deckhand.widgets import Sheet
        Sheet.ask = staticmethod(lambda parent, title, text="", buttons=(), **k: (
            self.asked.append(title), sheet_actions.append(buttons),
            list(buttons).index("Uninstall") if "Uninstall" in buttons else 0)[-1])
        self.page._activate(self._addon_row("arcadia"))
        self.assertIn("Remove from Steam", sheet_actions[0])  # (it's in Steam: Deckhand put it there)
        self.wait_for(lambda: self.addons.arcadia_app() is None and not self.win.workers)
        self.assertFalse(any(a.id == "addon-arcadia" for a in core.Library(self.paths).load()))
        self.assertEqual(core.steam_shortcuts([self.steam]), [])

    def test_arcadia_with_an_update_offers_it_first(self):
        self._addons_page()
        from deckhand import updates
        self._choose("arcadia", 0)
        self.wait_for(lambda: self.addons.arcadia_app() is not None and not self.win.workers)
        self.win.addon_updates["arcadia"] = updates.Found("arcadia", "Arcadia", "0.2.0")
        buttons = []
        from deckhand.widgets import Sheet
        Sheet.ask = staticmethod(lambda parent, title, text="", b=(), **k: (buttons.append((text, b)), -1)[1])
        self.page._activate(self._addon_row("arcadia"))
        text, offered = buttons[0]
        self.assertTrue(text.startswith("Arcadia 0.2.0 is out."))
        self.assertEqual(offered[0], "Update to 0.2.0")

    def test_addons_show_when_they_were_last_updated(self):
        import time as _time
        from deckhand import addons
        self._addons_page()
        self.assertNotIn("Updated ", self._addon_row("arcadia").text())  # (not set up by Deckhand yet)
        self._choose("arcadia", 0)  # Download Arcadia
        self.wait_for(lambda: self.addons.arcadia_app() is not None and not self.win.workers)
        self.assertGreater(addons.updated_at(self.paths, "arcadia"), 0)
        self.assertIn("Updated just now", self._addon_row("arcadia").text())
        addons.remember_updated(self.paths, "arcadia", now=_time.time() - 2 * 86400 - 3600)
        self.page.refresh()
        self.assertIn("Updated 2 days ago", self._addon_row("arcadia").text())
        # Add-ons set up before this was kept show no date until they are updated again.
        self.paths.remember(addons_updated_at={})
        self.page.refresh()
        self.assertNotIn("Updated ", self._addon_row("arcadia").text())
        # Updating through Deckhand records the time at once.
        self.win.addon_updated("decky")
        self.assertGreater(addons.updated_at(self.paths, "decky"), 0)

    def test_streaming_services_show_when_they_were_last_updated(self):
        import time as _time
        from deckhand import addons, core
        lib = core.Library(self.paths)
        lib.save([core.App(id="stream-xbox-cloud", name="Xbox Cloud Gaming", exe=str(self.tmp / "xbox"),
                           prefix="", runtime_name="", runtime_kind="", runtime_path="", kind="stream")])
        addons.remember_updated(self.paths, "xbox-cloud", now=_time.time() - 2 * 86400 - 3600)
        self._fake_flatpak()
        page = self._streaming_page()
        self.assertIn("Updated 2 days ago", page.list.item(self._row(page, "xbox-cloud")).text())

    def _sheet_buttons(self, answer):
        """Answer the next sheet with `answer`, recording the buttons each one offered."""
        from deckhand.widgets import Sheet
        offered = []
        Sheet.ask = staticmethod(lambda parent, title, text="", b=(), **k: (
            self.asked.append(title), offered.append(b), answer)[2])
        return offered

    def _fake_arcadia_update(self, version="0.2.0", fail=None):
        """An Arcadia AppImage on the Deck and its update, from a faked GitHub release: (its file, its new bytes)."""
        import hashlib
        import json
        from deckhand import addons
        from tests.test_addons import FakeResponse
        real = addons.download_arcadia
        body = b"\x7fELF" + b"arcadia " + version.encode()

        def release(_url):
            return json.dumps({"tag_name": f"v{version}", "assets": [
                {"name": addons.ARCADIA_APPIMAGE, "browser_download_url": "https://example.invalid/arcadia",
                 "digest": "sha256:" + hashlib.sha256(body).hexdigest()}]}).encode()

        def fake(progress=lambda d, t: None, **kw):
            if fail is not None:
                raise fail
            return real(progress, fetch=release, opener=lambda _url: FakeResponse(body), info=kw.get("info"),
                        cancelled=kw.get("cancelled", lambda: False))

        addons.download_arcadia = fake
        self.addCleanup(setattr, addons, "download_arcadia", real)
        apps = self.home / "Applications"
        apps.mkdir(parents=True, exist_ok=True)
        appimage = apps / addons.ARCADIA_APPIMAGE
        appimage.write_bytes(b"old arcadia")
        return appimage, body

    def _fake_deckhand_update(self, version="9.0.0", damaged=False):
        """A Deckhand update published on a local HTTP server: (the update, the file it replaces, what it
        installs, the restarts it asked for)."""
        import hashlib
        from deckhand import updater
        from tests.test_update import NEW_APP, Server
        web = self.tmp / "web" / "bin"
        web.mkdir(parents=True, exist_ok=True)
        (web / updater.ASSET).write_bytes(NEW_APP)
        server = Server(self.tmp / "web")
        self.addCleanup(server.close)
        target = self.tmp / "installed" / "deckhand"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"old app")
        self.addCleanup(setattr, updater, "self_path", updater.self_path)
        updater.self_path = lambda: target
        restarted: list[Path] = []
        self.addCleanup(setattr, updater, "restart", updater.restart)
        updater.restart = lambda t, args=None: restarted.append(t)
        sha = "0" * 64 if damaged else hashlib.sha256(NEW_APP).hexdigest()
        update = updater.Update(version, f"{server.url}/bin/{updater.ASSET}", sha, notes="Shiny new things.")
        return update, target, NEW_APP, restarted

    def _fake_nexus_update(self, version="0.5.0", fail=None):
        """A Nexus Launcher AppImage on the Deck and its update, from a faked GitHub release: (its file, new bytes)."""
        import hashlib
        import json
        from deckhand import addons
        from tests.test_addons import FakeResponse
        real = addons.download_nexus
        body = b"\x7fELF" + b"nexus " + version.encode()
        name = f"Nexus-Launcher-{version}-x86_64.AppImage"

        def release(url):
            if url.endswith("/sum"):
                return f"{hashlib.sha512(body).hexdigest()}  {name}\n".encode()
            return json.dumps({"tag_name": f"v{version}", "assets": [
                {"name": name, "browser_download_url": "https://example.invalid/nexus"},
                {"name": name + ".sha512sum", "browser_download_url": "https://example.invalid/sum"}]}).encode()

        def fake(progress=lambda d, t: None, **kw):
            if fail is not None:
                raise fail
            return real(progress, fetch=release, opener=lambda _url: FakeResponse(body), info=kw.get("info"),
                        note=kw.get("note", lambda s: None), cancelled=kw.get("cancelled", lambda: False))

        addons.download_nexus = fake
        self.addCleanup(setattr, addons, "download_nexus", real)
        apps = self.home / "Applications"
        apps.mkdir(parents=True, exist_ok=True)
        appimage = apps / addons.NEXUS_APPIMAGE
        appimage.write_bytes(b"old nexus")
        return appimage, body

    def _fake_solstice_update(self, version="0.1.7"):
        """A Solstice AppImage on the Deck and its update, from a faked GitHub release: (its file, new bytes)."""
        from deckhand import addons
        from tests.test_addons import FakeResponse, solstice_release
        real = addons.download_solstice
        body = b"\x7fELF" + b"solstice " + version.encode()

        def fake(progress=lambda d, t: None, **kw):
            return real(progress, fetch=lambda _url: solstice_release(body, version), opener=lambda _url: FakeResponse(body), info=kw.get("info"),
                        cancelled=kw.get("cancelled", lambda: False))

        addons.download_solstice = fake
        self.addCleanup(setattr, addons, "download_solstice", real)
        apps = self.home / "Applications"
        apps.mkdir(parents=True, exist_ok=True)
        appimage = apps / addons.SOLSTICE_APPIMAGE
        appimage.write_bytes(b"old solstice")
        return appimage, body

    def _fake_ge_proton_update(self, version="GE-Proton10-99"):
        """A GE-Proton update from a faked GitHub release: the folder it lands in (in Steam's compatibility tools)."""
        import hashlib
        import json
        from deckhand import proton
        from tests.test_addons import FakeResponse
        from tests.test_proton import ge_tarball
        tar = ge_tarball(version)
        files = {proton.RELEASES_API: json.dumps({"assets": [
                     {"name": f"{version}.tar.gz", "browser_download_url": "https://x.invalid/t",
                      "size": len(tar)},
                     {"name": f"{version}.sha512sum", "browser_download_url": "https://x.invalid/s"}]}).encode(),
                 "https://x.invalid/t": tar, "https://x.invalid/s": hashlib.sha512(tar).hexdigest().encode()}
        real_latest, real_install = proton.latest, proton.install

        def latest(*_a, **_k):
            return real_latest(files.__getitem__)

        def install(release, roots=None, progress=lambda d, t: None, status=lambda s: None,
                    cancelled=lambda: False):
            return real_install(release, roots, progress=progress, status=status, fetch=files.__getitem__,
                                opener=lambda url: FakeResponse(files[url]), cancelled=cancelled)

        proton.latest, proton.install = latest, install
        self.addCleanup(setattr, proton, "latest", real_latest)
        self.addCleanup(setattr, proton, "install", real_install)
        return self.steam / "compatibilitytools.d" / version

    def _updates(self, **found):
        """These are the versions on the Deck and the updates a check found: id=(have, newest). Shows the Updates page,
        checked just now (so it doesn't check again)."""
        from deckhand import updates, versions
        ids = {k.replace("_", "-"): v for k, v in found.items()}
        self.win.have = {**self.win.have, **{i: have for i, (have, _new) in ids.items()}}
        self.win.addon_updates = {i: updates.Found(i, versions.name(i), new, have) for i, (have, new) in ids.items()
                                  if i != "deckhand" and new != have}
        self.win.have["deckhand"] = core_version()
        state = self.paths.state()
        versions.remember_newest(self.paths, {  # (what a test didn't say itself)
            i: new for i, (_have, new) in {"deckhand": ("", core_version()), **ids}.items()
            if i not in state.get(versions.NEWEST, {}) and i not in state.get(versions.FAILED, {})})
        self.paths.remember(updates_checked_at=time.time())
        self.win.show_updates()
        self.pump()
        return self.win.updates

    def _pills(self):
        """The rows of a running update: id → (its pill, what is under its name)."""
        from deckhand.widgets import PILL_ROLE, SUB_ROLE
        rows = [self.win.updating.list.item(i) for i in range(self.win.updating.list.count())]
        return {r.data(Qt.ItemDataRole.UserRole): (r.data(PILL_ROLE), r.data(SUB_ROLE)) for r in rows}

    def test_the_updates_page_shows_what_is_here_beside_the_newest(self):
        from deckhand import updater, versions
        from deckhand.widgets import COLUMNS_ROLE, HEADING_ROLE, PILL_ROLE
        versions.remember_newest(self.paths, {"arcadia": "0.2.0", "decky": "3.1.10"}, {"nexus": "HTTP 503"})
        self.win.update_info = updater.Update("99.0.0", "https://example.invalid/deckhand", "")
        page = self._updates(arcadia=("0.1.8", "0.2.0"), decky=("3.1.10", "3.1.10"), nexus=("0.5.0", "0.5.0"),
                             battlenet=("2.31", "2.31"))
        rows = [page.list.item(i) for i in range(page.list.count())]
        self.assertEqual([r.text() for r in rows if r.data(HEADING_ROLE)],
                         ["Ready to update", "Not checked", "Up to date", "Update themselves"])
        self.assertEqual(rows[0].data(COLUMNS_ROLE), (("On this Deck", ""), ("Newest", "")))
        said = {r.data(Qt.ItemDataRole.UserRole): ([t for t, _tone in r.data(COLUMNS_ROLE)], r.data(PILL_ROLE))
                for r in rows if not r.data(HEADING_ROLE)}
        self.assertEqual(said["deckhand"], ([core_version(), "99.0.0"], "Update"))
        self.assertEqual(said["arcadia"], (["0.1.8", "0.2.0"], "Update"))
        self.assertEqual(said["decky"], (["3.1.10", "3.1.10"], "Up to date"))
        self.assertEqual(said["nexus"], (["0.5.0", "Couldn't check"], None))
        self.assertEqual(said["battlenet"], (["2.31", "Updates itself"], None))
        self.assertEqual(page.subtitle.text(), "2 updates ready  ·  Checked just now")
        self.assertEqual(page.all_btn.text(), "Update all")
        self.assertIs(QApplication.focusWidget(), page.all_btn)

    def test_one_app_of_the_updates_page(self):
        from deckhand import versions
        from deckhand.widgets import Sheet
        versions.remember_newest(self.paths, {"arcadia": "0.2.0", "decky": "3.1.10", "solstice": "0.1.10"})
        page = self._updates(arcadia=("0.1.8", "0.2.0"), decky=("3.1.9", "3.1.10"), solstice=("0.1.10", "0.1.10"))
        seen, started = [], []
        self.win.start_updates = started.append
        pick = {"answer": 0}
        Sheet.ask = staticmethod(lambda parent, title, text="", b=(), **k: (
            seen.append((title, b, [(w, v) for w, v, _t in k.get("facts", ())])), pick["answer"])[1])
        page._activate(self.item(page, "arcadia"))
        self.assertEqual(seen[-1], ("Arcadia", ("Update to 0.2.0", "Show in Games", "Close"),
                                    [("On this Deck", "0.1.8"), ("Newest", "0.2.0")]))
        self.assertEqual(started, [["arcadia"]])
        page._activate(self.item(page, "solstice"))  # (nothing to update: it leads to where it's managed)
        self.assertEqual(seen[-1][1], ("Show in Games", "Close"))
        self.assertIs(self.win.stack.currentWidget(), self.win.stores)
        self.assertEqual(self.win.stores.list.currentItem().data(Qt.ItemDataRole.UserRole), "solstice")
        # Decky Loader's own installer asks for the admin password: its dialog under Tools does that.
        services = self.home / "homebrew/services"
        services.mkdir(parents=True)
        (services / "PluginLoader").write_text("")
        (services / ".loader.version").write_text("v3.1.9")
        self.win.show_updates()
        answers = [0, -1]
        Sheet.ask = staticmethod(lambda parent, title, text="", b=(), **k: (seen.append((title, b, text)),
                                                                            answers.pop(0))[1])
        page._activate(self.item(page, "decky"))
        self.assertEqual([t for t, *_ in seen[-2:]], ["Decky Loader", "Decky Loader"])
        self.assertIn("Update to the latest release", seen[-1][1])
        self.assertIn("Decky Loader 3.1.10 is out.", seen[-1][2])
        self.assertIs(self.win.stack.currentWidget(), self.win.addons)
        self.assertEqual(started, [["arcadia"]])

    def test_update_all_leaves_out_what_needs_you(self):
        from deckhand import updater, updates
        page = self._updates(decky=("3.1.9", "3.1.10"))
        self.assertFalse(page.all_btn.isVisible())  # (Decky Loader alone: nothing Update all could do)
        self.assertIs(QApplication.focusWidget(), page.list)
        page = self._updates(decky=("3.1.9", "3.1.10"), arcadia=("0.1.8", "0.2.0"))
        self.assertEqual(page.all_btn.text(), "Update now")
        self.win.update_info = updater.Update("9.0.0", "https://example.invalid/deckhand", "")
        self.assertEqual(updates.run_order(self.win.waiting()), ["arcadia", "deckhand"])  # (Deckhand last)
        self.assertEqual(updates.run_order(["com.google.Chrome", "deckhand", "heroic", "ge-proton"]),
                         ["ge-proton", "heroic", "com.google.Chrome", "deckhand"])

    def test_update_all_installs_everything_one_after_another_and_restarts_once(self):
        arcadia_file, arcadia_body = self._fake_arcadia_update()
        nexus_file, nexus_body = self._fake_nexus_update()
        ge_folder = self._fake_ge_proton_update("GE-Proton10-99")
        self.win.update_info, target, new_app, restarted = self._fake_deckhand_update()
        page = self._updates(arcadia=("0.1.8", "0.2.0"), nexus=("0.4.0", "0.5.0"),
                             ge_proton=("GE-Proton9-20", "GE-Proton10-99"))
        phases = []
        real_phase = self.win.updating.on_phase
        self.win.updating.on_phase = lambda text: (phases.append(text), real_phase(text))
        page.all_btn.click()
        self.assertIs(self.win.stack.currentWidget(), self.win.updating)
        self.assertEqual(self.win.updating.what.text(), "4 apps, one after another")
        self.assertEqual(list(self._pills()), ["arcadia", "nexus", "ge-proton", "deckhand"])
        self.wait_for(lambda: self.win.updating.finished)
        self.assertEqual([p for p in phases if p != "Starting…"], [
            "Downloading Arcadia…", "Downloading Nexus Launcher…", "Downloading GE-Proton10-99…",
            "Downloading Deckhand 9.0.0…"])
        self.assertEqual(arcadia_file.read_bytes(), arcadia_body)
        self.assertEqual(nexus_file.read_bytes(), nexus_body)
        self.assertTrue((ge_folder / "proton").is_file())
        self.assertEqual(target.read_bytes(), new_app)
        self.assertEqual({p for p, _sub in self._pills().values()}, {"Updated"})
        self.assertEqual(self.win.updating.heading.text(), "Updated")
        self.assertEqual(self.win.updating.what.text(), "4 apps updated")
        self.assertEqual(self.win.addon_updates, {})
        self.assertIsNone(self.win.update_info)
        self.assertEqual(restarted, [])  # (it doesn't restart on its own...)
        self.assertEqual(self.win.updating.restart_btn.text(), "Restart Deckhand")
        self.assertTrue(self.win.updating.later_btn.isVisible())
        self.win.updating.restart_btn.click()  # (...and restarts once, when they are all done)
        self.assertEqual(restarted, [target])

    def test_if_one_fails_the_others_still_update_and_the_page_says_so(self):
        arcadia_file, _body = self._fake_arcadia_update(
            fail=core.InstallError("The Arcadia download was damaged. Try again."))
        nexus_file, nexus_body = self._fake_nexus_update()
        self.win.update_info, target, _new_app, restarted = self._fake_deckhand_update(damaged=True)
        page = self._updates(arcadia=("0.1.8", "0.2.0"), nexus=("0.4.0", "0.5.0"))
        page.x()  # (X on the controller: Update all)
        self.wait_for(lambda: self.win.updating.finished)
        self.assertEqual(nexus_file.read_bytes(), nexus_body)
        self.assertEqual(arcadia_file.read_bytes(), b"old arcadia")
        self.assertEqual(target.read_bytes(), b"old app")
        self.assertEqual(self._pills(), {
            "arcadia": ("Failed", "The Arcadia download was damaged. Try again."), "nexus": ("Updated", ""),
            "deckhand": ("Failed", "The download was damaged (checksum mismatch). Try again.")})
        self.assertEqual(self.win.updating.what.text(),
                         "Nexus Launcher 0.5.0 updated  ·  Arcadia and Deckhand couldn't be updated")
        self.assertEqual(set(self.win.waiting()), {"arcadia", "deckhand"})  # (still waiting: they weren't updated)
        self.assertEqual(self.win.updating.restart_btn.text(), "Done")  # (nothing to restart)
        self.win.updating.restart_btn.click()
        self.assertIs(self.win.stack.currentWidget(), self.win.updates)
        self.assertEqual(restarted, [])

    def test_an_app_updated_from_the_page_is_set_up_as_its_own_section_does_it(self):
        for app_id, fake in (("nexus", self._fake_nexus_update), ("solstice", self._fake_solstice_update)):
            with self.subTest(app_id):
                appimage, body = fake()
                new = {"nexus": "0.5.0", "solstice": "0.1.7"}[app_id]
                page = self._updates(**{app_id: ("0.1.0", new)})
                self.answers = [0]  # Update to …
                page._activate(self.item(page, app_id))
                self.assertIs(self.win.stack.currentWidget(), self.win.updating)
                self.wait_for(lambda: self.win.updating.finished)
                self.assertEqual(appimage.read_bytes(), body)  # (checked against its checksum, then swapped in)
                self.assertNotIn(app_id, self.win.addon_updates)
                self.assertEqual(self.win.have[app_id], new)
                # Its launcher, menu entry and Steam shortcut.
                self.assertTrue((self.paths.launchers / f"addon-{app_id}.sh").is_file())
                self.assertTrue(any(a.id == f"addon-{app_id}" for a in core.Library(self.paths).load()))
                self.win.updating.restart_btn.click()
                self.wait_for(lambda: not self.win.workers)
        self.assertEqual(len(core.steam_shortcuts([self.steam])), 2)

    def test_flathub_apps_are_updated_too(self):
        from deckhand import streaming
        db = {"com.heroicgameslauncher.hgl": "2.18.0", "com.google.Chrome": "143.0"}
        asked = []

        def update_app(app, progress=lambda pct: None, cancelled=lambda: False):
            asked.append(app)
            progress(40)
            if app == "com.google.Chrome":
                raise core.InstallError("Couldn't update Google Chrome from Flathub (is the Deck online?).\n\nerror: 1")
            db[app] = "2.18.1"

        for name, fake in (("update_app", update_app), ("installed_versions", lambda: dict(db))):
            self.addCleanup(setattr, streaming, name, getattr(streaming, name))
            setattr(streaming, name, fake)
        page = self._updates(**{"heroic": ("2.18.0", "2.18.1"), "com.google.Chrome": ("143.0", "143.1")})
        page.all_btn.click()
        self.wait_for(lambda: self.win.updating.finished)
        self.assertEqual(asked, ["com.heroicgameslauncher.hgl", "com.google.Chrome"])
        self.assertEqual(self._pills(), {"heroic": ("Updated", ""), "com.google.Chrome": (
            "Failed", "Couldn't update Google Chrome from Flathub (is the Deck online?).")})
        self.assertEqual(self.win.have["heroic"], "2.18.1")
        self.assertEqual(list(self.win.waiting()), ["com.google.Chrome"])
        self.wait_for(lambda: not self.win.workers)
        self.assertEqual(self.win.info("heroic").state, "current")

    def test_the_updates_page_checks_when_the_last_check_is_old(self):
        checked = []
        self.win.check_addon_updates = lambda: checked.append(1)
        self.win.show_updates()  # (never checked)
        self.assertEqual(len(checked), 1)
        self.paths.remember(updates_checked_at=time.time() - 300)
        self.win.show_updates()
        self.assertEqual(len(checked), 1)
        self.assertIn("Checked 5 min ago", self.win.updates.subtitle.text())
        self.paths.remember(updates_checked_at=time.time() - 90000)
        self.win.show_updates()
        self.assertEqual(len(checked), 2)
        self.assertIn("Checked yesterday", self.win.updates.subtitle.text())
        self.win.updates.y()  # (Y: Check again)
        self.assertEqual(len(checked), 3)
        self.assertEqual(self.asked, [])

    def test_checking_again_says_so_and_then_what_it_found(self):
        import threading
        from deckhand import updates
        go = threading.Event()
        found = [updates.Found("arcadia", "Arcadia", "0.3.0", "0.1.8")]
        real = updates.check
        self.addCleanup(setattr, updates, "check", real)

        def check(paths, report=None, **_kw):
            go.wait(10)
            report.newest.update(arcadia="0.3.0", solstice="0.1.10")
            report.failed["nexus"] = "HTTP 503"
            return list(found)

        updates.check = check
        page = self._updates(arcadia=("0.1.8", "0.2.0"), solstice=("0.1.10", "0.1.10"), nexus=("0.4.0", "0.5.0"))
        page.again_btn.click()
        self.assertEqual(page.subtitle.text(), "Checking for updates…")
        self.win.check_updates_again()  # (once is enough)
        self.assertEqual(sum(w.kind == "addon-updates" for w in self.win.workers), 1)
        go.set()
        self.wait_for(lambda: not self.win.updates_checking())
        self.pump()
        self.assertEqual(self.win.info("arcadia").line, "0.1.8 → 0.3.0")
        self.assertEqual(self.win.info("solstice").words, "Newest version")
        self.assertEqual(self.win.info("nexus").line, "0.4.0 → 0.5.0")  # (couldn't be looked up: still known of)
        self.assertEqual(page.subtitle.text(), "2 updates ready  ·  Checked just now")

    def test_the_home_screen_says_how_everything_stands(self):
        from deckhand import versions
        hub = self.win.hub
        hub.refresh()
        self.assertEqual((hub.status.title, hub.status.tone), ("Versions and updates", "busy"))
        self.assertFalse(hub.update_btn.isVisible())
        self._updates(arcadia=("0.1.8", "0.2.0"), decky=("3.1.9", "3.1.10"))
        self.win.go_hub()
        self.assertEqual((hub.status.title, hub.status.tone), ("2 updates ready", "new"))
        self.assertEqual(hub.status.detail, "Arcadia 0.1.8 → 0.2.0  ·  Decky Loader 3.1.9 → 3.1.10")
        self.assertEqual(hub.status.checked, "Checked just now")
        self.assertTrue(hub.update_btn.isVisible())
        self.assertIs(QApplication.focusWidget(), hub.status)  # (back from the page it opens)
        self.win.addon_updates = {}
        versions.remember_newest(self.paths, {"arcadia": "0.1.8", "decky": "3.1.9"})
        hub.refresh()
        self.assertEqual((hub.status.title, hub.status.detail, hub.status.tone),
                         ("Everything is up to date", "2 apps checked", "ok"))
        self.win.have["flatseal"] = "2.4.0"  # (set up since)
        hub.refresh()
        self.assertEqual((hub.status.title, hub.status.detail), ("No updates found", "Not checked yet: Flatseal"))
        versions.remember_newest(self.paths, {"flatseal": "2.4.0"}, {"arcadia": "HTTP 503"})
        hub.refresh()
        self.assertEqual((hub.status.title, hub.status.detail, hub.status.tone),
                         ("No updates found", "Couldn't check Arcadia", "alert"))
        versions.remember_newest(self.paths, {}, {i: "offline" for i in self.win.have})
        hub.refresh()
        self.assertEqual((hub.status.title, hub.status.tone), ("Couldn't check for updates", "alert"))

    def test_the_home_screens_line_never_cuts_an_app_in_half(self):
        from PyQt6.QtGui import QFont, QFontMetrics
        card = self.win.hub.status
        card.show_state("3 updates ready", ["Arcadia 0.1.8 → 0.2.0", "Solstice 0.1.7 → 0.1.10", "Heroic 2.18.0 → 2.18.1"],
                        "", "new")
        fm = QFontMetrics(QFont())
        wide = fm.horizontalAdvance(card.detail)
        self.assertEqual(card.fitting(fm, wide), card.detail)
        self.assertEqual(card.fitting(fm, wide - 1), "Arcadia 0.1.8 → 0.2.0  ·  Solstice 0.1.7 → 0.1.10  ·  1 more")
        self.assertEqual(card.fitting(fm, wide * 0.55), "Arcadia 0.1.8 → 0.2.0  ·  2 more")

    def test_opening_updates_checks_what_was_set_up_since_the_last_check(self):
        from deckhand import versions
        checked = []
        self.win.check_addon_updates = lambda: checked.append(1)
        self._updates(arcadia=("0.2.0", "0.2.0"))
        self.assertEqual(checked, [])
        self.win.have["flatseal"] = "2.4.0"
        self.win.show_updates()
        self.assertEqual(len(checked), 1)
        # A newer one is out, but the check didn't list it: asked again after a while, not each time.
        versions.remember_newest(self.paths, {"flatseal": "2.5.0"})
        self.win.show_updates()
        self.assertEqual(self.win.info("flatseal").words, "Not offered yet")
        self.assertEqual(len(checked), 1)
        self.paths.remember(updates_checked_at=time.time() - 400)
        self.win.show_updates()
        self.assertEqual(len(checked), 2)

    def test_versions_are_read_again_when_something_changed(self):
        from deckhand import versions
        real = versions.on_deck
        self.addCleanup(setattr, versions, "on_deck", real)
        self._updates(arcadia=("0.1.8", "0.2.0"), solstice=("0.1.7", "0.1.10"))
        # Arcadia updated itself meanwhile, and Solstice was removed.
        versions.on_deck = lambda paths: {"deckhand": core_version(), "arcadia": "0.2.0"}
        self.win.read_versions()
        self.wait_for(lambda: not self.win.workers)
        self.assertEqual(self.win.waiting(), {})
        self.assertEqual(versions.last_seen(self.paths), {"deckhand": core_version(), "arcadia": "0.2.0"})
        # Setting something up reads them again.
        versions.on_deck = lambda paths: {"deckhand": core_version(), "arcadia": "0.2.0", "flatseal": "2.4.0"}
        self.win.run_worker(lambda _s: None, lambda _r: None, lambda _m: None, kind="addon")
        self.wait_for(lambda: self.win.have.get("flatseal") == "2.4.0")

    def test_the_menu_is_in_groups_that_cover_it(self):
        from deckhand.widgets import Sheet
        seen = []
        Sheet.ask = staticmethod(lambda parent, title, text="", b=(), **k: (seen.append((b, k["groups"])), -1)[1])
        self.win.open_menu()
        buttons, groups = seen[0]
        self.assertEqual([g for g, _n in groups], ["Your Deck", "Steam", "Deckhand"])
        self.assertEqual(sum(n for _g, n in groups) + 1, len(buttons))  # (Close is the one across the bottom)
        self.assertEqual((buttons[0], buttons[-1]), ("Versions and updates", "Close"))

    def test_a_browser_can_be_updated_and_uninstalled_from_the_stream_page(self):
        db = self._fake_flatpak(["com.google.Chrome"])
        self._updates(**{"com.google.Chrome": ("143.0", "143.1")})
        page = self._streaming_page()
        started = []
        self.win.start_updates = started.append
        self.answers = [0]
        page._activate(page.list.item(self._row(page, "com.google.Chrome")))
        self.assertEqual(started, [["com.google.Chrome"]])
        self.answers = [1, 0]  # Uninstall; Uninstall (confirm)
        page._activate(page.list.item(self._row(page, "com.google.Chrome")))
        self.assertEqual(self.asked[-2:], ["Google Chrome", "Uninstall Google Chrome?"])
        self.wait_for(lambda: "com.google.Chrome" not in db.read_text() and not self.win.workers)
        self.wait_for(lambda: "com.google.Chrome" not in self.win.have)

    def test_installed_programs_show_their_version(self):
        from deckhand.widgets import VERSION_ROLE
        real = core.exe_version
        self.addCleanup(setattr, core, "exe_version", real)
        core.exe_version = lambda exe: "1.6.15" if exe.name == "game.exe" else ""
        lib = core.Library(self.paths)
        for i, exe in (("p1", "game.exe"), ("p2", "tool.exe")):
            lib.upsert(core.App(id=i, name=i, exe=str(self.tmp / exe), prefix="", runtime_name="", runtime_kind="",
                                runtime_path="", kind="program", installed_at=time.time()))
        self.win.show_installed()
        page = self.win.installed
        self.wait_for(lambda: self.item(page, "p1").data(VERSION_ROLE) == ("1.6.15", "Version", ""))
        self.assertIsNone(self.item(page, "p2").data(VERSION_ROLE))

    def test_nexus_download_add_to_steam_and_uninstall(self):
        self._addons_page()
        self._choose("nexus", 0)  # Download Nexus Launcher
        self.assertEqual(self.asked[-1], "Xbox PC games")
        self.wait_for(lambda: self.addons.nexus_app() is not None and not self.win.workers)
        self.assertTrue(any(a.id == "addon-nexus" for a in core.Library(self.paths).load()))
        self._choose("nexus", 0)  # Open Nexus Launcher
        self.assertEqual(self.opened, ["nexus"])
        # Removed from Steam, it offers Add to Steam again; then Uninstall.
        app = next(a for a in core.Library(self.paths).load() if a.id == "addon-nexus")
        self.answers = [0]  # Remove from Steam
        self.win.remove_from_steam(app)
        self.wait_for(lambda: not self.win.workers)
        self.page.refresh()
        offered = []
        from deckhand.widgets import Sheet
        Sheet.ask = staticmethod(lambda parent, title, text="", b=(), **k: (
            offered.append(b), list(b).index("Uninstall") if "Uninstall" in b else 0)[-1])
        self.page._activate(self._addon_row("nexus"))
        self.assertIn("Add to Steam", offered[0])
        self.wait_for(lambda: self.addons.nexus_app() is None and not self.win.workers)

    def test_solstice_download_open_and_uninstall(self):
        self._addons_page()
        self._choose("solstice", 0)  # Download Solstice
        self.assertEqual(self.asked[-1], "Solstice")
        self.wait_for(lambda: self.addons.solstice_app() is not None and not self.win.workers)
        self.assertTrue(any(a.id == "addon-solstice" for a in core.Library(self.paths).load()))
        self.assertIn("Installed", self._addon_row("solstice").text())
        from deckhand import artwork
        app = next(a for a in core.Library(self.paths).load() if a.id == "addon-solstice")
        grid = self.steam / "userdata/12345/config/grid"
        for kind in artwork.STEAM_ART:
            got = artwork.load_icon(str(grid / f"{app.steam_appid}{kind}.png"))
            want = artwork.render_app("solstice", kind)
            self.assertEqual(got.pixelColor(8, 8).rgba(), want.pixelColor(8, 8).rgba(), kind)
        self._choose("solstice", 0)  # Open Solstice
        self.assertEqual(self.opened, ["solstice"])
        # Removed from Steam, it offers Add to Steam again; then Uninstall.
        app = next(a for a in core.Library(self.paths).load() if a.id == "addon-solstice")
        self.answers = [0]  # Remove from Steam
        self.win.remove_from_steam(app)
        self.wait_for(lambda: not self.win.workers)
        self.page.refresh()
        offered = []
        from deckhand.widgets import Sheet
        Sheet.ask = staticmethod(lambda parent, title, text="", b=(), **k: (
            offered.append(b), list(b).index("Uninstall") if "Uninstall" in b else 0)[-1])
        self.page._activate(self._addon_row("solstice"))
        self.assertIn("Add to Steam", offered[0])
        self.wait_for(lambda: self.addons.solstice_app() is None and not self.win.workers)


if __name__ == "__main__":
    unittest.main()
