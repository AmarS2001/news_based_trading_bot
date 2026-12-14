from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

import typer

from services.discord.context import DiscordCommandContext

# Typer app — add new commands here (commander.js style).
app = typer.Typer(
    no_args_is_help=False,
    help="Discord bot commands. Mention the bot: @bot <command> [args]",
)

_pending: tuple[str, dict[str, Any]] | None = None

Handler = Callable[[DiscordCommandContext, dict[str, Any]], Awaitable[str]]
_HANDLERS: dict[str, Handler] = {}


def _queue(name: str, **kwargs: Any) -> None:
    global _pending
    _pending = (name, kwargs)


def register(name: str) -> Callable[[Handler], Handler]:
    """Register an async handler for a command name."""

    def decorator(fn: Handler) -> Handler:
        _HANDLERS[name] = fn
        return fn

    return decorator


# --- Typer command definitions (parsing + --help) -------------------------


@app.command("pick")
def pick(
    symbol: str = typer.Argument(..., help="Stock symbol to track, e.g. SBI"),
) -> None:
    """Pick a symbol and fetch market news for it."""
    _queue("pick", symbol=symbol.strip().upper())


@app.command("ping")
def ping() -> None:
    """Check bot connectivity."""
    _queue("ping")


@app.command("help")
def help_cmd() -> None:
    """Show available commands."""
    _queue("help")


# --- Async handlers (business logic) ----------------------------------------


@register("pick")
async def handle_pick(ctx: DiscordCommandContext, args: dict[str, Any]) -> str:
    symbol = args["symbol"]
    if ctx.news is None:
        return "News service is not available."
    watched = await ctx.news.pick_symbol(
        symbol,
        requested_by=str(ctx.message.author.id),
        channel_id=str(ctx.message.channel.id),
        guild_id=str(ctx.message.guild.id) if ctx.message.guild else None,
    )
    return (
        f"Picked **{watched.symbol}** — fetched market news "
        f"(stored new articles on first run)."
    )


@register("ping")
async def handle_ping(_ctx: DiscordCommandContext, _args: dict[str, Any]) -> str:
    return "pong"


@register("help")
async def handle_help(_ctx: DiscordCommandContext, _args: dict[str, Any]) -> str:
    return (
        "**Commands**\n"
        "• `@bot ping` — check connectivity\n"
        "• `@bot pick <SYMBOL>` — track market news (e.g. `@bot pick SBI`)\n"
        "• `@bot help` — show this message"
    )


def take_pending() -> tuple[str, dict[str, Any]] | None:
    global _pending
    item = _pending
    _pending = None
    return item


async def run_pending(ctx: DiscordCommandContext) -> str | None:
    item = take_pending()
    if item is None:
        return None
    name, args = item
    handler = _HANDLERS.get(name)
    if handler is None:
        return f"Unknown command: `{name}`"
    return await handler(ctx, args)
