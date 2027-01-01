from __future__ import annotations

import logging
import time
from collections.abc import Iterator, Sequence
from typing import Any

import requests
from bs4 import BeautifulSoup

from jobhound.config import ProfileConfig
from jobhound.utils.logging_utils import log_event
from jobhound.models import Job, make_job_id
from jobhound.scrapers.base import BaseScraper

log = logging.getLogger(__name__)

JOB_SITES = ("linkedin", "indeed")
RESULTS_WANTED = 25
HOURS_OLD = 72
SEARCH_WAITS = (3, 10, 20, 30)
REQUEST_TIMEOUT = 15
TOO_MANY_REQUESTS = 429
DESCRIPTION_WAITS = (3, 5, 10, 20, 30)
DESCRIPTION_SELECTOR = ".show-more-less-html__markup"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/130.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}


class JobSpyScraper(BaseScraper):
    def __init__(
        self,
        search_terms: Sequence[str],
        country: str = "",
        location: str = "",
        job_sites: Sequence[str] = JOB_SITES,
        session: requests.Session | None = None,
    ) -> None:
        super().__init__(search_terms)
        self.country = country
        self.location = location or country.title()
        self.job_sites = job_sites
        self.session = session or requests.Session()

    @classmethod
    def from_profile(cls, profile: ProfileConfig) -> JobSpyScraper | None:
        sites = [s for s in JOB_SITES if s not in profile.disable_scrapers]
        if not sites:
            return None
        return cls(profile.search_terms, profile.country, profile.location, job_sites=sites)

    def scrape(self) -> Iterator[Job]:
        seen: set[str] = set()
        for term in self.search_terms:
            log.info(f"[jobspy] searching: {term} in {self.location}")
            for row in self._search(term):
                job = self._to_job(row)
                if job and job.id not in seen:
                    seen.add(job.id)
                    yield job

    def _search(self, term: str) -> Iterator[Any]:
        from jobspy import scrape_jobs

        sites = list(self.job_sites)
        linkedin_found = 0
        for wait in SEARCH_WAITS:
            time.sleep(wait)
            try:
                jobs = scrape_jobs(
                    site_name=sites,
                    search_term=term,
                    location=self.location,
                    country_indeed=self.country,
                    results_wanted=RESULTS_WANTED - linkedin_found,
                    offset=linkedin_found,
                    hours_old=HOURS_OLD,
                    description_format="markdown",
                )
            except Exception as exc:
                self.failed_searches["linkedin + indeed"] += 1
                log.warning(log_event("jobspy", "term.failed", term=term, error=exc))
                return

            for _, row in jobs.iterrows():
                yield row

            if "linkedin" not in jobs.attrs["errors"]:
                return
            linkedin_found += int((jobs["site"] == "linkedin").sum())
            sites = ["linkedin"]

        self.failed_searches["linkedin"] += 1
        log.warning(log_event("linkedin", "search.incomplete", term=term, found=linkedin_found))

    def add_description(self, job: Job) -> None:
        if job.site == "linkedin" and not job.description:
            job.description = self._linkedin_description(job.url)

    def _linkedin_description(self, url: str) -> str:
        for wait in DESCRIPTION_WAITS:
            time.sleep(wait)
            try:
                response = self.session.get(url, headers=HEADERS, timeout=REQUEST_TIMEOUT)
                if response.status_code == TOO_MANY_REQUESTS:
                    continue
                response.raise_for_status()
            except requests.RequestException as exc:
                log.warning(log_event("linkedin", "description.failed", url=url, error=exc))
                return ""
            element = BeautifulSoup(response.text, "lxml").select_one(DESCRIPTION_SELECTOR)
            return element.get_text(separator="\n", strip=True) if element else ""

        log.warning(log_event("linkedin", "description.blocked", url=url))
        return ""

    def _to_job(self, row: Any) -> Job | None:
        site = clean_text(row.get("site"))
        url = clean_text(row.get("job_url"))
        title = clean_text(row.get("title"))
        company = clean_text(row.get("company"))

        if not title or not url:
            return None

        return Job(
            id=make_job_id(site, url, title, company),
            site=site,
            title=title,
            company=company,
            location=clean_text(row.get("location")),
            url=url,
            description=clean_text(row.get("description")),
            posted_date=clean_text(row.get("date_posted")),
        )


def clean_text(value: Any) -> str:
    if value is None:
        return ""

    text = str(value).strip()
    return "" if text.lower() == "nan" else text
