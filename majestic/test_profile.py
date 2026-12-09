"""Explicit isolation for a dedicated Discord test bot and guild."""
import argparse
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path


def discord_id(value):
    if not value.isascii() or not value.isdecimal() or not 0 < int(value) < 2**63:
        raise argparse.ArgumentTypeError("Ожидается числовой Discord ID.")
    return int(value)


@dataclass(frozen=True)
class TestProfile:
    guild_id: int
    bot_id: int

    @property
    def name(self):
        return f"CramerHelper-TEST-{self.guild_id}-{self.bot_id}"

    def check_database(self, path):
        if database_guilds(path) - {self.guild_id}:
            raise ValueError("База содержит данные другого сервера и не подходит для TEST.")

    async def connect(self, bot, token, *, reconnect):
        # REST verification happens before opening the Gateway or synchronizing commands.
        await bot.login(token)
        if bot.user.id != self.bot_id:
            raise ValueError("Токен принадлежит другому боту. Проверьте ID тестового бота.")
        guilds = {guild.id async for guild in bot.fetch_guilds(limit=None)}
        if guilds != {self.guild_id}:
            raise ValueError("Тестовый бот должен состоять только на указанном тестовом сервере.")
        await bot.connect(reconnect=reconnect)


def database_guilds(path):
    path = Path(path)
    if not path.is_file():
        return set()
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as database:
        tables = database.execute("""
            SELECT name FROM sqlite_schema WHERE type='table'
            AND EXISTS(SELECT 1 FROM pragma_table_info(sqlite_schema.name) WHERE name='guild')
        """).fetchall()
        guilds = set()
        for (name,) in tables:
            quoted = '"' + name.replace('"', '""') + '"'
            guilds.update(row[0] for row in database.execute(f"SELECT DISTINCT guild FROM {quoted} WHERE guild>0"))
        return guilds


def read_test_profile(args):
    parser = argparse.ArgumentParser()
    parser.add_argument("--smoke-test", action="store_true")
    parser.add_argument("--test-guild", type=discord_id)
    parser.add_argument("--test-bot", type=discord_id)
    parsed = parser.parse_args(args)
    if parsed.test_guild or parsed.test_bot:
        if not parsed.test_guild or not parsed.test_bot or parsed.smoke_test:
            parser.error("Для TEST укажите --test-guild и --test-bot вместе, без --smoke-test.")
        return TestProfile(parsed.test_guild, parsed.test_bot)
    return None
