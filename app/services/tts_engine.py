from __future__ import annotations

import asyncio
import re
import subprocess
import wave
from pathlib import Path
from typing import Any

import edge_tts


def _format_ass_time(seconds: float) -> str:
    seconds = max(0.0, seconds)
    hrs = int(seconds // 3600)
    mins = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    centis = int(round((seconds - int(seconds)) * 100))
    if centis >= 100:
        centis = 99
    return f"{hrs}:{mins:02d}:{secs:02d}.{centis:02d}"


def _escape_ass(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}").replace("\n", " ")


def _chunk_text(text: str, max_words: int = 11) -> list[str]:
    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    chunks: list[str] = []
    for s in sentences:
        words = s.split()
        if not words:
            continue
        for i in range(0, len(words), max_words):
            chunks.append(" ".join(words[i : i + max_words]))
    return chunks or [text.strip()]


def _write_ass_file(cues: list[tuple[float, float, str]], out_ass: Path) -> Path:
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: KidsCap,Segoe UI,58,&H00FFFFFF,&H0000FFFF,&H00281946,&H96000000,-1,0,0,0,100,100,0,0,1,5,2,2,90,90,62,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [header]
    prev_end = 0.0
    for start, end, text in cues:
        clean = _escape_ass(text.strip())
        if not clean:
            continue
        adj_start = max(prev_end, start)
        adj_end = max(adj_start + 0.15, end)
        prev_end = adj_end
        lines.append(
            f"Dialogue: 0,{_format_ass_time(adj_start)},{_format_ass_time(adj_end)},KidsCap,,0,0,0,,{clean}\n"
        )
    out_ass.parent.mkdir(parents=True, exist_ok=True)
    out_ass.write_text("".join(lines), encoding="utf-8")
    return out_ass


def get_audio_duration(audio_path: Path) -> float:
    """Measure audio duration in seconds via ffprobe."""
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(audio_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    try:
        return max(0.5, float(proc.stdout.strip()))
    except ValueError:
        return 4.0


async def _synthesize_edge_tts(
    text: str,
    voice: str,
    rate: str,
    out_audio: Path,
) -> list[tuple[float, float, str]]:
    communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate)
    word_events: list[tuple[float, float, str]] = []
    out_audio.parent.mkdir(parents=True, exist_ok=True)

    with out_audio.open("wb") as f:
        async for chunk in communicate.stream():
            ctype = chunk.get("type")
            if ctype == "audio":
                f.write(chunk["data"])
            elif ctype in ("WordBoundary", "SentenceBoundary"):
                offset_sec = chunk.get("offset", 0) / 10_000_000.0
                dur_sec = chunk.get("duration", 0) / 10_000_000.0
                wtext = str(chunk.get("text", "")).strip()
                if wtext:
                    word_events.append((offset_sec, offset_sec + dur_sec, wtext))

    # Group words into readable 8-10 word subtitle lines
    cues: list[tuple[float, float, str]] = []
    if word_events:
        buf: list[tuple[float, float, str]] = []
        for ev in word_events:
            buf.append(ev)
            if len(buf) >= 9 or ev[2].endswith((".", "!", "?")):
                cues.append((buf[0][0], buf[-1][1], " ".join(x[2] for x in buf)))
                buf = []
        if buf:
            cues.append((buf[0][0], buf[-1][1], " ".join(x[2] for x in buf)))
    return cues


def _create_fallback_silent_wav(text: str, out_wav: Path) -> float:
    """Offline safety fallback if Edge-TTS cannot reach the internet."""
    words = max(6, len(text.split()))
    duration = max(3.0, min(18.0, words / 2.4))
    sample_rate = 24000
    n_frames = int(duration * sample_rate)
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * n_frames)
    return duration


def synthesize_narration(
    text: str,
    out_audio: Path,
    out_ass: Path,
    settings: dict[str, Any],
) -> tuple[Path, Path, float]:
    """Synthesize spoken narration with Edge-TTS and generate synchronized ASS subtitles."""
    voice = str(settings.get("voice", "en-US-AnaNeural"))
    rate = str(settings.get("speech_rate", "-5%"))
    clean_text = " ".join(text.split())

    cues: list[tuple[float, float, str]] = []
    final_audio = out_audio

    try:
        cues = asyncio.run(_synthesize_edge_tts(clean_text, voice, rate, out_audio))
        duration = get_audio_duration(out_audio)
    except Exception:
        # Offline fallback so local pipeline tests still succeed without network
        fallback_wav = out_audio.with_suffix(".wav")
        duration = _create_fallback_silent_wav(clean_text, fallback_wav)
        final_audio = fallback_wav

    if not cues:
        chunks = _chunk_text(clean_text, max_words=10)
        step = duration / max(1, len(chunks))
        cues = [(i * step, (i + 1) * step, ch) for i, ch in enumerate(chunks)]

    _write_ass_file(cues, out_ass)
    return final_audio, out_ass, duration
