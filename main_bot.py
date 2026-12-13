from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")
load_dotenv()


def configure_logging() -> None:
    """Configure console and rotating file logging."""
    level_name = os.getenv("LOG_LEVEL", "INFO").upper()
    log_level = getattr(logging, level_name, logging.INFO)

    formatter = logging.Formatter(
        "%(asctime)s:%(levelname)s:%(name)s: %(message)s"
    )

    file_handler = RotatingFileHandler(
        filename=BASE_DIR / "discord_bot.log",
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)

    root_logger = logging.getLogger()
    root_logger.setLevel(log_level)
    root_logger.handlers.clear()
    root_logger.addHandler(file_handler)
    root_logger.addHandler(stream_handler)


def _create_intents() -> discord.Intents:
    intents = discord.Intents.default()
    intents.message_content = True
    intents.voice_states = True
    intents.members = True
    return intents


async def _send_ephemeral(interaction: discord.Interaction, message: str) -> None:
    """Safely send an ephemeral response whether or not the interaction was deferred."""
    try:
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)
    except discord.HTTPException:
        logging.debug("Failed to send error message for interaction %s", interaction.id)


class MusicBot(commands.Bot):
    def __init__(self) -> None:
        super().__init__(command_prefix="!", intents=_create_intents())

    async def setup_hook(self) -> None:
        """Load cogs, register error handlers, and sync slash commands."""
        logging.info("Running setup hook...")
        self.tree.on_error = self.on_app_command_error

        try:
            import davey  # noqa: F401
        except ImportError:
            logging.warning(
                "The 'davey' package is not installed. Discord requires DAVE E2EE for voice "
                "connections (discord.py >= 2.7.0). Install with: pip install 'discord.py[voice]>=2.7.0'"
            )

        cogs_to_load = [
            "cogs.music_cog",
            "cogs.role_assign_cog",
            "cogs.admin_cog",
        ]

        if os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"):
            cogs_to_load.append("cogs.ai_cog")
        else:
            logging.warning(
                "Neither GEMINI_API_KEY nor GOOGLE_API_KEY is set. Skipping cogs.ai_cog."
            )

        for extension in cogs_to_load:
            try:
                await self.load_extension(extension)
                logging.info("Loaded extension: %s", extension)
            except Exception:
                logging.exception("Failed to load extension: %s", extension)

        await self._sync_commands()

    async def _sync_commands(self) -> None:
        """Sync slash commands to a test guild (if SYNC_GUILD_ID is set) or globally."""
        sync_guild_raw = os.getenv("SYNC_GUILD_ID", "").strip()
        try:
            if sync_guild_raw:
                guild_id = int(sync_guild_raw)
                guild_obj = discord.Object(id=guild_id)
                self.tree.copy_global_to(guild=guild_obj)
                synced = await self.tree.sync(guild=guild_obj)
                logging.info("Synced %d command(s) to guild %d.", len(synced), guild_id)
            else:
                synced = await self.tree.sync()
                logging.info("Synced %d command(s) globally.", len(synced))
        except ValueError:
            logging.error("Invalid SYNC_GUILD_ID '%s'; must be an integer.", sync_guild_raw)
        except Exception:
            logging.exception("Failed to sync application commands.")

    async def on_app_command_error(
        self,
        interaction: discord.Interaction,
        error: app_commands.AppCommandError,
    ) -> None:
        """Global slash command error handler."""
        if isinstance(error, app_commands.MissingPermissions):
            perms = ", ".join(p.replace("_", " ").title() for p in error.missing_permissions)
            await _send_ephemeral(
                interaction,
                f"❌ You need the following permission(s) to use this command: **{perms}**.",
            )
            return

        if isinstance(error, app_commands.BotMissingPermissions):
            perms = ", ".join(p.replace("_", " ").title() for p in error.missing_permissions)
            await _send_ephemeral(
                interaction,
                f"❌ I am missing the required permission(s): **{perms}**.",
            )
            return

        if isinstance(error, app_commands.CommandOnCooldown):
            await _send_ephemeral(
                interaction,
                f"⏳ This command is on cooldown. Try again in **{error.retry_after:.1f}s**.",
            )
            return

        if isinstance(error, app_commands.NoPrivateMessage):
            await _send_ephemeral(interaction, "❌ This command can only be used in a server.")
            return

        if isinstance(error, app_commands.CheckFailure):
            await _send_ephemeral(
                interaction,
                "❌ You do not meet the requirements to use this command.",
            )
            return

        original = error.original if isinstance(error, app_commands.CommandInvokeError) else error
        command_name = interaction.command.name if interaction.command else "unknown"
        logging.error(
            "Unhandled error in /%s (guild=%s, user=%s)",
            command_name,
            interaction.guild_id,
            interaction.user.id,
            exc_info=(type(original), original, original.__traceback__),
        )
        await _send_ephemeral(
            interaction,
            "❌ An unexpected error occurred while running that command.",
        )

    async def on_ready(self) -> None:
        if self.user is not None:
            logging.info(
                "Logged in as %s (%s) | discord.py %s | %d guild(s)",
                self.user.name,
                self.user.id,
                discord.__version__,
                len(self.guilds),
            )


def main() -> None:
    configure_logging()
    token = os.getenv("DISCORD_TOKEN", "").strip()
    if not token:
        logging.critical("DISCORD_TOKEN environment variable is not set.")
        raise SystemExit(1)

    bot = MusicBot()
    try:
        bot.run(token, log_handler=None)
    except discord.LoginFailure:
        logging.critical("Invalid DISCORD_TOKEN. Check your .env file.")
        raise SystemExit(1)
    except KeyboardInterrupt:
        logging.info("Bot shutdown requested.")


if __name__ == "__main__":
    main()
