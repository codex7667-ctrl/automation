import json
import shutil
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from studio import story
from studio.story_format import story_channel
from studio.writers import Router, ollama_schema, write_episode


class StoryTests(unittest.TestCase):
    def test_history_cli_and_saved_outline(self):
        from studio.__main__ import parser
        from studio.project import read, ROOT
        from studio.writers import outline_scene

        args = parser().parse_args(["create", "--history", "--narrate-outline"])
        self.assertTrue(args.history and args.narrate_outline)
        source = read(ROOT / "examples/roman-aqueduct.json")
        episode = {
            "source": source,
            "scenes": [],
            "plan": {"outline": ["Gravity carried water along a shallow slope."]},
        }
        scene = outline_scene(episode, 0)
        self.assertIn("slope", scene["evidence"])
        self.assertEqual(scene["narration"], episode["plan"]["outline"][0])

    def test_writer_rejects_a_repeated_shot_and_continues_with_shared_memory(self):
        channel = story_channel({}, 4)
        samples = [
            "Builders cut limestone from a nearby quarry.",
            "Stone arches carry the top channel over the river.",
            "Gravity moves water along a gentle slope.",
            "Fresh water arrives in the city each day.",
        ]
        pictures = [
            "Quarry workers chisel pale blocks in morning light",
            "Wide bridge spanning a blue river between cliffs",
            "Close-up of clear water passing over a shallow incline",
            "People at a city fountain fill their terracotta jars",
        ]
        episode = {
            "channel": channel,
            "source": {"notes": " ".join(samples)},
            "history": [],
            "writers": [],
            "scenes": [],
            "plan": {"outline": samples},
        }

        def respond(provider, context):
            number = context["scene_number"] - 1
            if number == 1 and provider == "first":
                number = 0
            if provider == "second":
                self.assertEqual(context["previous_scenes"][0]["narration"], samples[0])
            schema = ollama_schema(context)
            self.assertEqual(
                set(schema["required"]), {"picture", "narration", "evidence", "heading"}
            )
            return {
                "heading": samples[number][:30],
                "narration": samples[number],
                "picture": pictures[number],
                "evidence": samples[number],
            }

        with tempfile.TemporaryDirectory() as work:
            write_episode(
                episode,
                Path(work) / "episode.json",
                Router(["first", "second"], respond),
            )
        self.assertEqual(episode["writers"], ["first", "second", "first", "first"])
        self.assertEqual([s["picture"] for s in episode["scenes"]], pictures)

    def test_resume_repairs_duplicate_assignments_and_preserves_good_checkpoints(self):
        from studio.project import read, save
        from studio.writers import outline_scene, template_text

        facts = [
            "Workers fired the clay bricks in a kiln.",
            "Caravans carried pepper between the two ports.",
            "Stone cisterns caught the winter rainfall.",
            "Market stalls lined the eastern entrance.",
            "A painted inscription recorded the town charter.",
        ]
        channel = story_channel({}, 4)
        channel["example"] = "An unrelated sentence about a console."
        label = channel["beats"][1] + ": "
        episode = {
            "channel": channel,
            "source": {"title": "The port", "notes": " ".join(facts)},
            "history": [],
            "scenes": [],
            "writers": ["planner"],
            "plan": {
                "outline": [facts[0], label + facts[0], facts[0], channel["example"]]
            },
        }
        good = outline_scene(episode, 0)
        episode["scenes"].append(good)
        episode["writers"].append("writer")
        episode["scenes"].append({**good, "narration": label + facts[0]})
        episode["writers"].append("saved-outline")
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "draft.json"
            save(path, episode)
            original = read(path)
            write_episode(episode, path, Router([]), use_outline=True)
            self.assertEqual(
                read(path.with_suffix(".before-outline-repair.bak")), original
            )
            self.assertEqual(episode["scenes"][0], good)
            self.assertEqual(len({s["narration"] for s in episode["scenes"]}), 4)
            self.assertTrue(
                all(
                    s["evidence"] in facts
                    and not template_text(s["narration"], channel)
                    for s in episode["scenes"]
                )
            )
            self.assertEqual(episode["writers"][1:3], ["writer", "source-recovery"])
            # Reopen after scene three was checkpointed, with the new assignments already persisted.
            partial = read(path)
            partial["scenes"].pop()
            partial["writers"].pop()
            save(path, partial)
            write_episode(partial, path, Router([]), use_outline=True)
            self.assertEqual(partial, episode)
            self.assertEqual(
                read(path.with_suffix(".before-outline-repair.bak")), original
            )

    def test_insufficient_research_does_not_partially_change_a_draft(self):
        from studio.project import read, save

        fact = "A stone bridge linked both banks of the river."
        episode = {
            "channel": story_channel({}, 4),
            "source": {"notes": fact},
            "history": [],
            "scenes": [],
            "writers": ["writer"],
            "plan": {"outline": [fact] * 4},
        }
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "draft.json"
            save(path, episode)
            with self.assertRaisesRegex(ValueError, "unused, distinct"):
                write_episode(episode, path, Router([]), use_outline=True)
            self.assertEqual(read(path), episode)

    @unittest.skipUnless(
        shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs ffmpeg"
    )
    def test_render_aligned_widescreen_and_portrait_with_captions(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            pictures = []
            for i, color in enumerate(["teal", "orange"]):
                path = d / f"{i}.png"
                Image.new("RGB", (128, 80), color).save(path)
                pictures.append(path)
            voice = d / "voice.wav"
            with wave.open(str(voice), "wb") as w:
                w.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
                w.writeframes(bytes(2 * 48000 * 2))
            episode = {
                "channel": {"voice": "M1"},
                "plan": {"title": "Test", "description": "Test story"},
                "source": {"url": "https://example.org/"},
                "scenes": [
                    {
                        "heading": str(i),
                        "narration": "A short spoken line.",
                        "picture": f"Panel {i}",
                    }
                    for i in range(2)
                ],
            }
            with (
                patch.object(story, "ensure_story_tools"),
                patch.object(story, "picture_asset", side_effect=pictures),
                patch.object(story, "voice_asset", return_value=voice),
                patch.object(story, "MEMORY", d / "memory" / "episodes"),
            ):
                video = story.render_story(episode, d, "ffmpeg")
                meta = json.loads((d / "metadata.json").read_text())
                reel, reelmeta = story.facebook_copy(video, meta)
            timeline = json.loads((d / "storyboard.json").read_text())["shots"]
            self.assertEqual([s["start_frame"] for s in timeline], [0, 54])
            self.assertEqual(meta["duration"], 4.5)
            self.assertNotEqual(meta["video_hash"], reelmeta["video_hash"])
            self.assertIn("00:00:02,250", (d / "captions.srt").read_text())
            for media, size in ((video, (1280, 720)), (reel, (720, 1280))):
                streams = json.loads(
                    subprocess.check_output(
                        [
                            "ffprobe",
                            "-v",
                            "error",
                            "-show_streams",
                            "-of",
                            "json",
                            str(media),
                        ]
                    )
                )["streams"]
                self.assertEqual(
                    [s["codec_type"] for s in streams], ["video", "audio", "subtitle"]
                )
                self.assertEqual((streams[0]["width"], streams[0]["height"]), size)
                self.assertEqual(
                    (streams[0]["nb_frames"], streams[0]["avg_frame_rate"]),
                    ("108", "24/1"),
                )
