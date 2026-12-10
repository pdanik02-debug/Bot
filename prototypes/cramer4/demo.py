"""Standalone visual prototype. All records and actions stay in memory."""
import argparse
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QKeySequence, QPainter, QPainterPath, QPen, QShortcut
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLayout,
    QLineEdit, QMainWindow, QMenu, QPushButton, QScrollArea, QSizePolicy, QSpinBox, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

PAGES = ("Главная", "Мероприятия", "Состав семьи", "Рекрутинг", "Финансы", "Статистика", "Настройки")
ICONS = ("▦", "▣", "♧", "＋", "₽", "▥", "⚙")
RED, TEXT, MUTED = "#fc4c67", "#f4f1f5", "#aaa9b5"
EVENTS = [
    ("БАНК · общий сбор", "Сегодня, 21:00", "12 / 20", "Открыта запись"),
    ("Капт · East Side", "Завтра, 20:30", "8 / 12", "Открыта запись"),
    ("Патруль · вечерний", "12 декабря, 21:00", "4 / 10", "Запланирован"),
]
PEOPLE = [
    ("Diana Cross", "428306", "Руководство", "Активен"),
    ("Arcen Vale", "604822", "Коллер", "Активен"),
    ("Mira North", "534219", "Рекрутер", "Активен"),
    ("Leon Hale", "719332", "Участник", "Нет роли"),
    ("Sofia Gray", "763512", "Участник", "Активен"),
]
APPLICATIONS = [
    ("№124 · Morgan Lee", "672510", "Сегодня, 18:40", "Новая"),
    ("№123 · Sara West", "547162", "Сегодня, 16:20", "Собеседование"),
    ("№122 · Noah Reed", "631480", "8 декабря", "Принята"),
    ("№121 · Elena Ford", "512973", "6 декабря", "Отклонена"),
]
LEDGER = [
    ("№284 · БАНК", "8 декабря", "18 чел.", "450 000 ₽", "Подтверждено"),
    ("№279 · Патруль", "5 декабря", "11 чел.", "165 000 ₽", "Подтверждено"),
    ("№271 · Капт", "2 декабря", "12 чел.", "240 000 ₽", "Черновик"),
]
SETTINGS = [
    ("Каналы и права", "Роли семьи, уведомления, каналы сборов и каптов"),
    ("Оформление", "Карточки Discord, логотип и цвета"),
    ("Автоматизация", "Таймеры, часовой пояс и напоминания"),
    ("Подключения", "Discord и Telegram"),
    ("Резервные копии", "Создание и восстановление копий SQLite"),
    ("Диагностика", "Права, каналы, журнал и целостность данных"),
]

STYLE = """
QWidget { color: #f4f1f5; background: #15151b; font-size: 13px; }
QLabel { background: transparent; }
QLabel[muted="true"] { color: #aaa9b5; }
QWidget#sidebar { background: #1a1a22; border-right: 1px solid #30303a; }
QWidget#top { background: #191921; border-bottom: 1px solid #30303a; }
QFrame[card="true"] { background: #202029; border: 1px solid #343440; border-radius: 14px; }
QFrame[card="true"] QWidget { background: transparent; }
QFrame[card="true"] QHeaderView::section { background: #282832; }
QFrame[card="true"] QPushButton, QFrame[card="true"] QComboBox { background: #2a2a36; }
QFrame[card="true"] QPushButton:hover { background: #373746; }
QLabel#mark { color: #ffe9ed; background: #a51c37; border-radius: 10px; }
QLabel#badge { color: #ffc1ce; background: #402330; border-radius: 8px; padding: 5px 9px; }
QLabel#signal { color: #9be1c3; background: #233630; border-radius: 8px; padding: 6px 10px; }
QPushButton, QComboBox, QLineEdit { border: 1px solid #393947; border-radius: 8px;
    padding: 6px 12px; min-height: 23px; background: #242430; }
QPushButton:hover, QComboBox:hover { background: #30303d; }
QPushButton:focus, QLineEdit:focus, QComboBox:focus, QTableWidget:focus { border: 1px solid #fc7187; }
QPushButton[primary="true"] { background: #bd2644; border-color: #db3957; color: #fff; font-weight: bold; }
QPushButton[primary="true"]:hover { background: #d63051; }
QPushButton[nav="true"] { text-align: left; border: 1px solid transparent; background: transparent; padding: 8px 11px; }
QPushButton[nav="true"]:hover { background: #292934; }
QPushButton[nav="true"]:checked { background: #402330; border-color: #613144; color: #ff94a8; font-weight: bold; }
QPushButton[nav="true"]:focus { border-color: #fc7187; }
QTableWidget { border: 1px solid transparent; selection-background-color: #49303f;
    alternate-background-color: #22222c; gridline-color: #32323c; }
QHeaderView::section { color: #c7c5d0; padding: 7px 5px; border: 0; }
QScrollArea { border: 0; }
QScrollBar:vertical { width: 9px; background: #191921; margin: 0; }
QScrollBar:horizontal { height: 8px; background: #191921; margin: 0; }
QScrollBar::handle { background: #565666; border-radius: 4px; min-height: 25px; min-width: 25px; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QMenu { border: 1px solid #434353; background: #262631; }
QMenu::item { padding: 8px 18px; }
QMenu::item:selected { background: #48303c; }
"""


def label(text, size=13, *, strong=False, muted=False, wrap=False):
    widget = QLabel(text)
    widget.setStyleSheet(f"font-size: {size}px;" + ("font-weight: 700;" if strong else ""))
    widget.setProperty("muted", muted)
    widget.setWordWrap(wrap)
    return widget


def box(parent, *, horizontal=False, margin=0, spacing=12):
    layout = QHBoxLayout(parent) if horizontal else QVBoxLayout(parent)
    layout.setContentsMargins(margin, margin, margin, margin)
    layout.setSpacing(spacing)
    return layout


class Filter(QComboBox):
    def wheelEvent(self, event):
        event.ignore()


class Chart(QWidget):
    def __init__(self, values, *, bars=False):
        super().__init__()
        self.values, self.bars = values, bars
        self.setMinimumHeight(158)
        self.setAccessibleName("График по демонстрационным данным")

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        plot = QRectF(34, 8, self.width() - 45, self.height() - 32)
        for index in range(5):
            y = plot.bottom() - index * plot.height() / 4
            painter.setPen(QColor("#383843"))
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            painter.setPen(QColor(MUTED))
            painter.drawText(QPointF(1, y + 4), str(index * 10))
        points = [QPointF(plot.left() + (i + .5)*plot.width()/len(self.values),
                          plot.bottom() - v*plot.height()/40) for i, v in enumerate(self.values)]
        path = QPainterPath(points[0])
        for i, point in enumerate(points):
            if i:
                path.lineTo(point)
            if self.bars:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(RED))
                painter.drawRoundedRect(QRectF(point.x()-9, point.y(), 18, plot.bottom()-point.y()), 4, 4)
            painter.setPen(QColor(MUTED))
            painter.drawText(QRectF(point.x()-22, plot.bottom()+4, 44, 18), Qt.AlignmentFlag.AlignCenter, f"{i+3} дек")
        if not self.bars:
            fill = QPainterPath(path)
            fill.lineTo(points[-1].x(), plot.bottom())
            fill.lineTo(points[0].x(), plot.bottom())
            fill.closeSubpath()
            painter.fillPath(fill, QColor("#542b3e"))
            painter.setPen(QPen(QColor(RED), 2.5))
            painter.drawPath(path)
            painter.setBrush(QColor(RED))
            for point in points:
                painter.drawEllipse(point, 3, 3)


class Prototype(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Cramer Helper 4.0 · Визуальный прототип")
        self.setMinimumSize(790, 450)
        self.resize(1336, 900)
        self.section = 0
        root = QWidget()
        self.setCentralWidget(root)
        shell = box(root, horizontal=True, spacing=0)
        side = QWidget(objectName="sidebar")
        side.setFixedWidth(192)
        rail = box(side, margin=15, spacing=7)
        mark_row = QHBoxLayout()
        mark = label("C", 18, strong=True)
        mark.setObjectName("mark")
        mark.setFixedSize(34, 34)
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mark_row.addWidget(mark)
        mark_row.addWidget(label("CRAMER", 16, strong=True), 1)
        rail.addLayout(mark_row)
        rail.addSpacing(21)
        rail.addWidget(label("РАЗДЕЛЫ", 11, muted=True))
        self.buttons = []
        for index, name in enumerate(PAGES):
            button = self.button(f"{ICONS[index]}   {name}", lambda _=False, i=index: self.show_page(i))
            button.setProperty("nav", True)
            button.setCheckable(True)
            button.setAccessibleName(name)
            self.buttons.append(button)
            rail.addWidget(button)
        rail.addStretch()
        rail.addWidget(label("Прототип интерфейса", 12, strong=True))
        rail.addWidget(label("Демонстрационные данные", 11, muted=True, wrap=True))
        shell.addWidget(side)
        workspace = QWidget()
        column = box(workspace, spacing=0)
        top = QWidget(objectName="top")
        top.setFixedHeight(64)
        topbar = box(top, horizontal=True, margin=12)
        self.search = QLineEdit()
        self.search.setMaximumWidth(370)
        self.search.setPlaceholderText("Поиск по разделам   ·   Ctrl+K")
        self.search.setAccessibleName("Поиск по разделам")
        self.search.returnPressed.connect(self.find_page)
        QShortcut(QKeySequence("Ctrl+K"), self, activated=self.search.setFocus)
        topbar.addWidget(self.search)
        topbar.addStretch()
        topbar.addWidget(self.button("⚙  Настройки", lambda: self.show_page(6)))
        profile = QPushButton("МК   Профиль")
        menu = QMenu(profile)
        item = menu.addAction("Марк Крамер · демопрофиль владельца")
        item.setEnabled(False)
        profile.setMenu(menu)
        topbar.addWidget(profile)
        column.addWidget(top)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        column.addWidget(self.scroll, 1)
        shell.addWidget(workspace, 1)
        self.show_page(0)

    def find_page(self):
        query = self.search.text().strip().casefold()
        match = next((i for i, title in enumerate(PAGES) if query and query in title.casefold()), None)
        if match is not None:
            self.show_page(match)
        self.search.setToolTip("" if match is not None else "Раздел не найден")

    def button(self, caption, callback, *, primary=False):
        widget = QPushButton(caption)
        widget.setProperty("primary", primary)
        widget.clicked.connect(callback)
        return widget

    def filter(self, items):
        combo = Filter()
        combo.addItems(items)
        return combo

    def show_page(self, index):
        self.section = index
        for i, button in enumerate(self.buttons):
            button.setChecked(i == index)
        page = QWidget()
        self.content = box(page, margin=19, spacing=13)
        self.scroll.setWidget(page)
        getattr(self, ("home", "events", "people", "recruit", "finance", "stats", "settings")[index])()
        self.content.addStretch()
        self.content.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self.scroll.verticalScrollBar().setValue(0)

    def heading(self, title, description, actions=()):
        row = QHBoxLayout()
        heading = QVBoxLayout()
        heading.setSpacing(4)
        heading.addWidget(label(title, 27, strong=True, wrap=True))
        heading.addWidget(label(description, 13, muted=True, wrap=True))
        row.addLayout(heading, 1)
        for caption, action, primary in actions:
            row.addWidget(self.button(caption, action, primary=primary), 0, Qt.AlignmentFlag.AlignVCenter)
        self.content.addLayout(row)

    def message(self, title, detail):
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.information(self, title, detail + "\n\nДемонстрационный режим.")

    def dialog(self, title):
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        dialog.resize(490, 380)
        layout = box(dialog, margin=18)
        layout.addWidget(label(title, 21, strong=True, wrap=True))
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        layout.addLayout(form)
        layout.addStretch()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Готово")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Отмена")
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        return dialog, form

    def event_form(self):
        dialog, form = self.dialog("Создать сбор")
        form.addRow("Название", QLineEdit("БАНК · общий сбор"))
        form.addRow("Начало", self.filter(["Сегодня, 21:00", "Через 15 минут", "Через 30 минут"]))
        capacity = QSpinBox()
        capacity.setRange(1, 100)
        capacity.setValue(20)
        form.addRow("Количество мест", capacity)
        form.addRow("Описание", QLineEdit())
        dialog.exec()

    def finance_form(self):
        dialog, form = self.dialog("Предпросмотр премии")
        form.addRow("Мероприятие", self.filter(["№284 · БАНК · 8 декабря", "№279 · Патруль · 5 декабря"]))
        budget = QSpinBox()
        budget.setRange(0, 99_999_999)
        budget.setValue(250_000)
        percent = QSpinBox()
        percent.setRange(0, 100)
        percent.setValue(70)
        percent.setSuffix("%")
        result = label("", 17, strong=True)
        def update():
            result.setText(f"{budget.value() * percent.value() // 100 // 10:,} ₽ на участника".replace(",", " "))
        budget.valueChanged.connect(update)
        percent.valueChanged.connect(update)
        update()
        form.addRow("Прибыль", budget)
        form.addRow("Доля участников", percent)
        form.addRow("Получателей", label("10 · исключено 2"))
        form.addRow("Предпросмотр", result)
        dialog.exec()

    def roles_form(self):
        dialog, form = self.dialog("Каналы и права")
        dialog.resize(525, 500)
        form.addRow("Канал сборов", self.filter(["Мероприятия / сборы", "Мероприятия / капты"]))
        search = QLineEdit()
        search.setPlaceholderText("Поиск семейных ролей")
        form.addRow("Роли семьи", search)
        roles = ("Руководство", "Коллер", "Рекрутер", "Участник семьи", "Модератор", "Куратор",
                 "Старший состав", "Младший состав", "Ветеран", "Помощник", "Гость", "Кандидат")
        group = QWidget()
        layout = box(group, spacing=4)
        for i, name in enumerate(roles):
            role = QCheckBox(name)
            role.setChecked(i in (0, 3))
            layout.addWidget(role)
            search.textChanged.connect(lambda term, row=role: row.setVisible(term.casefold() in row.text().casefold()))
        form.addRow(group)
        dialog.exec()

    def card(self, title=None):
        frame = QFrame()
        frame.setProperty("card", True)
        layout = box(frame, margin=14, spacing=8)
        if title:
            layout.addWidget(label(title, 15, strong=True, wrap=True))
        return frame, layout

    def metrics(self, items):
        grid = QGridLayout()
        grid.setSpacing(10)
        for i, (name, value, detail) in enumerate(items):
            card, layout = self.card()
            layout.addWidget(label(name, 12, muted=True, wrap=True))
            layout.addWidget(label(value, 26, strong=True))
            layout.addWidget(label(detail, 11, muted=True, wrap=True))
            grid.addWidget(card, 0, i)
            grid.setColumnStretch(i, 1)
        self.content.addLayout(grid)

    def table(self, columns, records, *, container=None):
        view = QTableWidget(0, len(columns))
        view.setHorizontalHeaderLabels(columns)
        view.verticalHeader().hide()
        view.horizontalHeader().setMinimumSectionSize(24)
        view.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        view.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        view.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        view.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        view.setAlternatingRowColors(True)
        view.setShowGrid(False)
        view.setWordWrap(True)
        view.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        view.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        view.verticalHeader().setMinimumSectionSize(33)

        def fill(rows):
            view.setRowCount(len(rows))
            for r, row in enumerate(rows):
                for c, value in enumerate(row):
                    item = QTableWidgetItem(value)
                    item.setToolTip(value)
                    if c == len(columns)-1:
                        item.setForeground(QColor("#aee4cd" if value in ("Активен", "Принята", "Подтверждено", "Открыта запись") else "#efabba"))
                    view.setItem(r, c, item)
            view.resizeRowsToContents()
            view.setFixedHeight(max(69, view.horizontalHeader().height() + sum(view.rowHeight(r) for r in range(len(rows))) + 7))
        fill(records)
        view.itemDoubleClicked.connect(lambda it: self.message(view.item(it.row(), 0).text(),
                                                                 " · ".join(view.item(it.row(), c).text() for c in range(1, len(columns)))))
        (container or self.content).addWidget(view)
        return fill

    def listing(self, title, columns, rows, *, choices=(), placeholder=None, views=None):
        card, layout = self.card(title)
        toolbar = QHBoxLayout()
        search = QLineEdit()
        search.setPlaceholderText(placeholder or "Поиск в списке")
        search.setAccessibleName(placeholder or "Поиск в списке")
        toolbar.addWidget(search, 1)
        select = self.filter(choices) if choices else None
        if select:
            select.setAccessibleName("Фильтр списка")
            toolbar.addWidget(select)
        layout.addLayout(toolbar)
        fill = self.table(columns, rows, container=layout)

        def update():
            group = select.currentText() if select else ""
            source = views.get(group, rows) if views else rows
            term = search.text().strip().casefold()
            fill([row for row in source if term in " ".join(row).casefold()
                  and (views or not choices or select.currentIndex() == 0 or group == row[-1])])
        search.textChanged.connect(update)
        if select:
            select.currentIndexChanged.connect(update)
        self.content.addWidget(card)

    def overview_chart(self, title, values, *, bars=False):
        frame, layout = self.card(title)
        chart = Chart(values, bars=bars)
        chart.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        chart.setFixedHeight(165)
        layout.addWidget(chart)
        return frame

    def home(self):
        self.heading("Обзор семьи", "Декабрь 2026  /  Демонстрационный сервер",
                     [("К мероприятию", lambda: self.show_page(1), True)])
        self.metrics([("Участники", "48", "+3 за месяц"), ("Активные сборы", "2", "Ближайший сегодня"),
                      ("Новые заявки", "5", "2 на собеседовании"), ("Коллеры", "6", "4 в этом месяце")])
        row = QHBoxLayout()
        row.addWidget(self.overview_chart("Отметки участников · за неделю", [13, 24, 17, 29, 26, 36, 31]), 2)
        card, details = self.card("Состояние системы")
        state = label("Discord · демонстрация")
        state.setObjectName("signal")
        details.addWidget(state)
        details.addWidget(label("Telegram · не подключён", muted=True))
        details.addWidget(label("Часовой пояс · Москва", muted=True))
        details.addStretch()
        details.addWidget(self.button("Открыть заявки", lambda: self.show_page(3)))
        row.addWidget(card, 1)
        self.content.addLayout(row)
        card, layout = self.card("Ближайшие мероприятия")
        self.table(("Мероприятие", "Старт", "Состав", "Статус"), EVENTS, container=layout)
        self.content.addWidget(card)

    def events(self):
        self.heading("Мероприятия", "Сборы, капты, календарь и история",
                     [("Создать сбор", lambda: self.event_form(), True)])
        self.metrics([("Открыта запись", "2", "Сбор и капт"), ("В календаре", "3", "Ближайшие 7 дней"),
                      ("Завершено", "8", "За декабрь")])
        self.listing("Список мероприятий", ("Мероприятие", "Старт", "Состав", "Статус"), EVENTS,
                     choices=("Предстоящие", "Капты", "Календарь", "История", "Шаблоны"),
                     views={"Капты": EVENTS[1:2], "История": [("БАНК · вечерний", "8 декабря", "18 / 20", "Завершён")],
                            "Шаблоны": [("Сбор · стандарт", "21:00", "20 мест", "Шаблон")]})

    def people(self):
        self.heading("Состав семьи", "Участники, роли, Static ID и личные дела")
        self.metrics([("В семье", "48", "Демонстрационный состав"), ("Коллеры", "6", "Организаторы сборов"),
                      ("Без роли", "1", "Требует проверки")])
        self.listing("Участники", ("Игровой никнейм", "Static ID", "Роль", "Статус"), PEOPLE,
                     choices=("Все статусы", "Активен", "Нет роли"), placeholder="Никнейм, роль или Static ID")

    def recruit(self):
        self.heading("Рекрутинг", "Заявки, собеседования и работа рекрутеров",
                     [("Настройки", lambda: self.show_page(6), False)])
        self.metrics([("Новые заявки", "5", "За декабрь"), ("На собеседовании", "2", "В очереди"),
                      ("Принято", "7", "За декабрь")])
        self.listing("Заявки кандидатов", ("Кандидат", "Static ID", "Подана", "Статус"), APPLICATIONS,
                     choices=("Все статусы", "Новая", "Собеседование", "Принята", "Отклонена"))
        card, layout = self.card("Голосовые каналы")
        layout.addWidget(label("Ожидание · 2 кандидата     •     Собеседование №1 · 2/2     •     Собеседование №2 · 0/2", wrap=True))
        self.content.addWidget(card)

    def finance(self):
        self.heading("Финансы", "Премии, контрактные выплаты и история расчётов",
                     [("Калькулятор", lambda: self.finance_form(), True)])
        self.metrics([("Выплачено", "615 000 ₽", "За декабрь"), ("Подтверждено", "2", "Расчёта"),
                      ("Черновики", "1", "Ожидает подтверждения")])
        self.listing("История выплат", ("Мероприятие", "Дата", "Состав", "Сумма", "Статус"), LEDGER,
                     choices=("Все статусы", "Подтверждено", "Черновик"))

    def stats(self):
        period = self.filter(("Декабрь 2026", "Ноябрь 2026", "Вся история"))
        period.setAccessibleName("Период статистики")
        self.heading("Статистика", "Посещаемость участников, активность коллеров и рекрутеров")
        self.content.addWidget(period, 0, Qt.AlignmentFlag.AlignLeft)
        self.metrics([("Посещения", "24", "Отметки основы"), ("Мероприятия", "8", "Завершено"),
                      ("Коллеры", "6", "За период"), ("Рекрутеры", "4", "За период")])
        frame = self.overview_chart("Посещения по дням", [9, 22, 14, 26, 19, 33, 28], bars=True)
        chart = frame.findChild(Chart)
        period.currentIndexChanged.connect(lambda i: self.change_chart(chart, i))
        self.content.addWidget(frame)
        self.listing("Итоги по ролям", ("Группа", "Показатель", "Результат"),
                     [("Участники", "Фактические отметки", "24"), ("Коллеры", "Проведено сборов", "8"),
                      ("Рекрутеры", "Рассмотрено заявок", "12")])

    def change_chart(self, chart, index):
        chart.values = ([9,22,14,26,19,33,28], [5,10,13,22,25,19,27], [16,28,25,35,31,38,37])[index]
        chart.update()

    def settings(self):
        self.heading("Настройки", "Разделы управления приложением и подключениями")
        grid = QGridLayout()
        grid.setSpacing(10)
        for i, (title, detail) in enumerate(SETTINGS):
            card, layout = self.card(title)
            layout.addWidget(label(detail, muted=True, wrap=True))
            layout.addWidget(self.button("Открыть", lambda _=False, t=title, d=detail: self.roles_form() if t == "Каналы и права" else self.message(t, d)))
            grid.addWidget(card, i//2, i%2)
            grid.setColumnStretch(i%2, 1)
        self.content.addLayout(grid)
        card, layout = self.card("Диагностика")
        layout.addWidget(label("Discord Gateway · не проверено     •     Целостность БД · не проверено", muted=True, wrap=True))
        self.content.addWidget(card)


def verify(window, app):
    for index, name in enumerate(PAGES):
        window.buttons[index].click()
        app.processEvents()
        assert window.section == index and window.buttons[index].isChecked(), name
        page = window.scroll.widget()
        assert page.minimumSizeHint().width() <= window.scroll.viewport().width(), name
        assert window.scroll.horizontalScrollBar().maximum() == 0, name
        for chart in page.findChildren(Chart):
            assert chart.y() + chart.height() <= chart.parentWidget().height(), name
        vertical = window.scroll.verticalScrollBar()
        vertical.setValue(vertical.maximum())
        assert page.height() - vertical.value() <= window.scroll.viewport().height() + 1, name
    window.search.setText("состав")
    window.search.returnPressed.emit()
    assert window.section == 2
    table = window.scroll.widget().findChild(QTableWidget)
    window.scroll.widget().findChild(QLineEdit).setText("604822")
    assert table.rowCount() == 1 and table.item(0, 0).text() == "Arcen Vale"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--capture", type=Path)
    parser.add_argument("--width", type=int, default=1336)
    parser.add_argument("--height", type=int, default=900)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    app = QApplication([])
    app.setStyle("Fusion")
    app.setFont(QFont("Segoe UI", 10))
    app.setStyleSheet(STYLE)
    window = Prototype()
    window.resize(args.width, args.height)
    window.show()
    app.processEvents()
    if args.verify:
        verify(window, app)
        print(f"PASS: Qt {app.platformName()}, DPR {window.devicePixelRatio():.2f}, window {window.width()}×{window.height()}")
    window.search.clear()
    if args.capture:
        args.capture.mkdir(parents=True, exist_ok=True)
        for index in range(len(PAGES)):
            window.show_page(index)
            window.buttons[index].setFocus()
            app.processEvents()
            if not window.grab().save(str(args.capture / f"{index+1:02}.png")):
                raise RuntimeError(f"Не удалось снять экран {PAGES[index]}")
        for filename, method in (("08-сбор", window.event_form), ("09-премия", window.finance_form),
                                 ("10-роли", window.roles_form)):
            result = []
            def capture_dialog():
                dialog = app.activeModalWidget()
                if dialog is not None:
                    result.append(dialog.grab().save(str(args.capture / f"{filename}.png")))
                    dialog.reject()
            QTimer.singleShot(70, capture_dialog)
            method()
            if result != [True]:
                raise RuntimeError(f"Не удалось снять окно {filename}")
    if not (args.capture or args.verify):
        return app.exec()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
