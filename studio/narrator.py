"""Offline neural narration using Supertone's pinned Supertonic 3 reference implementation."""

import importlib.util
import os
import re
import subprocess
import tempfile
import wave
from functools import lru_cache
from pathlib import Path

from filelock import FileLock

ROOT = Path(__file__).resolve().parents[1] / "memory" / "voice" / "supertonic-3"
MODEL = "https://huggingface.co/Supertone/supertonic-3/resolve/3cadd1ee6394adea1bd021217a0e650ede09a323/"
CODE = "https://raw.githubusercontent.com/supertone-inc/supertonic/1e9799e964ea4c0dad7cde993b65c3c813a7b373/"
FILES = [
    "onnx/" + s
    for s in (
        "duration_predictor.onnx",
        "text_encoder.onnx",
        "vector_estimator.onnx",
        "vocoder.onnx",
        "tts.json",
        "unicode_indexer.json",
    )
] + ["voice_styles/M1.json", "voice_styles/F1.json", "LICENSE"]


def setup():
    ROOT.mkdir(parents=True, exist_ok=True)
    with FileLock(str(ROOT / "setup.lock")):
        for name, url in [(f, MODEL + f) for f in FILES] + [
            ("helper.py", CODE + "py/helper.py")
        ]:
            target = ROOT / name
            if target.is_file() and target.stat().st_size:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            print("Downloading " + name, flush=True)
            with tempfile.TemporaryDirectory(dir=target.parent) as directory:
                tmp = Path(directory) / "download"
                subprocess.run(
                    [
                        "curl",
                        "-fLsS",
                        "--retry",
                        "3",
                        "--connect-timeout",
                        "20",
                        "--max-time",
                        "600",
                        "-o",
                        str(tmp),
                        url,
                    ],
                    check=True,
                )
                if not os.path.getsize(str(tmp)):
                    raise ValueError("Empty download: " + name)
                os.replace(tmp, target)


@lru_cache(maxsize=1)
def engine():
    if not (ROOT / "helper.py").exists():
        raise ValueError(
            "Run ./setup-story-voice in the Codespace before rendering a story."
        )
    spec = importlib.util.spec_from_file_location(
        "supertonic_reference", ROOT / "helper.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod, mod.load_text_to_speech(str(ROOT / "onnx"), False)


@lru_cache(maxsize=2)
def voice_style(name):
    if name not in ("M1", "F1"):
        raise ValueError("Choose M1 or F1 for the story voice.")
    return engine()[0].load_voice_style(
        [str(ROOT / "voice_styles" / f"{name}.json")], verbose=False
    )


# Speech-only spellings. Original scripts and captions retain the editorial spelling.
PRONUNCIATIONS = {"Vijayanagara": "Vijaya Nagara", "Tungabhadra": "Tunga Bhadra"}


SMALL = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = "zero ten twenty thirty forty fifty sixty seventy eighty ninety".split()


def cardinal(value):
    if value < 20:
        return SMALL[value]
    if value < 100:
        return TENS[value // 10] + (" " + SMALL[value % 10] if value % 10 else "")
    for unit, name in (
        (10**9, "billion"),
        (10**6, "million"),
        (1000, "thousand"),
        (100, "hundred"),
    ):
        if value >= unit:
            quotient, rest = divmod(value, unit)
            return (
                cardinal(quotient) + " " + name + (" " + cardinal(rest) if rest else "")
            )


def expand_numbers(text):
    def expand(match):
        digits, suffix = match.groups()
        value = int(digits.replace(",", ""))
        phrase = cardinal(value)
        if not suffix:
            if 1100 <= value < 2000 and re.search(
                r"\b(in|since|until|before|after|around|from|of)\s+$",
                text[: match.start()],
                re.I,
            ):
                century, year = divmod(value, 100)
                ending = (
                    ("oh " if 0 < year < 10 else "") + cardinal(year)
                    if year
                    else "hundred"
                )
                return cardinal(century) + " " + ending
            return phrase
        prefix, space, last = phrase.rpartition(" ")
        irregular = {
            "one": "first",
            "two": "second",
            "three": "third",
            "five": "fifth",
            "eight": "eighth",
            "nine": "ninth",
            "twelve": "twelfth",
        }
        return (
            prefix
            + space
            + irregular.get(
                last, last[:-1] + "ieth" if last.endswith("y") else last + "th"
            )
        )

    return re.sub(
        r"(?<![\w.])([0-9]{1,3}(?:,[0-9]{3}){1,3}|[0-9]{1,12})(st|nd|rd|th)?(?!\w|\.\d)",
        expand,
        text,
        flags=re.I,
    )


def spoken_text(text, overrides=None):
    lexicon = {**PRONUNCIATIONS, **(overrides or {})}
    if not all(
        isinstance(k, str) and k.strip() and isinstance(v, str) and v.strip()
        for k, v in lexicon.items()
    ):
        raise ValueError("Each pronunciation needs a name and a spoken spelling.")
    lookup = {k.casefold(): v for k, v in lexicon.items()}
    pattern = (
        r"(?<!\w)(?:"
        + "|".join(map(re.escape, sorted(lookup, key=len, reverse=True)))
        + r")(?!\w)"
    )
    return expand_numbers(
        re.sub(pattern, lambda m: lookup[m.group().casefold()], text, flags=re.I)
    )


def phrases(text, retry=False):
    # Keep abbreviations inside their sentence. Split at a clause only on the second take.
    boundaries = r"(?<=[!?])\s+|(?<=\.)\s+(?=[A-Z\"“])"
    if retry:
        boundaries += r"|(?<=[,;:])\s+"
    parts = []
    for chunk in re.split(boundaries, text.strip()):
        if parts and re.search(r"\b(?:Mr|Mrs|Dr|St|Jr|[A-Z])\.$", parts[-1]):
            parts[-1] += " " + chunk
        elif chunk:
            parts.append(chunk)
    return parts


def narrate(text, path, voice="M1", *, original=None):
    import numpy as np
    from . import speech_check

    tts = engine()[1]
    for attempt in range(2):
        issue = ""
        with wave.open(str(path), "wb") as track:
            track.setparams((1, 2, tts.sample_rate, 0, "NONE", "not compressed"))
            for index, line in enumerate(phrases(text, retry=bool(attempt))):
                wav, duration = tts(
                    line, "en", voice_style(voice), 10, 0.99 if attempt else 1.02
                )
                signal = wav[0, : int(duration[0].item() * tts.sample_rate)]
                if (
                    not len(signal)
                    or not np.isfinite(signal).all()
                    or np.max(np.abs(signal)) < 0.001
                ):
                    issue = "silent or invalid audio"
                    break
                if index:
                    track.writeframes(bytes(2 * round(tts.sample_rate * 0.14)))
                track.writeframes(
                    (np.clip(signal, -1, 1) * 32767).astype("<i2").tobytes()
                )
        heard = ""
        if not issue:
            heard = speech_check.transcript(path)
            issue = speech_check.problem(text, heard)
            if original and issue:
                issue = speech_check.problem(original, heard)
        if not issue:
            return
        print(f"Speech check, take {attempt + 1}: {issue}", flush=True)
    raise ValueError(
        f"Narration needs review ({issue}). Script: {original or text}. Heard: {heard}"
    )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--setup", action="store_true", required=True)
    parser.parse_args()
    setup()
