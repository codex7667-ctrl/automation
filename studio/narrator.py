"""Offline neural narration using Supertone's pinned Supertonic 3 reference implementation."""

import importlib.util
import os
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


def narrate(text, path, voice="M1"):
    import numpy as np

    tts = engine()[1]
    wav, duration = tts(text, "en", voice_style(voice), 8, 1.02)
    signal = wav[0, : int(duration[0].item() * tts.sample_rate)]
    if (
        not np.isfinite(signal).all()
        or not len(signal)
        or np.max(np.abs(signal)) < 0.001
    ):
        raise ValueError("The neural narrator produced no usable speech.")
    with wave.open(str(path), "wb") as track:
        track.setparams((1, 2, tts.sample_rate, 0, "NONE", "not compressed"))
        track.writeframes((np.clip(signal, -1, 1) * 32767).astype("<i2").tobytes())


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--setup", action="store_true", required=True)
    parser.parse_args()
    setup()
