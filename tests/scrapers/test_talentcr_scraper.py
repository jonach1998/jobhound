from __future__ import annotations

import unittest
from unittest.mock import MagicMock

import requests

from jobhound.scrapers.talentcr_scraper import _MAX_PAGES, TalentCRScraper

RAW_JOB = {
    "id": 42,
    "name": "Analista de Logística",
    "provincia": "Alajuela",
    "canton": "Grecia",
    "description": "<p>Se busca <b>analista de logística</b> con experiencia.</p>",
    "requirements": "<ul><li>Manejo de ERP</li></ul>",
    "desired": None,
    "workplace": "on-site",
}

SITE = {
    "home": {"categories": [{"id": 1}, {"id": 2}]},
    "organization-by-category/1": {
        "data": [
            {"slug": "acme", "job_posting_sum_hires_required": 3},
            {"slug": "quiet", "job_posting_sum_hires_required": 0},
            {"slug": "empty", "job_posting_sum_hires_required": None},
        ],
        "last_page": 1,
    },
    "organization-by-category/2": {
        "data": [{"slug": "acme", "job_posting_sum_hires_required": 3}],
        "last_page": 1,
    },
    "company/acme": {"name": "ACME S.A.", "job_posting": [RAW_JOB]},
}


class FakeSession:
    def __init__(self, site: dict) -> None:
        self.site = site
        self.calls: list[tuple[str, int | None]] = []

    def get(self, url: str, params: dict, headers: dict, timeout: int) -> MagicMock:
        path = url.split("/api/candidate/")[1]
        self.calls.append((path, params.get("page")))
        content = self.site.get((path, params.get("page")), self.site.get(path))
        if isinstance(content, Exception):
            raise content
        response = MagicMock()
        if content is None:
            response.raise_for_status.side_effect = requests.HTTPError("404")
        response.json.return_value = content
        return response


def scrape(site: dict, *terms: str) -> tuple[list, TalentCRScraper]:
    scraper = TalentCRScraper(terms or ("logística",), session=FakeSession(site))
    return list(scraper.scrape()), scraper


def make_profile(country: str) -> MagicMock:
    return MagicMock(search_terms=["logistica"], country=country)


class TalentCRScraperTest(unittest.TestCase):
    def test_scrape_reads_jobs_of_hiring_companies_once(self) -> None:
        jobs, scraper = scrape(SITE)
        paths = [path for path, _ in scraper.session.calls]

        self.assertEqual([job.title for job in jobs], ["Analista de Logística"])
        self.assertEqual(paths.count("company/acme"), 1)
        self.assertNotIn("company/quiet", paths)
        self.assertNotIn("company/empty", paths)
        self.assertEqual(scraper.down_sources(), [])

    def test_job_fields(self) -> None:
        job = scrape(SITE)[0][0]

        self.assertEqual(job.site, "talentcr")
        self.assertEqual(job.company, "ACME S.A.")
        self.assertEqual(job.location, "Alajuela, Grecia")
        self.assertEqual(job.url, "https://talento.procomer.com/interview/42")

    def test_description_joins_sections_without_html(self) -> None:
        description = scrape(SITE)[0][0].description

        self.assertTrue(description.startswith("Workplace: on-site\n"))
        self.assertIn("analista de logística", description)
        self.assertIn("Manejo de ERP", description)
        self.assertNotIn("<", description)

    def test_term_matches_when_all_its_words_appear(self) -> None:
        self.assertEqual(len(scrape(SITE, "Analista ERP")[0]), 1)
        self.assertEqual(len(scrape(SITE, "Python Developer", "logística")[0]), 1)
        self.assertEqual(len(scrape(SITE, "Analista Python")[0]), 0)

    def test_term_matches_whole_words_only(self) -> None:
        self.assertEqual(len(scrape(SITE, "log")[0]), 0)

    def test_jobs_outside_the_terms_do_not_mark_the_source_as_down(self) -> None:
        jobs, scraper = scrape(SITE, "Python Developer")

        self.assertEqual(jobs, [])
        self.assertEqual(scraper.down_sources(), [])

    def test_reads_every_page_of_a_category(self) -> None:
        site = SITE | {
            "home": {"categories": [{"id": 1}]},
            ("organization-by-category/1", 1): {"data": [], "last_page": 2},
            ("organization-by-category/1", 2): SITE["organization-by-category/2"] | {"last_page": 2},
        }
        jobs, scraper = scrape(site)

        self.assertEqual(len(jobs), 1)
        self.assertEqual([page for path, page in scraper.session.calls if "category" in path], [1, 2])

    def test_stops_at_max_pages(self) -> None:
        site = {
            "home": {"categories": [{"id": 1}]},
            "organization-by-category/1": {"data": [], "last_page": 9999},
        }
        _, scraper = scrape(site)

        self.assertEqual(len(scraper.session.calls), 1 + _MAX_PAGES)

    def test_one_broken_company_does_not_stop_the_rest(self) -> None:
        site = SITE | {
            "organization-by-category/2": {
                "data": [{"slug": "broken", "job_posting_sum_hires_required": 1}]
            },
            "company/broken": requests.ConnectionError("refused"),
        }
        jobs, scraper = scrape(site)

        self.assertEqual(len(jobs), 1)
        self.assertEqual(scraper.down_sources(), [])

    def test_source_is_down_when_no_open_job_can_be_read(self) -> None:
        without_companies = {key: value for key, value in SITE.items() if key != "company/acme"}
        for name, site in (
            ("home missing", {}),
            ("home unreachable", {"home": requests.ConnectionError("refused")}),
            ("companies missing", without_companies),
        ):
            with self.subTest(name):
                jobs, scraper = scrape(site, "logística", "compras")
                self.assertEqual(jobs, [])
                self.assertEqual(scraper.down_sources(), ["talentcr"])

    def test_unexpected_format_does_not_raise(self) -> None:
        for name, site in (
            ("home is a list", {"home": [1, 2]}),
            ("categories is text", {"home": {"categories": "none"}}),
            ("companies are text", SITE | {"organization-by-category/1": {"data": ["acme"]}}),
            ("jobs is null", SITE | {"company/acme": {"name": None, "job_posting": None}}),
            ("job without title or id", SITE | {"company/acme": {"job_posting": [{"name": "Dev"}, {"id": 1}]}}),
        ):
            with self.subTest(name):
                scrape(site)

    def test_missing_optional_fields(self) -> None:
        site = SITE | {"company/acme": {"job_posting": [{"id": 7, "name": "Logística"}]}}
        job = scrape(site)[0][0]

        self.assertEqual((job.company, job.location), ("", ""))
        self.assertEqual(job.description, "Workplace: not specified")

    def test_job_id_is_stable_and_unique(self) -> None:
        site = SITE | {"company/acme": {"name": "ACME", "job_posting": [RAW_JOB, RAW_JOB | {"id": 99}]}}
        first, second = scrape(site)[0]

        self.assertEqual(first.id, scrape(site)[0][0].id)
        self.assertNotEqual(first.id, second.id)

    def test_only_enabled_for_costa_rica(self) -> None:
        self.assertIsNotNone(TalentCRScraper.from_profile(make_profile("costa rica")))
        for country in ("mexico", "usa", "colombia"):
            self.assertIsNone(TalentCRScraper.from_profile(make_profile(country)))


if __name__ == "__main__":
    unittest.main()
