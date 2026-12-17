from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any, Callable

from google import genai
from google.genai import types

from app.services.cartoon_animator import render_animated_scene_clip
from app.services.video_assembler import _escape_ffmpeg_path, _run_ffmpeg, probe_duration

LogFn = Callable[[str], None]


def render_omni_video_scene_clip(
    scene: dict[str, Any],
    audio_path: Path,
    ass_path: Path,
    out_clip: Path,
    settings: dict[str, Any],
    save_hero_frame: Path | None = None,
    log: LogFn | None = None,
) -> float:
    """Generate a real AI animated cartoon video clip using Gemini Omni 1.2 Flash (Interactions API).

    Automatically falls back to the free local 30fps 2D toddler cartoon animator if no Gemini API key
    is configured or if the API request fails.
    """
    api_key = str(settings.get("gemini_api_key", "") or "").strip()
    if not api_key:
        if log:
            log("No Gemini API key set for Gemini Omni Video — using free 30fps 2D toddler cartoon animator.")
        return render_animated_scene_clip(
            scene=scene,
            audio_path=audio_path,
            ass_path=ass_path,
            out_clip=out_clip,
            save_hero_frame=save_hero_frame,
        )

    video_model = str(settings.get("gemini_video_model", "gemini-omni-1.2-flash"))
    art_style = str(settings.get("art_style", "Vibrant 3D Pixar-style toddler cartoon animation"))
    scene_prompt = str(scene.get("image_prompt") or scene.get("narration") or "Cute woodland animal friends playing")
    full_prompt = (
        f"Bright, joyful toddler-friendly 3D cartoon animation in the style of {art_style}. "
        f"Smooth gentle motion, expressive cute characters, warm cheerful lighting, no on-screen text: {scene_prompt}"
    )

    dur = probe_duration(audio_path) + 0.45
    clip_sec = max(5, min(15, int(round(dur))))
    raw_omni_path = out_clip.with_name(f"{out_clip.stem}_omni_raw.mp4")

    try:
        if log:
            log(f"Generating {clip_sec}s AI cartoon clip with {video_model}...")
        client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=600_000),
        )
        interaction = client.interactions.create(
            model=video_model,
            input=[{"type": "text", "text": full_prompt}],
            response_format={
                "type": "video",
                "delivery": "uri",
                "aspect_ratio": "16:9",
                "resolution": "1080p",
                "duration": f"{clip_sec}s",
            },
        )
        output_video = getattr(interaction, "output_video", None)
        if not output_video or not getattr(output_video, "uri", None):
            raise RuntimeError("Gemini Omni returned no video URI.")

        raw_omni_path.parent.mkdir(parents=True, exist_ok=True)
        video_bytes = client.files.download(file=output_video)
        raw_omni_path.write_bytes(video_bytes)

        if save_hero_frame:
            save_hero_frame.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(
                [
                    "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                    "-ss", "1.5", "-i", str(raw_omni_path),
                    "-frames:v", "1", "-q:v", "2", str(save_hero_frame),
                ],
                check=False,
            )

        # Loop/trim generated video cleanly to exact narration duration, normalize to 1080p 30fps, burn ASS subtitles
        ass_escaped = _escape_ffmpeg_path(ass_path)
        vf = (
            f"scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,fps=30,"
            f"fade=t=in:st=0:d=0.3,fade=t=out:st={max(0.2, dur - 0.3):.2f}:d=0.3,"
            f"ass='{ass_escaped}'"
        )
        _run_ffmpeg(
            [
                "-stream_loop", "-1",
                "-i", str(raw_omni_path),
                "-i", str(audio_path),
                "-t", f"{dur:.2f}",
                "-map", "0:v:0",
                "-map", "1:a:0",
                "-vf", vf,
                "-c:v", "libx264",
                "-preset", "veryfast",
                "-crf", "22",
                "-pix_fmt", "yuv420p",
                "-c:a", "aac",
                "-ar", "44100",
                "-ac", "2",
                "-b:a", "128k",
                str(out_clip),
            ],
            f"omni video composite {out_clip.name}",
        )
        try:
            raw_omni_path.unlink(missing_ok=True)
        except OSError:
            pass
        return probe_duration(out_clip)
    except Exception as exc:
        if log:
            log(f"Gemini Omni Video fallback to free 2D cartoon animator: {exc}", )
        return render_animated_scene_clip(
            scene=scene,
            audio_path=audio_path,
            ass_path=ass_path,
            out_clip=out_clip,
            save_hero_frame=save_hero_frame,
        )
