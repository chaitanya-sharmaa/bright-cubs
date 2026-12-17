from __future__ import annotations

import math
import struct
import wave
from pathlib import Path

from app.config import MUSIC_DIR


def get_or_generate_bgm() -> Path:
    """Return a user-supplied music file in assets/music/ or synthesize a gentle kids music-box loop."""
    for ext in ("*.mp3", "*.wav", "*.m4a", "*.ogg"):
        found = sorted(MUSIC_DIR.glob(ext))
        if found:
            return found[0]

    default_bgm = MUSIC_DIR / "gentle_story_lullaby.wav"
    if default_bgm.exists() and default_bgm.stat().st_size > 10_000:
        return default_bgm

    return _synthesize_lullaby_loop(default_bgm)


def _synthesize_lullaby_loop(out_path: Path) -> Path:
    """Synthesize a warm, cozy 16-second pentatonic music-box loop for kids stories."""
    sample_rate = 22050
    bpm = 90
    beat_sec = 60.0 / bpm
    # C major pentatonic gentle melody (Hz)
    melody = [
        (523.25, 1.0), (659.25, 1.0), (783.99, 1.0), (659.25, 1.0),
        (587.33, 1.0), (659.25, 1.0), (523.25, 2.0),
        (440.00, 1.0), (523.25, 1.0), (659.25, 1.0), (587.33, 1.0),
        (523.25, 1.0), (392.00, 1.0), (523.25, 2.0),
        (659.25, 1.0), (783.99, 1.0), (880.00, 1.0), (783.99, 1.0),
        (659.25, 1.0), (587.33, 1.0), (523.25, 2.0),
    ]
    chords = [
        (261.63, 329.63, 392.00),  # C
        (293.66, 349.23, 440.00),  # Dm
        (220.00, 261.63, 329.63),  # Am
        (196.00, 246.94, 293.66),  # G
        (261.63, 329.63, 392.00),  # C
        (261.63, 329.63, 392.00),  # C
    ]

    total_beats = sum(b for _, b in melody)
    total_samples = int(total_beats * beat_sec * sample_rate)
    buffer = [0.0] * total_samples

    # Soft pad chords
    chord_beats = 4.0
    for idx, chord in enumerate(chords):
        start_s = int(idx * chord_beats * beat_sec * sample_rate)
        dur_s = int(chord_beats * beat_sec * sample_rate)
        for i in range(dur_s):
            pos = start_s + i
            if pos >= total_samples:
                break
            t = i / sample_rate
            env = math.sin(math.pi * (i / max(1, dur_s))) * 0.10
            val = sum(math.sin(math.tau * f * t) for f in chord) / len(chord)
            buffer[pos] += val * env

    # Gentle music-box plucked melody
    cursor = 0
    for freq, beats in melody:
        dur_s = int(beats * beat_sec * sample_rate)
        for i in range(dur_s):
            pos = cursor + i
            if pos >= total_samples:
                break
            t = i / sample_rate
            attack = min(1.0, t / 0.015)
            decay = math.exp(-3.4 * t)
            tone = (
                0.75 * math.sin(math.tau * freq * t)
                + 0.20 * math.sin(math.tau * (freq * 2.0) * t) * math.exp(-2.0 * t)
                + 0.05 * math.sin(math.tau * (freq * 3.0) * t) * math.exp(-4.0 * t)
            )
            buffer[pos] += tone * attack * decay * 0.28
        cursor += dur_s

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        packed = bytearray()
        for sample in buffer:
            clamped = max(-0.95, min(0.95, sample))
            packed.extend(struct.pack("<h", int(clamped * 32767)))
        wf.writeframes(bytes(packed))
    return out_path
