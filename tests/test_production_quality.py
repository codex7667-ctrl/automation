import unittest

from PIL import Image

from studio import narrator, speech_check, story


class ProductionQualityTests(unittest.TestCase):
    def test_spoken_forms_leave_names_inside_other_words_alone(self):
        line = "Vijayanagara greeted Apollo 17 on the 21st."
        self.assertEqual(
            narrator.spoken_text(line),
            "Vijaya Nagara greeted Apollo seventeen on the twenty first.",
        )
        self.assertEqual(
            narrator.spoken_text(
                "Nottingham and Hampi", {"Hampi": "Humpee", "ham": "x"}
            ),
            "Nottingham and Humpee",
        )
        self.assertEqual(
            narrator.spoken_text("3.14 and 1,200"), "3.14 and one thousand two hundred"
        )
        self.assertEqual(
            narrator.phrases("Dr. Lee spoke. Then the bell rang."),
            ["Dr. Lee spoke.", "Then the bell rang."],
        )

    def test_detects_added_repetitions_and_missing_phrases(self):
        text = "The rover camera followed the module into the dark sky"
        self.assertIn(
            "repeated",
            speech_check.problem(text, text.replace("dark sky", "dark sky dark sky")),
        )
        self.assertIn(
            "missing", speech_check.problem(text, "The rover camera the dark sky")
        )
        self.assertFalse(
            speech_check.problem("She had had enough time", "She had had enough time")
        )
        self.assertFalse(speech_check.problem(text, text.replace("rover", "r over")))

    def test_resumed_episode_uses_its_last_working_local_writer(self):
        from studio.writers import Router

        calls = []

        def send(name, context):
            calls.append(name)
            if name == "groq":
                raise ValueError("unavailable")
            return {"ok": True}

        router = Router(names=["groq", "ollama:large", "ollama:small"], send=send)
        router.remember_local_writer(["ollama:small", "saved-outline"])
        _, name = router.write({"previous_scenes": []}, lambda value: None)
        self.assertEqual((calls, name), (["groq", "ollama:small"], "ollama:small"))
        self.assertEqual(router.names, ["groq", "ollama:large", "ollama:small"])

    def test_written_stutters_and_recognized_digits(self):
        from studio.writers import repeated_phrase

        self.assertTrue(repeated_phrase("The red gate the red gate opened."))
        self.assertTrue(repeated_phrase("They crossed the the river."))
        self.assertFalse(repeated_phrase("They had had time."))
        self.assertFalse(repeated_phrase("Ships passed Bora Bora."))
        self.assertFalse(speech_check.problem("Apollo seventeen", "Apollo 17"))

    def test_one_repeated_word_and_natural_year(self):
        self.assertTrue(
            speech_check.problem(
                "He closed the wooden gate.", "He closed the the wooden gate."
            )
        )
        self.assertFalse(
            speech_check.problem("They had had time.", "They had had time.")
        )
        self.assertEqual(
            narrator.spoken_text("Built in 1565."), "Built in fifteen sixty five."
        )

    def test_no_writer_produces_a_persisted_source_backed_story(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from studio.story_format import story_channel
        from studio.writers import Router, write_episode

        evidence = [
            "Merchants brought woven cloth to the stone bazaar.",
            "A raised canal carried water along the hillside.",
            "Carved pillars supported the roof of the inner hall.",
            "A royal procession crossed the river on a wooden raft.",
        ]
        episode = {
            "source": {"title": "Life in the valley", "notes": " ".join(evidence)},
            "channel": story_channel({}, 4),
            "history": [],
            "scenes": [],
            "writers": [],
        }
        with TemporaryDirectory() as temp:
            path = Path(temp) / "episode.json"
            write_episode(episode, path, Router(names=[]))
            self.assertTrue(path.exists())
            self.assertEqual([s["evidence"] for s in episode["scenes"]], evidence)
            self.assertTrue(all(s["picture"] for s in episode["scenes"]))

    def test_drawn_panels_follow_the_fact_and_compose_both_formats(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from studio import panels

        source = {"title": "How Apollo 17 filmed departure"}
        scenes = [
            {
                "heading": "Remote camera",
                "narration": "Ed Fendell operated the camera from Mission Control.",
            },
            {
                "heading": "The signal delay",
                "narration": "Signals traveled between Earth and the Moon.",
            },
        ]
        self.assertEqual(
            [panels.scene_kind(s, source, i) for i, s in enumerate(scenes)],
            ["control", "signal"],
        )
        with TemporaryDirectory() as temp:
            target = Path(temp) / "panel.png"
            for short, expected in ((False, (1280, 720)), (True, (720, 1280))):
                with self.subTest(short=short):
                    panels.render(scenes[0], source, 0, short, target)
                    with Image.open(target) as im:
                        self.assertEqual(im.size, expected)
                        self.assertGreater(
                            len(im.resize((100, 100)).getcolors(10000)), 30
                        )
        self.assertEqual(
            panels.scene_kind(
                {"narration": "Merchants met in the bazaar."}, {"title": "Hampi"}, 0
            ),
            "market",
        )

    def test_shots_share_art_direction_and_fit_the_requested_screen(self):
        episode = {"source": {"title": "A history of Hampi"}, "channel": {}}
        first = {"picture": "A merchant shows a necklace at a stone market"}
        second = {"picture": "A carved stone pillar stands inside a temple"}
        p, seed, w, h = story.picture_settings(first, episode, 0)
        q, next_seed, _, _ = story.picture_settings(second, episode, 1)
        self.assertEqual(seed, next_seed)
        self.assertNotEqual(p, q)
        self.assertIn(story.ART_DIRECTION, p)
        self.assertGreater(w, h)
        episode["channel"]["delivery"] = "short"
        _, _, w, h = story.picture_settings(first, episode, 0)
        self.assertLess(w, h)
        frame = Image.new("RGB", (w, h), "red")
        _, frames, panel = next(story.artwork_views(frame, 24, size=(720, 1280)))
        self.assertEqual((frames, panel.size), (24, (720, 1280)))
        self.assertEqual(panel.getpixel((10, 10)), (255, 0, 0))
