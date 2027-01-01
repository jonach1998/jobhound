from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import requests
from openai import APIStatusError

from jobhound.app import JobHoundApp, _RunStats
from jobhound.models import Job
from jobhound.scrapers import TalentCRScraper
from jobhound.services import JobScorer, TelegramNotifier


class DownSourceTest(unittest.TestCase):
    def _scraper(self, *failures: bool) -> TalentCRScraper:
        good = MagicMock()
        good.json.return_value = {"data": {"jobs": {"data": [], "last_page": 1}}}
        session = MagicMock()
        session.get.side_effect = [requests.HTTPError("404") if f else good for f in failures]
        scraper = TalentCRScraper([f"term {i}" for i in range(len(failures))], session=session)
        list(scraper.scrape())
        return scraper

    def test_source_is_down_only_when_every_search_fails(self) -> None:
        self.assertEqual(self._scraper(True, True).down_sources(), ["talentcr"])
        self.assertEqual(self._scraper(True, False).down_sources(), [])
        self.assertEqual(self._scraper(False, False).down_sources(), [])

    def test_down_source_is_reported_to_telegram(self) -> None:
        notifier = MagicMock(enabled=True)
        app = JobHoundApp(MagicMock(), MagicMock(), notifier)
        profile = SimpleNamespace(display_name="P", score_threshold=72)

        app._notify_run_summary([(profile, _RunStats(down_sources=["talentcr"]))])
        app._notify_run_summary([(profile, _RunStats())])

        messages = [call.args[0] for call in notifier.notify_summary.call_args_list]
        self.assertEqual(sum("talentcr" in message for message in messages), 1)

    def test_summary_is_always_sent(self) -> None:
        profile = SimpleNamespace(display_name="P", score_threshold=72)
        for stats in (_RunStats(), _RunStats(new_jobs=4), _RunStats(new_jobs=7, notified=5)):
            notifier = MagicMock(enabled=True)
            JobHoundApp(MagicMock(), MagicMock(), notifier)._notify_run_summary([(profile, stats)])

            notifier.notify_summary.assert_called_once()


class TelegramRetryTest(unittest.TestCase):
    def setUp(self) -> None:
        patcher = patch("jobhound.services.telegram_notifier.time.sleep")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.session = MagicMock()
        self.notifier = TelegramNotifier(token="t", chat_ids=("1",), session=self.session)

    def test_lost_connection_is_retried(self) -> None:
        self.session.post.side_effect = [requests.ConnectionError(), MagicMock(ok=True)]

        self.assertTrue(self.notifier.send("hello"))
        self.assertEqual(self.session.post.call_count, 2)

    def test_read_timeout_is_not_retried(self) -> None:
        self.session.post.side_effect = requests.ReadTimeout()

        self.assertFalse(self.notifier.send("hello"))
        self.assertEqual(self.session.post.call_count, 1)

    def test_gives_up_after_all_attempts(self) -> None:
        self.session.post.side_effect = requests.ConnectionError()

        self.assertFalse(self.notifier.send("hello"))
        self.assertEqual(self.session.post.call_count, 3)


class ScorerStatusTest(unittest.TestCase):
    def _reason(self, status: int) -> str:
        scorer = JobScorer(api_key="k", model="m", base_url="https://x", system_prompt="p")
        response = MagicMock(status_code=status)
        scorer._completion = MagicMock(
            side_effect=APIStatusError("failed", response=response, body=None)
        )
        return scorer.score("cv", Job(id="1", site="x", title="Dev"))[1]

    def test_account_problems_are_retried_later(self) -> None:
        for status in (401, 402, 403, 429, 500):
            self.assertTrue(self._reason(status).startswith("transient:"), status)

    def test_invalid_request_is_permanent(self) -> None:
        self.assertTrue(self._reason(400).startswith("error:"))
