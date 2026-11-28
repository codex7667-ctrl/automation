"""Smoke-test the owner's workflow with isolated storage and no external uploads."""

import json
import math
import struct
import os
import shutil
import subprocess
import tempfile
import unittest
import wave
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image
from studio import (
    dashboard,
    desk_accounts,
    desk_jobs,
    discovery,
    project,
    publish,
    render,
    story,
)


class DashboardTests(unittest.TestCase):
    def setUp(self):
        stack = self.enterContext(ExitStack())
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.root = root
        memory, output, desk = root / "episodes", root / "output", root / "desk"
        for module, name, value in [
            (project, "MEMORY", memory),
            (dashboard, "MEMORY", memory),
            (desk_jobs, "MEMORY", memory),
            (dashboard, "SECRETS", root / "secrets"),
            (desk_jobs, "DESK", desk),
            (discovery, "CACHE", desk / "topics.json"),
            (dashboard, "PREFS", desk / "preferences.json"),
            (dashboard.revenue, "REPORT", desk / "rpm.json"),
            (render, "OUTPUT", output),
            (desk_jobs, "OUTPUT", output),
            (dashboard, "OUTPUT", output),
        ]:
            stack.enter_context(patch.object(module, name, value))
        stack.enter_context(
            patch.object(desk_jobs, "active_models", return_value=([], []))
        )
        stack.enter_context(patch.object(desk_accounts, "choices", return_value=[]))
        stack.enter_context(
            patch.object(
                desk_accounts,
                "status",
                return_value={
                    key: {"connected": False} for key in ("youtube", "facebook")
                },
            )
        )
        self.client = dashboard.create_app().test_client()
        self.topic = discovery.candidate(
            "Culture",
            "Test records",
            "https://example.org/archive",
            "A documentary test source with enough recorded detail for the storyboard. "
            * 16,
            "Test archive",
        )
        project.save(
            discovery.CACHE, {"items": [self.topic], "updated": None, "warnings": []}
        )
        state = self.client.get("/api/state")
        self.assertEqual(state.status_code, 200)
        self.headers = {"X-Studio-Token": state.json["csrf"]}

    def build(self, kind, count, **options):
        return self.client.post(
            "/api/build",
            json={
                "topic": self.topic["id"],
                "format": kind,
                "scenes": count,
                **options,
            },
            headers=self.headers,
        )

    def test_defaults_and_input_validation(self):
        self.assertEqual(
            self.client.get("/api/state").json["preferences"]["targets"], []
        )
        self.assertEqual(self.client.post("/api/build", json={}).status_code, 403)
        self.assertEqual(self.build("short", 12).status_code, 400)
        self.assertEqual(self.build("video", 12, targets=["facebook"]).status_code, 400)
        self.assertEqual(self.build("short", 4).status_code, 202)
        self.assertEqual(self.build("short", 4).status_code, 400)
        self.assertEqual(len(desk_jobs.recent()), 1)

    @unittest.skipUnless(
        shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg"
    )
    def test_both_formats_reach_library_and_play(self):
        frame = self.root / "plate.png"
        Image.new("RGB", (160, 90), "#3a576b").save(frame)
        voice = self.root / "voice.wav"
        with wave.open(str(voice), "wb") as track:
            track.setparams((1, 2, 24000, 0, "NONE", "PCM"))
            track.writeframes(
                b"".join(
                    struct.pack(
                        "<h", int(5500 * math.sin(i * 2 * math.pi * 270 / 24000))
                    )
                    for i in range(19200)
                )
            )

        def script(ep, path, router):
            ep["plan"] = {
                "title": "Archive test",
                "description": "A source-grounded episode.",
            }
            ep["scenes"] = [
                {
                    "narration": "One recorded fact.",
                    "heading": f"Scene {i}",
                    "picture": "An illustrated archive.",
                }
                for i, _ in enumerate(ep["channel"]["beats"])
            ]
            project.save(path, ep)

        with (
            patch.object(desk_jobs, "write_episode", side_effect=script),
            patch.object(story, "ensure_story_tools"),
            patch.object(story, "voice_asset", return_value=voice),
            patch.object(story, "picture_asset", return_value=frame),
            patch.object(desk_jobs, "publish") as upload,
        ):
            for kind, count, size in [
                ("short", 4, (720, 1280)),
                ("video", 12, (1280, 720)),
            ]:
                with self.subTest(kind=kind):
                    job = self.build(kind, count)
                    self.assertEqual(job.status_code, 202, job.json)
                    with desk_jobs.database() as db:
                        row = db.execute(
                            "SELECT * FROM jobs WHERE id=?", (job.json["id"],)
                        ).fetchone()
                    desk_jobs.run(row)
                    episode = row["episode"]
                    folder = render.OUTPUT / episode
                    streams = json.loads(
                        subprocess.check_output(
                            [
                                "ffprobe",
                                "-v",
                                "error",
                                "-show_streams",
                                "-of",
                                "json",
                                str(folder / "video.mp4"),
                            ]
                        )
                    )["streams"]
                    self.assertEqual((streams[0]["width"], streams[0]["height"]), size)
                    self.assertEqual(
                        {s["codec_type"] for s in streams},
                        {"video", "audio", "subtitle"},
                    )
                    with self.client.get(
                        f"/media/{episode}/video.mp4", headers={"Range": "bytes=0-15"}
                    ) as preview:
                        self.assertEqual(
                            (preview.status_code, len(preview.data)), (206, 16)
                        )
                    entry = next(
                        e
                        for e in self.client.get("/api/state").json["episodes"]
                        if e["id"] == episode
                    )
                    self.assertEqual(
                        (entry["state"], entry["format"], entry["scenes"]),
                        ("Ready", kind.title(), count),
                    )
            upload.assert_not_called()

    def test_page_video_draft_and_interrupted_submission(self):
        mp4 = self.root / "video.mp4"
        mp4.write_bytes(b"fixture")
        receipt = {}

        def response(body):
            result = Mock(status_code=200)
            result.json.return_value = body
            return result

        creds = {
            "user_token": "test-user",
            "page_id": "page",
            "page_token": "test-page",
        }
        with (
            patch.dict(os.environ, {"FB_APP_ID": "test-app"}),
            patch.object(desk_accounts, "fb_creds", return_value=creds),
            patch.object(
                publish.requests, "get", return_value=response({"file_offset": "0"})
            ),
            patch.object(
                publish.requests,
                "post",
                side_effect=[
                    response({"id": "upload:session"}),
                    response({"h": "file"}),
                    response({"id": "video-id"}),
                ],
            ) as post,
        ):
            meta = {"title": "Fixture", "description": "Fixture upload"}
            self.assertEqual(
                publish.facebook_page_video(mp4, meta, receipt, receipt.update, False),
                "video-id",
            )
            self.assertEqual(post.call_args.kwargs["data"]["published"], "false")
            with self.assertRaisesRegex(ValueError, "already have accepted"):
                publish.facebook_page_video(mp4, meta, receipt, receipt.update, False)
            self.assertEqual(post.call_count, 3)
