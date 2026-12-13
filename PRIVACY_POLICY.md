# Privacy Policy for WFJ Bot

**Last Updated:** 2026-12-12

This Privacy Policy describes how **WFJ Bot** ("Bot", "we", "us") collects, uses, and handles information when you interact with the Bot on Discord. Your privacy is important to us. By using the Bot, you agree to the collection and use of information in accordance with this policy.

## 1. Information We Collect

We collect information necessary for the Bot to function correctly:

- **User-Provided Information:**
  - **User IDs, Guild (Server) IDs, Channel IDs, and Role IDs:** Collected automatically via Discord's API when you interact with the Bot (e.g., use slash commands or click buttons) to identify you, the server, the channel, and configured self-assignable roles.
  - **Command Content:** The text and parameters you provide in slash commands (e.g., search terms or URLs for `/play`, prompts for `/ask`, user mentions and reasons for `/kick` or `/ban`, message count for `/clear`, and role button labels/styles for `/setup_role`).
- **Automatically Collected Information:**
  - **Voice State Information:** When you use commands like `/join` or `/play`, the Bot accesses your current voice channel information via Discord's API to connect to the correct channel and manage inactivity disconnects.
  - **Interaction Data:** Information about your interactions with buttons (e.g., music playback controls and role assignment buttons).
  - **Server Logs:** The Bot runs on a server managed by the operator (`@khimmmm` on Discord). Standard server logs may be generated that include timestamps, interacting User IDs, Guild IDs, Channel IDs, command usage, and error details used for monitoring, troubleshooting, and security.
- **Information Shared with Third-Party Services:**
  - **Music Services (YouTube / SoundCloud):** When you request music playback via search or URL, the query or URL is sent via `yt-dlp` to retrieve audio stream metadata. These services operate under their own privacy policies.
  - **Google Gemini API:** When you use `/ask`, the prompt text you submit is sent to Google's Gemini API to generate a response under Google's privacy policy and terms.

## 2. How We Use Information

We use the collected information solely to:

- Operate and maintain the Bot (voice connections, music playback, queue and audio effects, self-assignable role menus, AI Q&A, and moderation commands).
- Process interactive component clicks (music controls and persistent role buttons).
- Troubleshoot issues, monitor stability, and prevent abuse.
- Enforce our Terms of Service.

## 3. How We Share Information

We do not sell your personal information. We only share information in the following limited circumstances:

- **With Discord's API:** As required to receive commands and send responses in accordance with Discord's Developer Policy.
- **With Third-Party Services:** Music queries/URLs are sent to YouTube/SoundCloud via `yt-dlp`, and `/ask` prompts are sent to the Google Gemini API. No Discord User IDs are intentionally attached to these requests.
- **For Legal Reasons:** If required by law or valid legal process, only to the extent legally required.

## 4. Data Storage and Security

- **In-Memory Data:** Music queues, audio effect selections, and active voice states are held in memory while the Bot is running and cleared when the Bot stops or restarts.
- **Role Configuration (`role_config.json`):** Server IDs, Role IDs, and button appearance settings configured via `/setup_role` are stored persistently on the host server so role menus continue working across restarts.
- **Server Logs:** Rotating application logs are stored on the host server managed by the operator (`@khimmmm` on Discord) and rotated/cleared during routine maintenance.

We take reasonable measures to protect data handled by the Bot, though no method of internet transmission or electronic storage is 100% secure.

## 5. Data Retention

- **In-memory data** is retained only for the duration of the current session or voice connection.
- **Role configuration data** is retained until removed via `/remove_role` or by operator request.
- **Server logs** are automatically rotated and retained only for troubleshooting and operational monitoring.

## 6. User Rights

You may manage or limit your data interaction by:

- Removing configured roles using `/remove_role` (for server administrators).
- Leaving servers where the Bot is present.
- Contacting the Bot operator `@khimmmm` on Discord with requests regarding stored configuration or log data.

## 7. Children's Privacy

The Bot is not intended for use by children under the age of 13 (or the minimum digital consent age in your jurisdiction). We do not knowingly collect personal information from children under these ages.

## 8. Changes to This Privacy Policy

We may update this Privacy Policy from time to time. The most current version will be maintained in this repository. Continued use of the Bot after changes constitutes acceptance of the updated policy.

## 9. Contact Information

If you have questions or concerns about this Privacy Policy or our data practices, please contact `@khimmmm` on Discord.
