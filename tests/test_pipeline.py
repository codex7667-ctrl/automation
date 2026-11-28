import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import requests

from studio import publish
from studio.project import ROOT, new_episode, read, save
from studio.writers import Router, request_model, write_episode


def limited():
    response = requests.Response()
    response.status_code = 429
    response.headers["Retry-After"] = "90"
    return requests.HTTPError(response=response)


class ContinuityTests(unittest.TestCase):
    def test_provider_adapters_send_the_same_json_context(self):
        context = {
            "source": {"notes": "test observation"},
            "previous_scenes": [{"heading": "First scene"}],
        }
        encoded = json.dumps({"heading": "Next scene"})
        with patch.dict(
            "os.environ",
            {"GEMINI_API_KEY": "test", "GROQ_API_KEY": "test", "OLLAMA_MODEL": "test"},
        ):
            for name in ("gemini", "groq", "ollama"):
                with self.subTest(provider=name), patch("requests.post") as post:
                    msg = {"content": encoded}
                    post.return_value.json.return_value = (
                        {"message": msg}
                        if name == "ollama"
                        else {"choices": [{"message": msg}]}
                    )
                    self.assertEqual(
                        request_model(name, context), {"heading": "Next scene"}
                    )
                    sent = post.call_args.kwargs["json"]["messages"]
                    self.assertEqual(json.loads(sent[1]["content"]), context)

    def test_backup_receives_same_snapshot_then_resumes_after_restart(self):
        demo = read(ROOT / "examples/moon.json")
        channel = read(ROOT / "channel.json")
        attempts = []

        def first(provider, context):
            attempts.append((provider, json.dumps(context, sort_keys=True)))
            if "plan" not in context:
                return demo["plan"]
            index = len(context["previous_scenes"])
            if provider == "primary" and index == 2:
                raise limited()
            if index == 3:
                raise requests.Timeout()
            return {**demo["scenes"][index], "prop": "orbit"}

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "episode.json"
            cooldown = Path(folder) / "cooldown.json"
            with patch("studio.project.MEMORY", Path(folder)):
                ep = new_episode(demo["source"], channel)
            with self.assertRaisesRegex(ValueError, "Writing paused"):
                write_episode(ep, path, Router(["primary", "backup"], first, cooldown))
            partial = read(path)
            self.assertEqual(len(partial["scenes"]), 3)
            self.assertEqual(
                partial["writers"], ["primary", "primary", "primary", "backup"]
            )
            self.assertEqual(attempts[3][1], attempts[4][1])
            snapshot = json.loads(attempts[4][1])
            self.assertEqual(snapshot["previous_scenes"], partial["scenes"][:2])
            self.assertEqual(snapshot["source"], demo["source"])
            self.assertEqual(snapshot["channel"], channel)

            def resume(provider, context):
                self.assertEqual(provider, "backup")
                self.assertEqual(context["previous_scenes"], partial["scenes"][:3])
                return {**demo["scenes"][3], "prop": "orbit"}

            write_episode(
                partial, path, Router(["primary", "backup"], resume, cooldown)
            )
            self.assertEqual(len(read(path)["scenes"]), 4)

    def test_bad_evidence_is_never_checkpointed(self):
        demo = read(ROOT / "examples/moon.json")
        ep = {
            **demo,
            "channel": read(ROOT / "channel.json"),
            "scenes": [],
            "writers": [],
        }

        def invalid(provider, context):
            return {
                **demo["scenes"][0],
                "prop": "orbit",
                "evidence": "Invented reference.",
            }

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "draft.json"
            with self.assertRaisesRegex(ValueError, "Evidence"):
                write_episode(ep, path, Router(["test"], invalid))
            self.assertFalse(path.exists())


class UploadTests(unittest.TestCase):
    def test_youtube_resumes_at_server_offset(self):
        with tempfile.TemporaryDirectory() as folder:
            video = Path(folder) / "test.mp4"
            video.write_bytes(b"0123456789")
            session = Path(folder) / "session.json"
            save(session, {"url": "https://www.googleapis.com/upload/session"})

            def put(url, **args):
                response = Mock()
                if args["data"] == b"":
                    response.status_code = 308
                    response.headers = {"Range": "bytes=0-3"}
                else:
                    self.assertEqual(args["headers"]["Content-Range"], "bytes 4-9/10")
                    self.assertEqual(args["data"].read(), b"456789")
                    response.status_code = 201
                    response.json.return_value = {"id": "test-id"}
                return response

            client = Mock()
            client.put.side_effect = put
            with patch.object(publish, "google_session", return_value=client):
                self.assertEqual(
                    publish.youtube(
                        video, {}, {"stage": "uploading"}, Mock(), False, False, session
                    ),
                    "test-id",
                )
            client.post.assert_not_called()

    def test_facebook_drafts_then_skips_duplicate(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "episode.json"
            video = Path(folder) / "video.mp4"
            video.write_bytes(b"fake media")
            ep = {"id": "example"}
            meta = {
                "title": "Example",
                "description": "Demo",
                "duration": 42,
                "video_hash": "hash",
            }
            responses = [
                {
                    "video_id": "123",
                    "upload_url": "https://rupload.facebook.com/video-upload/123",
                },
                {"success": True},
                {"success": True},
            ]

            def post(url, **kwargs):
                if kwargs.get("json", {}).get("upload_phase") == "finish":
                    self.assertEqual(kwargs["json"]["video_state"], "DRAFT")
                r = Mock()
                r.json.return_value = responses.pop(0)
                return r

            with (
                patch.dict(
                    "os.environ", {"FB_PAGE_TOKEN": "test", "FB_PAGE_ID": "123"}
                ),
                patch.object(publish, "checked_video", return_value=(video, meta)),
                patch("requests.post", side_effect=post) as calls,
            ):
                publish.publish(ep, path, "facebook", False, False)
                publish.publish(read(path), path, "facebook", False, False)
                self.assertEqual(calls.call_count, 3)
                self.assertEqual(
                    read(path)["uploads"]["facebook"]["stage"], "submitted"
                )
