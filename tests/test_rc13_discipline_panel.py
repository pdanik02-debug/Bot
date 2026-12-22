from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from majestic.discipline_discord import persistent_discipline_view


class DisciplinePanelTests(IsolatedAsyncioTestCase):
    async def test_new_view_accepts_only_current_panel(self):
        bot = NS(require_guild=AsyncMock(), call=AsyncMock(return_value={"channel": 88, "message": 99}))
        interaction = NS(guild_id=17, channel_id=88, message=NS(id=98), user=NS(id=54))
        initial = persistent_discipline_view(bot)
        restarted = persistent_discipline_view(bot)
        self.assertTrue(restarted.is_persistent())
        self.assertEqual(initial.children[0].custom_id, restarted.children[0].custom_id)
        with patch("majestic.discipline_discord.discipline_panel", new_callable=AsyncMock) as open_panel:
            with self.assertRaisesRegex(ValueError, "действующую карточку"):
                await restarted.children[0].callback(interaction)
            open_panel.assert_not_called()
            interaction.message.id = 99
            await restarted.children[0].callback(interaction)
            open_panel.assert_awaited_once_with(bot, interaction, (17, 54))

    async def test_closed_statistics_checks_roles_on_each_open(self):
        from majestic.staff_statistics import show_staff_statistics, statistics_staff_view

        access = AsyncMock(return_value=None)
        bot = NS(staff_access_api=NS(authorize=access), require_guild=AsyncMock(),
                 call=AsyncMock(return_value={"channel": 88, "message": 99}))
        interaction = NS(guild_id=17, channel_id=88, message=NS(id=99), user=NS(id=54))
        view = statistics_staff_view(bot)
        self.assertTrue(view.is_persistent())
        with self.assertRaisesRegex(ValueError, "Deputy"):
            await view.children[0].callback(interaction)
        access.assert_awaited_once_with(17, 54)
        with self.assertRaisesRegex(ValueError, "своё меню"):
            await show_staff_statistics(bot, interaction, 42)
        bot.call.assert_awaited_once_with("service_panel", 17, "staff_statistics")
