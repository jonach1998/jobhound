from __future__ import annotations

import unittest

from jobhound.models import Job
from jobhound.services import RepeatDetector


def _text(prefix: str, size: int = 100) -> str:
    return " ".join(f"{prefix}{number}" for number in range(size))


def _job(title: str, company: str = "Acme", description: str = "", job_id: str = "1") -> Job:
    return Job(id=job_id, site="linkedin", title=title, company=company, description=description)


class RepeatDetectorTest(unittest.TestCase):
    def _is_repeat(self, known: Job, candidate: Job) -> bool:
        return RepeatDetector([known]).find(candidate) is not None

    def test_same_text_is_repeat_even_with_other_title_and_company(self) -> None:
        self.assertTrue(
            self._is_repeat(
                _job("SRE", "Progress", _text("a")),
                _job("Reliability Engineer", "Progress Software", _text("a")),
            )
        )

    def test_same_title_with_other_text_is_a_different_job(self) -> None:
        self.assertFalse(
            self._is_repeat(
                _job("Data Engineer", "EY", _text("a")),
                _job("Data Engineer", "EY", _text("b")),
            )
        )

    def test_same_title_with_edited_text_is_repeat(self) -> None:
        self.assertTrue(
            self._is_repeat(
                _job("Data Engineer", "EY", _text("a")),
                _job("Data Engineer", "EY", f"{_text('a')} {_text('b', 20)}"),
            )
        )

    def test_without_text_uses_title_and_company(self) -> None:
        known = _job("AI Engineer (Remote, Cartago)", "Blacksmith Agency", _text("a"))

        self.assertTrue(self._is_repeat(known, _job("AI Engineer (Remote, Heredia)", "Blacksmith Agency")))
        self.assertFalse(self._is_repeat(known, _job("AI Engineer (Remote, Heredia)", "Other")))
        self.assertFalse(self._is_repeat(known, _job("Senior AI Engineer", "Blacksmith Agency")))

    def test_without_text_or_company_is_not_repeat(self) -> None:
        self.assertFalse(self._is_repeat(_job("AI Engineer", ""), _job("AI Engineer", "")))
