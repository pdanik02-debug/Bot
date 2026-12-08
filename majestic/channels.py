"""Validate configured Discord destinations without substituting a channel."""
import discord


class ChannelProblem(ValueError):
    pass


async def configured_text_channel(bot, guild, channel_id, purpose):
    from .bot import missing_permissions

    if not channel_id:
        target = {"control": "канал управления сборами", "capt": "канал каптов",
                  "finance": "канал выплат", "recruitment": "канал подачи заявок",
                  "recruitment_review": "канал рассмотрения заявок"}.get(purpose, "канал обычных сборов")
        raise ChannelProblem(f"Не выбран {target}.")
    channel = guild.get_channel(channel_id)
    if channel is None:
        try:
            channel = await bot.fetch_channel(channel_id)
        except discord.NotFound:
            raise ChannelProblem("Канал удалён в Discord. Выберите другой канал и сохраните настройки.") from None
        except discord.Forbidden:
            raise ChannelProblem("Discord запрещает боту просматривать сохранённый канал.") from None
        if channel is None:
            raise ChannelProblem("Сохранённый канал отсутствует на выбранном сервере. Проверьте сервер и доступ бота.")
    if not isinstance(channel, discord.TextChannel) or channel.guild.id != guild.id:
        raise ChannelProblem("Канал должен быть текстовым и принадлежать выбранному серверу.")
    if guild.me is None:
        raise ChannelProblem("Данные бота на сервере ещё загружаются.")
    missing = missing_permissions(channel)
    if missing:
        raise ChannelProblem(f"#{channel.name}: боту не хватает прав — {', '.join(missing)}.")
    return channel
