"""ProtonDB ratings for setup files, through Steam's store search — deckhand/protondb.py."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from deckhand import protondb, updater  # noqa: E402
from tests.test_core import Env  # noqa: E402


class FakeAPI:
    """Steam's store search and ProtonDB's summaries, faked by URL."""

    def __init__(self, items, summaries):
        self.items, self.summaries, self.calls = items, summaries, []

    def fetch(self, url: str) -> bytes:
        self.calls.append(url)
        if "storesearch" in url:
            return json.dumps({"total": len(self.items), "items": self.items}).encode()
        appid = int(url.rsplit("/", 1)[-1].removesuffix(".json"))
        if appid not in self.summaries:
            raise updater.UpdateError(f"HTTP 404 for {url}")
        return json.dumps(self.summaries[appid]).encode()


class TestProtonDB(Env):
    def test_the_store_match_gives_the_games_rating(self):
        api = FakeAPI([{"type": "app", "id": 620, "name": "Portal 2"}],
                      {620: {"tier": "platinum", "score": 0.89, "total": 357}})
        self.assertEqual(protondb.fetch_line("Portal 2", api.fetch).line,
                         "ProtonDB: Platinum · 89% of 357 reports say it runs well")
        self.assertIn("term=Portal+2", api.calls[0])  # (the name is what Steam's store search is asked)

    def test_the_store_name_is_matched_ignoring_case_and_punctuation(self):
        api = FakeAPI([{"type": "app", "id": 400, "name": "Portal"},
                       {"type": "app", "id": 620, "name": "Portal 2"}],
                      {400: {"tier": "gold", "score": 0.78, "total": 1204}})
        self.assertEqual(protondb.steam_app("PORTAL!", api.fetch), 400)  # (the name itself, not the first hit)
        self.assertEqual(protondb.fetch_line("portal", api.fetch).line,
                         "ProtonDB: Gold · 78% of 1,204 reports say it runs well")

    def test_a_subtitle_in_the_store_name_still_matches(self):
        api = FakeAPI([{"type": "app", "id": 292030, "name": "The Witcher 3: Wild Hunt — Remastered"}],
                      {292030: {"tier": "platinum", "score": 0.92, "total": 5000}})
        self.assertEqual(protondb.steam_app("The Witcher 3", api.fetch), 292030)

    def test_no_store_match_is_no_line(self):
        api = FakeAPI([{"type": "app", "id": 999, "name": "Something Else Entirely"}], {999: {"tier": "gold"}})
        answer = protondb.fetch_line("Cool Game", api.fetch)
        self.assertEqual(answer, protondb.Answer("", True))  # (an answer: it isn't looked up again)
        self.assertEqual(len(api.calls), 1)  # (ProtonDB wasn't even asked)

    def test_an_app_protondb_has_no_reports_for_says_so(self):
        api = FakeAPI([{"type": "app", "id": 5, "name": "Cool Game"}], {})
        self.assertEqual(protondb.fetch_line("Cool Game", api.fetch).line, "ProtonDB: no reports for this name")

    def test_offline_is_no_line_and_nothing_kept(self):
        def offline(url):
            raise updater.UpdateError("offline")
        self.assertEqual(protondb.fetch_line("Cool Game", offline), protondb.Answer("", False))

    def test_answers_are_kept_for_a_week_per_name(self):
        now = 1_000_000.0
        self.assertIsNone(protondb.remembered(self.paths, "Cool Game", now))
        rated = "ProtonDB: Gold · 78% of 1,204 reports say it runs well"
        protondb.remember(self.paths, "Cool Game", rated, now)
        protondb.remember(self.paths, "Other Game", "", now + 10)  # (no store match: no line)
        self.assertEqual(protondb.remembered(self.paths, "cool game", now + 3600), rated)
        self.assertEqual(protondb.remembered(self.paths, "Other Game", now + 3600), "")
        self.assertIsNone(protondb.remembered(self.paths, "Cool Game", now + protondb.WEEK + 1))  # a week on: again
        self.assertEqual(protondb.remembered(self.paths, "Other Game", now + 10 + protondb.WEEK - 1), "")

    def test_no_words_to_search_for_is_no_answer(self):
        calls = []

        def fetch(url):
            calls.append(url)
            raise AssertionError("nothing to look up")
        self.assertEqual(protondb.fetch_line("A", fetch), protondb.Answer("", True))
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
