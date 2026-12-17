from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

from app.config import resolve_client_secrets_path, resolve_youtube_token_path

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/youtube.force-ssl",
]

LogFn = Callable[[str], None]


def _load_credentials() -> Credentials | None:
    token_path = resolve_youtube_token_path()
    if not token_path.exists():
        return None
    try:
        creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
            token_path.write_text(creds.to_json(), encoding="utf-8")
        if creds and creds.valid:
            return creds
    except Exception:
        return None
    return None


def get_youtube_status() -> dict[str, Any]:
    secrets_path = resolve_client_secrets_path()
    has_secrets = secrets_path.exists()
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
        "client_secrets_path": str(secrets_path),
        "connected": connected,
        "channel_title": channel_title,
        "channel_id": channel_id,
    }


def authenticate_youtube() -> dict[str, Any]:
    """Launch local OAuth2 browser consent flow and save refreshable token."""
    secrets_path = resolve_client_secrets_path()
    if not secrets_path.exists():
        raise FileNotFoundError(
            f"Missing YouTube OAuth file at {secrets_path}. "
            "Download your OAuth 2.0 Desktop Client JSON from Google Cloud Console and save it there."
        )
    flow = InstalledAppFlow.from_client_secrets_file(str(secrets_path), SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent")
    token_path = resolve_youtube_token_path()
    token_path.parent.mkdir(parents=True, exist_ok=True)
    token_path.write_text(creds.to_json(), encoding="utf-8")
    return get_youtube_status()


def disconnect_youtube() -> None:
    token_path = resolve_youtube_token_path()
    if token_path.exists():
        token_path.unlink()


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
            "YouTube channel is not connected yet. Click 'Connect YouTube' in Settings first."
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
                log(f"Note: Video uploaded, but custom thumbnail skipped (channel may need phone verification): {exc}")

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
