"""Render screenshots from the RC11 Discord handlers, using isolated fixtures."""
import argparse
import asyncio
from contextlib import ExitStack
from datetime import datetime, timezone
from html import escape
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace as Obj
from unittest.mock import AsyncMock, patch
from zipfile import ZIP_DEFLATED, ZipFile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from majestic.bot import FamilyBot
from majestic import discipline_discord as discipline, personnel_discord as personnel, publication_discord as publisher
from majestic.family_hub import hub_embed, hub_view
from majestic.personal_finance import show_payments
from majestic.event_wizard import EventDraft
from majestic.store import Store
from scripts.capture_41_rc10 import payload, markup, STYLE


def profile(key, name, rank):
    return Obj(id=key,display_name=name,bot=False,pending=False,roles=[Obj(id=30),Obj(id=100+rank)],
               display_avatar=Obj(url="https://cdn.discordapp.com/embed/avatars/0.png"))


def interaction(guild, actor, channel=50):
    return Obj(guild_id=guild.id,guild=guild,user=actor,channel_id=channel,message=None,
               response=Obj(is_done=lambda:False,defer=AsyncMock(),send_modal=AsyncMock()))


async def collect(store):
    now=int(time.time())
    people=[profile(n,f"Игрок {n:02d} | {123400+n}",max(1,9-n//4)) for n in range(1,32)]
    officer=profile(99,"Aster",9)
    actor=profile(15,"Nova | 123456",5)
    people[14]=actor
    base=(guild_id:=10,actor.id)
    owner=(guild_id,officer.id)
    known={member.id:member for member in [officer,*people]}
    channel=Obj(id=63,name="новости",permissions_for=lambda _:Obj(view_channel=True,send_messages=True,read_message_history=True))
    guild=Obj(id=guild_id,chunked=True,unavailable=False,members=people,roles=officer.roles,
              text_channels=[channel],me=officer,fetch_member=AsyncMock(side_effect=known.__getitem__))
    active=interaction(guild,actor)
    manager=interaction(guild,officer)
    store.update_settings(guild_id,zone="Europe/Moscow",family_roles=[30],channels={"public":63,"voice":71})
    for area,data in (
        ("promotion",dict(enabled=True,family=30,ranks={str(n):100+n for n in range(1,10)},caller=120,recruiter=121,
            review=40,audit=41,reviewers=[109],recommend=[109],approve=[109],leaders=[109],duties=[109],baseline=[109])),
        ("discipline",dict(enabled=True,appeals=True,panel=50,review=51,audit=41,issue=[109],remove=[109],verify=[109],appeal=[109])),
        ("publication",dict(enabled=True,panel=60,audit=61,destinations=[63],publish=[109],edit=[109],delete=[109],mentions=[30]))):
        store.save_people_config(guild_id,officer.id,area,data,0)
    store.update_directory(guild_id,[(item.id,item.display_name,"Состав","",False,True) for item in people],
        profiles=[(item.id,item.display_name.split("|")[0].strip(),item.display_name.split("|")[1].strip(),"",
                   {role.id:["Роль",""] for role in item.roles},item.display_name,"") for item in people])
    store.people_baseline(guild_id,actor.id,5,105,now-86400,officer.id)
    a=store.create(guild=guild_id,channel=63,organizer=actor.id,role=30,title="Сбор семьи",
        description="Встречаемся у офиса.",starts=now+900,place="Офис семьи",kind="Сбор",mandatory=False,
        emergency=False,members=[],registration={"capacity":30,"roles":[30],"voice":71,
        "extras":{"rc4_finish_minutes":5,"rc5_event":True}})
    store.message(a,401)
    for item in people[13:16]:
        store.signup(a,item.id,item.display_name,[30])
    case_1,case_2=[store.sanction_issue(guild_id,officer.id,member,order,"Нарушение правил семейного мероприятия.",
        {},1,now=now) for member,order in ((actor.id,1),(14,0))]
    first=store.sanction_claim(guild_id,case_1,actor.id,"transfer",60,"Первая передача")
    store.sanction_review(guild_id,first,officer.id,True,"")
    second=store.sanction_claim(guild_id,case_1,actor.id,"transfer",90,"Передал ответственному в игре.")
    review=store.sanction_claims(guild_id,sanction=case_1)[0]
    assert second==review["id"]
    async with FamilyBot(store) as bot:
        real_call=bot.call

        async def call(method, *args, **kwargs):
            if method=="capt_statistics":
                return dict(win=9,loss=3,unknown=0)
            if method=="family_rating":
                return [dict(nickname=name,score=kills) for name,kills in (("Nova",28),("Orion",21),("Aster",17))]
            if method=="personal_finances":
                return [dict(title=title,stamp=now-day*86400,amount=amount,paid=paid,detail=detail)
                    for title,day,amount,paid,detail in (("Капт",0,100000,False,5),
                      ("Мероприятие семьи",1,150000,False,""),("Капт",2,450000,True,""),
                      ("Мероприятие семьи",3,300000,True,""))]
            return await real_call(method,*args,**kwargs)

        bot.call=call
        screens={}
        promo=store.people_config(guild_id,"promotion")
        disco=store.people_config(guild_id,"discipline")
        publi=store.people_config(guild_id,"publication")
        with ExitStack() as stack:
            snap=AsyncMock()
            for module in ("personnel_discord","personal_finance","discipline_discord","publication_discord","event_wizard"):
                stack.enter_context(patch(f"majestic.{module}.wizard_reply",new=snap))
            stack.enter_context(patch("majestic.discipline_discord.staff_access",new=AsyncMock(return_value=(officer,disco))))
            stack.enter_context(patch("majestic.discipline_discord.issue_target",new=AsyncMock(return_value=(disco,actor))))
            stack.enter_context(patch("majestic.publication_discord.access",new=AsyncMock(return_value=(officer,publi))))
            stack.enter_context(patch("majestic.publication_discord.publication_channel",new=AsyncMock(return_value=channel)))
            messages=AsyncMock()
            review_channel=Obj(id=40,send=messages)
            messages.return_value=Obj(id=555)
            stack.enter_context(patch("majestic.personnel_discord.checked_channel",new=AsyncMock(return_value=review_channel)))

            def remember(key):
                args,kwargs=snap.call_args
                screens[key]=payload(kwargs["embed"],args[2] if len(args)>2 else None,content=args[1],private=True)
                if len(args)>2:
                    return args[2]
                return None

            screens["D01"]=payload(await hub_embed(bot,guild),hub_view(bot))
            await show_payments(bot,active,*base)
            remember("D02")
            await show_payments(bot,active,*base,mode="pending")
            remember("D02a")
            screens["D03a"]=payload(**await bot.presentation(store.event(a)))
            store.registration_state(a,officer.id,"quiet")
            screens["D03b"]=payload(**await bot.presentation(store.event(a)))
            store.transition(a,"completed")
            screens["D03"]=payload(**await bot.presentation(store.event(a)))
            draft=EventDraft(bot,active,store.settings(guild_id),"regular")
            await draft.regular_settings(active)
            remember("D03d")
            await personnel.family_directory(bot,active,base)
            remember("D04")
            await personnel.family_directory(bot,active,base,page=2)
            remember("D04b")
            await personnel.personal_profile(bot,active,base)
            remember("D05")
            await personnel.promotion_profile(bot,active,base)
            remember("D06b")
            store.sanction_remove(guild_id,case_1,officer.id,"Исправлено")
            await personnel.promotion_profile(bot,active,base)
            remember("D06")
            number=store.promotion_submit(guild_id,actor.id,{30,105},"caller","Готов организовывать сборы.")
            await personnel.promotion_profile(bot,active,base,status=True)
            remember("D07")
            await personnel.deliver_promotion(bot,guild,number)
            screens["D08"]=payload(messages.call_args.kwargs["embed"],messages.call_args.kwargs["view"])
            await discipline.discipline_panel(bot,manager,owner)
            remember("D09")
            await discipline.issue_form(bot,manager,owner,actor.id)
            issue=remember("D10")
            issue.children[0]._values=["1"]
            await issue.children[0].callback(manager)
            modal=manager.response.send_modal.call_args.args[0]
            await modal.callback(manager,"Нарушение правил семейного мероприятия.","7","бронежилеты","150","досрочно блокирует")
            remember("D10")
            case_3=store.sanction_issue(guild_id,officer.id,actor.id,1,"Нарушение правил.",{},1)
            await discipline.personal_sanction(bot,active,base,case_3,False,0)
            view=remember("D11")
            await next(button for button in view.children if button.label=="Передал ресурсы").callback(active)
            modal=active.response.send_modal.call_args.args[0]
            screens["D12"]={"modal":modal.to_components(),"title":modal.title,"private":True}
            await discipline.review_claim(bot,manager,owner,review)
            remember("D13")
            draft=store.publication_draft(guild_id,officer.id,63,dict(kind="embed",title="Семейное мероприятие",
                                          text="Сегодня встречаемся у офиса в 21:00."))
            await publisher.draft_options(bot,manager,owner,draft["id"])
            remember("D14")
            await publisher.publication_preview(bot,manager,owner,draft["id"])
            remember("D14a")
            store.publication_begin(guild_id,draft["id"],officer.id,draft["revision"])
            recorded=store.publication_delivered(guild_id,draft["id"],507)
            screens["D15"]=payload(publisher.message_payload(recorded["content"])["embed"],None)
            await publisher.publication_item(bot,manager,owner,draft["id"])
            view=remember("D15a")
            await publisher.publication_history(bot,manager,owner)
            remember("D16")
            await next(button for button in view.children if button.label=="Удалить").callback(manager)
            remember("D17")
        return screens


def render(screen, result):
    if result.get("modal"):
        title=escape(result["title"])
        widgets=[child for item in result["modal"] for child in item.get("components",[item.get("component",item)])]
        details=[]
        for item in widgets:
            label=escape(item.get("label","Поле"))
            hint=escape(item.get("placeholder",""))
            value=escape(item.get("value",""))
            details.append(f"<p><strong>{label}</strong></p><p>{value or hint or '____________________________'}</p>")
        content=f"<article><h1>{title}</h1>{''.join(details)}</article>"

    else:
        card=result["embed"]
        blocks="".join('<div class="'+("inline" if field["inline"] else "block")+'"><h2>'+markup(field["name"])
            +"</h2>"+markup(field["value"])+"</div>" for field in card.get("fields",[]))
        rows=[]
        for row in result["components"]:
            buttons=[]
            for button in row["components"]:
                if button["type"]==2:
                    text=button.get("emoji",{}).get("name","")+" "+button["label"]
                else:
                    text=button.get("placeholder","Выбрать")
                buttons.append('<span class="button" style="opacity:'+("0.44" if button.get("disabled") else "1")+
                               '">'+markup(text)+("</span>"))
            rows.append("<nav>"+"".join(buttons)+"</nav>")
        content=(f"<p>{markup(result['content'] or '')}</p>"
                 f"<article style=\"border-left-color:#{card.get('color',0xb51e38):06x}\"><h1>{markup(card.get('title',''))}</h1>"
                 f"<p>{markup(card.get('description',''))}</p><div class='fields'>{blocks}</div>"
                 f"<footer>{markup(card.get('footer',{}).get('text',''))}</footer></article>"+"".join(rows))
    footer="<footer>Только вы видите этот ответ</footer>" if result["private"] else ""
    return ("<!doctype html><html lang='ru'><meta charset='utf-8'><style>"+STYLE+"</style><main>"
            f"<header>{escape(screen)} · Локальная визуализация компонентов Cramer Helper RC11</header>"
            +content+footer+"</main></html>")


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    root=args.output.resolve()
    root.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory() as temp:
        screens=asyncio.run(collect(Store(Path(temp)/"data.sqlite")))
    (root/"payloads.json").write_text(json.dumps(screens,ensure_ascii=False,indent=2),encoding="utf-8")
    browser=shutil.which("chromium") or shutil.which("google-chrome")
    if not browser:
        raise RuntimeError("Chromium или Chrome требуется для снимков.")
    for key,value in screens.items():
        (root/f"{key}.html").write_text(render(key,value),encoding="utf-8")
    js="""const {chromium}=require('playwright');
    const path=require('path'), fs=require('fs');
    const [executablePath,root,...screens]=process.argv.slice(1);
    (async()=>{
      const browser=await chromium.launch({executablePath,args:['--no-sandbox','--disable-dev-shm-usage']});
      const page=await browser.newPage({viewport:{width:650,height:850}});
      for(const id of screens){
        await page.setContent(fs.readFileSync(path.join(root,id+'.html'),'utf8'));
        await page.locator('main').screenshot({path:path.join(root,id+'.png')});
      }
      await browser.close();
    })().catch(error=>{console.error(error);process.exit(1)});
    """
    subprocess.run(["node","-e",js,browser,str(root),*screens],check=True,timeout=100)
    with ZipFile(root/"CramerHelper-RC11-Discord-Screenshots.zip","w",ZIP_DEFLATED) as archive:
        for file in sorted(root.iterdir()):
            if file.suffix in (".png",".html",".json"):
                archive.write(file,file.name)


if __name__=="__main__":
    main()
