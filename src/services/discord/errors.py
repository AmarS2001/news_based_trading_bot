class DiscordNotConfiguredError(RuntimeError):
    """Raised when Discord operations require a bot token that is not set."""

    def __init__(self) -> None:
        super().__init__(
            "DISCORD_BOT_TOKEN is not set. Add it to .env when ready to run the bot."
        )
