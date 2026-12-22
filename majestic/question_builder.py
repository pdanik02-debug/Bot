"""Card editor and candidate preview for the Discord recruitment form."""
from PySide6.QtCore import QMimeData, QRegularExpression, QTimer, Qt
from PySide6.QtGui import QDrag, QRegularExpressionValidator
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QFormLayout, QGridLayout, QHBoxLayout, QLineEdit,
    QScrollArea, QTabWidget, QTextEdit, QToolButton, QVBoxLayout, QWidget,
)

from .family_features import QUESTIONS_PER_STEP, recruitment_questions, validate_questions

ANSWER_TYPES = {"text": "Короткий текст", "long": "Длинный текст", "number": "Число"}
IDENTITY_KEYS = {"nick", "static"}
MIME = "application/x-cramer-recruitment-question"


class DragHandle(QToolButton):
    def mousePressEvent(self, event):
        self.start = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if (event.buttons() & Qt.MouseButton.LeftButton
                and (event.position().toPoint() - self.start).manhattanLength() >= QApplication.startDragDistance()):
            drag = QDrag(self)
            data = QMimeData()
            data.setData(MIME, self.key.encode("utf-8"))
            drag.setMimeData(data)
            drag.exec(Qt.DropAction.MoveAction)
            self.setDown(False)


class QuestionList(QWidget):
    def __init__(self, builder):
        super().__init__()
        self.builder = builder
        self.setAcceptDrops(True)
        self.cards = QVBoxLayout(self)
        self.cards.setContentsMargins(0, 0, 0, 0)
        self.cards.setSpacing(8)
        self.scroll_timer = QTimer(self)
        self.scroll_timer.setInterval(35)
        self.scroll_timer.timeout.connect(self.scroll_drag)
        self.scroll_step = 0

    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat(MIME) and self.isAncestorOf(event.source()):
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        area = self.builder.question_scroll
        viewport = area.viewport()
        y = self.mapTo(viewport, event.position().toPoint()).y()
        self.scroll_step = -18 if y < 32 else 18 if y > viewport.height() - 32 else 0
        if self.scroll_step and not self.scroll_timer.isActive():
            self.scroll_timer.start()
        elif not self.scroll_step:
            self.scroll_timer.stop()
        event.acceptProposedAction()

    def scroll_drag(self):
        scrollbar = self.builder.question_scroll.verticalScrollBar()
        scrollbar.setValue(scrollbar.value() + self.scroll_step)

    def dragLeaveEvent(self, event):
        self.scroll_timer.stop()
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        self.scroll_timer.stop()
        if not event.mimeData().hasFormat(MIME) or not self.isAncestorOf(event.source()):
            return
        key = bytes(event.mimeData().data(MIME)).decode("utf-8")
        position = event.position().y()
        def row(index):
            if self.builder.inline_preview:
                return self.builder.question_grid.itemAtPosition(index+1,1).widget()
            return self.cards.itemAt(index).widget()
        destination = next((i for i in range(len(self.builder.questions))
                            if position < row(i).mapTo(self,row(i).rect().center()).y()),
                           len(self.builder.questions))
        if self.builder.move(key, destination):
            event.acceptProposedAction()


class QuestionBuilder(QWidget):
    def __init__(self, window, questions, *, preview_layout=None, settings_form=None):
        from .ui import label

        super().__init__()
        self.window = window
        self.questions = [dict(question) for question in recruitment_questions(questions)]
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        header = QHBoxLayout()
        if preview_layout is None:
            header.addWidget(label("Конструктор анкеты", "title"), 1)
        else:
            header.addStretch()
        self.count = label("", "muted")
        header.addWidget(self.count)
        layout.addLayout(header)
        self.list = QuestionList(self)
        questions_tab = QWidget()
        questions_layout = QVBoxLayout(questions_tab)
        questions_layout.setContentsMargins(0, 0, 0, 0)
        self.question_scroll = self.scroll(self.list)
        questions_layout.addWidget(self.question_scroll, 1)
        self.add_question = self.window.button("＋ Добавить вопрос", lambda: self.edit(None))
        self.add_question.setStyleSheet("QPushButton { border: 1px dashed #ff5365; padding: 10px; }")
        self.ordering=False
        if preview_layout is not None:
            toolbar=QHBoxLayout()
            toolbar.addStretch()
            self.add_question.setStyleSheet("")
            toolbar.addWidget(self.add_question)
            order=self.window.button("Порядок вопросов",lambda:None)
            order.setCheckable(True)
            def change_order(enabled):
                self.ordering=enabled
                self.render()
            order.toggled.connect(change_order)
            toolbar.addWidget(order)
            questions_layout.addLayout(toolbar)
            self.question_scroll.setMinimumHeight(250)
            self.preview=preview_layout
            self.settings_form=settings_form
            layout.addWidget(questions_tab)
        else:
            questions_layout.addWidget(self.add_question)
            self.tabs = QTabWidget()
            self.tabs.setMinimumHeight(430)
            layout.addWidget(self.tabs)
            self.tabs.addTab(questions_tab, "Вопросы")
            view = QWidget()
            self.preview = QVBoxLayout(view)
            self.tabs.addTab(self.scroll(view), "Предпросмотр")
            settings = QWidget()
            self.settings_form = QFormLayout(settings)
            self.tabs.addTab(self.scroll(settings), "Настройки")
            self.tabs.currentChanged.connect(self.refresh_preview)
        self.inline_preview=preview_layout is not None
        self.render()

    @staticmethod
    def scroll(widget):
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setWidget(widget)
        return area

    def read(self):
        return validate_questions([dict(question) for question in self.questions])

    def move(self, key, destination):
        source = next((i for i, question in enumerate(self.questions) if question["id"] == key), None)
        if source is None:
            return False
        destination = max(0, min(destination, len(self.questions)))
        if destination > source:
            destination -= 1
        if source != destination:
            self.questions.insert(destination, self.questions.pop(source))
            QTimer.singleShot(0, self, self.render)
        return True

    def render(self):
        from .ui import clear, frame, label

        clear(self.list.cards)
        self.count.setText(f"Вопросов: {len(self.questions)}")
        if self.inline_preview:
            self.render_grid()
            self.add_question.setEnabled(len(self.questions) < 25)
            self.refresh_preview()
            return
        for number, question in enumerate(self.questions, 1):
            card, box = frame()
            heading = label(f"{number}. {question['label']}", "title")
            top = QHBoxLayout()
            top.addWidget(heading, 1)
            status = label("Обязательный" if question["required"] else "Необязательный")
            status.setStyleSheet("background: #214039; color: #8ee6ba; border-radius: 8px; padding: 2px 7px;"
                                 if question["required"] else "background: #37373f; color: #d4d4dd; border-radius: 8px; padding: 2px 7px;")
            top.addWidget(status, alignment=Qt.AlignmentFlag.AlignTop)
            box.addLayout(top)
            meta = label(ANSWER_TYPES[question["type"]], "muted")
            actions = QHBoxLayout()
            box.addWidget(meta)
            actions.addWidget(self.window.button("Редактировать",
                                                 lambda q=question: self.edit(q)), 1)
            handle = DragHandle()
            handle.key = question["id"]
            handle.setText("⠿")
            handle.setMinimumSize(30, 30)
            handle.setToolTip("Перетащить вопрос")
            handle.setAccessibleName(f"Перетащить вопрос {number}")
            handle.setCursor(Qt.CursorShape.OpenHandCursor)
            actions.addWidget(handle)
            remove = self.window.button("Удалить", lambda q=question: self.remove(q))
            remove.setAccessibleName("Удалить вопрос")
            remove.setEnabled(question["id"] not in IDENTITY_KEYS)
            if not remove.isEnabled():
                remove.setToolTip("Ключ используется ботом при обработке заявки")
            actions.addWidget(remove)
            box.addLayout(actions)
            self.list.cards.addWidget(card)
        self.add_question.setEnabled(len(self.questions) < 25)
        self.list.cards.addStretch()

    def render_grid(self):
        from .ui import label

        panel = QWidget()
        grid = self.question_grid = QGridLayout(panel)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(5)
        grid.setColumnStretch(1, 1)
        for column, title in enumerate(("Порядок", "Вопрос", "Обязательный", "")):
            grid.addWidget(label(title, "muted"), 0, column)
        for index, question in enumerate(self.questions, 1):
            handle = DragHandle()
            handle.key = question["id"]
            handle.setText(str(index))
            handle.setAccessibleName(f"Порядок вопроса {index}. Перетащить")
            handle.setCursor(Qt.CursorShape.OpenHandCursor)
            grid.addWidget(handle, index, 0, Qt.AlignmentFlag.AlignLeft)
            heading = label(question["label"])
            heading.setWordWrap(True)
            heading.setToolTip(f'{question["id"]} · {ANSWER_TYPES[question["type"]]}')
            grid.addWidget(heading, index, 1)
            required = label("Да" if question["required"] else "Нет")
            if question["required"]:
                required.setStyleSheet("background:#214039;color:#8ee6ba;border-radius:6px;padding:3px 8px;")
            grid.addWidget(required, index, 2, Qt.AlignmentFlag.AlignLeft)
            controls = QHBoxLayout()
            controls.setSpacing(3)
            controls.addWidget(self.window.button("Изменить", lambda q=question: self.edit(q)))
            for caption, name, destination, enabled in (
                ("↑", "Вверх", index-2, index>1),
                ("↓", "Вниз", index+1, index<len(self.questions)),
            ):
                button = self.window.button(caption, lambda q=question,d=destination:self.move(q["id"],d))
                button.setAccessibleName(f"{name} · {question['label']}")
                button.setEnabled(enabled)
                button.setFixedWidth(27)
                controls.addWidget(button)
                button.setVisible(self.ordering)
            remove = self.window.button("×", lambda q=question:self.remove(q))
            remove.setAccessibleName(f"Удалить · {question['label']}")
            remove.setEnabled(question["id"] not in IDENTITY_KEYS)
            remove.setFixedWidth(27)
            controls.addWidget(remove)
            remove.setVisible(self.ordering)
            grid.addLayout(controls, index, 3)
        self.list.cards.addWidget(panel)
        self.list.cards.addStretch()

    def remove(self, question):
        if question["id"] in IDENTITY_KEYS or question not in self.questions:
            return
        if self.window.confirm_dialog("Удалить вопрос", f"Удалить «{question['label']}» из новых анкет?"):
            self.questions.remove(question)
            self.render()

    def edit(self, question):
        from .ui import label

        dialog, form = self.window.form_dialog("Редактировать вопрос" if question else "Добавить вопрос",
                                               key="recruit-question", size=(530, 350))
        values = question or {}
        title = QLineEdit(values.get("label", ""))
        title.setMaxLength(45)
        key = QLineEdit(values.get("id", ""))
        key.setMaxLength(30)
        kind = self.window.combo([(name, value) for value, name in ANSWER_TYPES.items()])
        kind.setCurrentIndex(max(0, kind.findData(values.get("type"))))
        hint = QLineEdit(values.get("hint", ""))
        hint.setMaxLength(100)
        required = QCheckBox("Обязательный вопрос")
        required.setChecked(values.get("required", False))
        locked = values.get("id") in IDENTITY_KEYS
        key.setReadOnly(locked)
        kind.setEnabled(not locked)
        required.setEnabled(not locked)
        for caption, field in (("Название", title), ("Тип ответа", kind), ("Подсказка", hint)):
            form.addRow(caption, field)
        form.addRow(required)
        advanced = QCheckBox("Расширенные настройки")
        form.addRow(advanced)
        form.addRow("Ключ", key)
        form.setRowVisible(key, False)
        advanced.toggled.connect(lambda visible: form.setRowVisible(key, visible))
        if locked:
            form.addRow(label("Ключ, тип и обязательность используются ботом при обработке заявки.", "muted"))
        self.window.buttons(dialog, form, ok="Применить")
        while dialog.exec():
            updated = dict(values, label=title.text().strip(), id=key.text().strip(), type=kind.currentData(),
                           hint=hint.text().strip(), required=required.isChecked())
            proposed = list(self.questions)
            if question is None:
                proposed.append(updated)
            else:
                proposed[proposed.index(question)] = updated
            try:
                validate_questions(proposed)
            except ValueError as error:
                self.window.warn(error)
                continue
            self.questions = proposed
            self.render()
            return

    def refresh_preview(self, index=1):
        if index != 1:
            return
        from .ui import clear, frame, label

        clear(self.preview)
        self.preview.addWidget(label("Анкета кандидата", "title"))
        for start in range(0, len(self.questions), QUESTIONS_PER_STEP):
            card, content = frame()
            content.addWidget(label(f"Шаг {start // QUESTIONS_PER_STEP + 1}", "muted"))
            for question in self.questions[start:start + QUESTIONS_PER_STEP]:
                heading = label(question["label"] + (" *" if question["required"] else ""))
                content.addWidget(heading)
                field = QTextEdit() if question["type"] == "long" else QLineEdit()
                if question["type"] == "long":
                    field.setMaximumHeight(80)
                elif question["type"] == "number":
                    field.setValidator(QRegularExpressionValidator(QRegularExpression("[0-9]*"), field))
                field.setPlaceholderText(question.get("hint", ""))
                content.addWidget(field)
            self.preview.addWidget(card)
        self.preview.addStretch()
