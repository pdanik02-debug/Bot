"""Capture the actual RC10 Embed and component payloads in a local HTML renderer."""
import argparse
import asyncio
from datetime import datetime, timezone
from html import escape
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from zipfile import ZIP_DEFLATED, ZipFile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from majestic.bot import FamilyBot
from majestic.family_hub import hub_embed, hub_view
from majestic.personal_finance import show_payments
from majestic.store import DEFAULTS

NAMES={1:"Garpi | 423305",2:"Diana | 235857",3:"Zloy | 601303"}
GUILD=SimpleNamespace(id=100)
CAPTURE_TIME=int(datetime(2026,12,20,14,11,tzinfo=timezone.utc).timestamp())


class Fixtures(FamilyBot):
    def __init__(self):
        super().__init__(None)

    async def call(self,method,*args,**kwargs):
        if method=="require_guild":
            return None
        if method=="guild_enabled":
            return True
        if method=="directory":
            if kwargs.get("member"):
                return [dict(member=8,nickname="Stafan",name="Stafan",static_id="423305")]
            return [{"member":n} for n in range(30)]
        if method=="capt_statistics":
            return dict(win=9,loss=3,unknown=0)
        if method=="family_rating":
            return [dict(nickname=f"Cramer {name}",score=score)
                    for name,score in (("One",28),("Two",21),("Three",17))]
        if method=="hub_events":
            return [dict(title="Сбор семьи",starts=CAPTURE_TIME+6*3600+49*60,registered=14,capacity=30,event_type="regular"),
                    dict(title="Капт",starts=CAPTURE_TIME+8*3600+19*60,registered=16,capacity=20,event_type="capt")]
        if method=="personal_finances":
            return [dict(title=title,stamp=CAPTURE_TIME-day*86400,amount=amount,paid=paid,detail=detail)
                    for title,day,amount,paid,detail in (("Капты",0,100000,False,5),
                       ("Мероприятие семьи",1,150000,False,""),("Капты",2,450000,True,""),
                       ("Мероприятие семьи",3,300000,True,""))]
        if method=="settings":
            return DEFAULTS|{"zone":"UTC"}
        if method=="statistics_period":
            return 0
        if method=="registration":
            return dict(capacity=30,roles=[90],voice=105,closed=True,rc4_finish_minutes=5)
        if method=="event_detail":
            return [dict(member=number,name=NAMES[number].split(" | ")[0],static_id=NAMES[number].split(" | ")[1],
                         present=True,reserved=False) for number in (2,1,3)]
        raise AssertionError(method)


def payload(embed,view,content=None,private=False):
    return dict(embed=embed.to_dict(),components=view.to_components() if view else [],content=content,private=private)


async def collect():
    async with Fixtures() as bot:
        summary=payload(await hub_embed(bot,GUILD),hub_view(bot))
        interaction=SimpleNamespace(guild_id=100,user=SimpleNamespace(id=8))
        with patch("majestic.personal_finance.wizard_reply",new_callable=AsyncMock) as reply:
            await show_payments(bot,interaction,100,8)
            account=payload(reply.call_args.kwargs["embed"],reply.call_args.args[2],private=True)
        event=dict(id=1,guild=100,event_type="regular",title="Тестовый сбор",description="Проверка RC3",
                   starts=CAPTURE_TIME,organizer=1,place="Офис семьи",state="completed")
        result=await bot.presentation(event)
        return dict(D01=summary,D02=account,D03=payload(**result))


def markup(text):
    text=re.sub(r"<t:(\d+):[A-Za-z]>",lambda m:datetime.fromtimestamp(int(m[1]),timezone.utc).strftime("%d.%m.%Y %H:%M"),text)
    text=re.sub(r"<@(\d+)>",lambda m:"@"+NAMES.get(int(m[1]),"Участник"),text)
    text=text.replace("<@&90>","@cramer").replace("<#105>","🔊 Переговорная 1")
    return re.sub(r"\*\*([^*]+)\*\*",r"<strong>\1</strong>",escape(text)).replace("\n","<br>")


STYLE="""
body{margin:0;background:#313338;color:#dbdee1;font:15px/1.42 Arial,sans-serif}
main{margin:22px;max-width:590px}
header{font-size:11px;color:#b5bac1;margin-bottom:12px}
article{background:#2b2d31;border-left:4px solid;border-radius:4px;padding:14px;max-width:480px}
h1{color:#f2f3f5;font-size:19px;margin:0 0 4px}
h2{font-size:14px;margin:0 0 3px}
p{margin:0 0 8px}
.fields{display:flex;gap:9px 12px;flex-wrap:wrap}
.inline{flex:1;min-width:105px}.block{flex-basis:100%}
footer{margin-top:9px;color:#b5bac1;font-size:12px}
nav{display:flex;gap:6px;flex-wrap:wrap;margin-top:8px}
span.button{background:#41434a;color:#f2f3f5;border-radius:4px;padding:7px 9px;font-weight:bold;font-size:13px}
"""


def html(screen,data):
    embed=data["embed"]
    fields="".join('<div class="'+("inline" if f["inline"] else "block")+'"><h2>'
                   +markup(f["name"])+"</h2>"+markup(f["value"])+"</div>" for f in embed.get("fields",[]))
    buttons="".join('<span class="button">'+markup(item.get("emoji",{}).get("name","")+" "+item["label"]).strip()+"</span>"
                    for row in data["components"] for item in row["components"])
    footer=markup(embed.get("footer",{}).get("text",""))
    return (f'<!doctype html><html lang="ru"><meta charset="utf-8"><style>{STYLE}</style><main>'
            f'<header>{screen} • Локальная визуализация фактического Embed RC10</header>'
            f'<p>{markup(data["content"] or "")}</p><article style="border-left-color:#{embed["color"]:06x}">'
            f'<h1>{markup(embed["title"])}</h1><p>{markup(embed.get("description",""))}</p>'
            f'<div class="fields">{fields}</div><footer>{footer}</footer></article><nav>{buttons}</nav>'
            +("<footer>Это сообщение видите только вы.</footer>" if data["private"] else "")+"</main></html>")


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    root=args.output.resolve()
    root.mkdir(parents=True,exist_ok=True)
    screens=asyncio.run(collect())
    (root/"payloads.json").write_text(json.dumps(screens,ensure_ascii=False,indent=2),encoding="utf-8")
    browser=shutil.which("chromium") or shutil.which("google-chrome")
    if not browser:
        raise RuntimeError("Chromium или Chrome требуется для получения снимков.")
    for screen,result in screens.items():
        page=root/f"{screen}.html"
        page.write_text(html(screen,result),encoding="utf-8")
    render="""const {chromium}=require('playwright');
    const path=require('path'), fs=require('fs');
    const [executablePath,root,...screens]=process.argv.slice(1);
    (async()=>{
      const browser=await chromium.launch({executablePath,args:['--no-sandbox','--disable-dev-shm-usage']});
      const page=await browser.newPage({viewport:{width:630,height:780}});
      for(const id of screens){
        await page.setContent(fs.readFileSync(path.join(root,id+'.html'),'utf8'));
        await page.locator('main').screenshot({path:path.join(root,id+'.png')});
      }
      await browser.close();
    })().catch(error=>{console.error(error);process.exit(1)});
    """
    subprocess.run(["node","-e",render,browser,str(root),*screens],check=True,timeout=60)
    with ZipFile(root/"CramerHelper-RC10-Discord-Screenshots.zip","w",ZIP_DEFLATED) as archive:
        for file in sorted(root.iterdir()):
            if file.suffix in (".png",".html",".json"):
                archive.write(file,file.name)


if __name__=="__main__":
    main()
