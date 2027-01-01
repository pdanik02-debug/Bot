"""Helper 4.2 navigation. Route tuples remain the stable 4.1 controller addresses."""
from .rc12_navigation import SECTIONS


def routes(section, *tabs):
    return [(section, tab) for tab in (tabs or SECTIONS[section])]


SETTINGS = {
    "Приложение": routes("Приложение"),
    "Discord": routes("Discord", "Подключение", "Каналы", "Голосовые", "Журналы", "Профиль бота"),
    "Роли и права": routes("Роли и права", "Роли семьи", "Полномочия", "Приоритеты", "Доступ к финансам"),
    "Автоматизация": routes("Автоматизация"),
    "Данные": routes("Управление данными"),
}

DESTINATIONS = {
    "Обзор": routes("Обзор"),
    "Участники": routes("Состав семьи"),
    "Рекрутинг": routes("Рекрутинг"),
    "Повышения": (routes("Персонал", "Повышения", "Должности") + routes("Роли и права", "Ранги")
                   + routes("Правила семьи", "Повышения", "Обязанности")),
    "Отпуска": routes("Персонал", "Отпуска"),
    "Дисциплина": (routes("Персонал", "Взыскания", "Передача ресурсов", "Апелляции")
                    + routes("Правила семьи", "Взыскания и ресурсы", "Апелляции")),
    "Мероприятия": routes("Мероприятия"),
    "Финансы": routes("Финансы"),
    "Статистика": routes("Статистика"),
    "Публикации": routes("Discord", "Конструктор", "Панели", "Family Hub") + routes("Публикации"),
    "Журналы": routes("Диагностика"),
    "Настройки": [route for group in SETTINGS.values() for route in group],
}
GROUPS = {"Участники": "СЕМЬЯ", "Мероприятия": "РАБОТА", "Публикации": "УПРАВЛЕНИЕ"}
ICONS = dict(zip(DESTINATIONS, (0, 2, 3, 6, 11, 4, 1, 5, 12, 7, 10, 14), strict=True))
PARENT = {route: parent for parent, entries in DESTINATIONS.items() for route in entries}
CAPTION = {
    ("Состав семьи","Все участники"): "Все",
    ("Мероприятия","Все мероприятия"): "Все",
    ("Мероприятия","Обычные сборы"): "Сборы",
    ("Персонал","Повышения"): "Рассмотрения",
    ("Правила семьи","Повышения"): "Требования",
    ("Правила семьи","Взыскания и ресурсы"): "Правила взысканий",
    ("Правила семьи","Апелляции"): "Правила апелляций",
    ("Discord","Конструктор"): "Панели",
    ("Discord","Панели"): "Каналы панелей",
    ("Discord","Журналы"): "Адреса журналов",
    ("Публикации","История"): "История сообщений",
    ("Диагностика","Технический журнал"): "Технические",
    ("Диагностика","Голосовые сессии"): "Голосовые",
    ("Диагностика","Рабочая история"): "Моя история",
}


def location(route):
    parent = PARENT.get(route, "Мероприятия")  # event editor has a transient title
    group = next((key for key, values in SETTINGS.items() if route in values), None)
    return parent, group, SETTINGS[group] if group else DESTINATIONS[parent]
