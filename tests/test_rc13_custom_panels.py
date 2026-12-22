from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, patch

from majestic.custom_panels import panel_spec, panel_view, publish_custom_panel
from majestic.store import Store


SPEC = {"channel": 40, "title": "Рабочая панель", "description": "Проверьте заявки",
        "color": 0xC52D46, "roles": [62], "buttons": [{"adapter": "leave", "label": "Отпуска"}]}
PANEL = "1" * 32


class PanelStoreTests(TestCase):
    def test_validation_revision_and_per_guild_disable(self):
        with TemporaryDirectory() as folder:
            store = Store(Path(folder) / "panels.sqlite")
            for changes in ({"roles": [10]}, {"buttons": [{"adapter": "arbitrary", "label": "X"}]}):
                with self.assertRaises(ValueError):
                    panel_spec(SPEC | changes, 10)
            store.custom_panel_save(10, PANEL, None, panel_spec(SPEC, 10), 100)
            with self.assertRaises(ValueError):
                store.custom_panel_disable(11, PANEL, 1)
            store.custom_panel_save(10, PANEL, 1, panel_spec(SPEC | {"title": "Исправлено"}, 10), 100)
            self.assertEqual(Store(store.path).custom_panel(10, PANEL)["revision"], 2)
            with self.assertRaises(ValueError):
                store.custom_panel_disable(10, PANEL, 1)
            store.custom_panel_disable(10, PANEL, 2)
            self.assertIsNone(store.custom_panel(10, PANEL))


class PanelInteractionTests(IsolatedAsyncioTestCase):
    async def test_stale_card_and_role_revocation_block_adapter(self):
        member = NS(bot=False, pending=False, is_timed_out=lambda: False, roles=[])
        guild = NS(id=10, fetch_member=AsyncMock(return_value=member))
        interaction = NS(guild=guild, user=NS(id=22), message=NS(id=100), channel_id=40)
        row = {"revision": 2, "message": 100, "config": SPEC}
        bot = NS(require_guild=AsyncMock(), call=AsyncMock(return_value=row))
        current = panel_view(bot, PANEL, SPEC, 2)
        self.assertTrue(current.is_persistent())
        with patch("majestic.custom_panels.invoke_adapter", new_callable=AsyncMock) as adapter:
            with self.assertRaisesRegex(ValueError, "действующую"):
                await panel_view(bot, PANEL, SPEC, 1).children[0].callback(interaction)
            with self.assertRaisesRegex(ValueError, "доступа"):
                await current.children[0].callback(interaction)
            adapter.assert_not_awaited()
            member.roles = [NS(id=62)]
            await current.children[0].callback(interaction)
            self.assertEqual(adapter.await_args.args, (bot, interaction, "leave"))
            self.assertTrue(callable(adapter.await_args.kwargs["authorize"]))

    async def test_retry_same_publication_and_update_reuse_message(self):
        import asyncio

        with TemporaryDirectory() as folder:
            store = Store(Path(folder) / "publish.sqlite")
            guild = NS(id=10, fetch_roles=AsyncMock(return_value=[NS(id=62)]))
            lock = asyncio.Lock()
            bot = NS(event_lock=lambda _: lock,
                     call=AsyncMock(side_effect=lambda name, *args: getattr(store, name)(*args)))
            prior = []

            async def put_message(bot, channel, embed, view, marker, existing, save):
                prior.append(existing)
                await save(100)

            with patch("majestic.channels.configured_text_channel", new_callable=AsyncMock), patch(
                    "majestic.service_discord.upsert_message", side_effect=put_message):
                first = await publish_custom_panel(bot, guild, PANEL, None, SPEC)
                retry = await publish_custom_panel(bot, guild, PANEL, None, SPEC)
                updated = await publish_custom_panel(bot, guild, PANEL, 1, SPEC | {"title": "Изменено"})
            self.assertEqual((first["message"], retry["message"], updated["message"]), (100, 100, 100))
            self.assertEqual(prior, [None, {"channel": 40, "message": 100}])
