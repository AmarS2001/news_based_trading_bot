from __future__ import annotations

import shlex

import typer

from services.discord.cli import app, run_pending
from services.discord.context import DiscordCommandContext


class DiscordCommandRunner:
    """Parse Discord message text with Typer, then run the matching async handler."""

    async def dispatch(self, text: str, ctx: DiscordCommandContext) -> str | None:
        text = text.strip()
        if not text:
            text = "help"

        try:
            argv = shlex.split(text)
        except ValueError as exc:
            return f"Could not parse command: {exc}"

        try:
            app(argv, standalone_mode=False, prog_name="t-bot")
        except typer.Exit as exc:
            if exc.exit_code != 0:
                return "Invalid command. Try `@bot help`."
        except SystemExit as exc:
            if exc.code not in (0, None):
                return "Invalid command. Try `@bot help`."

        return await run_pending(ctx)