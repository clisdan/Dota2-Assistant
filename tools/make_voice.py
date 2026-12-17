"""Record the alert voice clips in `voice/`.

The clips are generated with Kokoro, an open-source (Apache-2.0) speech model,
so the app sounds the same on every PC and does not depend on the Windows voice.
The app only plays the finished .wav files; this script is needed again only if
a phrase changes or a different voice is wanted.

    pip install kokoro-onnx numpy
    # download kokoro-v1.0.onnx and voices-v1.0.bin from
    # https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0
    python tools/make_voice.py <folder with those two files> [voice] [output folder]

Voice: a calm, level, lower-pitched female voice, in the style of an aircraft
cockpit callout. Urgent calls are spoken a little faster than advisory ones,
because speaking rate is what listeners hear as urgency.
"""
import sys
import wave
from pathlib import Path

import numpy as np
from kokoro_onnx import Kokoro

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from timings import all_phrases, clip_name  # noqa: E402

VOICE = "bf_emma"
SPEED = 1.08
URGENT = {"Stack now": 1.22}  # phrase -> speed
RATE_OUT = 48000              # the rate sound cards run at; avoids resampling on playback
LOUDNESS = 0.16               # target RMS, so every clip is equally loud
PEAK = 0.89                   # about -1 dB, so nothing clips


def trim(samples: np.ndarray, rate: int) -> np.ndarray:
    """Cut the silence before and after, so a call starts the moment it is due."""
    loud = np.flatnonzero(np.abs(samples) > 0.008 * np.max(np.abs(samples)))
    start = max(loud[0] - int(0.010 * rate), 0)
    stop = min(loud[-1] + int(0.060 * rate), len(samples))
    return samples[start:stop]


def double_rate(samples: np.ndarray) -> np.ndarray:
    """24 kHz -> 48 kHz: insert zeros, then low-pass with a windowed-sinc filter."""
    stuffed = np.zeros(len(samples) * 2)
    stuffed[::2] = samples
    taps = np.arange(-63, 64)
    kernel = np.sinc(taps / 2) * np.kaiser(len(taps), 8.0)
    return np.convolve(stuffed, kernel, "same")


def finish(samples: np.ndarray, rate: int) -> np.ndarray:
    fade = int(0.008 * rate)
    samples[:fade] *= np.linspace(0, 1, fade)
    samples[-fade:] *= np.linspace(1, 0, fade)
    samples = samples * (LOUDNESS / np.sqrt(np.mean(samples ** 2)))
    return samples * min(1.0, PEAK / np.max(np.abs(samples)))


def main() -> None:
    models = Path(sys.argv[1])
    voice = sys.argv[2] if len(sys.argv) > 2 else VOICE
    out = Path(sys.argv[3]) if len(sys.argv) > 3 else ROOT / "voice"
    out.mkdir(parents=True, exist_ok=True)
    kokoro = Kokoro(str(models / "kokoro-v1.0.onnx"), str(models / "voices-v1.0.bin"))
    language = "en-gb" if voice.startswith("b") else "en-us"

    for phrase in all_phrases():
        samples, rate = kokoro.create(phrase + ".", voice=voice, lang=language,
                                      speed=URGENT.get(phrase, SPEED))
        samples = trim(np.asarray(samples, dtype=np.float64), rate)
        if rate * 2 == RATE_OUT:
            samples, rate = double_rate(samples), RATE_OUT
        samples = finish(samples, rate)
        path = out / clip_name(phrase)
        with wave.open(str(path), "wb") as clip:
            clip.setnchannels(1)
            clip.setsampwidth(2)
            clip.setframerate(rate)
            clip.writeframes((samples * 32767).astype("<i2").tobytes())
        print(f"{path.name:32} {len(samples) / rate:4.2f} s  peak {np.max(np.abs(samples)):.2f}")


if __name__ == "__main__":
    main()
