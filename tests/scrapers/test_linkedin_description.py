from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import requests

from jobhound.app import JobHoundApp
from jobhound.models import Job
from jobhound.repositories import JobRepository
from jobhound.scrapers.jobspy_scraper import DESCRIPTION_WAITS, JobSpyScraper

PAGE = '<div class="show-more-less-html__markup"><p>Build APIs</p><p>Python</p></div>'


def _response(status: int, text: str = "") -> requests.Response:
    response = requests.Response()
    response.status_code = status
    response._content = text.encode()
    return response


def _job(site: str = "linkedin", description: str = "") -> Job:
    return Job(id="1", site=site, title="Dev", url="https://x/1", description=description)


class LinkedInDescriptionTest(unittest.TestCase):
    def setUp(self) -> None:
        patcher = patch("jobhound.scrapers.jobspy_scraper.time.sleep")
        self.sleep = patcher.start()
        self.addCleanup(patcher.stop)
        self.session = MagicMock()
        self.scraper = JobSpyScraper(["dev"], session=self.session)

    def test_retries_with_longer_waits_when_linkedin_rejects(self) -> None:
        self.session.get.side_effect = [_response(429), _response(429), _response(200, PAGE)]
        job = _job()

        self.scraper.add_description(job)

        self.assertEqual(job.description, "Build APIs\nPython")
        self.assertEqual([call.args[0] for call in self.sleep.call_args_list], [3, 5, 10])

    def test_gives_up_without_failing_the_run(self) -> None:
        self.session.get.return_value = _response(429)
        job = _job()

        self.scraper.add_description(job)

        self.assertEqual(job.description, "")
        self.assertEqual(self.session.get.call_count, len(DESCRIPTION_WAITS))

    def test_other_errors_are_not_retried(self) -> None:
        for failure in (_response(404), requests.ConnectionError()):
            self.session.get.reset_mock()
            self.session.get.side_effect = [failure]
            job = _job()

            self.scraper.add_description(job)

            self.assertEqual(job.description, "")
            self.assertEqual(self.session.get.call_count, 1)

    def test_skips_other_sites_and_known_descriptions(self) -> None:
        self.scraper.add_description(_job(site="indeed"))
        self.scraper.add_description(_job(description="Known"))

        self.session.get.assert_not_called()


class OnlyNewJobsTest(unittest.TestCase):
    def test_description_is_requested_only_for_new_jobs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repository = JobRepository(Path(tmp_dir) / "jobs.sqlite")
            repository.save("p", Job(id="old", site="linkedin", title="Old"))
            scraper = MagicMock()
            scraper.scrape.return_value = iter(
                [Job(id="old", site="linkedin", title="Old"), Job(id="new", site="linkedin", title="New")]
            )
            app = JobHoundApp(MagicMock(), repository, MagicMock())
            app._scrapers_for = lambda _: [scraper]

            list(app._scrape_jobs(SimpleNamespace(id="p"), MagicMock()))

        self.assertEqual([call.args[0].id for call in scraper.add_description.call_args_list], ["new"])
