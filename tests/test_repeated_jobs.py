from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from jobhound.app import JobHoundApp
from jobhound.models import Job
from jobhound.repositories import JobRepository


def _job(job_id: str, title: str) -> Job:
    return Job(id=job_id, site="linkedin", title=title, company="Acme", url=f"https://x/{job_id}")


class RepeatedJobsTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(tmp_dir.cleanup)
        self.db_path = Path(tmp_dir.name) / "jobs.sqlite"
        self.notifier = MagicMock(enabled=True)
        self.notifier.notify_job.return_value = True
        self.scores: dict[str, int] = {}
        self.profile = SimpleNamespace(
            id="p", display_name="P", score_threshold=72, search_terms=(), cv_text=""
        )

    def _run(self, *jobs: Job) -> None:
        app = JobHoundApp(MagicMock(), JobRepository(self.db_path), self.notifier)
        app._scorer_for = lambda _: MagicMock(
            score=lambda _cv, job: (self.scores.get(job.id, 90), "ok")
        )
        app._scrape_jobs = lambda *_: iter(jobs)
        app._run_profile_once(self.profile)

    def _notified_ids(self) -> list[str]:
        return [call.args[0].id for call in self.notifier.notify_job.call_args_list]

    def test_copies_are_notified_once_across_runs(self) -> None:
        cartago = _job("1", "AI Engineer (Remote, Cartago)")
        heredia = _job("2", "AI Engineer (Remote, Heredia)")

        self._run(cartago, heredia)
        self._run(cartago, heredia)
        self._run(_job("3", "AI Engineer (Remote, Alajuela)"))

        self.assertEqual(self._notified_ids(), ["1"])

    def test_low_score_does_not_block_a_later_copy(self) -> None:
        self.scores["1"] = 60

        self._run(_job("1", "AI Strategist"))
        self._run(_job("2", "AI Strategist"))

        self.assertEqual(self._notified_ids(), ["2"])

    def test_low_score_does_not_block_a_copy_in_the_same_run(self) -> None:
        self.scores["1"] = 60

        self._run(_job("1", "AI Strategist"), _job("2", "AI Strategist"))

        self.assertEqual(self._notified_ids(), ["2"])

    def test_pending_telegram_match_blocks_its_copies(self) -> None:
        self.notifier.notify_job.return_value = False
        self._run(_job("1", "AI Engineer"))
        self._run(_job("2", "AI Engineer"))
        self.notifier.notify_job.return_value = True
        self._run(_job("2", "AI Engineer"))

        self.assertEqual(self._notified_ids(), ["1", "1", "1"])

    def test_job_is_notified_again_after_window(self) -> None:
        self._run(_job("1", "AI Engineer"))
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("UPDATE jobs SET seen_at = datetime('now', '-91 days')")
        self._run(_job("2", "AI Engineer"))

        self.assertEqual(self._notified_ids(), ["1", "2"])
