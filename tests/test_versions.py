"""Which version of an app is on the Deck, and the newest there is — deckhand/versions.py, and what it shows."""
import json
import os
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from deckhand import __version__, addons, core, streaming, updater, updates, versions  # noqa: E402
from tests.test_core import Env, make_pe_version  # noqa: E402

FLATPAK = r'''#!/bin/bash
case "$1" in
  list) cat "$FAKE_LIST" ;;
  remote-ls) [ -e "$FAKE_UPDATES" ] || { echo "error: offline" >&2; exit 1; }; cat "$FAKE_UPDATES" ;;
  update) if [ -n "$FAKE_SILENT" ]; then echo "$2 $3" > "$FAKE_LIST.asked"; sleep 30; echo done > "$FAKE_LIST.done"; exit 0; fi
          [ "$3" = net.lutris.Lutris ] && { echo "error: No remote refs found"; exit 1; }
          printf 'Looking for updates…\n\n\rUpdating 1/2…  0%%\rUpdating 1/2… ██ 50%%  9.5 MB/s\rUpdating 1/2… ██ 50%%  9.7 MB/s'
          printf '\rUpdating 2/2… ████ 100%%  9.5 MB/s\nUpdates complete.\n' ;;
esac
'''
HEROIC, CHROME, LUTRIS = "com.heroicgameslauncher.hgl", streaming.CHROME, "net.lutris.Lutris"


class TestOnTheDeck(Env):
    def setUp(self):
        super().setUp()
        self.apps = self.home / "Applications"
        self.apps.mkdir(parents=True)

    def test_an_appimage_says_its_version_in_its_menu_entry(self):
        app = self.apps / addons.ARCADIA_APPIMAGE
        app.write_bytes(b"\x7fELF\x02\x01\x01\x00AI\x02 the rest")
        asked = []

        def extract(appimage, pattern, into):  # (as AppImages have it: a link at the top to the real entry)
            asked.append(pattern)
            root = Path(into) / "squashfs-root"
            root.mkdir(exist_ok=True)
            if pattern == "*.desktop":
                (root / "arcadia.desktop").symlink_to("usr/share/applications/arcadia.desktop")
            else:
                (root / pattern).parent.mkdir(parents=True)
                (root / pattern).write_text("[Desktop Entry]\nName=Arcadia\nX-AppImage-Version=v0.1.9\n")

        self.addCleanup(setattr, versions, "_extract", versions._extract)
        versions._extract = extract
        self.assertEqual(versions.arcadia(self.home, self.paths), "0.1.9")
        self.assertEqual(asked, ["*.desktop", "usr/share/applications/arcadia.desktop"])
        self.assertEqual(versions.arcadia(self.home, self.paths), "0.1.9")
        self.assertEqual(len(asked), 2)  # (remembered: the same file isn't opened again)
        app.write_bytes(b"\x7fELF\x02\x01\x01\x00AI\x02 it updated itself")
        versions.arcadia(self.home, self.paths)
        self.assertEqual(len(asked), 4)  # (another file: read again)

    def test_an_entry_that_points_out_of_the_appimage_is_not_followed(self):
        app = self.apps / addons.ARCADIA_APPIMAGE
        app.write_bytes(b"\x7fELF\x02\x01\x01\x00AI\x02")
        outside = self.tmp / "outside.desktop"
        outside.write_text("X-AppImage-Version=6.6.6\n")

        def extract(_appimage, _pattern, into):
            root = Path(into) / "squashfs-root"
            root.mkdir()
            (root / "a.desktop").symlink_to(outside)
            (root / "b.desktop").symlink_to("../../b.desktop")

        self.addCleanup(setattr, versions, "_extract", versions._extract)
        versions._extract = extract
        self.assertEqual(versions.read_appimage_version(app), "")

    def test_the_version_noted_at_the_download_counts_until_the_file_changes(self):
        app = self.apps / addons.SOLSTICE_APPIMAGE
        app.write_bytes(b"solstice")  # (says no version itself)
        self.assertEqual(versions.solstice(self.home, self.paths), "")
        self.paths.remember(solstice_version="0.1.7")
        addons.remember_updated(self.paths, "solstice")
        self.assertEqual(versions.solstice(self.home, self.paths), "0.1.7")
        later = time.time() + 60
        app.write_bytes(b"solstice, updated by itself")
        os.utime(app, (later, later))
        self.assertEqual(versions.solstice(self.home, self.paths), "")

    def test_everything_on_the_deck(self):
        services = self.home / "homebrew/services"
        services.mkdir(parents=True)
        (services / "PluginLoader").write_text("")
        (services / ".loader.version").write_text("v3.1.10\n")
        exe = self.tmp / "Battle.net.exe"
        exe.write_bytes(make_pe_version({"ProductVersion": "2, 31, 0, 0"}))
        core.Library(self.paths).save([core.App(id="battlenet-1", name="Battle.net", exe=str(exe), prefix="",
                                                runtime_name="", runtime_kind="", runtime_path="", kind="program")])
        got = versions.on_deck(self.paths, self.home, [self.steam], {HEROIC: "2.22.4", "org.other.App": "1"})
        self.assertEqual(got["deckhand"], __version__)
        self.assertEqual(got["heroic"], "2.22.4")
        self.assertEqual(got["decky"], "3.1.10")
        self.assertEqual(got["battlenet"], "2.31")
        self.assertEqual(got.get("ge-proton"), versions.ge_proton([self.steam]))
        self.assertFalse({"arcadia", "nexus", "solstice", "lutris", "org.other.App"} & set(got))

    def test_a_windows_programs_version_as_people_write_it(self):
        exe = self.tmp / "a.exe"
        for strings, want in (({"ProductVersion": "1, 6, 15, 0"}, "1.6.15"), ({"ProductVersion": "v2.0.0.0"}, "2.0"),
                              ({"ProductVersion": "0.0.0.0", "FileVersion": "3.2"}, "3.2"),
                              ({"ProductVersion": "release"}, ""), ({"FileDescription": "Game"}, "")):
            exe.write_bytes(make_pe_version(strings))
            self.assertEqual(core.exe_version(exe), want, strings)
        self.assertEqual(core.exe_version(self.tmp / "gone.exe"), "")

    def test_the_version_of_steamos(self):
        f = self.tmp / "os-release"
        f.write_text('NAME="SteamOS"\nID=steamos\nVERSION_ID="3.7.13"\n')
        self.assertEqual(core.steamos_version(f), "3.7.13")
        f.write_text('ID=arch\nVERSION_ID="20261201"\n')
        self.assertEqual(core.steamos_version(f), "")
        self.assertEqual(core.steamos_version(self.tmp / "none"), "")


class TestFlathub(Env):
    def setUp(self):
        super().setUp()
        bindir = self.tmp / "flatpak-bin"
        bindir.mkdir()
        (bindir / "flatpak").write_text(FLATPAK)
        (bindir / "flatpak").chmod(0o755)
        self.list, self.updates = self.tmp / "list", self.tmp / "updates"
        self.list.write_text(f"{HEROIC}\tv2.22.3\n{CHROME}\t159.0-1\norg.other.App\t9\n")
        self.updates.write_text("")
        os.environ.update(PATH=f"{bindir}:{os.environ['PATH']}", FAKE_LIST=str(self.list),
                          FAKE_UPDATES=str(self.updates))
        self.releases = {HEROIC: "v2.22.4", CHROME: "160.0-1", LUTRIS: "0.5.23"}
        self.asked: list[str] = []

    def fetch(self, url: str) -> bytes:
        app = url.removeprefix(streaming.FLATHUB_APP)
        self.asked.append(app)
        if app not in self.releases:
            raise updater.UpdateError(f"HTTP 404 for {url}")
        return json.dumps({"id": app, "releases": [{"version": "99-beta", "type": "development"},
                                                   {"version": self.releases[app], "type": "stable"}]}).encode()

    def check(self, **kw) -> tuple[dict, updates.Report]:
        report = updates.Report()
        return {f.id: f for f in updates.check_flathub(self.paths, report, self.fetch, **kw)}, report

    def test_the_newest_release_flathub_lists(self):
        self.assertEqual(streaming.newest_on_flathub(HEROIC, self.fetch), "2.22.4")  # (no test release, and no "v")
        self.assertEqual(streaming.newest_on_flathub(HEROIC, lambda _url: b'{"releases": null}'), "")
        self.assertEqual(streaming.newest_on_flathub(HEROIC, lambda _url: b"[]"), "")

    def test_only_what_flatpak_itself_would_update_is_an_update(self):
        self.updates.write_text(f"{HEROIC}\tv2.22.4\norg.other.App\t10\n")
        found, report = self.check()
        self.assertEqual({i: (f.name, f.current, f.latest) for i, f in found.items()},
                         {"heroic": ("Heroic Games Launcher", "2.22.3", "2.22.4")})
        # Chrome 160 is listed on the website already, but isn't offered to this Deck: what is here is the newest.
        self.assertEqual(report.newest[CHROME], "159.0-1")
        self.assertEqual(report.newest["heroic"], "2.22.4")
        self.assertEqual(report.newest["lutris"], "0.5.23")  # (not installed: to show before you install it)
        self.assertEqual(report.failed, {})

    def test_an_update_whose_number_flathub_does_not_say(self):
        self.updates.write_text(f"{HEROIC}\t\n")
        del self.releases[HEROIC]
        found, _report = self.check()
        self.assertEqual((found["heroic"].current, found["heroic"].latest), ("2.22.3", ""))
        info = versions.info("heroic", {"heroic": "2.22.3"}, {"heroic": ""}, {})
        self.assertEqual((info.state, info.line), (versions.UPDATE, "2.22.3 → a newer build"))

    def test_offline_says_so_and_changes_nothing_known(self):
        self.updates.unlink()
        self.releases.clear()
        found, report = self.check()
        self.assertEqual(found, {})
        self.assertEqual(set(report.failed), {"heroic", CHROME})
        self.assertEqual(report.newest, {})

    def test_an_update_says_how_far_it_is(self):
        told: list[int] = []
        streaming.update_app(HEROIC, told.append)
        self.assertEqual(told, [0, 25, 100])  # (1/2 at 50%, then all of it: each told once)
        with self.assertRaisesRegex(core.InstallError, r"(?s)Couldn't update Lutris from Flathub.*No remote refs found"):
            streaming.update_app(LUTRIS)

    def test_cancel_stops_flatpak_at_once_while_it_says_nothing(self):
        os.environ["FAKE_SILENT"] = "1"
        asked = Path(f"{self.list}.asked")
        start = time.time()
        with self.assertRaises(core.Cancelled):
            streaming.update_app(HEROIC, cancelled=lambda: asked.exists())  # (cancelled once it's under way)
        self.assertLess(time.time() - start, 5)
        time.sleep(0.2)
        self.assertEqual(asked.read_text().strip(), f"-y {HEROIC}")
        self.assertFalse(Path(f"{self.list}.done").exists())

    def test_apps_that_arent_installed_are_looked_up_once_a_day(self):
        _found, report = self.check()
        updates.remember(self.paths, [], report)
        self.assertIn(LUTRIS, self.asked)
        self.asked.clear()
        self.check()
        self.assertNotIn(LUTRIS, self.asked)
        self.check(now=time.time() + 90000)
        self.assertIn(LUTRIS, self.asked)


class TestInfo(unittest.TestCase):
    STATE = {versions.NEWEST: {"arcadia": {"version": "0.2.0", "at": 1}, "ge-proton": {"version": "GE-Proton10-30",
                                                                                      "at": 1}}}

    def info(self, app_id, have=None, waiting=None, state=None):
        return versions.info(app_id, {} if have is None else {app_id: have}, waiting or {},
                             self.STATE if state is None else state)

    def test_each_state_in_words(self):
        for args, state, line, words in (
                (("arcadia", "0.1.8", {"arcadia": "0.2.0"}), versions.UPDATE, "0.1.8 → 0.2.0", "Update ready"),
                (("arcadia", "", {"arcadia": "0.2.0"}), versions.UPDATE, "0.2.0", "Update ready"),
                (("arcadia", "0.2.0"), versions.CURRENT, "0.2.0", "Newest version"),
                (("arcadia", "0.3.0"), versions.CURRENT, "0.3.0", "Newest version"),  # (ahead of the last check)
                (("arcadia", ""), versions.CURRENT, "0.2.0", "Newest version"),  # (its file is the newest one's)
                (("arcadia", "0.1.8"), versions.LATER, "0.1.8", "Not offered yet"),
                (("arcadia",), versions.MISSING, "0.2.0", "Newest version"),
                (("nexus", "0.5.0"), versions.UNKNOWN, "0.5.0", "Not checked yet"),
                (("nexus",), versions.MISSING, "", ""),
                (("battlenet", "2.31"), versions.ITSELF, "2.31", "Updates itself"),
                (("ge-proton", "GE-Proton10-29", {"ge-proton": "GE-Proton10-30"}), versions.UPDATE, "10-29 → 10-30",
                 "Update ready"),
                (("heroic", "2.22.4", {"heroic": "2.22.4"}), versions.UPDATE, "2.22.4 → a newer build",
                 "Update ready")):
            with self.subTest(args):
                i = self.info(*args)
                self.assertEqual((i.state, i.line, i.words), (state, line, words))

    def test_one_that_couldnt_be_looked_up_keeps_what_was_known(self):
        i = self.info("arcadia", "0.1.8", state={**self.STATE, versions.FAILED: {"arcadia": "HTTP 503"}})
        self.assertEqual((i.state, i.words, i.newest, i.failed), (versions.UNKNOWN, "Couldn't check", "0.2.0", "HTTP 503"))

    def test_every_app_has_a_name_and_one_place(self):
        catalog = versions.catalog()
        self.assertEqual(len({t.name for t in catalog.values()}), len(catalog))
        flatpaks = [t.app for t in catalog.values() if t.app]
        self.assertEqual(len(flatpaks), len(set(flatpaks)))
        self.assertTrue({a.id for a in addons.ADDONS} <= set(catalog))

    def test_versions_remembered_by_an_older_deckhand_or_damaged_are_no_trouble(self):
        for bad in ({}, {versions.NEWEST: {"arcadia": "0.2.0"}}, {versions.NEWEST: {"arcadia": {"at": "x"}}}):
            self.assertEqual(versions.newest_known(bad, "arcadia"), ("", 0.0), bad)


class TestStanding(unittest.TestCase):
    def info(self, app_id, state, **kw):
        return versions.Info(app_id, versions.name(app_id), state, "1", **kw)

    def test_what_couldnt_be_checked_is_never_called_up_to_date(self):
        ok = [self.info(i, versions.CURRENT) for i in ("arcadia", "nexus")]
        self.assertEqual(updates.standing(ok, True), ("Everything is up to date", ["2 apps checked"], "ok"))
        self.assertEqual(updates.standing([*ok, self.info("battlenet", versions.ITSELF)], True)[1],
                         ["2 apps checked", "1 updates itself"])
        bad = [self.info(i, versions.UNKNOWN, failed="HTTP 503") for i in ("decky", "heroic", "lutris", "discord")]
        self.assertEqual(updates.standing(ok + bad[:2], True),
                         ("No updates found", ["Couldn't check Decky Loader and Heroic Games Launcher"], "alert"))
        self.assertEqual(updates.standing(ok + bad, True)[1], ["Couldn't check 4 of 6 apps"])
        self.assertEqual(updates.standing(bad, True)[0], "Couldn't check for updates")
        self.assertEqual(updates.standing([*ok, self.info("solstice", versions.UNKNOWN)], True)[:2],
                         ("No updates found", ["Not checked yet: Solstice"]))
        self.assertEqual(updates.standing(ok, False)[0], "Versions and updates")

    def test_a_deckhand_that_cant_update_itself_doesnt_count(self):
        self.addCleanup(setattr, updater, "self_path", updater.self_path)
        updater.self_path = lambda: None
        mine = [self.info("deckhand", versions.UNKNOWN), self.info("arcadia", versions.CURRENT)]
        self.assertEqual(updates.standing(mine, True), ("Everything is up to date", ["1 app checked"], "ok"))


if __name__ == "__main__":
    unittest.main()
