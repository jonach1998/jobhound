from __future__ import annotations

import sys
import unittest
from unittest.mock import MagicMock, patch

import pandas as pd

from jobhound.scrapers.jobspy_scraper import SEARCH_WAITS, JobSpyScraper


def _page(site: str, *ids: int, blocked: bool = False) -> pd.DataFrame:
    page = pd.DataFrame(
        [{"site": site, "job_url": f"https://x/{i}", "title": f"Dev {i}", "company": "Acme"} for i in ids],
        columns=["site", "job_url", "title", "company"],
    )
    page.attrs["errors"] = {"linkedin": "429"} if blocked else {}
    return page


class JobSpySearchTest(unittest.TestCase):
    def setUp(self) -> None:
        self.scrape_jobs = MagicMock()
        for patcher in (
            patch("jobhound.scrapers.jobspy_scraper.time.sleep"),
            patch.dict(sys.modules, {"jobspy": MagicMock(scrape_jobs=self.scrape_jobs)}),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.scraper = JobSpyScraper(["dev"], "costa rica")

    def test_blocked_search_continues_where_it_stopped(self) -> None:
        self.scrape_jobs.side_effect = [
            _page("linkedin", *range(20), blocked=True),
            _page("linkedin", *range(20, 25)),
        ]

        jobs = list(self.scraper.scrape())

        self.assertEqual(len(jobs), 25)
        retry = self.scrape_jobs.call_args_list[1].kwargs
        self.assertEqual(
            (retry["site_name"], retry["offset"], retry["results_wanted"]), (["linkedin"], 20, 5)
        )

    def test_complete_search_runs_once(self) -> None:
        self.scrape_jobs.return_value = _page("indeed", 1, 2)

        self.assertEqual(len(list(self.scraper.scrape())), 2)
        self.assertEqual(self.scrape_jobs.call_count, 1)

    def test_gives_up_and_keeps_what_it_found(self) -> None:
        self.scrape_jobs.side_effect = [_page("linkedin", 1, blocked=True)] + [
            _page("linkedin", blocked=True) for _ in SEARCH_WAITS[1:]
        ]

        self.assertEqual(len(list(self.scraper.scrape())), 1)
        self.assertEqual(self.scrape_jobs.call_count, len(SEARCH_WAITS))
