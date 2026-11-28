import os
import unittest
from unittest.mock import MagicMock, patch

from studio import cloud_login
from studio.project import article_notes
from studio.writers import ollama_schema


class CloudStudioTests(unittest.TestCase):
    def test_labels_select_drawings_and_preserve_the_saved_scene(self):
        from studio.art import scene_for_drawing

        scene = {
            "prop": "label",
            "label": "Lunar rover",
            "narration": "Wear red and blue glasses.",
        }
        drawing = scene_for_drawing(scene)
        self.assertEqual((drawing["prop"], drawing["anaglyph"]), ("rover", True))
        self.assertEqual(scene["prop"], "label")
        self.assertEqual(scene_for_drawing({"label": "Lunar Module"})["prop"], "lander")
        self.assertEqual(scene_for_drawing({"label": "new subject"})["prop"], "label")
        self.assertEqual(
            scene_for_drawing({"label": "rover", "prop": "rocket"})["prop"], "rocket"
        )

    def test_stereo_drawing_has_distinct_eyes_and_moves(self):
        from PIL import Image, ImageChops
        from studio.art import W, H, draw_anaglyph

        first = Image.new("RGB", (W, H))
        second = first.copy()
        draw_anaglyph(first, "rover", 0, 0)
        draw_anaglyph(second, "rover", 1, 0.5)
        red, green, blue = first.split()
        self.assertIsNotNone(ImageChops.difference(red, green).getbbox())
        self.assertIsNone(ImageChops.difference(green, blue).getbbox())
        self.assertIsNotNone(ImageChops.difference(first, second).getbbox())

    def test_source_excerpts_survive_cleaning_and_match_scene_schema(self):
        article = "Apollo 17 astronauts parked their rover in the valley. " * 3
        raw = "Navigation Explanation: " + article + "Tomorrow’s picture: other story"
        notes = article_notes("APOD: Rover", raw)
        self.assertEqual(notes, article.strip())
        schema = ollama_schema({"source": {"notes": notes}, "previous_scenes": []})
        self.assertEqual(
            set(schema["properties"]["evidence"]["enum"]),
            {article.split(". ")[0] + "."},
        )
        self.assertEqual(article_notes("Another feed", raw), raw)

    @patch.dict(os.environ, {"OLLAMA_MODELS": "big,small,big"}, clear=True)
    @patch("studio.writers.requests.post")
    def test_named_models_keep_the_same_prompt_after_a_quota_error(self, post):
        import requests
        from studio.writers import Router

        limited = requests.Response()
        limited.status_code = 429
        ok = MagicMock()
        ok.json.return_value = {"message": {"content": '{"title":"test"}'}}
        post.side_effect = [limited, ok]
        context = {"channel": {"beats": ["opening"]}, "source": {"notes": "A source."}}
        result, name = Router().write(context, lambda value: value["title"])
        calls = [call.kwargs["json"] for call in post.call_args_list]
        self.assertEqual([call["model"] for call in calls], ["big", "small"])
        self.assertEqual(calls[0]["messages"], calls[1]["messages"])
        self.assertEqual(result["title"], "test")
        self.assertEqual(name, "ollama:small")

    @patch.dict(
        os.environ,
        {
            "CODESPACE_NAME": "test",
            "GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN": "example.com",
        },
    )
    @patch("google_auth_oauthlib.flow.Flow.from_client_config")
    @patch("studio.cloud_login.make_server")
    def test_callback_ignores_other_requests_before_matching_state(
        self, make_server, create_flow
    ):
        flow = create_flow.return_value
        flow.authorization_url.return_value = (
            "https://example.com/authorize",
            "expected",
        )
        queries = iter(["code=ignore&state=other", "code=matched&state=expected"])
        statuses = []

        def listen(host, port, app, **kwargs):
            server = MagicMock()

            def handle():
                app(
                    {"PATH_INFO": "/oauth2/callback", "QUERY_STRING": next(queries)},
                    lambda status, headers: statuses.append(status),
                )

            server.__enter__.return_value.handle_request.side_effect = handle
            return server

        make_server.side_effect = listen
        config = {"web": {"redirect_uris": [cloud_login.redirect_uri()]}}
        self.assertIs(cloud_login.authorize(config, []), flow.credentials)
        self.assertEqual(statuses, ["404 Not Found", "200 OK"])
        flow.fetch_token.assert_called_once_with(code="matched", timeout=30)
