from __future__ import annotations

import asyncio
from collections import deque
import logging
import os
from pathlib import Path
import time
from typing import Any

import discord
from discord import app_commands, ui
from discord.ext import commands, tasks
import yt_dlp

BASE_DIR = Path(__file__).resolve().parent.parent

FFMPEG_BEFORE_OPTIONS = "-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5"
AUDIO_EFFECTS: dict[str, tuple[str, str]] = {
    "normal": ("Normal", "-vn"),
    "bassboost": ("Bass Boost", '-vn -af "bass=g=15,dynaudnorm=f=150:g=15"'),
    "8d": ("8D Audio", '-vn -af "apulsator=hz=0.08"'),
}

try:
    INACTIVITY_TIMEOUT = max(30, int(os.getenv("INACTIVITY_TIMEOUT", "120")))
except ValueError:
    INACTIVITY_TIMEOUT = 120


def format_duration(seconds: int | float | None) -> str:
    """Format duration in seconds as M:SS or H:MM:SS."""
    if seconds is None or seconds < 0:
        return "N/A"
    total = int(seconds)
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def _resolve_cookies_file() -> str | None:
    """Resolve optional yt-dlp cookies file from env var or repository root."""
    env_path = os.getenv("YTDL_COOKIES_FILE", "").strip()
    if env_path:
        candidate = Path(env_path).expanduser()
        if candidate.is_file():
            return str(candidate)
        logging.warning("YTDL_COOKIES_FILE does not exist: %s", candidate)
        return None

    default_path = BASE_DIR / "cookies.txt"
    if default_path.is_file():
        return str(default_path)
    return None


def _build_ytdl_options() -> dict[str, Any]:
    opts: dict[str, Any] = {
        "format": "bestaudio/best",
        "outtmpl": str(BASE_DIR / "downloads" / "%(extractor)s-%(id)s-%(title)s.%(ext)s"),
        "restrictfilenames": True,
        "noplaylist": True,
        "ignoreerrors": False,
        "logtostderr": False,
        "quiet": True,
        "no_warnings": True,
        "default_search": "ytsearch",
        "source_address": "0.0.0.0",
    }
    cookies_file = _resolve_cookies_file()
    if cookies_file:
        opts["cookiefile"] = cookies_file
    return opts


class YTDLSource(discord.PCMVolumeTransformer):
    def __init__(
        self,
        source: discord.AudioSource,
        *,
        data: dict[str, Any],
        volume: float = 0.5,
    ) -> None:
        super().__init__(source, volume)
        self.data = data
        self.title: str = data.get("title") or "Unknown Title"
        self.url: str | None = data.get("webpage_url")
        self.duration: int | float | None = data.get("duration")
        self.thumbnail: str | None = data.get("thumbnail")
        if not self.thumbnail and data.get("thumbnails"):
            thumbnails = sorted(
                data["thumbnails"],
                key=lambda t: (t.get("width") or 0) * (t.get("height") or 0),
                reverse=True,
            )
            if thumbnails:
                self.thumbnail = thumbnails[0].get("url")
        self.extractor: str = str(data.get("extractor_key") or "Unknown").capitalize()
        self.uploader: str | None = data.get("uploader") or data.get("channel")
        self.uploader_url: str | None = data.get("uploader_url") or data.get("channel_url")
        self.view_count: int | None = data.get("view_count")
        self.like_count: int | None = data.get("like_count")
        self.upload_date: str | None = data.get("upload_date")

    @staticmethod
    def _extract(target: str, *, download: bool) -> tuple[dict[str, Any] | None, str | None]:
        opts = _build_ytdl_options()
        with yt_dlp.YoutubeDL(opts) as ydl:
            data = ydl.extract_info(target, download=download)
            if not data:
                return None, None
            if "entries" in data:
                entries = [entry for entry in (data.get("entries") or []) if entry]
                if not entries:
                    return None, None
                data = entries[0]
            media_source = (
                data.get("url")
                or (data.get("requested_formats") or [{}])[0].get("url")
                if not download
                else ydl.prepare_filename(data)
            )
            return data, media_source

    @classmethod
    async def from_query(
        cls,
        query: str,
        *,
        stream: bool = True,
        ffmpeg_options: str = "-vn",
    ) -> YTDLSource | None:
        loop = asyncio.get_running_loop()
        is_url = query.startswith(("http://", "https://"))
        target = query if is_url else f"ytsearch1:{query}"

        try:
            data, media_source = await loop.run_in_executor(
                None,
                lambda: cls._extract(target, download=not stream),
            )
        except yt_dlp.utils.DownloadError as exc:
            logging.error("yt-dlp download error for '%s': %s", query, exc)
            return None
        except Exception as exc:
            logging.error("yt-dlp unexpected error for '%s': %s", query, exc)
            return None

        if not data or not media_source:
            logging.warning("yt-dlp returned no playable source for '%s'", query)
            return None

        audio = discord.FFmpegPCMAudio(
            media_source,
            before_options=FFMPEG_BEFORE_OPTIONS if stream else None,
            options=ffmpeg_options,
        )
        return cls(audio, data=data)


class MusicControlsView(ui.View):
    def __init__(self, *, music_cog: MusicCog, guild_id: int, timeout: float | None = None) -> None:
        super().__init__(timeout=timeout)
        self.music_cog = music_cog
        self.guild_id = guild_id

    async def _check_same_voice(self, interaction: discord.Interaction) -> discord.VoiceClient | None:
        vc = self.music_cog._get_voice_client(self.guild_id)
        if not vc or not vc.is_connected():
            await interaction.response.send_message("I'm not connected to a voice channel.", ephemeral=True)
            return None

        if (
            not isinstance(interaction.user, discord.Member)
            or not interaction.user.voice
            or interaction.user.voice.channel != vc.channel
        ):
            await interaction.response.send_message(
                f"You must be in {vc.channel.mention} to control playback.",
                ephemeral=True,
            )
            return None

        return vc

    def sync_button_states(self, *, force_playing: bool = False) -> None:
        vc = self.music_cog._get_voice_client(self.guild_id)
        if force_playing:
            is_paused = False
            can_control = True
        elif vc and vc.is_connected():
            is_paused = vc.is_paused()
            can_control = vc.is_playing() or is_paused
        else:
            is_paused = False
            can_control = False

        for item in self.children:
            if not isinstance(item, ui.Button):
                continue
            if item.custom_id == "pause_resume":
                item.label = "▶️ Resume" if is_paused else "⏸️ Pause"
                item.style = discord.ButtonStyle.green if is_paused else discord.ButtonStyle.secondary
                item.disabled = not can_control
            elif item.custom_id in {"skip", "stop"}:
                item.disabled = not can_control
            elif item.custom_id == "show_queue" or (
                item.custom_id and item.custom_id.startswith("effect_")
            ):
                item.disabled = False

    def disable_all(self) -> None:
        for item in self.children:
            if isinstance(item, ui.Button):
                item.disabled = True
        self.stop()

    @ui.button(label="⏸️ Pause", style=discord.ButtonStyle.secondary, custom_id="pause_resume", row=0)
    async def pause_resume_button(
        self,
        interaction: discord.Interaction,
        button: ui.Button,
    ) -> None:
        vc = await self._check_same_voice(interaction)
        if not vc:
            return

        if vc.is_playing():
            vc.pause()
        elif vc.is_paused():
            vc.resume()
        else:
            await interaction.response.send_message("Nothing is currently playing.", ephemeral=True)
            return

        self.sync_button_states()
        await interaction.response.edit_message(view=self)

    @ui.button(label="⏭️ Skip", style=discord.ButtonStyle.primary, custom_id="skip", row=0)
    async def skip_button(
        self,
        interaction: discord.Interaction,
        button: ui.Button,
    ) -> None:
        vc = await self._check_same_voice(interaction)
        if not vc:
            return

        queue = self.music_cog.music_queues.get(self.guild_id)
        if vc.is_playing() or vc.is_paused():
            await interaction.response.send_message("⏭️ Skipping track...", ephemeral=True)
            vc.stop()
        elif queue and self.guild_id not in self.music_cog._loading_guilds:
            await interaction.response.defer(ephemeral=True)
            await interaction.followup.send("⏭️ Loading next track...", ephemeral=True)
            if interaction.channel is not None:
                await self.music_cog._play_next(self.guild_id, interaction.channel)
        else:
            await interaction.response.send_message("Nothing to skip.", ephemeral=True)

    @ui.button(label="⏹️ Stop", style=discord.ButtonStyle.danger, custom_id="stop", row=0)
    async def stop_button(
        self,
        interaction: discord.Interaction,
        button: ui.Button,
    ) -> None:
        vc = await self._check_same_voice(interaction)
        if not vc:
            return

        if not (vc.is_playing() or vc.is_paused()):
            await interaction.response.send_message("Nothing is currently playing.", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)
        if self.guild_id in self.music_cog.music_queues:
            self.music_cog.music_queues[self.guild_id].clear()

        self.music_cog._bump_playback_gen(self.guild_id)
        vc.stop()
        self.music_cog.last_activity[self.guild_id] = time.time()
        await self.music_cog._cleanup_now_playing(
            self.guild_id,
            content="⏹️ Stopped music and cleared queue.",
        )
        await interaction.followup.send("⏹️ Stopped playback and cleared the queue.", ephemeral=True)

    @ui.button(label="#️⃣ Q", style=discord.ButtonStyle.secondary, custom_id="show_queue", row=0)
    async def queue_button(
        self,
        interaction: discord.Interaction,
        button: ui.Button,
    ) -> None:
        embed = self.music_cog._build_queue_embed(self.guild_id)
        if embed is None:
            await interaction.response.send_message(
                "The queue is empty and nothing is playing.",
                ephemeral=True,
            )
            return
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @ui.button(label="🔊 BB", style=discord.ButtonStyle.primary, custom_id="effect_bassboost", row=1)
    async def bassboost_button(
        self,
        interaction: discord.Interaction,
        button: ui.Button,
    ) -> None:
        if not await self._check_same_voice(interaction):
            return
        await self.music_cog._apply_effect(interaction, "bassboost")

    @ui.button(label="🎧 8D", style=discord.ButtonStyle.primary, custom_id="effect_8d", row=1)
    async def eightd_button(
        self,
        interaction: discord.Interaction,
        button: ui.Button,
    ) -> None:
        if not await self._check_same_voice(interaction):
            return
        await self.music_cog._apply_effect(interaction, "8d")

    @ui.button(label="⚪ Normal", style=discord.ButtonStyle.secondary, custom_id="effect_normal", row=1)
    async def normal_button(
        self,
        interaction: discord.Interaction,
        button: ui.Button,
    ) -> None:
        if not await self._check_same_voice(interaction):
            return
        await self.music_cog._apply_effect(interaction, "normal")


class MusicCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.music_queues: dict[int, deque[dict[str, Any]]] = {}
        self.current_effects: dict[int, str] = {}
        self.now_playing_messages: dict[int, discord.Message] = {}
        self.now_playing_views: dict[int, MusicControlsView] = {}
        self.last_activity: dict[int, float] = {}
        self._guild_locks: dict[int, asyncio.Lock] = {}
        self._loading_guilds: set[int] = set()
        self._playback_gen: dict[int, int] = {}
        self.check_inactivity.start()
        logging.info("MusicCog initialized and inactivity check started.")

    def cog_unload(self) -> None:
        self.check_inactivity.cancel()
        for view in self.now_playing_views.values():
            view.stop()
        self.now_playing_views.clear()
        logging.info("MusicCog unloaded.")

    def _get_lock(self, guild_id: int) -> asyncio.Lock:
        lock = self._guild_locks.get(guild_id)
        if lock is None:
            lock = asyncio.Lock()
            self._guild_locks[guild_id] = lock
        return lock

    def _bump_playback_gen(self, guild_id: int) -> int:
        new_gen = self._playback_gen.get(guild_id, 0) + 1
        self._playback_gen[guild_id] = new_gen
        return new_gen

    def _get_voice_client(self, guild_id: int) -> discord.VoiceClient | None:
        guild = self.bot.get_guild(guild_id)
        if guild is None:
            return None
        vc = guild.voice_client
        return vc if isinstance(vc, discord.VoiceClient) else None

    async def _cleanup_now_playing(
        self,
        guild_id: int,
        *,
        content: str | None = None,
    ) -> bool:
        """Disable and stop the active Now Playing view and edit its message."""
        old_message = self.now_playing_messages.pop(guild_id, None)
        old_view = self.now_playing_views.pop(guild_id, None)

        if old_view is not None:
            old_view.disable_all()

        if old_message is None:
            return False

        try:
            edit_kwargs: dict[str, Any] = {"view": old_view}
            if content is not None:
                edit_kwargs["content"] = content
                edit_kwargs["embed"] = None
            await old_message.edit(**edit_kwargs)
        except (discord.NotFound, discord.HTTPException) as exc:
            logging.debug("Could not edit old Now Playing message in guild %s: %s", guild_id, exc)
        return True

    def _build_queue_embed(self, guild_id: int) -> discord.Embed | None:
        queue = self.music_queues.get(guild_id)
        voice_client = self._get_voice_client(guild_id)
        current_msg = self.now_playing_messages.get(guild_id)

        has_current = bool(voice_client and voice_client.source)
        if not queue and not has_current:
            return None

        embed = discord.Embed(title="Music Queue", color=discord.Color.blue())
        lines: list[str] = []

        if voice_client and isinstance(voice_client.source, YTDLSource):
            duration_str = format_duration(voice_client.source.duration)
            suffix = f" ({duration_str})" if duration_str != "N/A" else ""
            lines.append(f"▶️ **{voice_client.source.title}**{suffix}\n")
        elif current_msg and current_msg.embeds and current_msg.embeds[0].description:
            lines.append(f"▶️ {current_msg.embeds[0].description}\n")

        if queue:
            for idx, item in enumerate(list(queue)[:10], start=1):
                lines.append(f"{idx}. {item['query']}")
            if len(queue) > 10:
                lines.append(f"\n...and {len(queue) - 10} more.")
        else:
            lines.append("Queue is empty.")

        embed.description = "\n".join(lines)
        return embed

    def _build_now_playing_embed(
        self,
        player: YTDLSource,
        requester: discord.abc.User | None,
        queue_len: int,
    ) -> discord.Embed:
        embed = discord.Embed(title="🎶 Now Playing", color=discord.Color.green())
        if player.url:
            embed.description = f"**[{player.title}]({player.url})**"
        else:
            embed.description = f"**{player.title}**"

        if player.thumbnail:
            embed.set_thumbnail(url=player.thumbnail)

        embed.add_field(name="Duration", value=format_duration(player.duration), inline=True)
        embed.add_field(
            name="Requested by",
            value=requester.mention if requester else "Unknown",
            inline=True,
        )
        embed.add_field(name="Queue", value=f"{queue_len} remaining", inline=True)

        if player.extractor == "Youtube":
            if player.uploader:
                uploader_text = (
                    f"[{player.uploader}]({player.uploader_url})"
                    if player.uploader_url
                    else player.uploader
                )
                embed.add_field(name="Uploader", value=uploader_text, inline=True)
            if player.view_count is not None:
                embed.add_field(name="Views", value=f"{player.view_count:,}", inline=True)
            if player.upload_date and len(player.upload_date) == 8:
                formatted_date = (
                    f"{player.upload_date[:4]}-{player.upload_date[4:6]}-{player.upload_date[6:]}"
                )
                embed.add_field(name="Uploaded", value=formatted_date, inline=True)

        embed.set_footer(text=f"Source: {player.extractor}")
        return embed

    async def _ensure_voice(self, interaction: discord.Interaction) -> discord.VoiceClient | None:
        guild = interaction.guild
        if guild is None or not isinstance(interaction.user, discord.Member):
            return None

        user_voice = interaction.user.voice
        if not user_voice or not user_voice.channel:
            msg = "You need to be in a voice channel."
            if interaction.response.is_done():
                await interaction.followup.send(msg, ephemeral=True)
            else:
                await interaction.response.send_message(msg, ephemeral=True)
            return None

        target_channel = user_voice.channel
        vc = self._get_voice_client(guild.id)

        if vc and vc.is_connected():
            if vc.channel == target_channel:
                return vc
            # Allow moving only if the bot is idle or alone in its current channel
            has_other_humans = any(not m.bot for m in vc.channel.members)
            if has_other_humans and (vc.is_playing() or vc.is_paused()):
                msg = f"I'm already playing music in {vc.channel.mention}."
                if interaction.response.is_done():
                    await interaction.followup.send(msg, ephemeral=True)
                else:
                    await interaction.response.send_message(msg, ephemeral=True)
                return None
            await vc.move_to(target_channel)
            return vc

        try:
            vc = await target_channel.connect()
            self.music_queues.setdefault(guild.id, deque())
            self.current_effects.setdefault(guild.id, AUDIO_EFFECTS["normal"][1])
            self.last_activity[guild.id] = time.time()
            logging.info("Joined voice channel '%s' in guild %s", target_channel.name, guild.id)
            return vc
        except Exception as exc:
            logging.exception("Failed joining VC '%s' in guild %s", target_channel.name, guild.id)
            error_msg = f"❌ Failed to join {target_channel.name}: {exc}"
            if interaction.response.is_done():
                await interaction.followup.send(error_msg, ephemeral=True)
            else:
                await interaction.response.send_message(error_msg, ephemeral=True)
            return None

    async def _apply_effect(self, interaction: discord.Interaction, effect_key: str) -> None:
        if interaction.guild_id is None:
            return
        effect_name, ffmpeg_opts = AUDIO_EFFECTS[effect_key]
        self.current_effects[interaction.guild_id] = ffmpeg_opts
        logging.info("Effect set to %s in guild %s by user %s", effect_name, interaction.guild_id, interaction.user.id)
        await interaction.response.send_message(
            f"🎧 Audio effect set to **{effect_name}** (applies to the next track).",
            ephemeral=True,
        )

    async def _play_next(
        self,
        guild_id: int,
        channel: discord.abc.Messageable,
        interaction: discord.Interaction | None = None,
    ) -> None:
        """Advance to the next queued track for a guild without overlapping playback."""
        while True:
            async with self._get_lock(guild_id):
                vc = self._get_voice_client(guild_id)
                if not vc or not vc.is_connected():
                    logging.info("Voice client disconnected for guild %s; halting queue.", guild_id)
                    await self._cleanup_now_playing(guild_id, content="Disconnected from voice channel.")
                    return

                if vc.is_playing() or vc.is_paused() or guild_id in self._loading_guilds:
                    return

                queue = self.music_queues.get(guild_id)
                if not queue:
                    self.last_activity[guild_id] = time.time()
                    edited = await self._cleanup_now_playing(guild_id, content="⏹️ Queue finished.")
                    if not edited:
                        try:
                            await channel.send("⏹️ Queue finished!")
                        except discord.HTTPException:
                            pass
                    return

                queue_entry = queue.popleft()
                self._loading_guilds.add(guild_id)

            query: str = queue_entry.get("query", "Unknown")
            requester: discord.abc.User | None = queue_entry.get("requester")
            ffmpeg_opts = self.current_effects.get(guild_id, AUDIO_EFFECTS["normal"][1])
            thinking_msg: discord.Message | None = None
            player: YTDLSource | None = None

            try:
                await self._cleanup_now_playing(guild_id, content="*Playback ended/skipped.*")

                if interaction is None:
                    try:
                        thinking_msg = await channel.send(
                            f"🔄 Loading `{query}`...",
                            allowed_mentions=discord.AllowedMentions.none(),
                        )
                    except discord.HTTPException:
                        thinking_msg = None

                player = await YTDLSource.from_query(
                    query,
                    stream=True,
                    ffmpeg_options=ffmpeg_opts,
                )

                if thinking_msg is not None:
                    try:
                        await thinking_msg.delete()
                    except discord.HTTPException:
                        pass

                if player is None:
                    err_msg = f"❌ Failed to load `{query}`. Skipping."
                    try:
                        if interaction is not None and interaction.response.is_done():
                            await interaction.followup.send(
                                err_msg,
                                ephemeral=True,
                                allowed_mentions=discord.AllowedMentions.none(),
                            )
                        else:
                            await channel.send(
                                err_msg,
                                allowed_mentions=discord.AllowedMentions.none(),
                            )
                    except discord.HTTPException:
                        pass
                    interaction = None
                    continue

                vc = self._get_voice_client(guild_id)
                if not vc or not vc.is_connected():
                    player.cleanup()
                    return

                queue_len = len(self.music_queues.get(guild_id, ()))
                embed = self._build_now_playing_embed(player, requester, queue_len)
                view = MusicControlsView(music_cog=self, guild_id=guild_id)
                view.sync_button_states(force_playing=True)

                if interaction is not None and interaction.response.is_done():
                    try:
                        now_playing_msg = await interaction.followup.send(
                            embed=embed,
                            view=view,
                            wait=True,
                        )
                    except discord.HTTPException:
                        now_playing_msg = await channel.send(embed=embed, view=view)
                else:
                    now_playing_msg = await channel.send(embed=embed, view=view)

                self.now_playing_messages[guild_id] = now_playing_msg
                self.now_playing_views[guild_id] = view
                self.last_activity[guild_id] = 0

                playback_gen = self._bump_playback_gen(guild_id)
                loop = asyncio.get_running_loop()

                def _after(err: Exception | None, gen: int = playback_gen) -> None:
                    future = asyncio.run_coroutine_threadsafe(
                        self._after_playback(guild_id, channel, err, gen),
                        loop,
                    )
                    future.add_done_callback(self._log_callback_exception)

                vc.play(player, after=_after)
                logging.info("Started playing '%s' in guild %s", player.title, guild_id)
                return

            except Exception as exc:
                logging.exception("Error starting playback for '%s' in guild %s", query, guild_id)
                if player is not None:
                    player.cleanup()
                await self._cleanup_now_playing(guild_id, content="❌ Playback error.")
                try:
                    await channel.send(
                        f"❌ Playback error for `{query}`: {exc}",
                        allowed_mentions=discord.AllowedMentions.none(),
                    )
                except discord.HTTPException:
                    pass
                interaction = None
                await asyncio.sleep(1)
            finally:
                self._loading_guilds.discard(guild_id)

    @staticmethod
    def _log_callback_exception(future: asyncio.Future[Any]) -> None:
        try:
            exc = future.exception()
            if exc is not None:
                logging.error(
                    "Unhandled exception in playback after-callback",
                    exc_info=(type(exc), exc, exc.__traceback__),
                )
        except asyncio.CancelledError:
            pass

    async def _after_playback(
        self,
        guild_id: int,
        channel: discord.abc.Messageable,
        error: Exception | None,
        playback_gen: int,
    ) -> None:
        if self._playback_gen.get(guild_id) != playback_gen:
            return

        if error is not None:
            logging.error("Player error in guild %s: %s", guild_id, error)
            try:
                await channel.send(f"❌ Player error: {error}. Skipping.")
            except discord.HTTPException:
                pass

        await self._play_next(guild_id, channel)

    @commands.Cog.listener()
    async def on_voice_state_update(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ) -> None:
        if self.bot.user is None:
            return

        guild_id = member.guild.id

        # Bot itself was disconnected from voice
        if member.id == self.bot.user.id and before.channel is not None and after.channel is None:
            logging.info("Bot disconnected from voice in guild %s; cleaning up.", guild_id)
            self._bump_playback_gen(guild_id)
            if guild_id in self.music_queues:
                self.music_queues[guild_id].clear()
            self.last_activity.pop(guild_id, None)
            self._loading_guilds.discard(guild_id)
            await self._cleanup_now_playing(guild_id, content="Disconnected from voice channel.")
            return

        # A user left the channel the bot is currently in
        if before.channel is not None and before.channel != after.channel:
            vc = self._get_voice_client(guild_id)
            if vc and vc.is_connected() and vc.channel == before.channel:
                if all(m.bot for m in vc.channel.members):
                    self.last_activity[guild_id] = time.time()

    @tasks.loop(seconds=30)
    async def check_inactivity(self) -> None:
        current_time = time.time()
        for raw_vc in list(self.bot.voice_clients):
            if not isinstance(raw_vc, discord.VoiceClient) or not raw_vc.is_connected():
                continue

            guild_id = raw_vc.guild.id
            queue = self.music_queues.get(guild_id)
            is_alone = all(m.bot for m in raw_vc.channel.members)
            is_idle = (
                not raw_vc.is_playing()
                and not raw_vc.is_paused()
                and not queue
                and guild_id not in self._loading_guilds
            )

            if is_idle or is_alone:
                last_active = self.last_activity.get(guild_id, 0)
                if last_active == 0:
                    self.last_activity[guild_id] = current_time
                    continue
                if current_time - last_active >= INACTIVITY_TIMEOUT:
                    logging.info(
                        "Inactivity timeout in guild %s (idle=%s, alone=%s). Disconnecting.",
                        guild_id,
                        is_idle,
                        is_alone,
                    )
                    try:
                        if guild_id in self.music_queues:
                            self.music_queues[guild_id].clear()
                        if raw_vc.is_playing() or raw_vc.is_paused():
                            self._bump_playback_gen(guild_id)
                            raw_vc.stop()
                        await self._cleanup_now_playing(
                            guild_id,
                            content="👋 Left voice channel due to inactivity.",
                        )
                        await raw_vc.disconnect()
                    except Exception:
                        logging.exception("Error disconnecting due to inactivity in guild %s", guild_id)
                    finally:
                        self.last_activity.pop(guild_id, None)
            else:
                self.last_activity[guild_id] = 0

    @check_inactivity.before_loop
    async def before_check_inactivity(self) -> None:
        await self.bot.wait_until_ready()

    @app_commands.command(name="join", description="Tells the bot to join your voice channel.")
    @app_commands.guild_only()
    async def join_slash(self, interaction: discord.Interaction) -> None:
        if interaction.guild_id is None or not isinstance(interaction.user, discord.Member):
            return

        user_voice = interaction.user.voice
        if not user_voice or not user_voice.channel:
            await interaction.response.send_message("You aren't in a voice channel.", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)
        channel = user_voice.channel
        vc = self._get_voice_client(interaction.guild_id)

        if vc and vc.is_connected():
            if vc.channel != channel:
                has_other_humans = any(not m.bot for m in vc.channel.members)
                if (
                    has_other_humans
                    and (vc.is_playing() or vc.is_paused())
                    and not interaction.user.guild_permissions.move_members
                ):
                    await interaction.followup.send(
                        f"I'm currently playing music in {vc.channel.mention}.",
                        ephemeral=True,
                    )
                    return
                await vc.move_to(channel)
                msg = f"Moved to {channel.mention}."
            else:
                msg = f"Already in {channel.mention}."
            if not vc.is_playing() and not vc.is_paused() and not self.music_queues.get(interaction.guild_id):
                self.last_activity[interaction.guild_id] = time.time()
            await interaction.followup.send(msg, ephemeral=True)
            return

        new_vc = await self._ensure_voice(interaction)
        if new_vc:
            await interaction.followup.send(f"Joined {channel.mention}.", ephemeral=True)

    @app_commands.command(name="play", description="Searches YouTube or plays a URL and adds it to the queue.")
    @app_commands.describe(query="The YouTube search term or a URL (YouTube/SoundCloud).")
    @app_commands.guild_only()
    async def play_slash(self, interaction: discord.Interaction, query: str) -> None:
        if interaction.guild_id is None or interaction.channel is None:
            return

        await interaction.response.defer()
        vc = await self._ensure_voice(interaction)
        if not vc:
            return

        guild_id = interaction.guild_id
        queue = self.music_queues.setdefault(guild_id, deque())
        should_start = not (
            vc.is_playing() or vc.is_paused() or guild_id in self._loading_guilds
        )

        queue.append({"query": query, "requester": interaction.user})
        await interaction.followup.send(
            f"✅ Added to queue: **{query}**",
            allowed_mentions=discord.AllowedMentions.none(),
        )

        if should_start:
            await self._play_next(guild_id, interaction.channel, interaction=interaction)

    @app_commands.command(name="queue", description="Shows the current music queue.")
    @app_commands.guild_only()
    async def queue_slash(self, interaction: discord.Interaction) -> None:
        if interaction.guild_id is None:
            return

        embed = self._build_queue_embed(interaction.guild_id)
        if embed is None:
            await interaction.response.send_message(
                "The queue is empty and nothing is playing.",
                ephemeral=True,
            )
            return
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="leave", description="Disconnects the bot from the voice channel.")
    @app_commands.guild_only()
    async def leave_slash(self, interaction: discord.Interaction) -> None:
        if interaction.guild_id is None or not isinstance(interaction.user, discord.Member):
            return

        guild_id = interaction.guild_id
        vc = self._get_voice_client(guild_id)
        if not vc or not vc.is_connected():
            await interaction.response.send_message("I'm not in a voice channel.", ephemeral=True)
            return

        in_same_channel = bool(
            interaction.user.voice and interaction.user.voice.channel == vc.channel
        )
        can_force_leave = interaction.user.guild_permissions.move_members
        if not in_same_channel and not can_force_leave:
            await interaction.response.send_message(
                f"You must be in {vc.channel.mention} to disconnect me.",
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True)
        if guild_id in self.music_queues:
            self.music_queues[guild_id].clear()
        if vc.is_playing() or vc.is_paused():
            self._bump_playback_gen(guild_id)
            vc.stop()

        await self._cleanup_now_playing(guild_id, content="👋 Disconnected.")
        await vc.disconnect()
        self.last_activity.pop(guild_id, None)
        await interaction.followup.send("👋 Disconnected from voice channel.", ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    downloads_dir = BASE_DIR / "downloads"
    try:
        downloads_dir.mkdir(exist_ok=True)
    except OSError as exc:
        logging.error("Could not create downloads directory: %s", exc)

    await bot.add_cog(MusicCog(bot))
    logging.info("MusicCog loaded.")
