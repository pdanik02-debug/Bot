"""Private author controls for the two independent support queues."""
import discord

from .control import SafeView, add_button, card, wizard_reply
from .personnel_discord import Form, acknowledge, check_family
from .private_requests import STATES, TOPICS


async def support_menu(bot, interaction, topic, authorize, *, mine=False):
    scope = interaction.guild_id, interaction.user.id

    async def verify(current):
        if (current.guild_id,current.user.id) != scope:
            raise ValueError("Откройте собственное меню.")
        if authorize:
            await authorize(current)
        await check_family(bot,current,scope,fresh=True)

    async def create(current, reference=""):
        await verify(current)

        async def send(sent, text):
            await acknowledge(sent)
            await verify(sent)
            number = await bot.call("request_create",scope[0],topic,scope[1],sent.id,text,reference)
            await wizard_reply(sent, f"Обращение №{number} зарегистрировано. Ответ появится в «Моих обращениях».")

        await current.response.send_modal(Form(TOPICS[topic],[
            ("Опишите ситуацию без паролей и ключей","",900,True)],send))

    async def page(current, offset=0):
        await verify(current)
        view = SafeView(timeout=600)
        if mine:
            rows = await bot.call("request_list",scope[0],topic,scope[1],offset=offset)
            lines = []
            for row in rows[:5]:
                lines.append(f'№{row["id"]} · {STATES[row["state"]]} · <t:{row["created"]}:d>')
                async def detail(clicked, item=row):
                    await verify(clicked)
                    back = SafeView(timeout=600)
                    add_button(back,"Назад",lambda c:page(c,offset))
                    message = discord.utils.escape_markdown(item["body"])
                    if item["response"]:
                        message += "\n\n**Ответ**\n" + discord.utils.escape_markdown(item["response"])
                    await wizard_reply(clicked,None,back,embed=card(f'№{item["id"]} · {STATES[item["state"]]}',message))
                add_button(view,f'№{row["id"]}',detail,row=0)
            text = "\n".join(lines) or "Обращений пока нет."
        else:
            payments = await bot.call("personal_finances",*scope,with_references=True)
            rows = [item for item in payments if not item["invalid"]][offset:offset+6]
            lines = []
            for index, item in enumerate(rows[:5]):
                lines.append(f'{index+1}. {item["title"]} · {item["reference"]} · <t:{item["stamp"]}:d> · {item["amount"]:,}')
                async def choose(clicked, reference=item["reference"]):
                    await create(clicked,reference)
                add_button(view,str(index+1),choose,row=0)
            text = ("Выберите начисление для обращения. Суммы не изменятся.\n" + "\n".join(lines)
                    if rows else "Доступных начислений нет.")
        if offset:
            add_button(view,"Назад",lambda c:page(c,offset-5),row=1)
        if len(rows)>5:
            add_button(view,"Далее",lambda c:page(c,offset+5),row=1)
        await wizard_reply(current,None,view if view.children else None,embed=card(TOPICS[topic],text))

    if not mine and topic == "discipline":
        return await create(interaction)
    await page(interaction)
