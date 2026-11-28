import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path

from . import art
from .project import OUTPUT, read, save

FPS = 24
RATE = 48000


def speak(text, folder, ffmpeg):
    (folder / "line.txt").write_text(text, encoding="utf-8")
    model = os.getenv("PIPER_MODEL")
    if model:
        subprocess.run(
            [
                "piper",
                "--model",
                str(Path(model).resolve()),
                "--output_file",
                "raw.wav",
            ],
            cwd=folder,
            input=text,
            text=True,
            check=True,
        )
        inputs = ["-i", "raw.wav"]
    else:
        available = subprocess.check_output(
            [ffmpeg, "-hide_banner", "-filters"], text=True, stderr=subprocess.DEVNULL
        )
        if " flite " in available:
            inputs = ["-f", "lavfi", "-i", "flite=textfile=line.txt:voice=slt"]
        else:
            engine = shutil.which("espeak-ng") or shutil.which("espeak")
            if not engine:
                raise ValueError(
                    "Install FFmpeg with flite, espeak-ng, or configure PIPER_MODEL."
                )
            subprocess.run(
                [engine, "-v", "en", "-s", "155", "-w", "raw.wav", "-f", "line.txt"],
                cwd=folder,
                check=True,
            )
            inputs = ["-i", "raw.wav"]
    pace = ["-af", "atempo=0.72"] if not model and inputs[0] == "-f" else []
    subprocess.run(
        [
            ffmpeg,
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            *inputs,
            *pace,
            "-ac",
            "1",
            "-ar",
            str(RATE),
            "-c:a",
            "pcm_s16le",
            "line.wav",
        ],
        cwd=folder,
        check=True,
    )
    with wave.open(str(folder / "line.wav"), "rb") as wav:
        return wav.readframes(wav.getnframes())


def captions(text, sound_frames):
    chunks = []
    for phrase in re.split(r"(?<=[.,!?])\s+", text.strip()):
        words = phrase.split()
        groups = max(1, math.ceil(len(words) / 7))
        for i in range(groups):
            chunks.append(
                " ".join(
                    words[
                        round(i * len(words) / groups) : round(
                            (i + 1) * len(words) / groups
                        )
                    ]
                )
            )
    total = sum(len(chunk.split()) for chunk in chunks)
    used = 0
    groups = []
    for chunk in chunks:
        start = round(used * sound_frames / total)
        used += len(chunk.split())
        groups.append((start, round(used * sound_frames / total), chunk))
    return groups


def timestamp(frame):
    ms = round(frame * 1000 / FPS)
    return (
        f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"
    )


def fingerprint(episode):
    fields = {key: episode[key] for key in ("scenes", "plan", "channel", "source")}
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


def render(episode, progress=None):
    if "plan" not in episode or len(episode["scenes"]) != len(
        episode["channel"]["beats"]
    ):
        raise ValueError("Finish writing all the scenes before rendering.")
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise ValueError("Install FFmpeg or open this repository in its Codespace.")
    dest = OUTPUT / episode["id"]
    dest.mkdir(parents=True, exist_ok=True)
    if episode["channel"].get("format") == "illustrated-story":
        from .story import render_story

        return render_story(episode, dest, ffmpeg, progress=progress)
    with tempfile.TemporaryDirectory(dir=dest) as work:
        work = Path(work)
        timings, srt = [], []
        offset = 0
        with wave.open(str(work / "voice.wav"), "wb") as track:
            track.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
            for scene in episode["scenes"]:
                pcm = speak(scene["narration"], work, ffmpeg)
                sound = math.ceil(len(pcm) / 2 * FPS / RATE)
                frames = sound + 6
                track.writeframes(pcm + bytes(frames * (RATE // FPS) * 2 - len(pcm)))
                groups = captions(scene["narration"], sound)
                timings.append((frames, groups))
                for start, end, chunk in groups:
                    srt.append(
                        f"{len(srt) + 1}\n{timestamp(offset + start)} --> {timestamp(offset + end)}\n{chunk}\n"
                    )
                offset += frames
        command = [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            f"{art.W}x{art.H}",
            "-r",
            str(FPS),
            "-i",
            "pipe:0",
            "-i",
            "voice.wav",
            "-vf",
            "scale=720:1280:flags=lanczos",
            "-c:v",
            "libx264",
            "-threads",
            "3",
            "-preset",
            "veryfast",
            "-crf",
            "21",
            "-g",
            "48",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-ac",
            "2",
            "-ar",
            "48000",
            "-b:a",
            "160k",
            "-movflags",
            "+faststart",
            "video.mp4",
        ]
        with subprocess.Popen(command, cwd=work, stdin=subprocess.PIPE) as encoder:
            try:
                for i, (scene, (frames, groups)) in enumerate(
                    zip(episode["scenes"], timings)
                ):
                    scene = art.scene_for_drawing(scene)
                    bg = art.base(episode, scene, i)
                    current = 0
                    for n in range(frames):
                        while current + 1 < len(groups) and n >= groups[current][1]:
                            current += 1
                        cap = groups[current][2] if n < groups[-1][1] else ""
                        im = art.frame(bg, scene, n / FPS, n / max(1, frames - 1), cap)
                        if i == 0 and n == FPS:
                            im.save(work / "cover.jpg", quality=92)
                        encoder.stdin.write(im.tobytes())
            finally:
                encoder.stdin.close()
            if encoder.wait():
                raise ValueError("FFmpeg failed to encode the video.")
        (work / "captions.srt").write_text("\n".join(srt), encoding="utf-8")
        description = (
            episode["plan"]["description"] + "\n\nSource: " + episode["source"]["url"]
        )
        if os.getenv("VOICE_CREDIT"):
            description += "\nVoice: " + os.environ["VOICE_CREDIT"]
        with (work / "video.mp4").open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        save(
            work / "metadata.json",
            {
                "title": episode["plan"]["title"],
                "description": description,
                "duration": round(offset / FPS, 3),
                "format": "720x1280/24fps",
                "episode_hash": fingerprint(episode),
                "video_hash": digest,
            },
        )
        for name in ("video.mp4", "cover.jpg", "captions.srt", "metadata.json"):
            os.replace(work / name, dest / name)
    return dest / "video.mp4"


def checked_video(episode):
    dest = OUTPUT / episode["id"]
    meta = read(dest / "metadata.json")
    video = dest / "video.mp4"
    with video.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if meta["episode_hash"] != fingerprint(episode) or meta["video_hash"] != digest:
        raise ValueError(
            "Episode or MP4 has changed. Render it again before uploading."
        )
    return video, meta
