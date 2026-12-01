from __future__ import annotations


import click

from .core import cli, get_api, show_result, print_table, resolve_team

@cli.group()
def telegram() -> None:
    """Talk to a team from Telegram."""

@telegram.command("status")
@click.argument("team")
@click.pass_context
def telegram_status(ctx: click.Context, team: str) -> None:
    """Whether a bot is connected, and which chats are paired."""
    api = get_api(ctx)
    data = api.call("GET", f"/api/teams/{resolve_team(api, team)}/telegram")

    def human(d):
        if not d["configured"]:
            click.echo("No bot connected. Use: telegram connect TEAM --token ...")
            return
        click.echo(f"Bot @{d['bot']} - {'on' if d['enabled'] else 'off'}"
                   + (f" - last error: {d['error']}" if d["error"] else ""))
        print_table([[c["id"], c["name"]] for c in d["chats"]], ["chat", "name"])
        if d["pairing"]:
            click.echo("A pairing code is waiting to be used.")
    show_result(ctx, data, human)

@telegram.command("connect")
@click.argument("team")
@click.option("--token", required=True, help="Bot token from @BotFather.")
@click.pass_context
def telegram_connect(ctx: click.Context, team: str, token: str) -> None:
    """Connect a bot to a team (replaces any bot already connected)."""
    api = get_api(ctx)
    d = api.call("PUT", f"/api/teams/{resolve_team(api, team)}/telegram", {"token": token})
    click.echo(f"Connected @{d['bot']}. Next: telegram pair {team}")

@telegram.command("pair")
@click.argument("team")
@click.pass_context
def telegram_pair(ctx: click.Context, team: str) -> None:
    """Make a one-time code; send '/start CODE' to the bot to link a chat."""
    api = get_api(ctx)
    d = api.call("POST", f"/api/teams/{resolve_team(api, team)}/telegram/pair")
    click.echo(f"Open @{d['bot']} in Telegram and send:  /start {d['code']}")
    click.echo(f"The code works once, for {d['expires_in'] // 60} minutes.")

@telegram.command("unlink")
@click.argument("team")
@click.argument("chat", type=int)
@click.pass_context
def telegram_unlink(ctx: click.Context, team: str, chat: int) -> None:
    """Remove one paired chat."""
    api = get_api(ctx)
    api.call("DELETE", f"/api/teams/{resolve_team(api, team)}/telegram/chats/{chat}")
    click.echo("Unlinked.")

@telegram.command("off")
@click.argument("team")
@click.pass_context
def telegram_off(ctx: click.Context, team: str) -> None:
    """Stop listening, keeping the bot and its paired chats."""
    api = get_api(ctx)
    api.call("POST", f"/api/teams/{resolve_team(api, team)}/telegram/disable")
    click.echo("Telegram is off for this team.")

@telegram.command("disconnect")
@click.argument("team")
@click.pass_context
def telegram_disconnect(ctx: click.Context, team: str) -> None:
    """Forget the bot token and every paired chat."""
    api = get_api(ctx)
    api.call("DELETE", f"/api/teams/{resolve_team(api, team)}/telegram")
    click.echo("Disconnected.")

@cli.group()
def messenger() -> None:
    """Talk to a team from Facebook Messenger (Meta Messenger Platform)."""

@messenger.command("status")
@click.argument("team")
@click.pass_context
def messenger_status(ctx: click.Context, team: str) -> None:
    """Whether a Page is connected, who is linked, and the webhook address."""
    api = get_api(ctx)
    data = api.call("GET", f"/api/teams/{resolve_team(api, team)}/messenger")

    def human(d):
        if not d["configured"]:
            click.echo("No Page connected. Use: messenger connect TEAM --token ... --app-secret ...")
            return
        click.echo(f"Page {d['page']} - {'on' if d['enabled'] else 'off'}"
                   + (f" - last error: {d['error']}" if d["error"] else ""))
        click.echo(f"Webhook URL:  {d['webhook_url']}")
        click.echo(f"Verify token: {d['verify_token']}")
        print_table([[p["id"], p["name"]] for p in d["people"]], ["id", "name"])
        if d["pairing"]:
            click.echo("A pairing code is waiting to be used.")
    show_result(ctx, data, human)

@messenger.command("connect")
@click.argument("team")
@click.option("--token", required=True, help="Page access token.")
@click.option("--app-secret", required=True, help="App secret (signs every delivery).")
@click.pass_context
def messenger_connect(ctx: click.Context, team: str, token: str, app_secret: str) -> None:
    """Connect a Facebook Page to a team (replaces any Page already connected)."""
    api = get_api(ctx)
    d = api.call("PUT", f"/api/teams/{resolve_team(api, team)}/messenger",
                 {"token": token, "app_secret": app_secret})
    click.echo(f"Connected {d['page']}.")
    click.echo(f"In the Meta console set the webhook to  {d['webhook_url']}")
    click.echo(f"with verify token  {d['verify_token']}  and subscribe to 'messages'. Then: messenger pair {team}")

@messenger.command("pair")
@click.argument("team")
@click.pass_context
def messenger_pair(ctx: click.Context, team: str) -> None:
    """Make a one-time code; message 'link CODE' to the Page to link a person."""
    api = get_api(ctx)
    d = api.call("POST", f"/api/teams/{resolve_team(api, team)}/messenger/pair")
    click.echo(f"From Messenger, message {d['page']}:  link {d['code']}")
    click.echo(f"The code works once, for {d['expires_in'] // 60} minutes.")

@messenger.command("unlink")
@click.argument("team")
@click.argument("person")
@click.pass_context
def messenger_unlink(ctx: click.Context, team: str, person: str) -> None:
    """Remove one linked person (by the id that 'status' shows)."""
    api = get_api(ctx)
    api.call("DELETE", f"/api/teams/{resolve_team(api, team)}/messenger/people/{person}")
    click.echo("Unlinked.")

@messenger.command("off")
@click.argument("team")
@click.pass_context
def messenger_off(ctx: click.Context, team: str) -> None:
    """Stop answering, keeping the connection and its linked people."""
    api = get_api(ctx)
    api.call("POST", f"/api/teams/{resolve_team(api, team)}/messenger/disable")
    click.echo("Messenger is off for this team.")

@messenger.command("disconnect")
@click.argument("team")
@click.pass_context
def messenger_disconnect(ctx: click.Context, team: str) -> None:
    """Forget the credentials and everyone linked."""
    api = get_api(ctx)
    api.call("DELETE", f"/api/teams/{resolve_team(api, team)}/messenger")
    click.echo("Disconnected.")

@cli.group("builder-bot")
def builder_bot() -> None:
    """Build and run teams by chatting with a Telegram bot (one per account)."""

@builder_bot.command("status")
@click.pass_context
def builder_bot_status(ctx: click.Context) -> None:
    """Whether a bot is connected, and which chats are linked."""
    api = get_api(ctx)
    data = api.call("GET", "/api/builder-bot")

    def human(d):
        if not d["configured"]:
            click.echo("No bot connected. Use: builder-bot connect --token ...")
            return
        click.echo(f"Bot @{d['bot']} - {'on' if d['enabled'] else 'off'}"
                   + (f" - last error: {d['error']}" if d["error"] else ""))
        print_table([[c["id"], c["name"]] for c in d["chats"]], ["chat", "name"])
        if d["pairing"]:
            click.echo("A pairing code is waiting to be used.")
    show_result(ctx, data, human)

@builder_bot.command("connect")
@click.option("--token", required=True, help="Bot token from @BotFather.")
@click.pass_context
def builder_bot_connect(ctx: click.Context, token: str) -> None:
    """Connect a bot (it must not be a team's bot)."""
    d = get_api(ctx).call("PUT", "/api/builder-bot", {"token": token})
    click.echo(f"Connected @{d['bot']}. Next: builder-bot pair")

@builder_bot.command("pair")
@click.pass_context
def builder_bot_pair(ctx: click.Context) -> None:
    """Make a one-time code; send '/start CODE' to the bot to link a chat."""
    d = get_api(ctx).call("POST", "/api/builder-bot/pair")
    click.echo(f"Open @{d['bot']} in Telegram and send:  /start {d['code']}")
    click.echo(f"The code works once, for {d['expires_in'] // 60} minutes.")

@builder_bot.command("unlink")
@click.argument("chat", type=int)
@click.pass_context
def builder_bot_unlink(ctx: click.Context, chat: int) -> None:
    """Remove one linked chat."""
    get_api(ctx).call("DELETE", f"/api/builder-bot/chats/{chat}")
    click.echo("Unlinked.")

@builder_bot.command("off")
@click.pass_context
def builder_bot_off(ctx: click.Context) -> None:
    """Stop listening, keeping the bot and its linked chats."""
    get_api(ctx).call("POST", "/api/builder-bot/disable")
    click.echo("The builder bot is off.")

@builder_bot.command("disconnect")
@click.pass_context
def builder_bot_disconnect(ctx: click.Context) -> None:
    """Forget the bot token and every linked chat."""
    get_api(ctx).call("DELETE", "/api/builder-bot")
    click.echo("Disconnected.")
