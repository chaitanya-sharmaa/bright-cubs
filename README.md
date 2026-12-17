# Bright Cubs Learning — Automated Daily Kids Video Studio

An automated local studio that creates **daily 30-minute kids videos** (moral stories, fun poems/rhymes, and early learning lessons) with colorful illustrations, expressive voiceover, synchronized subtitles, gentle background music, chapter timestamps, and automatic YouTube uploads.

## Quick Start

1. **Launch the Web Dashboard:**
   ```powershell
   uv run python run.py
   ```
   Open **http://127.0.0.1:8765** in your browser.

2. **Add your Gemini API Key** (in the dashboard **Settings** tab):
   - Get a key at https://aistudio.google.com/apikey
   - Paste it into **Gemini API Key** and click **Save Settings**.
   - *(Without a key, the app still works in offline demo mode so you can preview the video output right away!)*

3. **Connect your YouTube Channel (`Bright Cubs Learning`):**
   - Go to [Google Cloud Console](https://console.cloud.google.com/) -> create a project -> enable **YouTube Data API v3**.
   - Go to **APIs & Services -> Credentials -> Create Credentials -> OAuth client ID -> Desktop app**.
   - Download the JSON file, paste its contents in the dashboard's **YouTube Setup** panel (or save it as `data/client_secrets.json`), and click **Connect YouTube Channel**.
   - By default, daily uploads are saved as **Private** with **Made for Kids** enabled so you can review them and click **Make Public** anytime.

4. **Enable Daily Automation:**
   - The web dashboard includes a built-in daily scheduler (default **08:00 AM**).
   - To run daily even when the dashboard is closed, register a Windows Scheduled Task:
     ```powershell
     powershell -ExecutionPolicy Bypass -File scripts\install_daily_task.ps1 -Hour 8 -Minute 0
     ```

## CLI Shortcuts

- **Quick 1-minute test video:** `uv run python run.py --test-short`
- **Full 30-minute daily video now:** `uv run python run.py --generate-now`
- **Custom duration & theme:** `uv run python run.py --generate-now --minutes 15 --theme "Kindness & Animals"`

## Custom Background Music

Drop any royalty-free `.mp3` or `.wav` kids music track into `assets/music/` and the studio will automatically loop and softly mix it behind the narration. If `assets/music/` is empty, the app automatically synthesizes a gentle music-box lullaby loop.
