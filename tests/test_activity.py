import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from filelock import FileLock

from studio import activity
from studio.project import save


@unittest.skipUnless(Path("/proc/locks").exists(), "Linux Codespace lock observations")
class BuildActivityTest(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.ep = self.root / "episode.json"
        self.job = dict(
            id="abc", episode="episode", stage="Writing", status="running", updated=2
        )
        for p in (
            patch.object(activity, "DESK", self.root),
            patch.object(activity, "episode_path", return_value=self.ep),
        ):
            p.start()
            self.addCleanup(p.stop)
        self.write_scene_count(1)

    def write_scene_count(self, n):
        save(
            self.ep,
            {
                "plan": {"outline": []},
                "channel": {"beats": [1, 2, 3]},
                "scenes": ["saved"] * n,
            },
        )

    def sample(self, old=None, sockets=None):
        return activity.observe(
            self.job, old or {}, activity.lock_owners(), sockets or set(), 100
        )

    def test_worker_release_and_last_checkpoint(self):
        with FileLock(str(self.root / "worker.lock")):
            with (
                FileLock(str(self.ep) + ".lock"),
                patch.object(
                    activity, "local_model_sockets", return_value={"socket:[123]"}
                ),
            ):
                first, sockets = self.sample()
                self.assertEqual(first["state"], "working")
                self.write_scene_count(2)
                second, sockets = self.sample(first, sockets)
                self.assertEqual(second["state"], "model")
                self.assertEqual(second["checkpoint"]["scenes"], 2)
                self.assertIn(
                    "Saved 2 of 3 scenes", [text for _, text in second["events"]]
                )
                repeated, _ = self.sample(second, sockets)
                self.assertEqual(repeated["events"], second["events"])
            released, _ = self.sample(second)
            self.assertEqual(released["state"], "unassigned")
        stopped, _ = self.sample(released)
        self.assertEqual(stopped["state"], "stopped")
        self.assertEqual(stopped["checkpoint"], second["checkpoint"])

    def test_unavailable_telemetry_and_job_retry(self):
        unknown, _ = activity.observe(self.job, {}, None, set(), 100)
        self.assertEqual(unknown["state"], "unconfirmed")
        self.job.update(status="failed", stage="Needs attention")
        failed, _ = self.sample(unknown)
        self.assertEqual(failed["state"], "failed")
        self.job.update(status="queued", stage="Queued")
        queued, _ = self.sample(failed)
        self.assertEqual(queued["state"], "stopped")
        self.assertEqual(queued["checkpoint"], failed["checkpoint"])
        with FileLock(str(self.root / "worker.lock")):
            ready, _ = self.sample(queued)
        self.assertEqual(ready["state"], "queued")

    def test_cpu_requires_two_samples_of_same_runner(self):
        key = ("123", "start")
        self.assertIsNone(activity.cpu_sample({key: 100}, {("123", "new"): 30}, 5))
        before = {key: 100}
        self.assertEqual(
            activity.cpu_sample(before, before, 5), {"used": 0, "window": 5}
        )
        self.assertEqual(
            activity.cpu_sample(before, {key: 100 + os.sysconf("SC_CLK_TCK")}, 5)[
                "used"
            ],
            1,
        )
