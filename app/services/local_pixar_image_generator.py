from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Callable

from PIL import Image

from app.services.video_assembler import _escape_ffmpeg_path, _run_ffmpeg, probe_duration

LogFn = Callable[[str], None]

PIXAR_MODEL_ID = "Lykon/dreamshaper-xl-v2-turbo"
_pipe_lock = threading.Lock()
_sdxl_pipe = None

NEGATIVE_PROMPT = (
    "orange haze, yellow tint, muddy colors, blurry, low quality, deformed hands, extra fingers, "
    "mutated limbs, ugly, creepy, melty face, cross-eyed, dark, 2d flat vector, watermark, text, letters, logo"
)


def _get_pixar_pipeline(log: LogFn | None = None):
    global _sdxl_pipe
    if _sdxl_pipe is not None:
        return _sdxl_pipe

    with _pipe_lock:
        if _sdxl_pipe is not None:
            return _sdxl_pipe

        import torch
        from diffusers import AutoPipelineForText2Image, DPMSolverMultistepScheduler

        if not torch.cuda.is_available():
            raise RuntimeError("CUDA GPU not available for local Pixar SDXL generation.")

        if log:
            gpu = torch.cuda.get_device_name(0)
            log(f"Loading crisp 3D Pixar SDXL model ({PIXAR_MODEL_ID}) on {gpu}...")

        pipe = AutoPipelineForText2Image.from_pretrained(
            PIXAR_MODEL_ID,
            torch_dtype=torch.float16,
            variant="fp16",
            use_safetensors=True,
        )
        pipe.scheduler = DPMSolverMultistepScheduler.from_config(
            pipe.scheduler.config,
            use_karras_sigmas=True,
        )
        pipe.to("cuda")
        _sdxl_pipe = pipe
        if log:
            log("Local RTX 4080 3D Pixar Cinema engine ready!")
        return _sdxl_pipe


def generate_local_pixar_frame(
    prompt: str,
    out_path: Path,
    seed: int | None = None,
    log: LogFn | None = None,
) -> Path:
    """Generate a razor-sharp 1920x1080 (native 1344x768) bright daylight 3D Pixar movie still on RTX GPU."""
    import torch

    pipe = _get_pixar_pipeline(log=log)
    generator = None
    if seed is not None:
        generator = torch.Generator(device="cuda").manual_seed(seed)

    # Keep prefix concise so character & action stay well inside CLIP's 77-token window
    clean_prompt = " ".join(prompt.split())
    words = clean_prompt.split()
    if len(words) > 54:
        clean_prompt = " ".join(words[:54])
    full_prompt = f"3D Disney Pixar animated movie still, bright crisp daylight, {clean_prompt}"

    result = pipe(
        prompt=full_prompt,
        negative_prompt=NEGATIVE_PROMPT,
        width=1344,
        height=768,
        num_inference_steps=8,
        guidance_scale=2.2,
        generator=generator,
    )
    img: Image.Image = result.images[0].convert("RGB").resize((1920, 1080), Image.Resampling.LANCZOS)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, format="JPEG", quality=94)
    return out_path


def render_local_pixar_multishot_clip(
    scene: dict[str, Any],
    audio_path: Path,
    ass_path: Path,
    out_clip: Path,
    scenes_dir: Path,
    scene_index: int = 0,
    save_hero_frame: Path | None = None,
    log: LogFn | None = None,
) -> float:
    """Render a dynamic multi-shot 3D Pixar scene (fresh crisp shot every ~6s) with 30fps Ken Burns motion + subtitles."""
    out_clip.parent.mkdir(parents=True, exist_ok=True)
    dur = probe_duration(audio_path) + 0.45
    fps = 30

    # Fresh 3D Pixar shot every ~6 seconds (min 1, max 4 shots per scene)
    num_shots = max(1, min(4, round(dur / 6.0)))
    shot_dur = dur / num_shots

    base_prompt = str(scene.get("image_prompt") or scene.get("narration") or "Cute toddler and dad smiling in a sunny park")
    camera_angles = [
        "medium shot, cheerful expression, ",
        "close-up expressive reaction, smiling warmly, ",
        "wide establishing shot, bright sunny background, ",
        "warm joyful over-the-shoulder angle, ",
    ]

    sub_clips: list[Path] = []
    for i in range(num_shots):
        angle = camera_angles[(scene_index + i) % len(camera_angles)]
        shot_img = scenes_dir / f"{out_clip.stem}_shot{i + 1}.jpg"
        generate_local_pixar_frame(
            prompt=f"{angle}{base_prompt}",
            out_path=shot_img,
            seed=2026 + scene_index * 31 + i * 7,
            log=log if (scene_index == 1 and i == 0) else None,
        )
        if save_hero_frame and i == 0:
            save_hero_frame.parent.mkdir(parents=True, exist_ok=True)
            Image.open(shot_img).save(save_hero_frame, format="JPEG", quality=94)

        sub_mp4 = out_clip.with_name(f"{out_clip.stem}_sub{i + 1}.mp4")
        frames = max(30, int(round(shot_dur * fps)))
        if (scene_index + i) % 2 == 0:
            z_expr = f"1.0+0.07*(on/{frames})"
        else:
            z_expr = f"1.07-0.07*(on/{frames})"

        vf = (
            f"scale=2112:1188:force_original_aspect_ratio=increase,crop=2112:1188,"
            f"zoompan=z='{z_expr}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s=1920x1080:fps={fps}"
        )
        _run_ffmpeg(
            [
                "-i", str(shot_img),
                "-t", f"{shot_dur:.2f}",
                "-vf", vf,
                "-c:v", "libx264",
                "-preset", "veryfast",
                "-crf", "21",
                "-pix_fmt", "yuv420p",
                "-an",
                str(sub_mp4),
            ],
            f"pixar sub-shot {sub_mp4.name}",
        )
        sub_clips.append(sub_mp4)

    # Concat sub-shots and overlay narration audio + ASS subtitles
    concat_file = out_clip.with_name(f"{out_clip.stem}_concat.txt")
    concat_file.write_text(
        "".join(f"file '{str(p.resolve()).replace(chr(92), '/')}'\n" for p in sub_clips),
        encoding="utf-8",
    )
    ass_escaped = _escape_ffmpeg_path(ass_path)
    vf_final = (
        f"fade=t=in:st=0:d=0.3,fade=t=out:st={max(0.2, dur - 0.3):.2f}:d=0.3,"
        f"ass='{ass_escaped}'"
    )
    _run_ffmpeg(
        [
            "-f", "concat",
            "-safe", "0",
            "-i", str(concat_file),
            "-i", str(audio_path),
            "-t", f"{dur:.2f}",
            "-vf", vf_final,
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-crf", "21",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-ar", "44100",
            "-ac", "2",
            "-b:a", "128k",
            str(out_clip),
        ],
        f"pixar multishot composite {out_clip.name}",
    )

    for p in sub_clips + [concat_file]:
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass

    return probe_duration(out_clip)
