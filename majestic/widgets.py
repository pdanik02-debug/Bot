"""Shared mouse-wheel and popup behavior for the Windows interface."""
from PySide6.QtCore import QEvent, QObject, QPoint, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import (
    QAbstractScrollArea, QAbstractSlider, QAbstractSpinBox, QComboBox, QListView, QScrollBar,
)


class WheelGuard(QObject):
    def eventFilter(self, widget, event):
        if event.type() != QEvent.Type.Wheel:
            return False
        current = widget
        while current is not None:
            if not hasattr(current, "parentWidget"):
                return False
            if isinstance(current, QAbstractScrollArea):
                return False  # An open popup has its own independently scrollable list.
            if isinstance(current, (QComboBox, QAbstractSpinBox, QAbstractSlider)) and not isinstance(current, QScrollBar):
                outer = current.parentWidget()
                while outer is not None and not isinstance(outer, QAbstractScrollArea):
                    outer = outer.parentWidget()
                if outer is not None:
                    point = event.globalPosition()
                    target = outer.viewport()
                    forwarded = QWheelEvent(target.mapFromGlobal(point), point, event.pixelDelta(), event.angleDelta(),
                                            event.buttons(), event.modifiers(), event.phase(), event.inverted(),
                                            event.source(), event.pointingDevice())
                    from PySide6.QtCore import QCoreApplication
                    QCoreApplication.sendEvent(target, forwarded)
                event.accept()
                return True
            current = current.parentWidget()
        return False


def install_wheel_guard(app):
    if not hasattr(app, "cramer_wheel_guard"):
        app.cramer_wheel_guard = WheelGuard(app)
        app.installEventFilter(app.cramer_wheel_guard)


LIST_STYLE = """
QListView { background: #202024; color: #f4f4f5; border: 1px solid #44444a; }
QListView::item { min-height: 24px; padding: 3px 7px; }
QListView::item:selected { background: #54212a; }
QScrollBar:vertical { width: 11px; background: #202024; margin: 0; }
QScrollBar::handle:vertical { background: #616167; border-radius: 5px; min-height: 25px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
"""


class ChoiceBox(QComboBox):
    def __init__(self):
        super().__init__()
        self.setStyleSheet("QComboBox { combobox-popup: 0; }")
        self.setMaxVisibleItems(12)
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
    from PySide6.QtCore import QSize
    from PySide6.QtWidgets import QDialog

    class FittedDialog(QDialog):
        def showEvent(self, event):
            screen = parent.screen().availableGeometry()
            maximum = QSize(max(1,screen.width()-32), max(1,screen.height()-64))
            desired = preferences.value("dialogs/" + key, type=QSize)
            if not desired.isValid():
                if size:
                    desired = QSize(*size)
                else:
                    form = getattr(self, "content_form", None)
                    height = form.sizeHint().height() + 110 if form else self.sizeHint().height()
                    desired = QSize(680, max(280, height))
            self.resize(desired.boundedTo(maximum))
            self.move(screen.center()-self.rect().center())
            super().showEvent(event)

    dialog = FittedDialog(parent)
    dialog.setWindowTitle(title)
    dialog.finished.connect(lambda _: preferences.setValue("dialogs/" + key, dialog.size()))
    return dialog
