from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Callable

LogFn = Callable[[str], None]


def _escape_ffmpeg_path(path: Path) -> str:
    """Escape a Windows or POSIX path for FFmpeg's libass/subtitles filter."""
    s = str(path.resolve()).replace("\\", "/")
    s = s.replace(":", "\\:")
    s = s.replace("'", "\\'")
    return s


def _run_ffmpeg(args: list[str], step_label: str) -> None:
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(f"FFmpeg failed during {step_label}: {err[:600]}")


def probe_duration(media_path: Path) -> float:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(media_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    try:
        return max(0.5, float(proc.stdout.strip()))
    except ValueError:
        return 3.0


def render_title_clip(
    image_path: Path,
    out_clip: Path,
    duration_sec: float = 3.5,
    audio_path: Path | None = None,
) -> float:
    """Render a chapter/intro title card clip with optional narration or clean silence."""
    out_clip.parent.mkdir(parents=True, exist_ok=True)
    fps = 30

    if audio_path and audio_path.exists():
        dur = probe_duration(audio_path) + 0.6
        args = [
            "-loop", "1",
            "-i", str(image_path),
            "-i", str(audio_path),
            "-t", f"{dur:.2f}",
            "-vf", "scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,fade=t=in:st=0:d=0.4,fade=t=out:st="
            + f"{max(0.2, dur - 0.4):.2f}:d=0.4",
            "-af", f"apad=whole_dur={dur:.2f}",
            "-r", str(fps),
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-crf", "23",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-ar", "44100",
            "-ac", "2",
            "-b:a", "128k",
            str(out_clip),
        ]
    else:
        dur = duration_sec
        args = [
            "-loop", "1",
            "-i", str(image_path),
            "-f", "lavfi",
            "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
            "-t", f"{dur:.2f}",
            "-vf", "scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,fade=t=in:st=0:d=0.35,fade=t=out:st="
            + f"{max(0.2, dur - 0.35):.2f}:d=0.35",
            "-r", str(fps),
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-crf", "23",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-ar", "44100",
            "-ac", "2",
            "-b:a", "128k",
            str(out_clip),
        ]

    _run_ffmpeg(args, f"title clip {out_clip.name}")
    return probe_duration(out_clip)


def render_scene_clip(
    image_path: Path,
    audio_path: Path,
    ass_path: Path,
    out_clip: Path,
    scene_index: int = 0,
) -> float:
    """Render an illustrated scene with gentle Ken Burns zoom, audio narration, and ASS subtitles."""
    out_clip.parent.mkdir(parents=True, exist_ok=True)
    fps = 30
    dur = probe_duration(audio_path) + 0.55
    frames = max(24, int(round(dur * fps)))

    # Smooth Ken Burns zoom-in / zoom-out alternating by scene
    if scene_index % 2 == 0:
        zoom_expr = f"1.0+0.08*(on/{frames})"
    else:
        zoom_expr = f"1.08-0.08*(on/{frames})"

    ass_escaped = _escape_ffmpeg_path(ass_path)
    vf = (
        f"scale=2112:1188:force_original_aspect_ratio=increase,crop=2112:1188,"
        f"zoompan=z='{zoom_expr}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s=1920x1080:fps={fps},"
        f"fade=t=in:st=0:d=0.35,fade=t=out:st={max(0.2, dur - 0.35):.2f}:d=0.35,"
        f"ass='{ass_escaped}'"
    )

    args = [
        "-i", str(image_path),
        "-i", str(audio_path),
        "-t", f"{dur:.2f}",
        "-vf", vf,
        "-af", f"apad=whole_dur={dur:.2f}",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "23",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-ar", "44100",
        "-ac", "2",
        "-b:a", "128k",
        str(out_clip),
    ]
    _run_ffmpeg(args, f"scene clip {out_clip.name}")
    return probe_duration(out_clip)


def assemble_final_video(
    clip_paths: list[Path],
    bgm_path: Path,
    out_video: Path,
    bgm_volume: float = 0.14,
    log: LogFn | None = None,
) -> float:
    """Concatenate all scene/title clips and blend gentle looping background music."""
    if not clip_paths:
        raise ValueError("No video clips provided for final assembly.")

    out_video.parent.mkdir(parents=True, exist_ok=True)
    concat_list = out_video.parent / "concat_list.txt"
    lines = []
    for p in clip_paths:
        safe = str(p.resolve()).replace("\\", "/").replace("'", "'\\''")
        lines.append(f"file '{safe}'\n")
    concat_list.write_text("".join(lines), encoding="utf-8")

    stitched_path = out_video.parent / "stitched_raw.mp4"
    if log:
        log(f"Concatenating {len(clip_paths)} rendered clips...")

    _run_ffmpeg(
        [
            "-f", "concat",
            "-safe", "0",
            "-i", str(concat_list),
            "-c", "copy",
            str(stitched_path),
        ],
        "concat clips",
    )

    total_dur = probe_duration(stitched_path)
    if log:
        log(f"Mixing gentle background music ({total_dur / 60:.1f} min total)...")

    vol = max(0.0, min(0.5, float(bgm_volume)))
    _run_ffmpeg(
        [
            "-i", str(stitched_path),
            "-stream_loop", "-1",
            "-i", str(bgm_path),
            "-t", f"{total_dur:.2f}",
            "-filter_complex",
            f"[1:a]volume={vol:.3f},aresample=44100,aformat=channel_layouts=stereo[bgm];"
            f"[0:a][bgm]amix=inputs=2:duration=first:dropout_transition=2:normalize=0[aout]",
            "-map", "0:v",
            "-map", "[aout]",
            "-c:v", "copy",
            "-c:a", "aac",
            "-b:a", "192k",
            "-movflags", "+faststart",
            str(out_video),
        ],
        "mix background music",
    )

    try:
        stitched_path.unlink(missing_ok=True)
    except OSError:
        pass

    return probe_duration(out_video)
