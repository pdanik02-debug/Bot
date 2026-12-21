"""Capture Discord SDK Embed and component payloads from RC12 handlers."""
import asyncio
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from zipfile import ZIP_DEFLATED, ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from majestic.bot import FamilyBot
from majestic.family_hub import hub_embed, hub_view
from majestic.personnel_discord import family_directory, family_ranks, personal_profile, promotion_profile
from majestic.publication_discord import message_payload
from majestic.store import Store
from scripts.capture_41_rc10 import payload
from scripts.capture_41_rc11_discord import interaction, profile, render


async def collect(store):
    guild_id, owner = 11, 501
    store.update_settings(guild_id, zone="Europe/Moscow", family_roles=[30])
    store.save_people_config(guild_id, owner, "promotion", dict(
        enabled=True, family=30, ranks={str(n):100+n for n in range(1,10)}, caller=120, recruiter=121,
        review=41, audit=42, reviewers=[109], recommend=[109], approve=[109], leaders=[109], duties=[109],
        baseline=[109]), 0)
    rows=store.rank_catalog(guild_id)["rows"]
    rows.insert(1, dict(name="Координатор", role=110, application=True, rules=[
        dict(title="Участие в семейных сборах",kind="regular",threshold=3,period="statistics"),
        dict(title="Уровень в игре",kind="manual",evidence="number"),
        dict(title="Нет блокирующего взыскания",kind="clear")]))
    store.prepare_rank_operation(guild_id,owner,"1"*32,0,1,dict(initial=1,rows=rows),[])
    store.finish_rank_operation(guild_id,"1"*32)
    members=[profile(n,f"Игрок {n:03d} | {123400+n}",1 if n==1 else n%9+1) for n in range(1,152)]
    actor=members[0]
    store.update_directory(guild_id,[(member.id,member.display_name,"Участник","",False,True) for member in members],
        profiles=[(m.id,m.display_name.split(" | ")[0],m.display_name.split(" | ")[1],"",
                   {role.id:["Роль",""] for role in m.roles},m.display_name,"") for m in members])
    store.people_baseline(guild_id,actor.id,1,101,int(time.time())-25*86400,owner)
    guild=SimpleNamespace(id=guild_id,chunked=True,unavailable=False,members=members)
    current=interaction(guild,actor)
    scope=(guild_id,actor.id)
    async with FamilyBot(store) as bot:
        result={"D01-Family-Hub":payload(await hub_embed(bot,guild),hub_view(bot))}
        output=AsyncMock()
        with patch("majestic.personnel_discord.wizard_reply",new=output):
            async def screen(label, action):
                await action
                arguments,values=output.call_args
                result[label]=payload(values["embed"],arguments[2],private=True)

            await screen("D02-Состав",family_directory(bot,current,scope))
            await screen("D03-Иерархия",family_ranks(bot,current,scope))
            await screen("D04-Требования",family_ranks(bot,current,scope,identifier=10))
            await screen("D05-Профиль",personal_profile(bot,current,scope))
            await screen("D06-Повышение",promotion_profile(bot,current,scope))
        card=message_payload(dict(kind="embed", title="Семейное объявление", text="Общий сбор сегодня в 21:00.",
                                   color=0xc52d46,mentions=[],filename=""))["embed"]
        result["D07-Публикация"]=payload(card,None)
        return result


def main(output):
    output.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory() as temp:
        screens=asyncio.run(collect(Store(Path(temp)/"fixture.sqlite")))
    (output/"payloads.json").write_text(json.dumps(screens,ensure_ascii=False,indent=2),encoding="utf8")
    for name,data in screens.items():
        (output/f"{name}.html").write_text(render(name,data).replace("Cramer Helper RC11","Cramer Helper RC12"),encoding="utf8")
    script="""
    const { chromium } = require('playwright');
    const fs = require('fs'), path = require('path');
    const [executablePath, folder, ...names] = process.argv.slice(1);
    (async () => {
        const browser = await chromium.launch({executablePath,args:['--no-sandbox','--disable-dev-shm-usage']});
        const page = await browser.newPage({viewport:{width:650,height:900},offline:true});
        for (const name of names) {
            await page.setContent(fs.readFileSync(path.join(folder,name+'.html'),'utf8'));
            await page.locator('main').screenshot({path:path.join(folder,name+'.png')});
        }
        await browser.close();
    })().catch(error=>{console.error(error);process.exit(1)});
    """
    chrome=shutil.which("chromium") or shutil.which("google-chrome")
    if not chrome:
        raise RuntimeError("Chromium требуется для снимков.")
    subprocess.run(["node","-e",script,chrome,str(output),*screens],check=True,timeout=90)
    with ZipFile(output/"CramerHelper-RC12-Discord-Local.zip","w",ZIP_DEFLATED) as archive:
        for entry in sorted(output.iterdir()):
            if entry.suffix in (".html",".json",".png"):
                archive.write(entry,entry.name)


if __name__=="__main__":
    main(Path(sys.argv[1]))
