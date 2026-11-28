"""Render a widescreen explanation with one original illustration per spoken beat."""

import hashlib
import json
import math
import os
import subprocess
import tempfile
import wave
from pathlib import Path

from filelock import FileLock
from PIL import Image, ImageOps

from . import archive, narrator
from .project import MEMORY, ROOT, save
from .render import FPS, RATE, captions, fingerprint, timestamp

ILLUSTRATOR = ROOT / "memory" / "illustrator"
PORTABLE = ILLUSTRATOR / "portable" / "sd-cli"
MODEL = ILLUSTRATOR / "dreamshaper.safetensors"
ART_DIRECTION = (
    "Wide single-panel editorial comic illustration, ink outlines, matte gouache colors, "
    "warm ochre highlights, slate blue shadows, expressive silhouettes, detailed setting, "
    "strong focal point, simple shapes, cinematic composition, no lettering. "
)


def cache_file(kind, settings, extension, create):
    digest = hashlib.sha256(json.dumps(settings, sort_keys=True).encode()).hexdigest()
    folder = MEMORY.parent / "story-cache" / kind
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / (digest + extension)
    with FileLock(str(target) + ".lock"):
        if not target.is_file():
            with tempfile.TemporaryDirectory(dir=folder) as work:
                partial = Path(work) / ("asset" + extension)
                create(partial)
                os.replace(partial, target)
    return target


def voice_asset(text, voice):
    return cache_file(
        "speech",
        ["supertonic3-v1", text, voice, 8, 1.02],
        ".wav",
        lambda p: narrator.narrate(text, p, voice),
    )


def picture_asset(scene):
    prompt = ART_DIRECTION + scene["picture"]
    seed = int(hashlib.sha256(prompt.encode()).hexdigest()[:8], 16) % 2147483647

    def generate(path):
        print("Illustrating: " + scene["heading"], flush=True)
        args = [
            str(
                Path(
                    os.environ.get(
                        "STUDIO_SD_CLI",
                        PORTABLE
                        if PORTABLE.is_file()
                        else ILLUSTRATOR / "runtime/build/bin/sd-cli",
                    )
                ).resolve()
            ),
            "-m",
            str(MODEL),
            "-p",
            prompt,
            "-W",
            "512",
            "-H",
            "320",
            "--mmap",
            "--type",
            "q4_0",
            "--vae-tiling",
            "--steps",
            "4",
            "--cfg-scale",
            "1",
            "--sampling-method",
            "lcm",
            "-t",
            "2",
            "-s",
            str(seed),
            "-o",
            str(path),
        ]
        with FileLock(str(ILLUSTRATOR / "render.lock")):
            subprocess.run(args, check=True)
        with Image.open(path) as image:
            image.verify()

    return cache_file(
        "panels",
        ["dreamshaper8-lcm-q4-v1", prompt, seed, 512, 320, 4],
        ".png",
        generate,
    )


def ensure_story_tools(needs_image_model=True):
    ROOT.joinpath("memory").mkdir(exist_ok=True)
    with FileLock(str(ROOT / "memory" / "story-tools.lock")):
        subprocess.run(
            [
                str(
                    ROOT
                    / (
                        "setup-story-tools"
                        if needs_image_model
                        else "setup-story-voice"
                    )
                )
            ],
            check=True,
        )


def render_story(episode, dest, ffmpeg):
    voice = episode["channel"].get("voice", "M1")
    scenes = episode["scenes"]
    if not scenes or any(not s.get("picture", "").strip() for s in scenes):
        raise ValueError(
            "The illustrated storyboard needs a picture description for every scene."
        )
    plates = episode["source"].get("artworks", [])
    if not isinstance(plates, list) or not all(isinstance(t, str) for t in plates):
        raise ValueError(
            "The source artworks field must be a list of Wikimedia Commons file titles."
        )
    ensure_story_tools(len(plates) < len(scenes) or not all(plates[: len(scenes)]))
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        work = Path(tmp)
        timeline, srt, segments = [], [], []
        offset = 0
        cmd = [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y"]
        with wave.open(str(work / "narration.wav"), "wb") as track:
            track.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
            for i, scene in enumerate(scenes):
                audio = voice_asset(scene["narration"], voice)
                pcm = subprocess.check_output(
                    cmd
                    + [
                        "-i",
                        str(audio),
                        "-ac",
                        "1",
                        "-ar",
                        str(RATE),
                        "-f",
                        "s16le",
                        "pipe:1",
                    ]
                )
                spoken = math.ceil(len(pcm) * FPS / (2 * RATE))
                frames = spoken + 6
                track.writeframes(pcm + bytes(frames * (RATE // FPS) * 2 - len(pcm)))
                for start, end, line in captions(scene["narration"], spoken):
                    srt.append(
                        chr(10).join(
                            [
                                str(len(srt) + 1),
                                f"{timestamp(offset + start)} --> {timestamp(offset + end)}",
                                line,
                                "",
                            ]
                        )
                    )
                plate = plates[i] if i < len(plates) else ""
                if plate:
                    pic = cache_file(
                        "archive",
                        ["commons-v1", plate],
                        ".png",
                        lambda p: archive.download_plate(plate, p),
                    )
                else:
                    pic = picture_asset(scene)
                with Image.open(pic) as im:
                    panel = ImageOps.fit(
                        im.convert("RGB"), (1280, 720), method=Image.Resampling.LANCZOS
                    )
                    panel.save(work / "panel.png")
                    if i == 0:
                        panel.save(work / "cover.jpg", quality=94)
                segment = f"shot-{i:04d}.mp4"
                subprocess.run(
                    cmd
                    + [
                        "-loop",
                        "1",
                        "-framerate",
                        str(FPS),
                        "-i",
                        "panel.png",
                        "-frames:v",
                        str(frames),
                        "-an",
                        "-c:v",
                        "libx264",
                        "-tune",
                        "stillimage",
                        "-preset",
                        "veryfast",
                        "-crf",
                        "18",
                        "-threads",
                        "2",
                        "-pix_fmt",
                        "yuv420p",
                        "-video_track_timescale",
                        "24000",
                        segment,
                    ],
                    cwd=work,
                    check=True,
                )
                segments.append("file " + segment)
                timeline.append(
                    {
                        "heading": scene["heading"],
                        "start_frame": offset,
                        "frames": frames,
                        "image_prompt": scene["picture"],
                        "picture_file": pic.name,
                        **(
                            {"artwork": plate, "artwork_url": archive.credit(plate)}
                            if plate
                            else {}
                        ),
                        "voice_file": audio.name,
                    }
                )
                offset += frames
        (work / "captions.srt").write_text(chr(10).join(srt), encoding="utf-8")
        (work / "shots.txt").write_text(chr(10).join(segments) + chr(10))
        subprocess.run(
            cmd
            + [
                "-f",
                "concat",
                "-safe",
                "1",
                "-i",
                "shots.txt",
                "-i",
                "narration.wav",
                "-i",
                "captions.srt",
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-map",
                "2:s:0",
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                "-b:a",
                "160k",
                "-af",
                "loudnorm=I=-16:TP=-1.5:LRA=9",
                "-ar",
                "48000",
                "-c:s",
                "mov_text",
                "-metadata:s:s:0",
                "language=eng",
                "-disposition:s:0",
                "0",
                "-movflags",
                "+faststart",
                "video.mp4",
            ],
            cwd=work,
            check=True,
        )
        with (work / "video.mp4").open("rb") as f:
            digest = hashlib.file_digest(f, "sha256").hexdigest()
        save(work / "storyboard.json", {"voice": voice, "fps": FPS, "shots": timeline})
        save(
            work / "metadata.json",
            {
                "title": episode["plan"]["title"],
                "description": chr(10).join(
                    [
                        episode["plan"]["description"],
                        "",
                        "Source: " + episode["source"]["url"],
                        "Narration: Supertonic 3.",
                        *(
                            ["Original generated illustrations."]
                            if any("artwork" not in shot for shot in timeline)
                            else []
                        ),
                        *[
                            f"Artwork: {title} — {archive.credit(title)}"
                            for title in dict.fromkeys(plates[: len(scenes)])
                            if title
                        ],
                    ]
                ),
                "duration": round(offset / FPS, 3),
                "format": "1280x720/24fps",
                "episode_hash": fingerprint(episode),
                "video_hash": digest,
            },
        )
        for name in (
            "cover.jpg",
            "captions.srt",
            "storyboard.json",
            "video.mp4",
            "metadata.json",
        ):
            os.replace(work / name, dest / name)
    return dest / "video.mp4"


def facebook_copy(video, meta):
    """Fit the complete widescreen illustration into a portrait reel."""
    if not 3 <= meta["duration"] <= 90:
        raise ValueError(
            "The Facebook Reels uploader accepts clips between 3 and 90 seconds. Render a shorter episode for this destination."
        )

    def encode(path):
        filters = (
            "[0:v]split[bg][fg];"
            "[bg]scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280,boxblur=24:2[back];"
            "[fg]scale=720:-2[front];[back][front]overlay=(W-w)/2:(H-h)/2,setsar=1[v]"
        )
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-loglevel",
                "error",
                "-filter_complex_threads",
                "1",
                "-i",
                str(video),
                "-filter_complex",
                filters,
                "-map",
                "[v]",
                "-map",
                "0:a:0",
                "-map",
                "0:s?",
                "-c:v",
                "libx264",
                "-threads",
                "2",
                "-preset",
                "veryfast",
                "-crf",
                "19",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "copy",
                "-c:s",
                "copy",
                "-movflags",
                "+faststart",
                str(path),
            ],
            check=True,
        )

    portrait = cache_file(
        "reels", [meta["video_hash"], "full-panel-v1"], ".mp4", encode
    )
    with portrait.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    return portrait, {**meta, "format": "720x1280/24fps", "video_hash": digest}
