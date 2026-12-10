"""Small RedDash charts shared by recruiter and caller detail views."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import QLabel, QWidget


class RoundAvatar(QLabel):
    def setPixmap(self, source):
        if source.isNull():
            return
        from PySide6.QtGui import QPainterPath
        target = QPixmap(40, 40)
        target.fill(Qt.GlobalColor.transparent)
        with QPainter(target) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            clip = QPainterPath()
            clip.addEllipse(QRectF(0, 0, 40, 40))
            painter.setClipPath(clip)
            scaled = source.scaled(40, 40, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                   Qt.TransformationMode.SmoothTransformation)
            painter.drawPixmap((40-scaled.width())//2, (40-scaled.height())//2, scaled)
        super().setPixmap(target)


class CompactTrend(QWidget):
    def __init__(self, entries, *, percent=False):
        super().__init__()
        self.entries = entries[-6:]
        self.percent = percent
        self.setMinimumHeight(139)
        self.setMaximumHeight(154)
        self.setAccessibleName("Явка по мероприятиям" if percent else "Решения по дням")

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QColor("#aaa9b5"))
            if not self.entries:
                painter.drawText(8, 24, "Нет подтверждённых данных за период")
                return
            scale = 100 if self.percent else max(4, max(value for _, value in self.entries))
            floor = self.height()-39
            top = 17
            for index in range(5):
                value = round(scale*index/4)
                y = floor-(floor-top)*index/4
                painter.setPen(QColor("#393947"))
                painter.drawLine(QPointF(42, y), QPointF(self.width()-8, y))
                painter.setPen(QColor("#aaa9b5"))
                painter.drawText(QPointF(3, y+4), f"{value}{'%' if self.percent else ''}")
            step = (self.width()-50)/len(self.entries)
            for index, (caption, value) in enumerate(self.entries):
                x = 43+step*(index+.5)
                bar = (floor-top)*value/scale
                width = min(24, step/2)
                painter.fillRect(QRectF(x-width/2, floor-bar, width, bar), QColor("#fc4c67"))
                painter.setPen(QColor("#f4f1f5"))
                display = f"{value:.0f}%" if self.percent else str(value)
                align = Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter
                painter.drawText(QRectF(x-step/2, floor-bar-16, step, 15), align, display)
                painter.drawText(QRectF(x-step/2, floor+3, step, 33), align, caption)
