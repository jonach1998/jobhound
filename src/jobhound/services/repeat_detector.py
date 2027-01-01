from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from jobhound.models import Job

REMOTE_TAG = re.compile(r"\([^()]*\bremot[eoa]\b[^()]*\)", re.IGNORECASE)
PHRASE_WORDS = 5
MIN_PHRASES = 30
SAME_TITLE_SIMILARITY = 0.5
OTHER_TITLE_SIMILARITY = 0.9


@dataclass(frozen=True, slots=True)
class _Fingerprint:
    job: Job
    title: str
    company: str
    phrases: frozenset[str]


class RepeatDetector:
    def __init__(self, known_jobs: Iterable[Job]) -> None:
        self._known = [_fingerprint(job) for job in known_jobs]

    def add(self, job: Job) -> None:
        self._known.append(_fingerprint(job))

    def find(self, job: Job) -> Job | None:
        candidate = _fingerprint(job)
        for known in self._known:
            if _is_repeat(candidate, known):
                return known.job
        return None


def _is_repeat(a: _Fingerprint, b: _Fingerprint) -> bool:
    same_title = a.title == b.title
    if a.phrases and b.phrases:
        required = SAME_TITLE_SIMILARITY if same_title else OTHER_TITLE_SIMILARITY
        return _similarity(a.phrases, b.phrases) >= required
    return same_title and bool(a.company) and a.company == b.company


def _similarity(a: frozenset[str], b: frozenset[str]) -> float:
    return len(a & b) / len(a | b)


def _fingerprint(job: Job) -> _Fingerprint:
    return _Fingerprint(
        job=job,
        title=_sorted_words(REMOTE_TAG.sub(" ", job.title)),
        company=_sorted_words(job.company),
        phrases=_phrases(job.description),
    )


def _phrases(text: str) -> frozenset[str]:
    words = _words(text)
    phrases = frozenset(
        " ".join(words[i : i + PHRASE_WORDS]) for i in range(len(words) - PHRASE_WORDS + 1)
    )
    return phrases if len(phrases) >= MIN_PHRASES else frozenset()


def _sorted_words(text: str) -> str:
    return " ".join(sorted(_words(text)))


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())
