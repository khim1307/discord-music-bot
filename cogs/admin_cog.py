from __future__ import annotations

import logging

import discord
from discord import app_commands
from discord.ext import commands


class AdminCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    def _validate_moderation_target(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        action: str,
    ) -> str | None:
        guild = interaction.guild
        if guild is None or not isinstance(interaction.user, discord.Member):
            return "This command can only be used in a server."
        if member == interaction.user:
            return f"You cannot {action} yourself."
        if self.bot.user is not None and member.id == self.bot.user.id:
            return f"I cannot {action} myself."
        if member == guild.owner:
            return f"You cannot {action} the server owner."
        if interaction.user != guild.owner and interaction.user.top_role <= member.top_role:
            return f"You cannot {action} a member with an equal or higher role than yours."
        if guild.me.top_role <= member.top_role:
            return f"My highest role isn't high enough to {action} {member.mention}."
        return None

    @app_commands.command(name="kick", description="Kicks a member from the server.")
    @app_commands.describe(member="The member to kick.", reason="The reason for kicking.")
    @app_commands.guild_only()
    @app_commands.default_permissions(kick_members=True)
    @app_commands.checks.has_permissions(kick_members=True)
    async def kick_slash(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        reason: str = "No reason provided",
    ) -> None:
        error_msg = self._validate_moderation_target(interaction, member, "kick")
        if error_msg:
            await interaction.response.send_message(error_msg, ephemeral=True)
            return

        try:
            await member.kick(reason=f"Kicked by {interaction.user}: {reason}")
            await interaction.response.send_message(
                f"👢 Kicked {member.mention} for: {reason}",
                allowed_mentions=discord.AllowedMentions(
                    users=[member],
                    everyone=False,
                    roles=False,
                ),
            )
            logging.info(
                "User %s kicked %s in guild %s (reason: %s)",
                interaction.user.id,
                member.id,
                interaction.guild_id,
                reason,
            )
        except discord.Forbidden:
            await interaction.response.send_message(
                "❌ I lack permission to kick that member.",
                ephemeral=True,
            )
        except discord.HTTPException as exc:
            logging.error("Kick failed for %s: %s", member.id, exc)
            await interaction.response.send_message(f"❌ Kick failed: {exc}", ephemeral=True)

    @app_commands.command(name="ban", description="Bans a member from the server.")
    @app_commands.describe(member="The member to ban.", reason="The reason for banning.")
    @app_commands.guild_only()
    @app_commands.default_permissions(ban_members=True)
    @app_commands.checks.has_permissions(ban_members=True)
    async def ban_slash(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        reason: str = "No reason provided",
    ) -> None:
        error_msg = self._validate_moderation_target(interaction, member, "ban")
        if error_msg:
            await interaction.response.send_message(error_msg, ephemeral=True)
            return

        try:
            await member.ban(
                reason=f"Banned by {interaction.user}: {reason}",
                delete_message_seconds=0,
            )
            await interaction.response.send_message(
                f"🔨 Banned {member.mention} for: {reason}",
                allowed_mentions=discord.AllowedMentions(
                    users=[member],
                    everyone=False,
                    roles=False,
                ),
            )
            logging.info(
                "User %s banned %s in guild %s (reason: %s)",
                interaction.user.id,
                member.id,
                interaction.guild_id,
                reason,
            )
        except discord.Forbidden:
            await interaction.response.send_message(
                "❌ I lack permission to ban that member.",
                ephemeral=True,
            )
        except discord.HTTPException as exc:
            logging.error("Ban failed for %s: %s", member.id, exc)
            await interaction.response.send_message(f"❌ Ban failed: {exc}", ephemeral=True)

    @app_commands.command(name="clear", description="Clears a specified number of messages.")
    @app_commands.describe(amount="Number of messages to delete (1-100).")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_messages=True)
    @app_commands.checks.has_permissions(manage_messages=True)
    async def clear_slash(
        self,
        interaction: discord.Interaction,
        amount: app_commands.Range[int, 1, 100],
    ) -> None:
        channel = interaction.channel
        if not isinstance(channel, (discord.TextChannel, discord.Thread)) or interaction.guild is None:
            await interaction.response.send_message(
                "❌ Messages can only be cleared in text channels or threads.",
                ephemeral=True,
            )
            return

        if not channel.permissions_for(interaction.guild.me).manage_messages:
            await interaction.response.send_message(
                "❌ I lack the 'Manage Messages' permission in this channel.",
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True)
        try:
            deleted = await channel.purge(limit=amount)
            await interaction.followup.send(
                f"🗑️ Deleted {len(deleted)} message(s).",
                ephemeral=True,
            )
            logging.info(
                "User %s cleared %d message(s) in channel %s (guild %s)",
                interaction.user.id,
                len(deleted),
                channel.id,
                interaction.guild_id,
            )
        except discord.Forbidden:
            await interaction.followup.send(
                "❌ I lack 'Manage Messages' permission.",
                ephemeral=True,
            )
        except discord.HTTPException as exc:
            logging.error("Clear failed in channel %s: %s", channel.id, exc)
            await interaction.followup.send(
                f"❌ Could not delete messages: {exc}",
                ephemeral=True,
            )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(AdminCog(bot))
    logging.info("AdminCog loaded.")
