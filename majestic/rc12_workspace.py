"""Native controls shared by the Rev2 work areas."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QBoxLayout, QFormLayout, QFrame, QLayout, QSizePolicy, QVBoxLayout, QWidget


class Columns(QWidget):
    def __init__(self, parent, *, breakpoint=740, spacing=14):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        self.breakpoint = breakpoint
        self.columns = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self.columns.setContentsMargins(0, 0, 0, 0)
        self.columns.setSpacing(spacing)
        self.columns.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        parent.addWidget(self)

    def add(self, title, stretch=1, *, card=True):
        from .ui import label

        container = QFrame(objectName="card") if card else QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(*((14, 12, 14, 12) if card else (0, 0, 0, 0)))
        layout.setSpacing(8)
        if title:
            layout.addWidget(label(title, "title"))
        self.columns.addWidget(container, stretch, Qt.AlignmentFlag.AlignTop)
        return layout

    def resizeEvent(self, event):
        direction = QBoxLayout.Direction.LeftToRight
        if event.size().width() < self.breakpoint:
            direction = QBoxLayout.Direction.TopToBottom
        self.columns.setDirection(direction)
        super().resizeEvent(event)


def form_for(layout):
    fields = QFormLayout()
    fields.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
    fields.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    fields.setSpacing(8)
    layout.addLayout(fields)
    return fields


class WorkArea(QWidget):
    """Owns inline controls and their draft lifetime for one route and guild."""
    def __init__(self, window, layout, title=""):
        super().__init__()
        self.window = window
        self.guild = window.current_guild()
        self.scope = window.rc12_section, window.rc12_tab
        self.generation = window.rc12_workspace_generation
        self.layout_box = QVBoxLayout(self)
        self.layout_box.setContentsMargins(0, 0, 0, 0)
        self.layout_box.setSpacing(12)
        self.changed = None
        self.save = None
        self.settings_action = None
        self.shared_actions = False
        self.disposed = False
        self.pending = False
        layout.addWidget(self)
        if title:
            from .ui import label
            self.layout_box.addWidget(label(title, "title"))

    @property
    def active(self):
        from shiboken6 import isValid

        return (isValid(self) and not self.disposed and self.window.rc12_workspace_generation == self.generation
                and self.window.current_guild() == self.guild
                and (self.window.rc12_section, self.window.rc12_tab) == self.scope)

    def guard(self, changed, save):
        self.changed, self.save = changed, save
        if self not in self.window.rc12_form_guards:
            self.window.rc12_form_guards.append(self)

def guarded(area, callback):
    def complete(*args):
        if area is None or area.active:
            callback(*args)
    return complete
