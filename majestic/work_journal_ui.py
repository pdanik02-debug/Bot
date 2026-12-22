from PySide6.QtWidgets import QLineEdit, QVBoxLayout
from .rc12_workspace import guarded


CATEGORIES = [("Все категории", ""), ("Мероприятия", "events"), ("Рекрутинг", "recruitment"),
              ("Повышения", "promotion"), ("Взыскания", "discipline"), ("Публикации", "publication"),
              ("Отпуска", "leave"), ("Голосовые сессии", "voice"), ("Аудит владельца", "administration")]


def draw_work_journal(window, area):
    from .ui import clear, label

    query = QLineEdit(maxLength=100, placeholderText="Действие, автор или участник")
    category = window.combo(CATEGORIES)
    area.layout_box.addWidget(category)
    area.layout_box.addWidget(query)
    status = label("", "muted")
    area.layout_box.addWidget(status)
    result = QVBoxLayout()
    area.layout_box.addLayout(result)

    def show(rows):
        clear(result)
        labels = {key: value for value, key in CATEGORIES}
        result.addWidget(window.detail_table(("Время", "Категория", "Автор", "Участник", "Действие", "Подробности"),
            [(window.local_date(row["stamp"]).strftime("%d.%m.%Y %H:%M"), labels[row["area"]],
              row["actor"] or "Система / неизвестен", row["member"] or "—", row["action"], row["detail"])
             for row in rows], accessible_name="Рабочая история"))

    def load():
        selected, text = category.currentData(), query.text()
        window.rc12_request("rc13-journal", lambda worker, guild: worker.desktop_work_journal(guild, selected, text),
                            guarded(area, show), status)
    area.layout_box.addWidget(window.button("Найти", load, True))
    query.returnPressed.connect(load)
    load()
