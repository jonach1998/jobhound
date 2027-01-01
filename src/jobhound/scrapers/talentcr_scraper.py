from __future__ import annotations

import logging
import re
from collections.abc import Iterator, Sequence

import requests
from bs4 import BeautifulSoup

from jobhound.config import ProfileConfig
from jobhound.models import Job, make_job_id
from jobhound.scrapers.base import BaseScraper
from jobhound.utils.logging_utils import log_event

log = logging.getLogger(__name__)

_BASE_URL = "https://talento.procomer.com"
_PAGE_SIZE = 100
_MAX_PAGES = 30
_REQUEST_TIMEOUT = 20
_DESCRIPTION_LIMIT = 10000

_SUPPORTED_COUNTRIES = frozenset({"costa rica"})

_HEADERS = {
    "Accept": "application/json",
    "X-Requested-With": "XMLHttpRequest",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/130.0.0.0 Safari/537.36"
    ),
}


class TalentCRScraper(BaseScraper):
    """Scraper for talento.procomer.com — PROCOMER's job board for Costa Rica free-trade-zone companies.

    The site has no job search: it lists companies by category, and each company lists its jobs.
    All jobs are in Costa Rica, so this scraper is only active for profiles with country = 'costa rica'.
    """

    def __init__(
        self,
        search_terms: Sequence[str],
        session: requests.Session | None = None,
    ) -> None:
        super().__init__(search_terms)
        self.session = session or requests.Session()
        self.term_words = [_words(term) for term in self.search_terms]

    @classmethod
    def from_profile(cls, profile: ProfileConfig) -> TalentCRScraper | None:
        if profile.country not in _SUPPORTED_COUNTRIES:
            return None
        return cls(profile.search_terms)

    def scrape(self) -> Iterator[Job]:
        log.info("[talentcr] reading companies with open jobs")
        open_jobs = 0
        for slug in self._hiring_companies():
            company = self._get(f"company/{slug}")
            for raw in _rows(company, "job_posting"):
                open_jobs += 1
                job = self._to_job(raw, company.get("name") or "")
                if job and self._matches(job):
                    yield job
        if not open_jobs:
            self.failed_searches["talentcr"] = len(self.search_terms)

    def _hiring_companies(self) -> list[str]:
        slugs: dict[str, None] = {}
        for category in _rows(self._get("home"), "categories"):
            path = f"organization-by-category/{category.get('id')}"
            for page in range(1, _MAX_PAGES + 1):
                result = self._get(path, page=page, per_page=_PAGE_SIZE)
                for company in _rows(result, "data"):
                    if company.get("slug") and company.get("job_posting_sum_hires_required"):
                        slugs[company["slug"]] = None
                if page >= (result.get("last_page") or 1):
                    break
        return list(slugs)

    def _get(self, path: str, **params: int) -> dict:
        try:
            response = self.session.get(
                f"{_BASE_URL}/api/candidate/{path}",
                params=params,
                headers=_HEADERS,
                timeout=_REQUEST_TIMEOUT,
            )
            response.raise_for_status()
            data = response.json()
            return data if isinstance(data, dict) else {}
        except (requests.RequestException, ValueError) as exc:
            log.warning(log_event("talentcr", "fetch.failed", path=path, error=exc))
            return {}

    def _matches(self, job: Job) -> bool:
        words = _words(f"{job.title} {job.description}")
        return any(term <= words for term in self.term_words)

    def _to_job(self, raw: dict, company: str) -> Job | None:
        job_id = raw.get("id")
        title = (raw.get("name") or "").strip()
        if not title or job_id is None:
            return None

        places = ((raw.get(key) or "").strip() for key in ("provincia", "canton"))
        url = f"{_BASE_URL}/interview/{job_id}"
        html = "\n".join(raw.get(key) or "" for key in ("description", "requirements", "desired"))
        description = BeautifulSoup(html, "lxml").get_text(separator="\n", strip=True)
        workplace = raw.get("workplace") or "not specified"

        return Job(
            id=make_job_id("talentcr", url, title, company),
            site="talentcr",
            title=title,
            company=company.strip(),
            location=", ".join(place for place in places if place),
            url=url,
            description=f"Workplace: {workplace}\n{description}".strip()[:_DESCRIPTION_LIMIT],
        )


def _rows(data: dict, key: str) -> list[dict]:
    value = data.get(key)
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def _words(text: str) -> frozenset[str]:
    return frozenset(re.findall(r"\w+", text.casefold()))
