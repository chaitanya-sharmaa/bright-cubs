from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

from app.config import DATA_DIR, resolve_client_secrets_path, resolve_youtube_token_path
from app.services.secret_store import load_encrypted_json, save_encrypted_json

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/youtube.force-ssl",
]

LogFn = Callable[[str], None]


def _encrypted_secrets_path() -> Path:
    return DATA_DIR / "client_secrets.dpapi"


def _encrypted_token_path() -> Path:
    return DATA_DIR / "youtube_token.dpapi"


def save_client_secrets_encrypted(parsed_json: dict[str, Any]) -> Path:
    """Encrypt OAuth client_secrets with Windows DPAPI and remove any plaintext copy."""
    out = save_encrypted_json(_encrypted_secrets_path(), parsed_json)
    plain = resolve_client_secrets_path()
    if plain.exists():
        try:
            plain.unlink()
        except OSError:
            pass
    return out


def _load_client_config() -> dict[str, Any] | None:
    enc = _encrypted_secrets_path()
    if enc.exists():
        return load_encrypted_json(enc)
    plain = resolve_client_secrets_path()
    if plain.exists():
        data = json.loads(plain.read_text(encoding="utf-8"))
        # Auto-migrate plaintext secrets to DPAPI-encrypted storage
        save_client_secrets_encrypted(data)
        return data
    return None


def _save_credentials(creds: Credentials) -> None:
    save_encrypted_json(_encrypted_token_path(), json.loads(creds.to_json()))
    plain_tok = resolve_youtube_token_path()
    if plain_tok.exists():
        try:
            plain_tok.unlink()
        except OSError:
            pass


def _load_credentials() -> Credentials | None:
    enc_tok = _encrypted_token_path()
    plain_tok = resolve_youtube_token_path()
    token_data: dict[str, Any] | None = None

    if enc_tok.exists():
        try:
            token_data = load_encrypted_json(enc_tok)
        except Exception:
            return None
    elif plain_tok.exists():
        try:
            token_data = json.loads(plain_tok.read_text(encoding="utf-8"))
        except Exception:
            return None

    if not token_data:
        return None

    try:
        creds = Credentials.from_authorized_user_info(token_data, SCOPES)
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
            _save_credentials(creds)
        if creds and creds.valid:
            return creds
    except Exception:
        return None
    return None


def get_youtube_status() -> dict[str, Any]:
    has_secrets = _encrypted_secrets_path().exists() or resolve_client_secrets_path().exists()
    creds = _load_credentials()
    connected = creds is not None
    channel_title = None
    channel_id = None

    if connected:
        try:
            yt = build("youtube", "v3", credentials=creds)
            resp = yt.channels().list(part="snippet", mine=True).execute()
            items = resp.get("items", [])
            if items:
                channel_id = items[0]["id"]
                channel_title = items[0]["snippet"]["title"]
        except Exception:
            pass

    return {
        "has_client_secrets": has_secrets,
        "encrypted": _encrypted_secrets_path().exists(),
        "client_secrets_path": str(_encrypted_secrets_path()),
        "connected": connected,
        "channel_title": channel_title,
        "channel_id": channel_id,
    }


def authenticate_youtube() -> dict[str, Any]:
    """Launch local OAuth2 browser consent flow and save DPAPI-encrypted refreshable token."""
    client_config = _load_client_config()
    if not client_config:
        raise FileNotFoundError(
            "Missing YouTube OAuth client secrets. Paste your OAuth Desktop Client JSON in YouTube Setup first."
        )
    flow = InstalledAppFlow.from_client_config(client_config, SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent")
    _save_credentials(creds)
    return get_youtube_status()


def disconnect_youtube() -> None:
    for p in (_encrypted_token_path(), resolve_youtube_token_path()):
        if p.exists():
            p.unlink()


def upload_video_to_youtube(
    video_path: Path,
    title: str,
    description: str,
    tags: list[str],
    privacy_status: str = "private",
    made_for_kids: bool = True,
    thumbnail_path: Path | None = None,
    log: LogFn | None = None,
) -> dict[str, str]:
    """Upload an MP4 video and optional thumbnail to the connected YouTube channel."""
    creds = _load_credentials()
    if not creds:
        raise RuntimeError(
            "YouTube channel is not connected yet. Click 'Connect YouTube Channel' in YouTube Setup first."
        )
    if not video_path.exists():
        raise FileNotFoundError(f"Video file not found: {video_path}")

    privacy = privacy_status.lower()
    if privacy not in ("private", "unlisted", "public"):
        privacy = "private"

    youtube = build("youtube", "v3", credentials=creds)
    body = {
        "snippet": {
            "title": title[:100],
            "description": description[:4900],
            "tags": [t[:30] for t in tags[:15]],
            "categoryId": "27",  # Education
            "defaultLanguage": "en",
            "defaultAudioLanguage": "en",
        },
        "status": {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": bool(made_for_kids),
        },
    }

    if log:
        log(f"Uploading '{title}' to YouTube ({privacy}, Made for Kids={made_for_kids})...")

    media = MediaFileUpload(
        str(video_path),
        mimetype="video/mp4",
        chunksize=8 * 1024 * 1024,
        resumable=True,
    )
    request = youtube.videos().insert(
        part="snippet,status",
        body=body,
        media_body=media,
    )

    response = None
    while response is None:
        status, response = request.next_chunk()
        if status and log:
            pct = int(status.progress() * 100)
            log(f"YouTube upload progress: {pct}%")

    video_id = response["id"]
    video_url = f"https://www.youtube.com/watch?v={video_id}"

    if thumbnail_path and thumbnail_path.exists():
        try:
            youtube.thumbnails().set(
                videoId=video_id,
                media_body=MediaFileUpload(str(thumbnail_path), mimetype="image/jpeg"),
            ).execute()
            if log:
                log("Uploaded custom YouTube thumbnail.")
        except Exception as exc:
            if log:
                log(f"Note: Video uploaded, but custom thumbnail skipped: {exc}")

    return {"video_id": video_id, "url": video_url, "privacy_status": privacy}


def update_video_privacy(video_id: str, privacy_status: str) -> dict[str, str]:
    """Change a previously uploaded YouTube video's visibility (e.g., private -> public)."""
    creds = _load_credentials()
    if not creds:
        raise RuntimeError("YouTube channel is not connected.")
    privacy = privacy_status.lower()
    if privacy not in ("private", "unlisted", "public"):
        raise ValueError("privacy_status must be private, unlisted, or public")

    youtube = build("youtube", "v3", credentials=creds)
    youtube.videos().update(
        part="status",
        body={"id": video_id, "status": {"privacyStatus": privacy}},
    ).execute()
    return {"video_id": video_id, "privacy_status": privacy}
