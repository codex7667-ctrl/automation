"""Check an English voice take against its script with a separate offline recognizer."""

import re
import subprocess
import tempfile

from .narrator import expand_numbers
from difflib import SequenceMatcher
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "memory" / "voice" / "verify"


def tokens(text):
    text = expand_numbers(text.lower())
    return re.findall(r"[\w]+", text.replace("’", "'").replace("'", ""))


def problem(script, heard):
    expected, actual = tokens(script), tokens(heard)
    if not actual:
        return "no speech recognized"
    match = SequenceMatcher(None, expected, actual, autojunk=False)
    matched = sum(block.size for block in match.get_matching_blocks())
    for action, start, end, heard_start, heard_end in match.get_opcodes():
        extra = actual[heard_start:heard_end]
        if (
            action == "insert"
            and extra
            and (
                actual[max(0, heard_start - len(extra)) : heard_start] == extra
                or actual[heard_end : heard_end + len(extra)] == extra
            )
        ):
            return "repeated words: " + " ".join(extra)
        if action == "delete" and end - start >= 4:
            return "missing words: " + " ".join(expected[start:end])
    if matched / max(len(expected), len(actual)) < 0.55:
        return "speech differs substantially from the script"
    return ""


def transcript(path):
    with tempfile.TemporaryDirectory() as temp:
        wav = Path(temp) / "take.wav"
        out = Path(temp) / "transcript"
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-loglevel",
                "error",
                "-i",
                str(path),
                "-ar",
                "16000",
                "-ac",
                "1",
                str(wav),
            ],
            check=True,
            timeout=90,
        )
        subprocess.run(
            [
                str(ROOT / "build/bin/whisper-cli"),
                "-m",
                str(ROOT / "ggml-tiny.en.bin"),
                "-f",
                str(wav),
                "-l",
                "en",
                "-t",
                "2",
                "-nt",
                "-otxt",
                "-of",
                str(out),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            timeout=240,
            stderr=subprocess.PIPE,
        )
        return out.with_suffix(".txt").read_text().strip()
