# WFJ Discord Music Bot

A modular `discord.py` bot featuring YouTube/SoundCloud music streaming with interactive controls and FFmpeg audio effects, Google Gemini AI Q&A (`/ask`), persistent self-assignable role button menus, and server moderation commands.

## Features

- **Music Playback (`cogs/music_cog.py`)**
  - `/join`, `/play <query>`, `/queue`, `/leave`
  - Interactive Now Playing controls: Pause/Resume, Skip, Stop, Queue, and audio effects (Normal, Bass Boost, 8D Audio)
  - Automatic disconnect after inactivity or when left alone in a voice channel
  - Discord DAVE end-to-end encrypted voice support (`discord.py[voice] >= 2.7.0` with `davey`)
- **Gemini AI (`cogs/ai_cog.py`)**
  - `/ask <prompt>` powered by the official `google-genai` SDK (configurable via `GEMINI_MODEL`, defaults to `gemini-3.8-flash`)
- **Self-Assignable Roles (`cogs/role_assign_cog.py`)**
  - `/setup_role`, `/remove_role`, `/role_menu`
  - Persistent role toggle buttons backed by `discord.ui.DynamicItem` and `role_config.json` (survives bot restarts)
- **Moderation (`cogs/admin_cog.py`)**
  - `/kick`, `/ban`, `/clear` with role hierarchy and permission checks

## Requirements

- **Python 3.11+**
- **FFmpeg** installed and available in `PATH`
- **Opus library** on Linux (`sudo apt install libopus0 ffmpeg`)
- **Discord Bot Intents:** Enable **Message Content Intent** and **Server Members Intent** in the Discord Developer Portal

## Setup

1. **Clone the repository and create a virtual environment:**
   ```bash
   git clone https://github.com/khim1307/discord-music-bot.git
   cd discord-music-bot
   python3 -m venv venv
   source venv/bin/activate  # On Windows: venv\Scripts\activate
   ```

2. **Install dependencies:**
   ```bash
   pip install --upgrade pip
   pip install -r requirements.txt
   ```
   > `discord.py[voice]>=2.7.0` installs `PyNaCl` and `davey` (required by Discord's DAVE voice encryption).  
   > `yt-dlp[default,deno]` installs `yt-dlp-ejs` and `deno` to solve YouTube JavaScript challenges.

3. **Configure environment variables:**
   ```bash
   cp .env.example .env
   ```
   Edit `.env` and fill in `DISCORD_TOKEN` (and optionally `GEMINI_API_KEY`).

4. **Run the bot:**
   ```bash
   python main_bot.py
   ```

## YouTube Cookies (VPS / Cloud Hosting)

Cloud/VPS IP addresses are frequently challenged by YouTube (`Sign in to confirm you're not a bot`). If that happens:

1. Export YouTube cookies in Netscape format to `cookies.txt` in the project root (or set `YTDL_COOKIES_FILE` in `.env`).
2. Keep `cookies.txt` private — it is listed in `.gitignore` and should never be committed.
3. Periodically update `yt-dlp`:
   ```bash
   pip install -U "yt-dlp[default,deno]"
   ```

## Running as a systemd Service (Ubuntu / Linux)

Example `/etc/systemd/system/discord-music-bot.service`:

```ini
[Unit]
Description=Discord Music Bot Service
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=ubuntu
WorkingDirectory=/home/ubuntu/discord-music-bot
ExecStart=/home/ubuntu/discord-music-bot/venv/bin/python /home/ubuntu/discord-music-bot/main_bot.py
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
```

Then reload and start:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now discord-music-bot.service
sudo journalctl -u discord-music-bot.service -f
```

## Slash Commands

| Command | Category | Description |
| :--- | :--- | :--- |
| `/join` | Music | Join or move to your current voice channel |
| `/play <query>` | Music | Search YouTube or play a YouTube/SoundCloud URL |
| `/queue` | Music | Display the currently playing track and upcoming queue |
| `/leave` | Music | Stop playback, clear queue, and leave voice |
| `/ask <prompt>` | AI | Ask Google Gemini a question (requires `GEMINI_API_KEY`) |
| `/setup_role` | Roles | Configure a self-assignable role button (Manage Roles) |
| `/remove_role` | Roles | Remove a configured role button (Manage Roles) |
| `/role_menu` | Roles | Post the persistent self-assignable role button menu (Manage Roles) |
| `/kick` | Admin | Kick a member (Kick Members) |
| `/ban` | Admin | Ban a member (Ban Members) |
| `/clear <amount>` | Admin | Delete 1–100 recent messages in a channel (Manage Messages) |

## Legal

- [Privacy Policy](PRIVACY_POLICY.md)
- [Terms of Service](TERMS_OF_SERVICE.md)
