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
from PIL import Image, ImageDraw, ImageFont, ImageOps

from . import archive, narrator, panels
from .project import MEMORY, ROOT, save
from .render import FPS, RATE, captions, fingerprint, timestamp

ILLUSTRATOR = ROOT / "memory" / "illustrator"
PORTABLE = ILLUSTRATOR / "portable" / "sd-cli"
MODEL = ILLUSTRATOR / "dreamshaper.safetensors"
ART_DIRECTION = (
    "Flat 2D cartoon, bold black ink outlines, simple expressive shapes, cel shading, "
    "ochre and teal accents, clean illustrated background, one clear subject, no lettering."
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


def voice_asset(text, voice, pronunciations=None):
    spoken = narrator.spoken_text(text, pronunciations)
    return cache_file(
        "speech",
        ["supertonic3-checked-v2", text, spoken, voice],
        ".wav",
        lambda path: narrator.narrate(spoken, path, voice, original=text),
    )


def picture_settings(scene, episode, index):
    short = episode["channel"].get("delivery") == "short"
    width, height = (448, 768) if short else (768, 448)
    source = episode["source"]
    setting = source.get("visual_setting") or source["title"]
    framing = (
        "establishing view",
        "medium shot",
        "detail view",
        "environmental portrait",
    )[index % 4]
    orientation = "vertical composition" if short else "widescreen composition"
    prompt = f"Flat ink cartoon of {scene['picture'].strip()}. {ART_DIRECTION} {framing}, {orientation}. {setting[:120]}."
    seed = (
        int(hashlib.sha256((setting + ART_DIRECTION).encode()).hexdigest()[:8], 16)
        % 2147483647
    )
    return prompt, seed, width, height


def picture_asset(scene, episode, index):
    if episode["channel"].get("art_mode", "drawn") == "drawn":
        source = episode["source"]
        short = episode["channel"].get("delivery") == "short"
        settings = [
            "drawn-atlas-v2",
            source["title"],
            source.get("visual_setting"),
            scene,
            index,
            short,
        ]
        return cache_file(
            "panels",
            settings,
            ".png",
            lambda path: panels.render(scene, source, index, short, path),
        )
    prompt, seed, width, height = picture_settings(scene, episode, index)
    negative = "photograph, 3D render, text, letters, captions, watermark, collage, split panel, duplicate subjects"
    steps = 7

    def generate(path):
        print("Illustrating: " + scene["heading"], flush=True)
        default = (
            PORTABLE if PORTABLE.is_file() else ILLUSTRATOR / "runtime/build/bin/sd-cli"
        )
        args = [
            str(Path(os.environ.get("STUDIO_SD_CLI", default)).resolve()),
            "-m",
            str(MODEL),
            "-p",
            prompt,
            "-n",
            negative,
            "-W",
            str(width),
            "-H",
            str(height),
            "--mmap",
            "--type",
            "q4_0",
            "--vae-tiling",
            "--steps",
            str(steps),
            "--cfg-scale",
            "1.4",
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
        with Image.open(path) as panel:
            low, high = panel.convert("L").getextrema()
            if panel.size != (width, height) or high - low < 12:
                raise ValueError(
                    "The illustrator returned an empty or incorrectly sized panel."
                )

    return cache_file(
        "panels",
        ["dreamshaper8-ink-v2", prompt, negative, seed, width, height, steps],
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


def artwork_views(image, frames, edits=None, size=(1280, 720)):
    """Compose timed views from a single still. Each cut starts at a fraction of its voice take."""
    image = image.convert("RGB")
    edits = edits if edits is not None else [{"at": 0, "frame": "fill"}]
    if not edits or edits[0]["at"] != 0:
        raise ValueError("The first artwork view must start at zero.")
    starts = [round(float(edit["at"]) * frames) for edit in edits] + [frames]
    if any(end <= start for start, end in zip(starts, starts[1:])):
        raise ValueError("Artwork cut positions must increase and fit within the shot.")
    aspect = size[0] / size[1]
    for edit, start, end in zip(edits, starts, starts[1:]):
        framing = edit["frame"]
        if framing == "whole":
            art = ImageOps.contain(image, size, method=Image.Resampling.LANCZOS)
            panel = Image.new("RGB", size, (25, 34, 38))
            panel.paste(art, ((size[0] - art.width) // 2, (size[1] - art.height) // 2))
        elif framing == "fill":
            panel = ImageOps.fit(image, size, method=Image.Resampling.LANCZOS)
        else:
            x, y, scale = framing
            if not (0 <= x <= 1 and 0 <= y <= 1 and 0 < scale <= 1):
                raise ValueError(
                    "Art detail needs a normalized center and a positive scale up to one."
                )
            w = min(image.width, image.height * aspect) * scale
            h = w / aspect
            left = min(max(0, image.width * x - w / 2), image.width - w)
            top = min(max(0, image.height * y - h / 2), image.height - h)
            panel = image.resize(
                size, Image.Resampling.LANCZOS, box=(left, top, left + w, top + h)
            )
        yield start, end - start, panel


def scene_card(panel, heading):
    """Typeset a brief scene label outside the subtitle area."""
    words = heading.strip().split()
    if not words or len(words) > 7:
        return
    text = " ".join(words)
    draw = ImageDraw.Draw(panel)
    margin = round(panel.width * 0.035)
    font_size = round(min(panel.size) * 0.043)
    for size in range(font_size, 15, -2):
        try:
            font = ImageFont.truetype("DejaVuSans-Bold.ttf", size)
        except OSError:
            font = ImageFont.load_default(size=size)
        if draw.textlength(text, font=font) < panel.width * 0.78:
            break
    left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
    pad = max(8, size // 3)
    width, height = right - left + pad * 2, bottom - top + pad * 2
    draw.rectangle(
        (margin, margin, margin + width, margin + height),
        fill="#fff6df",
        outline="#243336",
        width=2,
    )
    draw.text(
        (margin + pad - left, margin + pad - top), text, font=font, fill="#182c2d"
    )


def render_story(episode, dest, ffmpeg, progress=None):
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
    if progress:
        progress("Preparing tools")
    needs_drawings = len(plates) < len(scenes) or not all(plates[: len(scenes)])
    ensure_story_tools(
        needs_drawings and episode["channel"].get("art_mode", "drawn") == "ai"
    )
    # The CPU illustrator needs the memory held by the ONNX voice sessions.
    takes = []
    try:
        for i, scene in enumerate(scenes):
            if progress:
                progress(
                    f"Recording and checking speech for scene {i + 1} of {len(scenes)}"
                )
            takes.append(
                voice_asset(
                    scene["narration"], voice, episode["channel"].get("pronunciations")
                )
            )
    finally:
        narrator.voice_style.cache_clear()
        narrator.engine.cache_clear()
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        work = Path(tmp)
        timeline, srt, segments = [], [], []
        offset = 0
        cmd = [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y"]
        with wave.open(str(work / "narration.wav"), "wb") as track:
            track.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
            for i, scene in enumerate(scenes):
                audio = takes[i]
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
                if progress:
                    progress(f"Illustrating scene {i + 1} of {len(scenes)}")
                if plate:
                    pic = cache_file(
                        "archive",
                        ["commons-v1", plate],
                        ".png",
                        lambda p: archive.download_plate(plate, p),
                    )
                else:
                    pic = picture_asset(scene, episode, i)
                if progress:
                    progress(f"Editing scene {i + 1} of {len(scenes)}")
                cuts = []
                size = (
                    (720, 1280)
                    if episode["channel"].get("delivery") == "short"
                    else (1280, 720)
                )
                edits = scene.get("art_edits")
                if plate and size[0] < size[1] and edits is None:
                    edits = [{"at": 0, "frame": "whole"}]
                with Image.open(pic) as im:
                    for start, length, panel in artwork_views(im, frames, edits, size):
                        cuts.append(offset + start)
                        if not plate and start == 0:
                            label = scene["heading"]
                            if episode["channel"].get("art_mode", "drawn") == "drawn":
                                label = panels.label(scene, episode["source"], i)
                            scene_card(panel, label)
                        panel.save(work / "panel.png")
                        if i == 0 and start == 0:
                            panel.save(work / "cover.jpg", quality=94)
                        segment = f"shot-{i:04d}-{start:06d}.mp4"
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
                                str(length),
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
                        "cut_frames": cuts,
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
        if progress:
            progress("Assembling video, voice and captions")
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
                "format": "720x1280/24fps"
                if episode["channel"].get("delivery") == "short"
                else "1280x720/24fps",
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
