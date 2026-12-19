"""Shared mouse-wheel and popup behavior for the Windows interface."""
from PySide6.QtCore import QCoreApplication, QPoint, QSize, Qt
from PySide6.QtGui import QColor, QFontMetrics, QWheelEvent
from PySide6.QtWidgets import (
    QAbstractScrollArea, QCheckBox, QComboBox, QDateEdit, QDateTimeEdit, QDialog, QDialogButtonBox,
    QHBoxLayout, QLabel, QLineEdit, QListView, QListWidget, QListWidgetItem, QPushButton,
    QSizePolicy, QSpinBox, QVBoxLayout, QWidget,
)


def scroll_page(widget, event):
    outer = widget.parentWidget()
    while outer is not None and not isinstance(outer, QAbstractScrollArea):
        outer = outer.parentWidget()
    if outer is not None:
        point = event.globalPosition()
        target = outer.viewport()
        forwarded = QWheelEvent(target.mapFromGlobal(point), point, event.pixelDelta(), event.angleDelta(),
                                event.buttons(), event.modifiers(), event.phase(), event.inverted(),
                                event.source(), event.pointingDevice())
        QCoreApplication.sendEvent(target, forwarded)
    event.accept()


class PageSpinBox(QSpinBox):
    wheelEvent = scroll_page


class PageDateEdit(QDateEdit):
    wheelEvent = scroll_page


class PageDateTimeEdit(QDateTimeEdit):
    wheelEvent = scroll_page


LIST_STYLE = """
QListView { background: #202024; color: #f4f4f5; border: 1px solid #44444a; }
QListView::item { min-height: 24px; padding: 3px 7px; }
QListView::item:selected { background: #54212a; }
QScrollBar:vertical { width: 11px; background: #202024; margin: 0; }
QScrollBar::handle:vertical { background: #616167; border-radius: 5px; min-height: 25px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
"""


class ChoiceBox(QComboBox):
    wheelEvent = scroll_page

    def __init__(self):
        super().__init__()
        self.setStyleSheet("QComboBox { combobox-popup: 0; }")
        self.setMaxVisibleItems(12)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(8)
        self.setView(QListView(self))
        self.view().setStyleSheet(LIST_STYLE)

    def showPopup(self):
        screen = self.screen().availableGeometry()
        upper = self.mapToGlobal(QPoint(0, 0)).y() - screen.top()
        lower = screen.bottom() - self.mapToGlobal(QPoint(0, self.height())).y()
        self.setMaxVisibleItems(max(1, min(12, (max(upper, lower)-8)//30)))
        super().showPopup()
        popup = self.view().window()
        if popup is not self.window():
            width = min(popup.width(), screen.width())
            height = min(popup.height(), screen.height(), 390)
            popup.resize(width, height)
            popup.move(max(screen.left(), min(popup.x(), screen.right()-width+1)),
                       max(screen.top(), min(popup.y(), screen.bottom()-height+1)))


def fitted_dialog(parent, title, preferences, key, size=None):
    from PySide6.QtCore import QSize, QTimer
    from PySide6.QtWidgets import QDialog, QFormLayout, QLabel

    class FittedDialog(QDialog):
        allow_reject = None

        def reject(self):
            if self.allow_reject is None or self.allow_reject():
                super().reject()

        def showEvent(self, event):
            form = getattr(self, "content_form", None)
            if form:
                for row in range(form.rowCount()):
                    item = form.itemAt(row, QFormLayout.ItemRole.LabelRole)
                    if item and isinstance(item.widget(), QLabel):
                        item.widget().setWordWrap(True)
                        item.widget().setMaximumWidth(220)
            screen = parent.screen().availableGeometry()
            maximum = QSize(max(1,screen.width()-32), max(1,screen.height()-64))
            desired = preferences.value("dialogs/" + key, type=QSize)
            if desired is None or desired.isEmpty():
                if size:
                    desired = QSize(*size)
                else:
                    form = getattr(self, "content_form", None)
                    height = form.sizeHint().height() + 110 if form else self.sizeHint().height()
                    desired = QSize(680, max(280, height))
            self.setMinimumWidth(min(520, maximum.width()) if size else min(460, maximum.width()))
            def fit():
                if self.isVisible():
                    self.resize(desired.boundedTo(maximum))
                    self.move(screen.center()-self.rect().center())
            fit()
            super().showEvent(event)
            # Some platform plugins constrain geometry during the initial show.
            QTimer.singleShot(0, self, fit)

        def resizeEvent(self, event):
            form = getattr(self, "content_form", None)
            if form:
                mode = (QFormLayout.RowWrapPolicy.WrapAllRows if event.size().width() < 520 else
                        QFormLayout.RowWrapPolicy.WrapLongRows)
                form.setRowWrapPolicy(mode)
            super().resizeEvent(event)

    dialog = FittedDialog(parent)
    dialog.setWindowTitle(title)
    dialog.finished.connect(lambda _: preferences.setValue("dialogs/" + key, dialog.size()))
    return dialog


class MultiChoice(QWidget):
    """Compact selection field with an isolated, searchable editing dialog."""

    def __init__(self, names, selected=(), *, colors=None, details=None, avatars=None,
                 avatar_loader=None, title="Выбор ролей", noun="роли"):
        super().__init__()
        self.names = dict(names)
        self.selected = list(dict.fromkeys(selected))
        self.colors = colors or {}
        self.details = details or {}
        self.avatars = avatars or {}
        self.avatar_loader = avatar_loader
        self.title, self.noun = title, noun
        self.names.update({key: f"Недоступно · ID {key}" for key in self.selected if key not in self.names})
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.chips = QHBoxLayout()
        layout.addLayout(self.chips)
        button = QPushButton(f"Выбрать {noun} ▾")
        button.clicked.connect(self.edit)
        layout.addWidget(button)
        self.update_chips()

    def replace_options(self, names, colors):
        self.names = dict(names)
        self.names.update({key: f"Недоступно · ID {key}" for key in self.selected if key not in self.names})
        self.colors = dict(colors)
        self.update_chips()

    def add_selection(self, key):
        self.names.setdefault(key, f"Discord ID {key}")
        if key not in self.selected:
            self.selected.append(key)
            self.update_chips()

    def update_chips(self):
        while self.chips.count():
            item = self.chips.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for key in self.selected[:2]:
            name = self.names[key]
            button = QPushButton(self.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, 82) + " ×")
            button.setToolTip(name)
            button.setAccessibleName("Убрать " + name)
            button.clicked.connect(lambda _checked=False, identifier=key: self.remove_selection(identifier))
            self.chips.addWidget(button)
        if len(self.selected) > 2:
            counter = QPushButton(f"+{len(self.selected)-2}")
            counter.clicked.connect(self.edit)
            self.chips.addWidget(counter)
        self.chips.addStretch()

    def remove_selection(self, key):
        self.selected.remove(key)
        self.update_chips()

    def edit(self):
        dialog = QDialog(self)
        dialog.setWindowTitle(self.title)
        screen = self.screen().availableGeometry()
        width = min(680, screen.width()-32)
        row_height = max(30, QFontMetrics(self.font()).height()+10)
        dialog.resize(width, min(row_height*12+147, screen.height()-48))
        layout = QVBoxLayout(dialog)
        heading = QLabel(self.title, objectName="title")
        layout.addWidget(heading)
        search = QLineEdit()
        search.setPlaceholderText(f"Поиск · {self.noun}")
        layout.addWidget(search)
        count = QLabel()
        count.setWordWrap(True)
        layout.addWidget(count)
        selected_text=QLabel()
        selected_text.setWordWrap(True)
        selected_text.setTextFormat(Qt.TextFormat.PlainText)
        selected_text.setMaximumHeight(row_height*2)
        layout.addWidget(selected_text)
        items = QListWidget()
        items.setStyleSheet(LIST_STYLE)
        items.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        layout.addWidget(items, 1)
        checks = {}
        for key, name in self.names.items():
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, key)
            item.setData(Qt.ItemDataRole.AccessibleTextRole, name)
            items.addItem(item)
            row = QWidget()
            cells = QHBoxLayout(row)
            cells.setContentsMargins(7, 1, 4, 1)
            check = checks[key] = QCheckBox()
            check.setAccessibleName(name)
            check.setStyleSheet("""
                QCheckBox::indicator { width: 13px; height: 13px; border: 1px solid #777783; border-radius: 3px; }
                QCheckBox::indicator:checked { background: #e7485d; border: 1px solid #fb7c8c; }
            """)
            check.setChecked(key in self.selected)
            cells.addWidget(check)
            if self.avatar_loader:
                avatar = QLabel(name[:1], objectName="avatar")
                avatar.setFixedSize(32, 32)
                avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
                cells.addWidget(avatar)
                self.avatar_loader(avatar, self.avatars.get(key, ""))
            text = QLabel(name + (f" · {self.details[key]}" if key in self.details else ""))
            text.setTextFormat(Qt.TextFormat.PlainText)
            text.setWordWrap(True)
            text.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            if key in self.colors and QColor(self.colors[key]).isValid():
                text.setStyleSheet(f"color: {QColor(self.colors[key]).name()};")
            cells.addWidget(text, 1)
            item.setSizeHint(QSize(1, max(row_height, text.heightForWidth(max(90,width-105))+4)))
            items.setItemWidget(item, row)

        def checked():
            return [key for key, check in checks.items() if check.isChecked()]

        def filter_rows(term):
            query = term.strip().casefold()
            for index in range(items.count()):
                item = items.item(index)
                key = item.data(Qt.ItemDataRole.UserRole)
                item.setHidden(query not in f"{self.names[key]} {self.details.get(key, '')} {key}".casefold())

        def update_count():
            chosen=checked()
            unavailable=[key for key in chosen if self.names[key].startswith("Недоступно · ID ")]
            count.setText(f"Выбрано: {len(chosen)}" + (f" · недоступно: {len(unavailable)}" if unavailable else ""))
            summary=", ".join(self.names[key] for key in chosen)
            selected_text.setText(selected_text.fontMetrics().elidedText(summary,Qt.TextElideMode.ElideRight,max(100,width-55)))
            selected_text.setToolTip(summary)
            selected_text.setVisible(bool(summary))

        def clear_all():
            for check in checks.values():
                check.setChecked(False)

        controls = QDialogButtonBox()
        controls.addButton("Очистить", QDialogButtonBox.ButtonRole.ResetRole).clicked.connect(clear_all)
        controls.addButton("Отмена", QDialogButtonBox.ButtonRole.RejectRole)
        apply = controls.addButton("Применить", QDialogButtonBox.ButtonRole.AcceptRole)
        apply.setObjectName("primary")
        controls.accepted.connect(dialog.accept)
        controls.rejected.connect(dialog.reject)
        layout.addWidget(controls)
        search.textChanged.connect(filter_rows)
        for check in checks.values():
            check.toggled.connect(update_count)
        items.itemClicked.connect(lambda item: checks[item.data(Qt.ItemDataRole.UserRole)].toggle())
        update_count()
        search.setFocus()
        if dialog.exec():
            self.selected = checked()
            self.update_chips()
