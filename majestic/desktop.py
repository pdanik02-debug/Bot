from collections import Counter
from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QComboBox, QFormLayout, QLabel, QListWidget, QListWidgetItem, QMessageBox,
    QScrollArea, QWidget,
)

CHANNELS = {"public": "Публичный канал сборов", "control": "Закрытый канал управления",
            "history": "История сборов", "stats": "Статистика состава", "audit": "Журнал руководства"}
ACCESS = {"family": "Участники семьи", "caller": "Коллеры", "lead": "Руководство", "admin": "Администраторы"}


class Chart(QWidget):
    def __init__(self):
        super().__init__()
        self.series = []
        self.setMinimumHeight(125)
        self.setAccessibleName("График посещаемости по последним сборам")

    def update_data(self, rows):
        self.series = [row["present"] / row["eligible"] for row in rows
                       if row["state"] == "completed" and row["eligible"]][:20][::-1]
        self.update()

    def paintEvent(self, _event):
        with QPainter(self) as painter:
            painter.fillRect(self.rect(), QColor("#202126"))
            painter.setPen(QColor("#e9e8ed"))
            painter.drawText(12, 20, "Фактическая посещаемость · последние 20 сборов")
            if not self.series:
                painter.drawText(12, 56, "Пока нет данных")
                return
            width = max(10, (self.width() - 24) // len(self.series))
            for index, value in enumerate(self.series):
                height = max(2, int(min(value, 1) * (self.height() - 42)))
                painter.fillRect(12 + index * width, self.height() - height - 10,
                                 max(3, width - 4), height, QColor("#d93446"))


class ChannelSettings(QScrollArea):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.inventory = {}
        body = QWidget()
        self.setWidget(body)
        self.setWidgetResizable(True)
        form = QFormLayout(body)
        self.server = QComboBox()
        self.server.currentIndexChanged.connect(self.populate)
        form.addRow("Сервер Discord", self.server)
        self.channels = {}
        self.roles = {}
        for key, label in CHANNELS.items():
            item = QComboBox()
            self.channels[key] = item
            form.addRow(label, item)
        for key, label in ACCESS.items():
            item = QListWidget()
            item.setMaximumHeight(86)
            self.roles[key] = item
            form.addRow(label, item)
        self.note = QLabel("Запустите Discord-бота и загрузите список серверов.")
        self.note.setWordWrap(True)
        form.addRow(self.note)
        form.addRow(window.button("Загрузить серверы", self.load))
        form.addRow(window.button("Сохранить маршруты и роли", self.save, True))

    def load(self):
        worker = self.window.worker
        if not worker or not worker.loop or not worker.bot:
            self.note.setText("Сначала подключите Discord-бота.")
            return
        import asyncio
        future = asyncio.run_coroutine_threadsafe(worker.inventory(), worker.loop)
        self.window.submit(lambda: future.result(timeout=10), self.show_inventory)

    def show_inventory(self, items):
        self.inventory = {row["id"]: row for row in items}
        self.server.clear()
        for row in items:
            self.server.addItem(row["name"], row["id"])
        self.note.setText("Канал управления должен быть скрыт для @everyone."
                          if items else "Бот ещё подключается или не добавлен ни на один сервер.")

    def populate(self):
        record = self.inventory.get(self.server.currentData())
        if not record:
            return
        settings = record["settings"]
        for key, picker in self.channels.items():
            picker.clear()
            picker.addItem("Не выбран", 0)
            for channel, name, private, missing in record["channels"]:
                if key != "public" and not private:
                    continue
                suffix = f" · нет прав: {', '.join(missing)}" if missing else ""
                picker.addItem(f"#{name}{suffix}", channel)
            index = picker.findData(settings["channels"].get(key, 0))
            picker.setCurrentIndex(max(0, index))
        for key, picker in self.roles.items():
            picker.clear()
            selected = settings.get("family_roles", []) if key == "family" else settings["access"].get(key, [])
            if key == "caller" and settings["organizer_role"]:
                selected = [*selected, settings["organizer_role"]]
            for role, label in record["roles"]:
                option = QListWidgetItem(label)
                option.setData(Qt.ItemDataRole.UserRole, role)
                option.setCheckState(Qt.CheckState.Checked if role in selected else Qt.CheckState.Unchecked)
                picker.addItem(option)

    def save(self):
        guild = self.server.currentData()
        if not guild:
            return
        channels = {name: picker.currentData() for name, picker in self.channels.items()}
        values = [value for value in channels.values() if value]
        if len(values) != len(set(values)):
            QMessageBox.warning(self, "Garpi Helper", "Назначьте разные каналы для разных разделов.")
            return
        access = {name: [item.data(Qt.ItemDataRole.UserRole) for index in range(picker.count())
                         if (item := picker.item(index)).checkState() == Qt.CheckState.Checked]
                  for name, picker in self.roles.items()}
        store = self.window.store

        def write():
            store.update_settings(guild, channels=channels,
                                  access={key: ids for key, ids in access.items() if key != "family"},
                                  family_roles=access["family"], organizer_role=0)
            return store.settings(guild)

        def done(settings):
            self.inventory[guild]["settings"] = settings
            self.note.setText("Сохранено. Администратор может вызвать /центр_управления в Discord.")
        self.window.submit(write, done)


def caller_rows(rows):
    counts = Counter(row["organizer"] for row in rows)
    output = []
    for organizer, total in counts.most_common():
        events = [row for row in rows if row["organizer"] == organizer]
        completed = [row for row in events if row["state"] == "completed"]
        rates = [row["present"] / row["eligible"] for row in completed if row["eligible"]]
        output.append((organizer, total, len(completed),
                       sum(row["state"] == "cancelled" for row in events),
                       f"{sum(rates) / max(1, len(rates)):.1%}"))
    return output


def calendar_rows(rows):
    groups = Counter(datetime.fromtimestamp(row["starts"]).strftime("%Y-%m-%d") for row in rows)
    return sorted(groups.items())
