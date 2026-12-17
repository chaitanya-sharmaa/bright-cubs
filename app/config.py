from __future__ import annotations

import os
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
OUTPUT_DIR = BASE_DIR / "output"
ASSETS_DIR = BASE_DIR / "assets"
MUSIC_DIR = ASSETS_DIR / "music"

for _dir in (DATA_DIR, OUTPUT_DIR, MUSIC_DIR):
    _dir.mkdir(parents=True, exist_ok=True)


class EnvSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    gemini_api_key: str = ""
    gemini_text_model: str = "gemini-3.5-flash-lite"
    gemini_image_model: str = "gemini-nano-banana-2.1"
    gemini_video_model: str = "gemini-omni-1.2-flash"

    channel_name: str = "Bright Cubs Learning"
    channel_url: str = "https://www.youtube.com/@Bright-Cubs-Learning"
    default_voice: str = "en-US-AnaNeural"
    target_duration_minutes: int = 30

    daily_schedule_enabled: bool = True
    daily_schedule_hour: int = 8
    daily_schedule_minute: int = 0

    youtube_default_privacy: str = "private"
    youtube_auto_upload: bool = False
    youtube_client_secrets_file: str = "data/client_secrets.json"

    host: str = "127.0.0.1"
    port: int = 8765


env_settings = EnvSettings()

AVAILABLE_VOICES = [
    {"id": "en-US-AnaNeural", "label": "Ana (US — Sweet Childlike Voice)"},
    {"id": "en-US-JennyNeural", "label": "Jenny (US — Warm Storyteller)"},
    {"id": "en-US-AriaNeural", "label": "Aria (US — Cheerful & Expressive)"},
    {"id": "en-GB-MaisieNeural", "label": "Maisie (UK — Playful Young Voice)"},
    {"id": "en-GB-SoniaNeural", "label": "Sonia (UK — Gentle Bedtime Storyteller)"},
    {"id": "en-AU-NatashaNeural", "label": "Natasha (AU — Bright & Friendly)"},
]

DEFAULT_APP_SETTINGS: dict[str, object] = {
    "gemini_api_key": env_settings.gemini_api_key,
    "gemini_text_model": env_settings.gemini_text_model,
    "gemini_image_model": env_settings.gemini_image_model,
    "gemini_video_model": env_settings.gemini_video_model,
    "channel_name": env_settings.channel_name,
    "channel_url": env_settings.channel_url,
    "voice": env_settings.default_voice,
    "speech_rate": "-12%",
    "target_duration_minutes": env_settings.target_duration_minutes,
    "animation_mode": "local_gpu_pixar",
    "age_group": "2-5 years (toddlers & early English learners)",
    "content_mix": "everyday toddler life lessons, safety habits, manners, moral stories, and fun rhymes in slow clear English",
    "art_style": (
        "Theatrical Disney Pixar 3D animated movie still, ultra-detailed subsurface skin shading, "
        "soft individual hair strands, chubby-cheeked toddler proportions with oversized glossy sparkling eyes "
        "and thick expressive eyebrows, rich cinematic warm sunlight and rim lighting, shallow depth of field, "
        "consistent Bright Cubs family cast ("
        "Milo: adorable 3yo chubby-cheeked toddler boy with wild curly ginger-orange hair, huge teal-blue eyes, "
        "bright orange tank top and shorts with tiny blue car print, orange-white sneakers; "
        "Ruby: adorable 3yo chubby-cheeked toddler girl with wavy golden-copper hair, yellow oval hair clip on the left, "
        "huge blue eyes, white short-sleeve dress with tiny red cherries; "
        "Dad: warm young father with short textured dark brown hair, neat trimmed beard, expressive thick eyebrows, "
        "navy blue or emerald green polo shirt; "
        "Mom: warm mother with wavy chestnut hair and soft cream cardigan), no text in image"
    ),
    "daily_schedule_enabled": env_settings.daily_schedule_enabled,
    "daily_schedule_hour": env_settings.daily_schedule_hour,
    "daily_schedule_minute": env_settings.daily_schedule_minute,
    "youtube_privacy": env_settings.youtube_default_privacy,
    "youtube_auto_upload": env_settings.youtube_auto_upload,
    "youtube_made_for_kids": True,
    "bgm_volume": 0.14,
}


def resolve_client_secrets_path() -> Path:
    raw = Path(env_settings.youtube_client_secrets_file)
    return raw if raw.is_absolute() else (BASE_DIR / raw)


def resolve_youtube_token_path() -> Path:
    return DATA_DIR / "youtube_token.json"
