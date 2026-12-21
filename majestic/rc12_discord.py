"""Server-side RC12 operations shared by the desktop client and Discord."""
import hashlib
import json
import logging
import re

import discord

from .personnel_discord import (authorized, checked_channel, roles_of, validate_role_assignment)
from .publication_discord import (ASSETS, deliver_publication, message_payload, publication_channel,
                                  verify_mentions)
from .rank_catalog import active_ranks, catalog_of, normalize_catalog

LOG=logging.getLogger(__name__)


def fingerprint(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def check_operation(operation):
    if not isinstance(operation,str) or not re.fullmatch(r"[a-f0-9]{32}",operation):
        raise ValueError("Операция недействительна. Откройте форму заново.")
    return operation


async def rank_catalog_plan(bot,guild,actor,data,replacements):
    config=await bot.call("people_config",guild.id,"promotion")
    previous=catalog_of(config)
    normalized=normalize_catalog(data,previous,guild.id,(config["family"],config["caller"],config["recruiter"]))
    before={rank["id"]:rank for rank in active_ranks(config)}
    after={rank["id"]:rank for rank in active_ranks({"catalog":normalized})}
    roles={item.id:item for item in await guild.fetch_roles()}
    for item in after.values():
        if config["enabled"] and not item["role"]:
            raise ValueError("Настройте роль каждого действующего ранга или выключите повышения.")
        if item["role"] and (item["id"] not in before or before[item["id"]]["role"]!=item["role"]):
            validate_role_assignment(roles.get(item["role"]),guild,actor)
    changed={key:old for key,old in before.items() if old["role"] and
             (key not in after or after[key]["role"]!=old["role"])}
    changing_roles={item["role"] for item in changed.values()}
    if any(item["role"] in changing_roles for item in after.values()):
        raise ValueError("Снимите назначение роли с прежнего ранга отдельной операцией перед её переносом.")
    linked={}
    if changed:
        async for member in guild.fetch_members(limit=None):
            assigned=roles_of(member)
            for key,old in changed.items():
                if old["role"] in assigned:
                    linked.setdefault(key,[]).append(member)
    changes=[]
    for key,old in changed.items():
        occupants=linked.get(key,[])
        target=after.get(key) or after.get(replacements.get(str(key)))
        if occupants and (target is None or not target["role"]):
            raise ValueError(f"Ранг «{old['name']}» назначен участникам. Выберите действующий ранг-замену.")
        if not occupants:
            continue
        validate_role_assignment(roles.get(old["role"]),guild,actor)
        validate_role_assignment(roles.get(target["role"]),guild,actor)
        for member in occupants:
            if (member.bot or member.id in (guild.owner_id,actor.id) or member.guild_permissions.administrator
                    or actor.id!=guild.owner_id and member.top_role>=actor.top_role):
                raise ValueError("Один из участников защищён иерархией ролей.")
            if any(item["role"] in roles_of(member) for item in before.values() if item["id"]!=key):
                raise ValueError("У одного из участников несколько рангов. Сверьте его роли.")
            changes.append(dict(member=member.id,name=member.display_name,remove=old["role"],add=target["role"],
                                previous_id=key,rank_id=target["id"]))
    pending=await bot.call("desktop_personnel_rows",guild.id,"promotions",None,10000)
    blockers=[row for row in pending if row["state"] in ("pending","sync") and row["rank"] not in after]
    if blockers:
        raise ValueError("Ранг используется в активной заявке. Рассмотрите её перед архивированием.")
    changes.sort(key=lambda item:(item["member"],item["remove"]))
    return {"catalog":normalized,"changes":changes,"revision":previous["revision"],"config_revision":config["revision"],
            "digest":fingerprint((config["revision"],normalized,changes))}


async def apply_rank_operation(bot,guild,row):
    if not row or row["status"]!="sync":
        return row
    actor=await guild.fetch_member(row["actor"])
    await bot.require_owner(actor.id)
    roles={item.id:item for item in await guild.fetch_roles()}
    for change in row["players"]:
        candidate=await guild.fetch_member(change["member"])
        old,new=change["remove"],change["add"]
        actual=roles_of(candidate)
        if new in actual and (old not in actual or old==new):
            continue
        if (candidate.guild_permissions.administrator or candidate.id in (guild.owner_id,actor.id)
                or actor.id!=guild.owner_id and candidate.top_role>=actor.top_role):
            raise ValueError("Выдача роли остановлена из-за изменений иерархии.")
        validate_role_assignment(roles.get(old),guild,actor)
        validate_role_assignment(roles.get(new),guild,actor)
        if old not in actual:
            raise ValueError("Исходная роль была изменена вне Cramer. Нужна сверка.")
        if new not in actual:
            await candidate.add_roles(roles[new],reason="Cramer · смена привязки ранга")
        if old!=new:
            await candidate.remove_roles(roles[old],reason="Cramer · смена привязки ранга")
        verified=roles_of(await guild.fetch_member(candidate.id))
        if new not in verified or old!=new and old in verified:
            raise ValueError("Discord ещё не подтвердил смену ролей.")
    result=await bot.call("finish_rank_operation",guild.id,row["operation"])
    bot.stats_refresh_at=0
    bot.hub_signatures.pop(guild.id,None)
    return result


async def reconcile_rank_operations(bot,guild):
    row=await bot.call("rank_operation",guild.id)
    if not row:
        return
    try:
        async with bot.event_lock(("rc12-ranks",guild.id)):
            await apply_rank_operation(bot,guild,await bot.call("rank_operation",guild.id,row["operation"]))
    except (ValueError,OSError,discord.HTTPException):
        LOG.warning("Очередь обновления рангов ожидает сверки")


def publication_filter(guild,channel,actor,config):
    if not isinstance(channel,discord.TextChannel) or channel.guild.id!=guild.id:
        return False
    if config.get("policy","selected")!="all" and channel.id not in config["destinations"]:
        return False
    if channel.id in (config["panel"],config["audit"]):
        return False
    writer=channel.permissions_for(actor)
    owner=channel.permissions_for(guild.me)
    return writer.view_channel and writer.send_messages and owner.view_channel and owner.send_messages


def publication_attachment(data,body):
    if not body:
        return None
    if not isinstance(body,bytes) or len(body)>8*1024**2:
        raise ValueError("Допустимый размер изображения — до 8 МБ.")
    filename=data.get("filename")
    for name,signature in ASSETS.values():
        if name==filename and body.startswith(signature) and (name!="image.webp" or body[8:12]==b"WEBP"):
            return body
    raise ValueError("Поддерживаются PNG, JPEG, WEBP и GIF.")


class RC12Actions:
    async def rc12_rank_catalog(self,guild_id):
        guild=self.resolve_guild(guild_id)
        await self.operator(guild,administrator=True)
        catalog=await self.bot.call("rank_catalog",guild_id)
        counts={}
        if guild.chunked:
            for member in guild.members:
                for role in member.roles:
                    counts[role.id]=counts.get(role.id,0)+1
        return catalog|{"counts":counts,"complete":guild.chunked,
                        "pending":await self.bot.call("rank_operation",guild_id)}

    async def rc12_rank_save(self,guild_id,data,replacements,revision,*,operation=None,digest=None):
        guild=self.resolve_guild(guild_id)
        actor,_=await self.operator(guild,administrator=True)
        async with self.bot.event_lock(("rc12-ranks",guild.id)):
            if operation:
                check_operation(operation)
                if saved:=await self.bot.call("rank_operation",guild.id,operation):
                    if saved["actor"]!=actor.id:
                        raise ValueError("Операция принадлежит другому оператору.")
                    return await self._rc12_resume_ranks(guild,saved)
            plan=await rank_catalog_plan(self.bot,guild,actor,data,replacements)
            if plan["revision"]!=revision:
                raise ValueError("Каталог изменился. Откройте его заново.")
            if not operation:
                return plan
            if not digest or plan["digest"]!=digest:
                raise ValueError("Роли или состав изменились. Сформируйте новый план.")
            row=await self.bot.call("prepare_rank_operation",guild.id,actor.id,operation,revision,
                                    plan["config_revision"],data,plan["changes"])
            return await self._rc12_resume_ranks(guild,row)

    async def rc12_rank_resume(self,guild_id,operation):
        guild=self.resolve_guild(guild_id)
        actor,_=await self.operator(guild,administrator=True)
        async with self.bot.event_lock(("rc12-ranks",guild.id)):
            row=await self.bot.call("rank_operation",guild.id,check_operation(operation))
            if not row or row["actor"]!=actor.id:
                raise ValueError("Операция назначения недоступна.")
            return await self._rc12_resume_ranks(guild,row)

    async def _rc12_resume_ranks(self,guild,row):
        try:
            return await apply_rank_operation(self.bot,guild,row)
        except (ValueError,OSError,discord.HTTPException):
            return row|{"note":"Сохранённый план ожидает подтверждения Discord. Каталог пока не изменён."}

    async def rc12_personnel(self,guild_id,mode,before=None):
        guild=self.resolve_guild(guild_id)
        await self.operator(guild,administrator=True)
        if mode=="duties":
            options=await self.bot.call("people_config",guild_id,"promotion")
            members=await self.bot.call("directory",guild_id)
            return [dict(row)|{"duty":", ".join(title for key,title in (("caller","Коллер"),("recruiter","Рекрут"))
                    if str(options[key]) in json.loads(row["roles"]))} for row in members]
        return await self.bot.call("desktop_personnel_rows",guild_id,mode,before)

    async def _rc12_publisher(self,guild_id,right):
        guild=self.resolve_guild(guild_id)
        operator,_=await self.operator(guild,administrator=True)
        actor,config=await authorized(self.bot,guild,operator.id,"publication",right)
        await checked_channel(guild,config["panel"],closed=True)
        return guild,actor,config

    async def rc12_publication_targets(self,guild_id):
        guild,actor,config=await self._rc12_publisher(guild_id,"publish")
        channels=await guild.fetch_channels()
        category={channel.id:channel.name for channel in channels if isinstance(channel,discord.CategoryChannel)}
        available=[dict(id=item.id,name=item.name,category=category.get(item.category_id,""))
                   for item in channels if publication_filter(guild,item,actor,config)]
        return {"channels":sorted(available,key=lambda row:(row["category"].casefold(),row["name"].casefold(),row["id"])),
                "mentions":[(role.id,role.name) for role in await guild.fetch_roles() if role.id in config["mentions"]],
                "policy":config["policy"]}

    async def rc12_publication(self,guild_id,action,data,*,file=None):
        from .publications import normalize_publication
        right={"preview":"publish","send":"publish","history":"publish","edit":"edit","delete":"delete"}.get(action)
        if not right:
            raise ValueError("Неизвестная операция публикации.")
        guild,actor,config=await self._rc12_publisher(guild_id,right)
        if action=="history":
            channels=[item.id for item in await guild.fetch_channels()
                      if publication_filter(guild,item,actor,config) and item.permissions_for(actor).read_message_history]
            return await self.bot.call("publication_history",guild.id,actor.id,data.get("query",""),
                                       offset=max(0,data.get("offset",0)),channels=channels)
        if action in ("edit","delete"):
            number=data["id"]
            async with self.bot.event_lock(("publication",guild.id,number)):
                record=await self.bot.call("publication",guild.id,number)
                fields=data["content"] if action=="edit" else record["content"]
                await publication_channel(guild,actor,config,record["channel"],card=fields["kind"]=="embed")
                row=await self.bot.call("publication_mutation",guild.id,number,actor.id,data["revision"],
                                        data["content"] if action=="edit" else None)
                result=await deliver_publication(self.bot,guild,row)
                return {key:value for key,value in result.items() if key!="media"}
        body=publication_attachment(data,file)
        fields=normalize_publication(data,media=bool(body))
        channel=await publication_channel(guild,actor,config,data["channel"],
                                          card=fields["kind"]=="embed",media=bool(body))
        await verify_mentions(guild,channel,config,fields)
        digest=fingerprint((guild.id,channel.id,fields,hashlib.sha256(body).hexdigest() if body else None))
        if action=="preview":
            payload=message_payload(fields)
            return {"digest":digest,"channel":channel.id,"name":channel.name,"content":payload["content"],
                    "embed":payload["embed"].to_dict() if payload["embed"] else None}
        if data.get("digest")!=digest:
            raise ValueError("Черновик изменился. Откройте новый предпросмотр.")
        operation=check_operation(data["key"])
        draft=await self.bot.call("publication_draft",guild.id,actor.id,channel.id,fields,body,key=operation)
        async with self.bot.event_lock(("publication",guild.id,draft["id"])):
            row=await self.bot.call("publication",guild.id,draft["id"])
            if row["state"]=="draft":
                row=await self.bot.call("publication_begin",guild.id,row["id"],actor.id,row["revision"])
                row=await deliver_publication(self.bot,guild,row)
            elif row["state"]=="sending":
                row=await deliver_publication(self.bot,guild,row,retry=True)
        return {key:value for key,value in row.items() if key!="media"}

    async def rc12_hub_preview(self,guild_id):
        from .family_hub import hub_embed,hub_view
        guild=self.resolve_guild(guild_id)
        await self.operator(guild,administrator=True)
        return {"embed":(await hub_embed(self.bot,guild)).to_dict(),
                "components":hub_view(self.bot).to_components(),
                "catalog":await self.bot.call("rank_catalog",guild_id),
                "panel":await self.bot.call("service_panel",guild_id,"family_hub")}
