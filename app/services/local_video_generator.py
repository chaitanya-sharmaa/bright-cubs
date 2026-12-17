from __future__ import annotations

import subprocess
import threading
from pathlib import Path
from typing import Any, Callable

from app.services.video_assembler import _escape_ffmpeg_path, _run_ffmpeg, probe_duration

LogFn = Callable[[str], None]

WAN_MODEL_ID = "Wan-AI/Wan2.1-T2V-1.3B-Diffusers"
_pipe_lock = threading.Lock()
_wan_pipe: Any = None

NEGATIVE_PROMPT = (
    "blurry, low quality, distorted face, extra fingers, deformed hands, ugly, scary, dark, "
    "text, watermark, logo, subtitles, static image, slideshow, grainy, overexposed, creepy"
)


def _get_wan_pipeline(log: LogFn | None = None) -> Any:
    global _wan_pipe
    if _wan_pipe is not None:
        return _wan_pipe

    with _pipe_lock:
        if _wan_pipe is not None:
            return _wan_pipe

        import torch
        from diffusers import AutoencoderKLWan, WanPipeline

        if not torch.cuda.is_available():
            raise RuntimeError("CUDA GPU not available for local Wan 2.1 video generation.")

        if log:
            gpu_name = torch.cuda.get_device_name(0)
            log(f"Loading local 3D Pixar video model ({WAN_MODEL_ID}) on {gpu_name}...")

        vae = AutoencoderKLWan.from_pretrained(
            WAN_MODEL_ID,
            subfolder="vae",
            torch_dtype=torch.float32,
        )
        pipe = WanPipeline.from_pretrained(
            WAN_MODEL_ID,
            vae=vae,
            torch_dtype=torch.bfloat16,
        )
        # Fits cleanly in 16 GB VRAM (RTX 4080) with plenty of headroom
        pipe.enable_model_cpu_offload()
        _wan_pipe = pipe
        if log:
            log("Local Wan 2.1 GPU video engine loaded and ready!")
        return _wan_pipe


def generate_local_pixar_clip(
    prompt: str,
    out_mp4: Path,
    num_frames: int = 81,  # 81 frames @ 16fps = ~5.0 seconds
    num_inference_steps: int = 30,
    seed: int | None = None,
    log: LogFn | None = None,
) -> Path:
    """Generate a native 16:9 3D Pixar-style animated video clip locally on your NVIDIA GPU."""
    import torch
    from diffusers.utils import export_to_video

    pipe = _get_wan_pipeline(log=log)
    generator = None
    if seed is not None:
        generator = torch.Generator(device="cuda").manual_seed(seed)

    full_prompt = (
        "Theatrical Disney Pixar 3D animated film shot, chubby-cheeked expressive toddler proportions, "
        "oversized glossy sparkling eyes, detailed individual hair strands, soft subsurface skin shading, "
        "warm bright sunlight with cinematic rim light and shallow depth of field, smooth natural 3D facial "
        f"expressions and hand gestures, ultra-clean Pixar render: {prompt}"
    )

    if log:
        log(f"Rendering local 3D Pixar GPU clip ({num_frames} frames, {num_inference_steps} steps)...")

    output = pipe(
        prompt=full_prompt,
        negative_prompt=NEGATIVE_PROMPT,
        height=480,
        width=832,
        num_frames=num_frames,
        num_inference_steps=num_inference_steps,
        guidance_scale=5.0,
        generator=generator,
    )
    frames = output.frames[0]
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    export_to_video(frames, str(out_mp4), fps=16)
    return out_mp4


def render_local_gpu_scene_clip(
    scene: dict[str, Any],
    audio_path: Path,
    ass_path: Path,
    out_clip: Path,
    settings: dict[str, Any],
    scene_index: int = 0,
    save_hero_frame: Path | None = None,
    log: LogFn | None = None,
) -> float:
    """Render a 3D Pixar animated scene locally on RTX GPU, upscale to 1080p 30fps, and add audio + subtitles."""
    dur = probe_duration(audio_path) + 0.45
    raw_mp4 = out_clip.with_name(f"{out_clip.stem}_wan_raw.mp4")

    scene_prompt = str(scene.get("image_prompt") or scene.get("narration") or "Cute toddler and dad smiling in a sunny park")
    generate_local_pixar_clip(
        prompt=scene_prompt,
        out_mp4=raw_mp4,
        num_frames=65,
        num_inference_steps=22,
        seed=1000 + scene_index * 17,
        log=log,
    )

    if save_hero_frame:
        save_hero_frame.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-ss", "2.0", "-i", str(raw_mp4),
                "-vf", "scale=1920:1080:flags=lanczos",
                "-frames:v", "1", "-q:v", "2", str(save_hero_frame),
            ],
            check=False,
        )

    ass_escaped = _escape_ffmpeg_path(ass_path)
    # Smoothly ping-pong / loop the 5s animated clip to match narration duration with zero jarring cut
    vf = (
        f"scale=1920:1080:flags=lanczos,fps=30,"
        f"fade=t=in:st=0:d=0.35,fade=t=out:st={max(0.2, dur - 0.35):.2f}:d=0.35,"
        f"ass='{ass_escaped}'"
    )
    _run_ffmpeg(
        [
            "-stream_loop", "-1",
            "-i", str(raw_mp4),
            "-i", str(audio_path),
            "-t", f"{dur:.2f}",
            "-map", "0:v:0",
            "-map", "1:a:0",
            "-vf", vf,
            "-af", f"apad=whole_dur={dur:.2f}",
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
        f"local GPU composite {out_clip.name}",
    )

    try:
        raw_mp4.unlink(missing_ok=True)
    except OSError:
        pass

    return probe_duration(out_clip)
