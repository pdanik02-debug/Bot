import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, patch

from majestic.capt_discord import finance_authorize
from majestic.service_discord import finance_home, install_panel, old_finance_panel
from majestic.store import Store


class FinanceTests(unittest.TestCase):
    def test_menu_is_ephemeral_and_rechecks_removed_role(self):
        async def run():
            guild=NS(id=20,fetch_member=AsyncMock(return_value=NS(roles=[NS(id=52)])))
            send=AsyncMock()
            interaction=NS(guild=guild,guild_id=20,user=NS(id=40),channel_id=21,channel=NS(),
                           response=NS(is_done=lambda:False,send_message=send))
            async def call(method,*_):
                return {"settings":{"finance":{"roles":[52],"channel":21},"capt_rate":17352},
                        "service_panel":None}[method]
            bot=NS(require_guild=AsyncMock(),call=call,system_owner_id=AsyncMock(return_value=40))
            with patch("majestic.service_discord.private_channel"):
                await finance_home(bot,interaction,20,40)
            self.assertTrue(send.call_args.kwargs["ephemeral"])
            self.assertIn("17,352",send.call_args.args[0])
            buttons={item.label:item for item in send.call_args.kwargs["view"].children}
            self.assertIn("История выплат",buttons)
            self.assertIn("Настройки ставок",buttons)
            guild.fetch_member.return_value=NS(roles=[NS(id=20)])
            with self.assertRaisesRegex(ValueError,"нет доступа"):
                await buttons["История выплат"].callback(interaction)
            with self.assertRaises(ValueError):
                await finance_authorize(bot,interaction,20,41)
            with self.assertRaisesRegex(ValueError,"/финансы"):
                await install_panel(bot,guild,"finance")
        asyncio.run(run())

    def test_old_panel_checked_by_exact_id_author_channel_and_marker(self):
        async def run():
            guild=NS(id=1)
            message=NS(id=3,guild=guild,channel=NS(id=2),author=NS(id=9),delete=AsyncMock(),
                     embeds=[NS(title="CRAMER | FINANCE",footer=NS(text=None))],
                     components=[NS(children=[NS(custom_id="cramer:finance:find")])])
            bot=NS(user=NS(id=9),call=AsyncMock(return_value={"channel":2,"message":3}))
            with patch("majestic.service_discord.configured_text_channel",new=AsyncMock(
                       return_value=NS(fetch_message=AsyncMock(return_value=message)))):
                self.assertIs(await old_finance_panel(bot,guild),message)
                message.author.id=8
                with self.assertRaisesRegex(ValueError,"не совпало"):
                    await old_finance_panel(bot,guild)
                message.delete.assert_not_awaited()
        asyncio.run(run())

    def test_finance_history_is_guild_scoped_and_covers_four_sources(self):
        with TemporaryDirectory() as root:
            store=Store(Path(root)/"test.sqlite3")
            with store.db() as db:
                db.execute("""INSERT INTO events(id,guild,channel,title,description,starts,organizer,state,role,place,kind,mandatory,emergency)
                            VALUES(18,10,12,'Сбор','',1,1,'completed',0,'Офис','test',0,0)""")
                db.execute("INSERT INTO bonus_exports VALUES(18,1,1,100,'{}')")
                db.execute("INSERT INTO contract_payouts VALUES(18,'',1,101)")
                db.execute("""INSERT INTO manual_payouts(guild,actor,stamp,state,operation,parameters,digest,snapshot)
                            VALUES(10,1,102,'draft','operation','{}','','{}')""")
                db.execute("""INSERT INTO capt_sheets(guild,day,zone,state,actor,stamp,selection,snapshot,digest,file_text)
                            VALUES(10,'2026-01-01','UTC','draft',1,103,'[]','{}','','')""")
            self.assertEqual([row["source"] for row in store.finance_history(10)],
                             ["capt","calculator","contract","bonus"])
            self.assertEqual(store.finance_history(11),[])
