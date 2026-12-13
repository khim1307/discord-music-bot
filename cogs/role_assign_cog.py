from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import re
from typing import Any, Optional

import discord
from discord import app_commands, ui
from discord.ext import commands

BASE_DIR = Path(__file__).resolve().parent.parent
ROLE_CONFIG_FILE = BASE_DIR / "role_config.json"
MAX_BUTTONS_PER_MENU = 25

STYLE_MAP: dict[str, discord.ButtonStyle] = {
    "primary": discord.ButtonStyle.primary,
    "secondary": discord.ButtonStyle.secondary,
    "success": discord.ButtonStyle.success,
    "danger": discord.ButtonStyle.danger,
}

BUTTON_STYLE_CHOICES = [
    app_commands.Choice(name="Secondary (Default Gray)", value="secondary"),
    app_commands.Choice(name="Primary (Blurple)", value="primary"),
    app_commands.Choice(name="Success (Green)", value="success"),
    app_commands.Choice(name="Danger (Red)", value="danger"),
]


class RoleAssignButton(
    ui.DynamicItem[ui.Button],
    template=r"role_assign_(?P<role_id>[0-9]+)",
):
    """Persistent dynamic button compatible with existing role_assign_<id> menus."""

    def __init__(
        self,
        role_id: int,
        *,
        label: str | None = None,
        style: discord.ButtonStyle = discord.ButtonStyle.secondary,
        emoji: str | None = None,
    ) -> None:
        super().__init__(
            ui.Button(
                label=label or f"Role {role_id}",
                emoji=emoji,
                style=style,
                custom_id=f"role_assign_{role_id}",
            )
        )
        self.role_id = role_id

    @classmethod
    async def from_custom_id(
        cls,
        interaction: discord.Interaction,
        item: ui.Button,
        match: re.Match[str],
        /,
    ) -> RoleAssignButton:
        role_id = int(match["role_id"])
        return cls(role_id)

    async def callback(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        if guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message(
                "This button can only be used in a server.",
                ephemeral=True,
            )
            return

        cog = (
            interaction.client.get_cog("RoleAssignCog")
            if isinstance(interaction.client, commands.Bot)
            else None
        )
        if not isinstance(cog, RoleAssignCog):
            await interaction.response.send_message(
                "Role assignment system is currently unavailable.",
                ephemeral=True,
            )
            return

        guild_map = cog.role_mappings.get(guild.id, {})
        if self.role_id not in guild_map:
            await interaction.response.send_message(
                "This role is no longer configured for self-assignment.",
                ephemeral=True,
            )
            return

        role = guild.get_role(self.role_id)
        if role is None:
            await interaction.response.send_message(
                "That role no longer exists on this server.",
                ephemeral=True,
            )
            return

        if not guild.me.guild_permissions.manage_roles:
            await interaction.response.send_message(
                "❌ I lack the 'Manage Roles' permission.",
                ephemeral=True,
            )
            return

        if guild.me.top_role <= role:
            await interaction.response.send_message(
                f"❌ My role isn't high enough to manage **{role.name}**.",
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True)
        member = interaction.user
        try:
            if role in member.roles:
                await member.remove_roles(role, reason="Self-removed via role menu")
                action = "removed"
            else:
                await member.add_roles(role, reason="Self-assigned via role menu")
                action = "added"
            await interaction.followup.send(
                f"✅ Role **{role.name}** {action}.",
                ephemeral=True,
            )
            logging.info(
                "[RoleMenu] %s role %s for user %s in guild %s",
                action.capitalize(),
                role.id,
                member.id,
                guild.id,
            )
        except discord.Forbidden:
            await interaction.followup.send(
                f"❌ Forbidden: cannot modify role **{role.name}**.",
                ephemeral=True,
            )
        except discord.HTTPException as exc:
            logging.error("Role toggle HTTP error (role=%s, user=%s): %s", role.id, member.id, exc)
            await interaction.followup.send(
                f"❌ Error modifying role: {exc}",
                ephemeral=True,
            )


class RoleAssignView(ui.View):
    def __init__(self, role_mappings_for_guild: dict[int, dict[str, Any]]) -> None:
        super().__init__(timeout=None)
        for role_id, config in list(role_mappings_for_guild.items())[:MAX_BUTTONS_PER_MENU]:
            style = STYLE_MAP.get(
                str(config.get("style", "secondary")).lower(),
                discord.ButtonStyle.secondary,
            )
            self.add_item(
                RoleAssignButton(
                    role_id=int(role_id),
                    label=config.get("label") or f"Role {role_id}",
                    style=style,
                    emoji=config.get("emoji"),
                )
            )


class RoleAssignCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.role_mappings: dict[int, dict[int, dict[str, Any]]] = {}
        self._load_role_config()

    def cog_unload(self) -> None:
        self.bot.remove_dynamic_items(RoleAssignButton)

    def _load_role_config(self) -> None:
        try:
            with ROLE_CONFIG_FILE.open("r", encoding="utf-8") as handle:
                loaded_config = json.load(handle)
            self.role_mappings = {
                int(gid): {int(rid): data for rid, data in roles.items()}
                for gid, roles in loaded_config.items()
            }
            logging.info("Loaded role configuration from %s.", ROLE_CONFIG_FILE.name)
        except FileNotFoundError:
            logging.warning("%s not found. Starting with empty role mappings.", ROLE_CONFIG_FILE.name)
            self.role_mappings = {}
        except Exception:
            logging.exception("Failed to load %s.", ROLE_CONFIG_FILE.name)
            self.role_mappings = {}

    def _save_role_config(self) -> None:
        try:
            config_to_save = {
                str(gid): {str(rid): data for rid, data in roles.items()}
                for gid, roles in self.role_mappings.items()
            }
            tmp_path = ROLE_CONFIG_FILE.with_suffix(".json.tmp")
            with tmp_path.open("w", encoding="utf-8") as handle:
                json.dump(config_to_save, handle, indent=4, ensure_ascii=False)
                handle.write("\n")
            os.replace(tmp_path, ROLE_CONFIG_FILE)
            logging.info("Saved role configuration to %s.", ROLE_CONFIG_FILE.name)
        except Exception:
            logging.exception("Failed to save %s.", ROLE_CONFIG_FILE.name)

    @app_commands.command(name="setup_role", description="Adds or updates a self-assignable role button.")
    @app_commands.describe(
        role="The role to assign when clicked.",
        label="Button text (max 80 characters).",
        style="Button color.",
        emoji="Optional Unicode or custom emoji.",
    )
    @app_commands.choices(style=BUTTON_STYLE_CHOICES)
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_roles=True)
    @app_commands.checks.has_permissions(manage_roles=True)
    async def setup_role_slash(
        self,
        interaction: discord.Interaction,
        role: discord.Role,
        label: str,
        style: Optional[app_commands.Choice[str]] = None,
        emoji: Optional[str] = None,
    ) -> None:
        guild = interaction.guild
        if guild is None or not isinstance(interaction.user, discord.Member):
            return

        label = label.strip()
        if not label or len(label) > 80:
            await interaction.response.send_message("Label must be between 1 and 80 characters.", ephemeral=True)
            return
        emoji = emoji.strip() or None if emoji else None
        if emoji and len(emoji) > 50:
            await interaction.response.send_message("Emoji is too long.", ephemeral=True)
            return
        if role.is_default() or role.managed:
            await interaction.response.send_message(
                f"Role **{role.name}** cannot be self-assigned.",
                ephemeral=True,
            )
            return
        if not guild.me.guild_permissions.manage_roles:
            await interaction.response.send_message(
                "I need the 'Manage Roles' permission first.",
                ephemeral=True,
            )
            return
        if guild.me.top_role <= role:
            await interaction.response.send_message(
                f"My role isn't high enough to manage **{role.name}**.",
                ephemeral=True,
            )
            return
        if interaction.user != guild.owner and interaction.user.top_role <= role:
            await interaction.response.send_message(
                f"You cannot configure a role equal to or higher than your own (**{role.name}**).",
                ephemeral=True,
            )
            return

        guild_map = self.role_mappings.setdefault(guild.id, {})
        if role.id not in guild_map and len(guild_map) >= MAX_BUTTONS_PER_MENU:
            await interaction.response.send_message(
                f"Maximum of {MAX_BUTTONS_PER_MENU} role buttons per server reached.",
                ephemeral=True,
            )
            return

        # Validate button construction (e.g., invalid emoji syntax) before saving
        style_value = style.value if style else "secondary"
        try:
            RoleAssignButton(
                role_id=role.id,
                label=label,
                style=STYLE_MAP[style_value],
                emoji=emoji,
            )
        except Exception as exc:
            await interaction.response.send_message(
                f"❌ Invalid button configuration (check your emoji): {exc}",
                ephemeral=True,
            )
            return

        guild_map[role.id] = {
            "label": label,
            "style": style_value,
            "emoji": emoji,
        }
        self._save_role_config()

        await interaction.response.send_message(
            f"✅ Role button for **{role.name}** configured. Use `/role_menu` to post it.",
            ephemeral=True,
        )
        logging.info("Role %s configured by user %s in guild %s", role.id, interaction.user.id, guild.id)

    @app_commands.command(name="remove_role", description="Removes a role from the self-assignable button menu.")
    @app_commands.describe(role="The role button to remove.")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_roles=True)
    @app_commands.checks.has_permissions(manage_roles=True)
    async def remove_role_slash(self, interaction: discord.Interaction, role: discord.Role) -> None:
        guild_id = interaction.guild_id
        if guild_id is None:
            return

        if guild_id in self.role_mappings and role.id in self.role_mappings[guild_id]:
            del self.role_mappings[guild_id][role.id]
            if not self.role_mappings[guild_id]:
                del self.role_mappings[guild_id]
            self._save_role_config()
            await interaction.response.send_message(
                f"🗑️ Removed self-assignable config for **{role.name}**.",
                ephemeral=True,
            )
            logging.info("Role %s removed by user %s in guild %s", role.id, interaction.user.id, guild_id)
        else:
            await interaction.response.send_message(
                f"Role **{role.name}** isn't configured.",
                ephemeral=True,
            )

    @app_commands.command(name="role_menu", description="Posts the message with self-assignable role buttons.")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_roles=True)
    @app_commands.checks.has_permissions(manage_roles=True)
    async def role_menu_slash(self, interaction: discord.Interaction) -> None:
        guild_id = interaction.guild_id
        channel = interaction.channel
        if guild_id is None or not isinstance(channel, discord.abc.Messageable):
            return

        guild_map = self.role_mappings.get(guild_id, {})
        if not guild_map:
            await interaction.response.send_message(
                "No roles configured yet. Use `/setup_role` first.",
                ephemeral=True,
            )
            return

        try:
            view = RoleAssignView(role_mappings_for_guild=guild_map)
            await channel.send(
                content="**Self-Assignable Roles**\nClick a button below to add or remove a role:",
                view=view,
            )
            channel_label = getattr(channel, "mention", "this channel")
            await interaction.response.send_message(
                f"✅ Role menu posted in {channel_label}.",
                ephemeral=True,
            )
            logging.info("Role menu posted by user %s in guild %s", interaction.user.id, guild_id)
        except discord.HTTPException as exc:
            logging.error("Failed to post role menu in guild %s: %s", guild_id, exc)
            if not interaction.response.is_done():
                await interaction.response.send_message(
                    f"❌ Failed to post role menu: {exc}",
                    ephemeral=True,
                )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(RoleAssignCog(bot))
    bot.add_dynamic_items(RoleAssignButton)
    logging.info("RoleAssignCog loaded and RoleAssignButton registered.")
