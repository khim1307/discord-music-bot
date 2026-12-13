from __future__ import annotations

import logging
import os

import discord
from discord import app_commands
from discord.ext import commands
from google import genai
from google.genai import errors as genai_errors
from google.genai import types

DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"
DISCORD_MAX_MESSAGE_LENGTH = 2000
MAX_PROMPT_PREVIEW = 250


def _get_api_key() -> str | None:
    key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    return key.strip() if key and key.strip() else None


class AICog(commands.Cog):
    def __init__(self, bot: commands.Bot, *, api_key: str, model_name: str) -> None:
        self.bot = bot
        self.model_name = model_name
        self.client = genai.Client(api_key=api_key)
        self.generation_config = types.GenerateContentConfig(
            max_output_tokens=1500,
            safety_settings=[
                types.SafetySetting(
                    category=types.HarmCategory.HARM_CATEGORY_HARASSMENT,
                    threshold=types.HarmBlockThreshold.BLOCK_MEDIUM_AND_ABOVE,
                ),
                types.SafetySetting(
                    category=types.HarmCategory.HARM_CATEGORY_HATE_SPEECH,
                    threshold=types.HarmBlockThreshold.BLOCK_MEDIUM_AND_ABOVE,
                ),
                types.SafetySetting(
                    category=types.HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT,
                    threshold=types.HarmBlockThreshold.BLOCK_MEDIUM_AND_ABOVE,
                ),
                types.SafetySetting(
                    category=types.HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT,
                    threshold=types.HarmBlockThreshold.BLOCK_MEDIUM_AND_ABOVE,
                ),
            ],
        )
        logging.info("AICog initialized with model '%s'.", self.model_name)

    async def cog_unload(self) -> None:
        aio_client = getattr(self.client, "aio", None)
        aclose_fn = getattr(aio_client, "aclose", None)
        if callable(aclose_fn):
            try:
                await aclose_fn()
            except Exception as exc:
                logging.debug("Error closing async Gemini client: %s", exc)
        close_fn = getattr(self.client, "close", None)
        if callable(close_fn):
            try:
                close_fn()
            except Exception as exc:
                logging.debug("Error closing Gemini client: %s", exc)

    @staticmethod
    def _extract_response_text(response: types.GenerateContentResponse, prompt: str) -> str:
        prompt_feedback = getattr(response, "prompt_feedback", None)
        block_reason = getattr(prompt_feedback, "block_reason", None)
        if block_reason:
            reason_name = getattr(block_reason, "name", str(block_reason))
            logging.warning("AI prompt blocked (%s). Prompt: %r", reason_name, prompt)
            return f"⚠️ Response blocked: {reason_name}"

        text: str | None = None
        try:
            text = response.text
        except Exception:
            text = None

        if text and text.strip():
            return text.strip()

        candidates = getattr(response, "candidates", None) or []
        if candidates:
            finish_reason = getattr(candidates[0], "finish_reason", None)
            if finish_reason:
                reason_name = getattr(finish_reason, "name", str(finish_reason))
                if reason_name not in {"STOP", "FINISH_REASON_UNSPECIFIED"}:
                    logging.warning("AI response finished with %s.", reason_name)
                    return f"⚠️ Response unavailable ({reason_name})."

        logging.warning("AI returned an empty response.")
        return "😕 The AI returned an empty response."

    @staticmethod
    def _format_reply(user_mention: str, prompt: str, ai_text: str) -> str:
        clean_prompt = " ".join(prompt.splitlines()).strip()
        if len(clean_prompt) > MAX_PROMPT_PREVIEW:
            clean_prompt = clean_prompt[: MAX_PROMPT_PREVIEW - 3] + "..."

        header = f"{user_mention} asked:\n> {clean_prompt}\n\n**AI:**\n"
        max_body = DISCORD_MAX_MESSAGE_LENGTH - len(header)
        if len(ai_text) > max_body:
            suffix = "\n... *(truncated)*"
            ai_text = ai_text[: max(0, max_body - len(suffix))].rstrip() + suffix
        return header + ai_text

    @app_commands.command(name="ask", description="Ask Gemini AI a question.")
    @app_commands.describe(prompt="The question or prompt for the AI.")
    @app_commands.checks.cooldown(1, 3.0)
    async def ask_command(self, interaction: discord.Interaction, prompt: str) -> None:
        await interaction.response.defer(thinking=True)
        try:
            response = await self.client.aio.models.generate_content(
                model=self.model_name,
                contents=prompt,
                config=self.generation_config,
            )
            ai_text = self._extract_response_text(response, prompt)
            message = self._format_reply(interaction.user.mention, prompt, ai_text)
            await interaction.followup.send(
                message,
                allowed_mentions=discord.AllowedMentions(
                    users=[interaction.user],
                    everyone=False,
                    roles=False,
                ),
            )
        except genai_errors.APIError as exc:
            logging.error("Gemini API error (%s): %s", exc.code, exc.message)
            await interaction.followup.send(
                "❌ The AI service returned an error. Please try again later.",
                ephemeral=True,
            )
        except Exception:
            logging.exception("Unexpected error during AI generation")
            await interaction.followup.send(
                "❌ An unexpected error occurred while generating a response.",
                ephemeral=True,
            )


async def setup(bot: commands.Bot) -> None:
    api_key = _get_api_key()
    if not api_key:
        logging.warning("Skipping AICog load: GEMINI_API_KEY / GOOGLE_API_KEY is not set.")
        return

    model_name = os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL).strip() or DEFAULT_GEMINI_MODEL
    await bot.add_cog(AICog(bot, api_key=api_key, model_name=model_name))
    logging.info("AICog loaded.")
