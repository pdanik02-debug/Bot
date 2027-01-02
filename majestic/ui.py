"""Cramer Helper desktop presentation."""
import asyncio
import calendar
import csv
import json
import re
import sys
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.request import urlopen
from zoneinfo import ZoneInfo

from PySide6.QtCore import QDate, QDateTime, QEvent, QObject, QPoint, QProcess, QSettings, QSize, QSignalBlocker, Qt, QTimeZone, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QKeySequence, QPainter, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication, QCalendarWidget, QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox,
    QFileDialog, QFormLayout, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QInputDialog, QLabel,
    QLayout, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox, QProgressBar, QPushButton,
    QScrollArea, QSizePolicy, QSpinBox, QStackedWidget, QStyle, QSystemTrayIcon, QTableWidget, QTableWidgetItem, QTabWidget, QTextEdit,
    QVBoxLayout, QWidget,
)

from .persistence import save_preferences
from .app import SERVICE, VERSION, Window as BaseWindow
from .widgets import ChoiceBox, MultiChoice, LIST_STYLE, PageDateEdit, PageDateTimeEdit, PageSpinBox, fitted_dialog
from .bot import STATES
from .workspace import attendance_rate, date_bounds, month_window, percentage
from .service_ui import ServicePages
from .remote_desktop import RemoteActions, RemoteDesktop, RemoteStore, cache_render
from .family_ui import FAMILY, FamilyPage, family_members
from .capt_ui import CaptPages
from .payout_ui import PayoutPages
from .statistics_ui import StatisticsPages

PAGES = ("Главная", "Сборы", "Календарь", "Состав семьи", "Коллеры",
         "Статистика", "Шаблоны", "Каналы и права", "Оформление", "Подключения",
         "Настройки", "Журнал действий", "Рекрутинг", "Финансы", "Центр настроек", "Диагностика", "Управление данными", "История")
NAVIGATION = {
    "Главная": ("Главная",),
    "Мероприятия": ("Сборы", "Календарь", "Шаблоны", "История"),
    "Состав семьи": ("Состав семьи",),
    "Рекрутинг": ("Рекрутинг",),
    "Финансы": ("Финансы",),
    "Статистика": ("Статистика", "Коллеры"),
    "Настройки": ("Центр настроек", "Подключения", "Каналы и права", "Оформление", "Настройки", "Диагностика", "Журнал действий", "Управление данными"),
}
MONTHS = ("Январь", "Февраль", "Март", "Апрель", "Май", "Июнь", "Июль", "Август",
          "Сентябрь", "Октябрь", "Ноябрь", "Декабрь")
CHANNEL_KEYS = {"public": "Канал обычных сборов", "capt": "Канал каптов", "control": "Канал коллеров", "history": "История",
                "stats": "Статистика", "dashboard": "Канал Family Hub", "audit": "Журнал", "voice": "Войс обычных сборов", "capt_voice": "Войс каптов"}
ROLE_KEYS = {"family": "Участники семьи", "notify": "Уведомления обычных сборов", "capt_notify": "Уведомления каптов", "statistics": "Роли статистики", "caller": "Коллеры", "lead": "Руководство", "admin": "Администраторы"}
STYLE = """
QWidget { background: #0D0E17; color: #F4F4FF; font: 13px 'Segoe UI'; }
QWidget#sidebar { background: #131523; border-right: 1px solid #2A2C45; }
QWidget#topbar { background: #131523; border-bottom: 1px solid #2A2C45; }
QListWidget#navigation { background: transparent; border: 0; outline: 0; padding: 5px 0; }
QListWidget#navigation::item { padding: 6px 10px; margin: 1px 0; border-radius: 8px; color: #CFD1EB; }
QListWidget#navigation::item:hover { background: #292945; }
QListWidget#navigation::item:selected { background: #5231B7; color: #C6B9FF; font-weight: bold; }
QLabel, QCheckBox { background: transparent; }
QListWidget#navigation::item:selected { color: white; }
QFrame#card:hover { border-color: #544D80; }

QFrame#card > QPushButton, QWidget#sidebar > QPushButton { background-color: #22243A; }
QFrame#card > QPushButton#primary { background-color: #6741D9; }
QFrame#card > QPushButton:hover { background-color: #423775; }
QFrame#card > QLineEdit, QFrame#card > QComboBox, QWidget#sidebar > QComboBox { background-color: #22243A; }
QLabel#heading { font-size: 24px; font-weight: bold; color: #F4F4FF; }
QLabel#brand { font-size: 18px; font-weight: bold; color: #F4F4FF; }
QLabel#title { font-size: 16px; font-weight: bold; }
QLabel#metric { color: #BAA5FF; font-size: 28px; font-weight: bold; }
QLabel#muted { color: #B9BDD4; }
QLabel#eyebrow { color:#B9BDD4; font-size: 11px; font-weight:bold; }
QCheckBox::indicator:unchecked { background: #22243A; border: 1px solid #767A9A; border-radius: 3px; }
QCheckBox::indicator:checked { background-color: #6741D9; }
QCheckBox:disabled { color: #9497B0; }
QTabBar::tab { border: 0; }
QLabel#avatar { background: #3c3c45; color: #BAA5FF; border-radius: 20px; font-weight: bold; }
QFrame#card { background: #181A29; border: 1px solid #343754; border-radius: 9px; }
QPushButton { background: #22243A; border: 1px solid #343754; border-radius: 8px; padding: 7px 13px; }
QPushButton:hover { background: #353858; }
QPushButton#primary { background: #6741D9; border-color: #6741D9; color: #FFFFFF; font-weight: bold; }
QPushButton#primary:hover { background: #7954ED; }
QPushButton#day { background: #181A29; text-align: left; }
QPushButton#selectedDay { background: #5332B8; text-align: left; }
QPushButton:focus, QLineEdit:focus, QComboBox:focus { border: 1px solid #C6B9FF; }
QPushButton:disabled, QPushButton#primary:disabled { background: #292945; color: #8c8b99; border-color:#343754; }
QLineEdit, QComboBox, QDateEdit, QDateTimeEdit, QSpinBox, QTextEdit {
 background: #22243A; border: 1px solid #343754; border-radius: 8px; padding: 7px 10px;
}
QTableWidget { background: #181A29; alternate-background-color: #22243A; gridline-color: #32323c; selection-background-color: #473578; border: 0; }
QHeaderView::section { background: #21233A; color: #CFD1EB; padding: 8px 6px; border: 0; }
QScrollArea { border: 0; }
QScrollBar:vertical { width: 9px; background: #131523; margin: 0; }
QScrollBar::handle:vertical { background: #565666; border-radius: 4px; min-height: 25px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QProgressBar { border: 0; background: #44444c; border-radius: 4px; }
QProgressBar::chunk { background: #BAA5FF; border-radius: 4px; }
QTabWidget::pane { border: 0; }
QTabBar::tab { background: #22243A; padding: 8px 16px; margin-right: 6px; border-radius: 7px; }
QTabBar::tab:selected { background: #5231B7; color: #C6B9FF; }
QTabBar#routeTabs::tab { margin: 6px 3px; background: transparent; border-radius: 0; }
QTabBar#routeTabs::tab:selected { border-bottom:2px solid #926CFF; color:#F4F4FF; background:#181A29; }
QTabBar#routeTabs::tab:focus { border-bottom:2px solid #C6B9FF; }
QListWidget#navigation::item:focus, QTableWidget::item:focus { border:1px solid #C6B9FF; }
QCheckBox:focus, QTextEdit:focus, QDateEdit:focus, QDateTimeEdit:focus, QSpinBox:focus { border:1px solid #C6B9FF; }
QToolTip { color: #F4F4FF; background: #262631; border: 1px solid #434353; padding: 5px; }
"""


def label(text, role=None):
    item = QLabel(str(text))
    item.setTextFormat(Qt.TextFormat.PlainText)
    if role:
        item.setObjectName(role)
    item.setWordWrap(True)
    return item


def frame(horizontal=False):
    widget = QFrame()
    widget.setObjectName("card")
    box = QHBoxLayout(widget) if horizontal else QVBoxLayout(widget)
    box.setContentsMargins(16, 13, 16, 13)
    box.setSpacing(6)
    return widget, box


def horizontal(parent):
    layout = QHBoxLayout()
    layout.setSpacing(12)
    parent.addLayout(layout)
    return layout


def wrap(page):
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setObjectName("work-scroll")
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    body = QWidget()
    box = QVBoxLayout(body)
    box.setContentsMargins(22, 8, 22, 18)
    box.setSpacing(14)
    box.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
    area.setWidget(body)
    page.addWidget(area)
    return box


def clear(layout):
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().hide()
            item.widget().deleteLater()
        elif item.layout():
            clear(item.layout())


class _EventRosterFit(QObject):
    """Keep the first view of the regular roster aligned to complete rows."""
    def __init__(self, dialog, table):
        super().__init__(table)
        self.table = table
        self.area = dialog.findChild(QScrollArea, "dialog-scroll")
        self.timer = QTimer(self, singleShot=True)
        self.timer.timeout.connect(self.fit)
        self.area.viewport().installEventFilter(self)
        table.installEventFilter(self)
        table.horizontalHeader().geometriesChanged.connect(self.schedule)
        self.schedule()

    def schedule(self):
        self.timer.start(0)

    def eventFilter(self, widget, event):
        if event.type() in (QEvent.Type.Show, QEvent.Type.Resize, QEvent.Type.Move):
            self.schedule()
        return False

    def fit(self):
        table = self.table
        if not table.isVisible():
            return
        content = self.area.widget()
        top = table.mapTo(content, QPoint()).y()
        frame = 2 * table.frameWidth() + table.horizontalHeader().height()
        available = self.area.viewport().height() - top - content.layout().contentsMargins().bottom()
        row = table.verticalHeader().defaultSectionSize()
        count = min(6, table.rowCount())
        # On short screens scroll the whole form, keeping a usable table.
        if available >= frame + row:
            count = min(count, (available - frame) // row)
        height = frame + count * row
        if table.height() != height or table.minimumHeight() != height:
            table.setFixedHeight(height)


class ClickableCard(QFrame):
    def __init__(self, action):
        super().__init__()
        self.action = action
        if action:
            self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mouseReleaseEvent(self, event):
        if self.action and event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.action()
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if self.action and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.action()
            event.accept()
        else:
            super().keyPressEvent(event)


class Bars(QWidget):
    def __init__(self):
        super().__init__()
        self.data = []
        self.counts = False
        self.setMinimumHeight(195)

    def set_data(self, data, *, counts=False):
        self.data = data[-14:]
        self.counts = counts
        fmt = "d" if counts else ".0%"
        self.setAccessibleName("График: " + ", ".join(f"{key} {value:{fmt}}" for key, value in self.data))
        self.update()

    def paintEvent(self, _event):
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QColor("#a1a1aa"))
            if not self.data:
                painter.drawText(4, 38, "Нет данных за выбранный период")
                return
            max_count = max(value for _,value in self.data)
            step = max(1,(max_count+3)//4) if self.counts else .25
            scale = 4*step
            left, top, floor = 46, 22, self.height()-32
            column = (self.width()-left-8)/len(self.data)
            for tick in range(5):
                number = tick*step
                y = floor-(floor-top)*tick/4
                painter.setPen(QColor("#343944"))
                painter.drawLine(left,round(y),self.width()-8,round(y))
                painter.setPen(QColor("#a1a1aa"))
                painter.drawText(4,round(y)+4,str(number) if self.counts else f"{number:.0%}")
            width = min(25,max(3,int(column*.52)))
            for index,(caption,value) in enumerate(self.data):
                center = left+column*(index+.5)
                height = round((floor-top)*value/scale)
                if height:
                    painter.setBrush(QColor("#916BFF"))
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.drawRoundedRect(round(center-width/2),floor-height,width,height,3,3)
                painter.setPen(QColor("#c7c5d0"))
                value_label = str(value) if self.counts else f"{value:.0%}"
                painter.drawText(round(center-painter.fontMetrics().horizontalAdvance(value_label)/2),floor-height-5,value_label)
                if column >= 39 or index%2==0:
                    painter.drawText(round(center-painter.fontMetrics().horizontalAdvance(caption)/2),floor+20,caption)



from .rc12_ui import RC12Pages
from .navigation import CAPTION, DESTINATIONS, GROUPS, ICONS, PARENT, SETTINGS, location
from .rc12_navigation import SECTIONS, INDEX, EXTRA_PAGES, icon as navigation_icon

PAGES += EXTRA_PAGES


class GarpiWindow(RC12Pages, RemoteDesktop, StatisticsPages, PayoutPages, CaptPages, FamilyPage, ServicePages, BaseWindow):
    def __init__(self, store, directory, *, smoke=False, test_profile=None):
        QMainWindow.__init__(self)
        self.smoke = smoke
        self.test_profile = test_profile
        self.store, self.directory = store, directory
        self.worker = self.job = None
        self.restart = self.exit_requested = False
        self.status, self.telegram_status = "Остановлен", "Не подключён"
        self.preferences = (QSettings(str(directory / "test-settings.ini"), QSettings.Format.IniFormat)
                            if smoke or test_profile else QSettings("Majestic", "FamilyControl"))
        self.inventory = {}
        self.inventory_revision = 0
        self.inventory_retry = QTimer(self, interval=250, singleShot=True)
        self.inventory_retry.timeout.connect(lambda: self.load_inventory(quiet=True))
        self.inventory_periodic = QTimer(self, interval=300_000)
        self.inventory_periodic.timeout.connect(lambda: self.status == "Подключён" and self.load_inventory(quiet=True))
        if not smoke:
            self.inventory_periodic.start()
        self.selected = self.preferences.value("selected_guild", 0, type=int)
        self.month = date.today().replace(day=1)
        self.day = date.today()
        self.filters = {}
        self.avatar_cache = {}
        self.avatar_pending = {}
        self.profile_key = None
        self.setWindowTitle(f"{SERVICE} · TEST" if test_profile else SERVICE)
        screen=self.screen().availableGeometry()
        self.setMinimumSize(min(600,screen.width()-20),min(340,screen.height()-40))
        self.resize(min(1100,screen.width()-20),min(800,screen.height()-50))
        if restored:=self.preferences.value("window/geometry"):
            self.restoreGeometry(restored)
        icon = QIcon(str(Path(__file__).resolve().parent / "assets" / "cramer.ico"))
        self.setWindowIcon(icon)
        QApplication.instance().setWindowIcon(icon)
        root = QWidget()
        shell = QHBoxLayout(root)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)

        sidebar = self.main_sidebar = QWidget()
        self.last_workspace_page="Сборы"
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(228)
        self.rc12_collapsed=self.preferences.value("rc12/sidebar_collapsed",False,type=bool)
        menu = QVBoxLayout(sidebar)
        menu.setContentsMargins(12,14,12,12)
        menu.setSpacing(7)
        brand=horizontal(menu)
        self.rc12_brand=label("Cramer Helper","brand")
        brand.addWidget(self.rc12_brand,1)
        collapse=self.button("≡",self.toggle_rc12_sidebar)
        collapse.setAccessibleName("Свернуть или раскрыть меню")
        collapse.setFixedWidth(36)
        brand.addWidget(collapse)
        self.rc12_server_hint=label("Сервер Discord","eyebrow")
        menu.addWidget(self.rc12_server_hint)
        self.server = self.combo([])
        self.server.setAccessibleName("Сервер Discord")
        self.rc12_server_menu=menu
        menu.addWidget(self.server)
        self.server.currentIndexChanged.connect(self.select_server)
        self.nav = QListWidget()
        self.nav.setObjectName("navigation")
        self.nav.setAccessibleName("Основные разделы")
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.rc12_nav_items={}
        self.rc12_nav_labels=[]
        for section in DESTINATIONS:
            if section in GROUPS:
                name = GROUPS[section]
                heading=QListWidgetItem(name)
                heading.setForeground(QColor("#989FAB"))
                heading.setFlags(Qt.ItemFlag.NoItemFlags)
                heading.setSizeHint(QSize(100,27))
                self.nav.addItem(heading)
                self.rc12_nav_labels.append((name,heading))
            item=QListWidgetItem(navigation_icon(ICONS[section]),section)
            item.setData(Qt.ItemDataRole.UserRole,section)
            item.setData(Qt.ItemDataRole.AccessibleTextRole,section)
            self.nav.addItem(item)
            self.rc12_nav_items[section]=item
        menu.addWidget(self.nav, 1)
        self.rc12_connection_label=label("Discord · Остановлен","muted")
        self.rc12_owner_label=label("Доступ · Проверяется","eyebrow")
        menu.addWidget(self.rc12_connection_label)
        menu.addWidget(self.rc12_owner_label)
        shell.addWidget(sidebar)

        workspace = QWidget()
        workspace_layout = QVBoxLayout(workspace)
        workspace_layout.setContentsMargins(0, 0, 0, 0)
        workspace_layout.setSpacing(0)
        topbar = QWidget()
        topbar.setObjectName("topbar")
        topbar.setFixedHeight(54)
        top_layout = QHBoxLayout(topbar)
        self.rc12_top_layout=top_layout
        top_layout.setContentsMargins(18, 9, 20, 9)
        top_layout.setSpacing(12)
        self.global_search = QLineEdit()
        self.global_search.setMaximumWidth(440)
        self.global_search.setPlaceholderText("Раздел, участник или событие  ·  Ctrl+K")
        self.global_search.setAccessibleName("Глобальный поиск разделов")
        self.global_search.returnPressed.connect(self.find_page)
        self.rc12_breadcrumb=label("Рабочая область / Обзор","muted")
        top_layout.addWidget(self.rc12_breadcrumb,1)
        top_layout.addWidget(self.global_search,1)
        self.discord_badge = label(f"● Discord · {self.status}", "muted")
        self.telegram_badge = label(f"● Telegram · {self.telegram_status}", "muted")
        self.discord_badge.hide()
        self.telegram_badge.hide()
        workspace_layout.addWidget(topbar)
        self.settings_compact_menu=ChoiceBox()
        self.settings_compact_menu.setAccessibleName("Разделы настроек")
        self.settings_compact_menu.hide()
        workspace_layout.addWidget(self.settings_compact_menu)
        from PySide6.QtWidgets import QTabBar
        header=QWidget()
        self.rc12_header_layout=QHBoxLayout(header)
        self.rc12_header_layout.setContentsMargins(22,18,22,10)
        heading_box=QVBoxLayout()
        heading_box.setSpacing(4)
        self.rc12_heading=label("Обзор","heading")
        self.rc12_subtitle=label("","muted")
        heading_box.addWidget(self.rc12_heading)
        heading_box.addWidget(self.rc12_subtitle)
        self.rc12_header_layout.addLayout(heading_box,1)
        self.rc12_header_actions=QHBoxLayout()
        self.rc12_header_layout.addLayout(self.rc12_header_actions)
        workspace_layout.addWidget(header)
        self.settings_groups = QTabBar()
        self.settings_groups.setAccessibleName("Группы настроек")
        self.settings_groups.setExpanding(False)
        self.settings_groups.setUsesScrollButtons(True)
        for group in SETTINGS:
            self.settings_groups.addTab(group)
        self.settings_groups.currentChanged.connect(self.select_settings_group)
        workspace_layout.addWidget(self.settings_groups)
        self.rc12_tabbar=QTabBar()
        self.rc12_tabbar.setObjectName("routeTabs")
        self.rc12_tabbar.setAccessibleName("Вкладки выбранного раздела")
        self.rc12_tabbar.setUsesScrollButtons(True)
        self.rc12_tabbar.setExpanding(False)
        self.rc12_tabbar.currentChanged.connect(self.rc12_tab_selected)
        workspace_layout.addWidget(self.rc12_tabbar)

        self.stack = QStackedWidget()
        main_row=QHBoxLayout()
        main_row.setSpacing(0)
        workspace_layout.addLayout(main_row,1)
        self.settings_sidebar=QWidget()
        self.settings_sidebar.setObjectName("sidebar")
        self.settings_sidebar.setFixedWidth(150)
        self.settings_side_layout=QVBoxLayout(self.settings_sidebar)
        self.settings_side_layout.setContentsMargins(10,12,10,10)
        self.settings_sidebar.hide()
        main_row.addWidget(self.settings_sidebar)
        main_row.addWidget(self.stack,1)
        footer=QWidget(objectName="topbar")
        footer_layout=QHBoxLayout(footer)
        footer_layout.setContentsMargins(18,7,18,7)
        self.rc12_footer_status=label("Discord · Остановлен","muted")
        footer_layout.addWidget(self.rc12_footer_status,1)
        self.rc12_footer_actions=QHBoxLayout()
        footer_layout.addLayout(self.rc12_footer_actions)
        workspace_layout.addWidget(footer)
        shell.addWidget(workspace, 1)
        self.setCentralWidget(root)
        QShortcut(QKeySequence("Ctrl+K"), self, activated=self.global_search.setFocus)
        self.layouts = {}
        self.bodies = {}
        for page in PAGES:
            pane = QWidget()
            outer = QVBoxLayout(pane)
            outer.setContentsMargins(0, 0, 0, 0)
            box = wrap(outer)
            self.layouts[page] = box
            body = QVBoxLayout()
            body.setSpacing(12)
            box.addLayout(body)
            box.addStretch(1)
            self.bodies[page] = body
            self.stack.addWidget(pane)
        self.setup_home()
        for page in ("Сборы", "История", "Коллеры"):
            self.setup_list(page)
        self.setup_family_page()
        self.setup_calendar()
        self.setup_stats()
        self.setup_channels()
        self.setup_recruitment()
        self.setup_design()
        self.setup_connections()
        self.setup_remote_connection()
        self.setup_settings()
        self.setup_logs()
        self.setup_settings_center()
        self.setup_statistics_admin(self.bodies["Управление данными"])
        self.setup_finance_page()
        self.setup_diagnostics()
        self.rc12_event_index=PAGES.index("Редактор мероприятия")
        self.prepare_rc12_pages()
        self.receive_inventory([])
        from .rc12_workspace import Columns
        self.template_columns=Columns(self.bodies["Шаблоны"],breakpoint=670)
        self.template_groups={}
        for key,title in (("regular","Обычный сбор"),("capt","Капт")):
            items=QVBoxLayout()
            self.template_columns.add(title).addLayout(items)
            self.template_groups[key]=items
        self.tray = QSystemTrayIcon(icon, self)
        tray_menu = QMenu(self)
        tray_menu.addAction("Открыть", self.showNormal)
        tray_menu.addAction("Выход", self.quit_from_tray)
        self.tray.setContextMenu(tray_menu)
        self.tray.activated.connect(self.tray_clicked)
        if QSystemTrayIcon.isSystemTrayAvailable() and not smoke:
            self.tray.show()
        self.nav.currentRowChanged.connect(self.navigate)
        self.rc12_sidebar_layout()
        self.open_rc12_route("Обзор")
        self.timer = QTimer(self, interval=5000)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()
        if not smoke and sys.platform == "win32" and not self.preferences.value("remote_address", ""):
            if self.preferences.value("autostart_bot", False, type=bool):
                QTimer.singleShot(0, self.start_bot)
            elif not self.preferences.value("setup_shown", False, type=bool):
                QTimer.singleShot(0, self.first_run)
            self.daily_backup()

    def current_guild(self):
        if self.selected or self.inventory:
            return self.selected or next(iter(self.inventory), 0)
        guilds = self.store.cached("guild_ids") if isinstance(self.store, RemoteStore) else self.store.guild_ids()
        return next(iter(guilds),0)

    def zone(self):
        guild = self.current_guild()
        settings = self.store.cached("settings",guild) if isinstance(self.store,RemoteStore) else self.store.settings(guild)
        return ZoneInfo(settings["zone"])

    def local_date(self, stamp):
        return datetime.fromtimestamp(stamp, self.zone())

    def owner_access(self):
        return self.smoke or bool(self.status == "Подключён" and
                                  self.inventory.get(self.current_guild(), {}).get("owner_access"))

    def find_page(self):
        from .rc12_navigation import SEARCH
        query=self.global_search.text().strip().casefold()
        if not query:
            return
        for name, routes in DESTINATIONS.items():
            if name.casefold() == query:
                self.open_rc12_route(*routes[0])
                return
        matches=[]
        for section,tabs in SECTIONS.items():
            for index,tab in enumerate(tabs):
                search=" ".join((SEARCH.get((section,tab),""), PARENT[section,tab], CAPTION.get((section,tab),"")))
                if query in (section.casefold(),tab.casefold()):
                    matches.append((0 if index==0 else 1,section,tab))
                elif all(word in f"{section} {tab} {search}".casefold() for word in query.split()):
                    matches.append((2,section,tab))
        if matches:
            _,section,tab=min(matches,key=lambda item:item[0])
            self.open_rc12_route(section,tab)
            self.global_search.setToolTip(f"Открыт раздел: {section} / {tab}")
        else:
            guild = self.current_guild()
            if not guild:
                return self.statusBar().showMessage("Сначала выберите сервер.", 5000)
            def lookup():
                people = family_members(self.store.directory(guild), self.store.settings(guild), guild)
                events = self.store.event_cards(guild)
                member = any(query in str(row[key] or "").casefold() for row in people
                             for key in ("member", "static_id", "name", "nickname"))
                event = any(query in row["title"].casefold() and row["state"] == "active" for row in events)
                return member, event
            def found(result):
                if self.current_guild() != guild or self.global_search.text().strip().casefold() != query:
                    return
                member, event = result
                if member:
                    self.open_rc12_route("Состав семьи", "Все участники")
                    if (self.rc12_section, self.rc12_tab) == ("Состав семьи", "Все участники"):
                        self.family_role.setCurrentIndex(0)
                        self.filters[FAMILY]["search"].setText(query)
                elif event:
                    self.open_rc12_route("Мероприятия", "Все мероприятия")
                    if (self.rc12_section, self.rc12_tab) == ("Мероприятия", "Все мероприятия"):
                        self.reset_event_filters()
                        self.filters["Сборы"]["search"].setText(query)
                else:
                    self.statusBar().showMessage("Нет совпадений в доступных разделах, участниках и событиях.", 6000)
            self.load_dialog_data(lookup, found)

    def navigate(self,index):
        if index<0:
            return
        section=self.nav.item(index).data(Qt.ItemDataRole.UserRole)
        if section:
            self.open_rc12_route(*DESTINATIONS[section][0])

    def select_settings_group(self, index):
        if index >= 0:
            self.open_rc12_route(*SETTINGS[self.settings_groups.tabText(index)][0])

    def rc12_tab_selected(self,index):
        if index >= 0 and self.rc12_tabbar.tabData(index):
            self.open_rc12_route(*self.rc12_tabbar.tabData(index))

    def sync_navigation(self, section, tab):
        route = (section, tab)
        parent, group, targets = location(route)
        self.rc12_breadcrumb.setText("  /  ".join(dict.fromkeys(
            text for text in (parent, group, CAPTION.get(route, tab)) if text)))
        with QSignalBlocker(self.nav), QSignalBlocker(self.rc12_tabbar), QSignalBlocker(self.settings_groups):
            self.nav.setCurrentItem(self.rc12_nav_items[parent])
            self.settings_groups.setVisible(bool(group))
            if group:
                self.settings_groups.setCurrentIndex(list(SETTINGS).index(group))
            while self.rc12_tabbar.count():
                self.rc12_tabbar.removeTab(0)
            for entry in targets:
                index = self.rc12_tabbar.addTab(CAPTION.get(entry, entry[1]))
                self.rc12_tabbar.setTabData(index, entry)
            self.rc12_tabbar.setCurrentIndex(targets.index(route) if route in targets else -1)
            self.rc12_tabbar.setVisible(len(targets) > 1 and route in targets)

    def go(self,name):
        if name=="Настройки":
            return self.open_rc12_route("Автоматизация")
        if name=="Центр настроек":
            return self.open_rc12_route("Discord")
        if route:=INDEX.get(name):
            return self.open_rc12_route(*route)

    def apply_rc12_page(self,page,section,tab):
        protected=page in ("Каналы и права","Оформление","Финансы","Управление данными","Журнал действий",
                           "Ранги","Требования","Персонал","Операции с данными","Доступ к финансам","Полномочия")
        if protected and not self.owner_access():
            self.connection_status["Discord"].setText("Это действие доступно владельцу Cramer после подключения.")
            page="Подключения"
            section,tab="Discord","Подключение"
            self.rc12_section,self.rc12_tab=section,tab
        self.sync_navigation(section, tab)
        self.stack.setCurrentIndex(PAGES.index(page))
        self.rc12_route_header(section,tab)
        self.rc12_sidebar_layout()
        self.update_settings_navigation(False)

    def update_settings_navigation(self,in_settings=False):
        self.settings_sidebar.hide()
        self.settings_compact_menu.hide()
        self.layout_settings_cards()

    def setup_settings_center(self):
        body=self.bodies["Центр настроек"]
        overview=horizontal(body)
        self.settings_overview={}
        for key,title in (("discord","Discord"),("channels","Каналы"),("roles","Роли")):
            card,column=frame()
            column.addWidget(label(title,"muted"))
            self.settings_overview[key]=label("—","title")
            column.addWidget(self.settings_overview[key])
            overview.addWidget(card,1)
        panel,content=frame()
        content.addWidget(label("Подключение и доступ","title"))
        content.addWidget(label("Проверяйте подключение Discord и настраивайте права выбранного сервера.","muted"))
        row=horizontal(content)
        row.addWidget(self.button("Подключения",lambda:self.go("Подключения")))
        row.addWidget(self.button("Каналы и права",lambda:self.go("Каналы и права"),True))
        row.addStretch()
        body.addWidget(panel)
        sidebar=self.settings_side_layout
        sidebar.addWidget(label("Настройки","title"))
        sidebar.addWidget(self.button("‹ Все настройки",lambda:self.go("Центр настроек")))
        search=QLineEdit()
        search.setPlaceholderText("Поиск")
        search.setAccessibleName("Поиск по настройкам")
        sidebar.addWidget(search)
        self.settings_nav=QListWidget()
        self.settings_nav.setObjectName("navigation")
        self.settings_nav.setAccessibleName("Разделы настроек")
        self.settings_nav.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        actions={
            "Подключения":("Подключения",None), "Каналы и права":("Каналы и права",None),
            "Приоритеты":(None,self.rank_priorities), "Оформление":("Оформление",None),
            "Рекрутинг":(None,lambda:self.service_settings("recruitment")),
            "Финансы Discord":(None,lambda:self.service_settings("finance")),
            "Капты и финансы":(None,self.capt_settings), "Автоматизация":("Настройки",None),
            "Управление данными":("Управление данными",None), "Резервные копии":(None,self.backup_settings),
            "Диагностика":("Диагностика",None), "Журнал действий":("Журнал действий",None),
            "Приложение":(None,self.startup_settings),
        }
        for name,(page,_) in actions.items():
            item=QListWidgetItem(name)
            item.setData(Qt.ItemDataRole.UserRole,page)
            self.settings_nav.addItem(item)
        self.settings_compact_menu.addItems(["Разделы настроек",*actions])
        def open_item(item):
            if item:
                page,action=actions[item.text()]
                if page:
                    self.go(page)
                elif self.owner_access():
                    action()
                else:
                    self.warn("Действие доступно владельцу Cramer.")
        self.settings_nav.itemClicked.connect(open_item)
        self.settings_nav.itemActivated.connect(open_item)
        def open_category(index):
            if index:
                self.settings_compact_menu.setCurrentIndex(0)
                open_item(self.settings_nav.item(index-1))
        self.settings_compact_menu.activated.connect(open_category)
        def filter_settings(value):
            for index in range(self.settings_nav.count()):
                item=self.settings_nav.item(index)
                item.setHidden(value.casefold().strip() not in item.text().casefold())
        search.textChanged.connect(filter_settings)
        sidebar.addWidget(self.settings_nav,1)

    def setup_finance_page(self):
        from .rc12_workspace import Columns
        body = self.bodies["Финансы"]
        totals=horizontal(body)
        self.finance_numbers={}
        for key,title in (("accrued","Начислено по ведомостям"),("paid","Подтверждённые оплаты"),("reserved","К выплате по ведомостям")):
            card,box=frame()
            box.addWidget(label(title,"muted"))
            self.finance_numbers[key]=label("—","metric")
            box.addWidget(self.finance_numbers[key])
            totals.addWidget(card,1)
        self.finance_note=label("","muted")
        body.addWidget(self.finance_note)
        columns=Columns(body)
        list_box=columns.add("Начисления",3)
        actions=columns.add("Важные действия",2)
        self.finance_search = QLineEdit()
        self.finance_search.setPlaceholderText("Название или ID мероприятия")
        list_box.addWidget(self.finance_search)
        actions.addWidget(self.button("Ведомости",lambda:self.open_rc12_route("Финансы","Ведомости")))
        actions.addWidget(self.button("Ставки каптов",lambda:self.open_rc12_route("Финансы","Ставки каптов")))
        self.finance_obligations_button=self.button("Обязательства до сброса",lambda:self.open_rc12_route("Финансы","Обязательства"))
        actions.addWidget(self.finance_obligations_button)
        actions.addWidget(self.button("Настройки выплат Discord",lambda:self.open_rc12_route("Роли и права","Доступ к финансам")))
        actions.addWidget(self.button("Очистка финансов",lambda:self.open_rc12_route("Управление данными","Финансы")))
        self.finance_search.textChanged.connect(lambda _: self.turn_finance_page(0, reset=True))
        self.finance_list = QVBoxLayout()
        list_box.addLayout(self.finance_list)
        pages = horizontal(list_box)
        self.finance_page = 0
        self.finance_previous = self.button("Назад", lambda: self.turn_finance_page(-1))
        self.finance_next = self.button("Далее", lambda: self.turn_finance_page(1))
        self.finance_counter = label("", "muted")
        for widget in (self.finance_previous, self.finance_counter, self.finance_next):
            pages.addWidget(widget)
        pages.addStretch()

    def turn_finance_page(self, step, *, reset=False):
        self.finance_page = 0 if reset else max(0, self.finance_page + step)
        self.draw_finance_page()

    @cache_render
    def draw_finance_page(self):
        clear(self.finance_list)
        guild = self.current_guild()
        amounts=self.store.finance_overview(guild) if guild else {}
        for key,widget in self.finance_numbers.items():
            total=amounts.get(key)
            widget.setText(f"{total:,} $".replace(","," ") if total is not None else "—")
        self.finance_note.setText(f"Ведомости без рассчитанной суммы: {amounts['unpriced']}"
                                  if amounts.get("unpriced") else "")
        query = self.finance_search.text().strip()
        events=self.store.settlement_events(guild,self.finance_page*20,query)
        if not events and self.finance_page:
            self.finance_page=0
            events=self.store.settlement_events(guild,0,query)
        self.finance_counter.setText(f"Страница {self.finance_page+1}")
        self.finance_previous.setEnabled(self.finance_page>0)
        self.finance_next.setEnabled(len(events)>20)
        self.finance_obligations_button.setVisible(bool(self.store.settlement_events(guild,archived=True)))
        if events:
            visible=events[:20]
            self.finance_list.addWidget(self.detail_table(("Мероприятие","Дата и время",""),[
                (event["title"],self.local_date(event["starts"]).strftime("%d.%m.%Y %H:%M"),
                 self.button("Открыть",lambda number=event["id"]:self.mp_settlement(guild,number))) for event in visible],
                 accessible_name="Начисления",open_row=lambda i:self.mp_settlement(guild,visible[i]["id"])))
        if not events:
            self.finance_list.addWidget(label("Завершённых мероприятий без ведомости пока нет.","muted"))

    def finance_obligations(self,page=0,*,area=None):
        from .rc12_workspace import form_for, guarded
        from .rc12_ui import panel
        guild=self.current_guild()
        if not guild:
            if area is not None:
                area.layout_box.addWidget(label("Выберите сервер Discord.","muted"))
            return
        def show(rows):
            if area is None:
                dialog,form=self.form_dialog("Обязательства до сброса",size=(660,480))
            else:
                dialog=None
                clear(area.layout_box)
                form=form_for(panel(area.layout_box,"Обязательства"))
            if not rows:
                form.addRow(label("Сохранённых обязательств пока нет.","muted"))
            else:
                form.addRow(self.detail_table(("Мероприятие","Дата и время"),[
                    (row["title"],self.local_date(row["starts"]).strftime("%d.%m.%Y %H:%M")) for row in rows[:20]],
                    accessible_name="Сохранённые обязательства",
                    open_row=lambda i:self.mp_settlement(guild,rows[i]["id"],archived=True)))
            def change(step):
                if dialog is not None:
                    dialog.accept()
                self.finance_obligations(page+step,area=area)
            if page:
                form.addRow(self.button("Предыдущая страница",lambda:change(-1)))
            if len(rows)>20:
                form.addRow(self.button("Следующая страница",lambda:change(1)))
            if dialog is not None:
                dialog.exec()
        self.read_for_dialog("settlement_events",(guild,page*20),{"archived":True},guarded(area,show))

    def finance_history_dialog(self,page=0,*,area=None,due=None):
        from .rc12_workspace import guarded
        guild=self.current_guild()
        if guild:
            if due is None:
                due = getattr(self, "show_due_payments", False)
            if due and isinstance(self.store, RemoteStore) and "v42-ledger-filter" not in self.remote_capabilities:
                area.layout_box.addWidget(label("Сервер поддерживает только полную историю ведомостей.", "muted"))
                area.layout_box.addWidget(self.button("Все ведомости", lambda: self.finance_history_dialog(area=area, due=False)))
                return
            self.read_for_dialog("finance_history",(guild,page),{"due":True} if due else {},
                                 guarded(area,lambda rows:self.draw_finance_history(guild,page,rows,area=area,due=due)))
        elif area is not None:
            area.layout_box.addWidget(label("Выберите сервер Discord.","muted"))

    def draw_finance_history(self,guild,page,rows,*,area=None,due=False):
        from .finance_rc4 import LABELS
        from .rc12_workspace import Columns,form_for
        types={"event":"МП","capt":"Капты","calculator":"Калькулятор","bonus":"Премия","contract":"Контракт"}
        if area is None:
            dialog,form=self.form_dialog("История выплат",size=(780,565))
        else:
            dialog=None
            clear(area.layout_box)
            columns=Columns(area.layout_box)
            form=form_for(columns.add("К выплате" if due else "Ведомости",3))
            form.addRow(self.button("Все ведомости" if due else "Только к выплате",
                                    lambda: self.finance_history_dialog(area=area, due=not due)))
            next_actions=columns.add("Важные действия",2)
            next_actions.addWidget(self.button("Ставки каптов",lambda:self.open_rc12_route("Финансы","Ставки каптов")))
            next_actions.addWidget(self.button("Обязательства",lambda:self.open_rc12_route("Финансы","Обязательства")))
            next_actions.addWidget(self.button("Очистка финансов",lambda:self.open_rc12_route("Управление данными","Финансы")))
        def open_row(index):
            row=rows[index]
            source,number=row["source"],row["number"]
            if source=="event":
                self.read_for_dialog("settlement",(guild,number),{},lambda item:self.mp_settlement_item(guild,item))
            elif source=="capt":
                self.capt_sheet_dialog(guild,number)
            elif source=="calculator":
                self.payout_item(guild,number)
            else:
                def download(data):
                    path,_=QFileDialog.getSaveFileName(dialog or area,"Сохранить TXT","payment.txt","Текст (*.txt)")
                    if path:
                        try:
                            with open(path,"xb") as target:
                                target.write(data.encode("utf-8"))
                        except OSError:
                            self.warn("Файл недоступен. Выберите другое имя.")
                self.read_for_dialog("legacy_finance_file",(guild,source,number,row["revision"]),{},download)
        if rows:
            form.addRow(self.detail_table(("Выплата","Тип","Дата","Сумма","Статус"),[
                (row["title"],types[row["source"]],self.local_date(row["stamp"]).strftime("%d.%m.%Y %H:%M"),
                 f"{row['amount']:,} $" if row["amount"] is not None else "TXT без суммы",
                 LABELS.get(row["state"],row["state"])) for row in rows[:12]],
                accessible_name="История выплат",open_row=open_row))
        else:
            form.addRow(label("Записей пока нет.","muted"))
        def change(step):
            if dialog is not None:
                dialog.accept()
            self.finance_history_dialog(page+step,area=area,due=due)
        for title,delta,enabled in (("Предыдущая",-1,page>0),("Следующая",1,len(rows)>12)):
            if enabled:
                form.addRow(self.button(title,lambda step=delta:change(step)))
        if dialog is not None:
            form.addRow(self.button("Закрыть",dialog.accept))
            dialog.exec()

    def mp_settlement(self,guild,event,data=None,*,archived=False):
        if data is None:
            return self.read_for_dialog("settlement_players",(guild,event),{"archived":archived},
                                        lambda rows:self.mp_settlement(guild,event,rows,archived=archived))
        from uuid import uuid4
        title,people=data
        dialog,form=self.form_dialog(title,size=(670,540))
        table=self.detail_table(("Выбор","Игрок","Static ID"),
            [("",p["nickname"],p["static_id"] or p["suggested_static"] or "—") for p in people],
            accessible_name="Получатели выплаты")
        for index,person in enumerate(people):
            table.item(index,0).setCheckState(Qt.CheckState.Checked if person["selected"] else Qt.CheckState.Unchecked)
        form.addRow(table)
        profit,percent=QLineEdit(),QLineEdit()
        form.addRow("Прибыль",profit)
        form.addRow("Процент",percent)
        operation=uuid4().hex
        def export_file(mode):
            selection=[person["member"] for index,person in enumerate(people)
                       if table.item(index,0).checkState()==Qt.CheckState.Checked]
            if not selection:
                return self.warn("Выберите получателей выплаты.")
            path,_=QFileDialog.getSaveFileName(dialog,"Сохранить TXT","event.txt","Текст (*.txt)")
            if not path:
                return
            values={"event":event,"operation":operation,"members":selection,"mode":mode,
                    "profit":profit.text(),"percent":percent.text(),"archived":archived}
            def saved(row):
                try:
                    with open(path,"xb") as target:
                        target.write(row["snapshot"]["text"].encode("utf-8"))
                except OSError:
                    self.warn("TXT сохранён в ведомости. Откройте её и скачайте файл повторно.")
                dialog.accept()
                self.mp_settlement_item(guild,row)
            self.network(lambda worker:worker.desktop_settlement(guild,"export",**values),
                         saved,operation="Выплата за МП")
        form.addRow(self.button("Сформировать TXT",lambda: export_file("premium"),True))
        form.addRow(self.button("TXT без суммы",lambda: export_file("contract")))
        dialog.exec()

    def mp_settlement_item(self,guild,row):
        from .finance_rc4 import LABELS
        snapshot=row["snapshot"]
        dialog,form=self.form_dialog(snapshot["title"],size=(550,340))
        amount=f"{snapshot['total']:,} $" if snapshot["total"] is not None else "TXT без суммы"
        form.addRow(label(f"{LABELS[row['state']]} · {amount}","title"))
        def download():
            path,_=QFileDialog.getSaveFileName(dialog,"Сохранить TXT","event.txt","Текст (*.txt)")
            if path:
                try:
                    with open(path,"xb") as target:
                        target.write(snapshot["text"].encode("utf-8"))
                except OSError:
                    self.warn("Файл недоступен. Выберите новое имя.")
        def action(key,message):
            if self.confirm_dialog("Ведомость выплат",message):
                def updated(item):
                    dialog.accept()
                    self.refresh()
                    self.mp_settlement_item(guild,item)
                self.network(lambda worker:worker.desktop_settlement(guild,key,number=row["id"]),
                             updated,operation="Статус выплаты")
        if row["state"] in ("exported","paid"):
            form.addRow(self.button("Скачать TXT",download))
        if row["state"]=="exported":
            form.addRow(self.button("Оплачено",lambda:action("pay","Подтвердить фактический перевод?"),True))
            form.addRow(self.button("Отменить",lambda:action("cancel","Подтвердите, что деньги не переводились.")))
        form.addRow(self.button("Назад",dialog.accept))
        dialog.exec()

    def bonus_dialog(self, event, defaults=None):
        from .service_discord import finance_text
        from .family_features import calc_bonus
        guild, number = event["guild"], event["id"]
        if defaults is None:
            return self.read_for_dialog("finance_defaults", (guild, number), {},
                                        lambda result: self.bonus_dialog(event, result))
        title, roster, excluded = defaults
        dialog, form = self.form_dialog(f"Премия · {title}", size=(700, 515))
        profit, percent = QLineEdit(), QLineEdit()
        profit.setMaxLength(16)
        percent.setMaxLength(10)
        form.addRow(label("Расчёт премии", "title"))
        form.addRow(label("Фонд = прибыль × процент. Премия: 423305;35000;БАНК. "
                          "Первая строка премии: staticId;amount;comment. Контракт: 423305;;Тест выплат.", "muted"))
        form.addRow(label(title, "muted"))
        inputs = QWidget()
        input_row = QHBoxLayout(inputs)
        input_row.setContentsMargins(0, 0, 0, 0)
        for caption, field in (("Общая прибыль", profit), ("Процент участникам", percent)):
            column = QVBoxLayout()
            column.setSpacing(3)
            column.addWidget(label(caption, "muted"))
            column.addWidget(field)
            input_row.addLayout(column, 1)
        form.addRow(inputs)
        recipients = self.detail_table(("Выбор", "Игрок", "Static ID", "Сумма"),
            [("", player["nickname"], player["static_id"] or "Не указан", "—") for player in roster],
            accessible_name="Получатели премии")
        recipients.setMinimumHeight(100)
        recipients.setMaximumHeight(170)
        recipients.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        recipients.setColumnWidth(0, 65)
        for index, player in enumerate(roster):
            item = recipients.item(index, 0)
            item.setData(Qt.ItemDataRole.UserRole, player["member"])
            item.setCheckState(Qt.CheckState.Unchecked if player["member"] in excluded else Qt.CheckState.Checked)
        totals = QWidget()
        numbers = QHBoxLayout(totals)
        numbers.setContentsMargins(0, 0, 0, 0)
        payout_summary = QWidget()
        payout_totals = QHBoxLayout(payout_summary)
        payout_totals.setContentsMargins(0, 0, 0, 0)
        result_cards = {}
        for key, caption in (("fund", "Фонд выплат"), ("rest", "Остаток прибыли"), ("each", "Каждому"), ("total", "Всего к выплате")):
            card, layout = frame()
            layout.addWidget(label(caption, "muted"))
            display = label("—", "metric")
            layout.addWidget(display)
            result_cards[key] = display
            (numbers if key in ("fund", "rest") else payout_totals).addWidget(card)
        form.addRow(totals)
        result_label = label("", "muted")
        form.addRow("Получатели", recipients)
        form.addRow(payout_summary)
        form.addRow(result_label)
        profit.setPlaceholderText("0")
        percent.setPlaceholderText("0–100")
        def options():
            return dict(profit=profit.text().strip(), percent=percent.text().strip().replace(",", "."),
                        excluded=[recipients.item(i, 0).data(Qt.ItemDataRole.UserRole) for i in range(recipients.rowCount())
                                  if recipients.item(i, 0).checkState() != Qt.CheckState.Checked])

        def update():
            data = None
            try:
                data = self.store._bonus(title, roster, **options())
            except ValueError as error:
                result_label.setText(str(error) if profit.text() and percent.text() else "Введите прибыль и процент.")
            totals_only = None
            try:
                args = options()
                totals_only = calc_bonus(args["profit"], args["percent"], len(roster)-len(args["excluded"]))
            except ValueError:
                pass
            if data:
                result_label.setText(f"Получателей: {len(data['recipients'])} из {len(roster)}")
            for key, widget in result_cards.items():
                widget.setText(f"{totals_only[key]} $" if totals_only else "—")
            with QSignalBlocker(recipients):
                for index, person in enumerate(roster):
                    static_item = recipients.item(index, 2)
                    amount = (f"{totals_only['each']:,} $" if totals_only
                              and person["member"] not in args["excluded"] else "—")
                    recipients.item(index, 3).setText(amount)
                    note = (f"Discord предлагает {person['suggested_static']}" if person.get("suggested_static") else
                            f"Снимок сохранён, текущий Static ID: {person['static_conflict']}" if person.get("static_conflict") else "")
                    static_item.setText(f"{person['static_id'] or 'Не указан'} · {note}" if note else person["static_id"] or "Не указан")
                    static_item.setToolTip(static_item.text())
            return data
        profit.textChanged.connect(update)
        percent.textChanged.connect(update)
        recipients.itemChanged.connect(update)
        update()

        def save_file(result):
            data, created = result
            path, _ = QFileDialog.getSaveFileName(dialog, "Сохранить TXT", f"bonus-{number}.txt", "Текст (*.txt)")
            if path:
                try:
                    with Path(path).open("x", encoding="utf-8", newline="") as stream:
                        stream.write(data["text"])
                except OSError:
                    return self.warn("Не удалось записать TXT. Выберите новое имя файла.")
            result_label.setText("Выплата сохранена." if created else "Использован ранее сохранённый расчёт.")
            self.draw_finance_page()

        def preview():
            arguments = options()
            selected = [person for person in roster if person["member"] not in arguments["excluded"]]
            approved = self.confirm_static_ids(selected)
            if approved is None:
                return
            arguments["static_ids"] = approved
            def confirm(data):
                text = finance_text(data).replace("**", "")
                if self.confirm_dialog("Подтверждение премии", text):
                    self.job_continuation = lambda: self.network(
                        lambda worker: worker.desktop_bonus(guild, number, **arguments, export=True),
                        save_file, operation="Сохранение премии")
            self.network(lambda worker: worker.desktop_bonus(guild, number, **arguments), confirm, operation="Расчёт премии")

        footer = QHBoxLayout()
        footer.addWidget(self.button("Предпросмотр премии", preview, True), 1)
        footer.addWidget(self.button("Выплата за контракт", lambda: self.contract_dialog(event)), 1)
        dialog.layout().addLayout(footer)
        if event["paid"]:
            dialog.layout().addWidget(self.button("Скачать сохранённый TXT", lambda: self.network(
                lambda worker: worker.desktop_bonus(guild, number, export=True), save_file, operation="Скачать TXT")))
        dialog.exec()

    def setup_diagnostics(self):
        from .diagnostics import CHECKS
        from .rc12_workspace import Columns,form_for
        body = self.bodies["Диагностика"]
        columns=Columns(body)
        checks=form_for(columns.add("Проверки",3))
        help_box=columns.add("Что делать при ошибке",2)
        self.diagnostic_labels = {}
        for name in CHECKS:
            status = self.diagnostic_labels[name] = label("Не проверено", "muted")
            checks.addRow(name,status)
        for title,section,tab in (("К каналам","Discord","Каналы"),("К ролям","Роли и права","Роли семьи"),
                                  ("К копиям","Управление данными","Копии")):
            help_box.addWidget(self.button(title,lambda s=section,t=tab:self.open_rc12_route(s,t)))

    def run_diagnostics(self):
        if getattr(self, "remote_connection", None):
            return self.poll_remote()
        from .diagnostics import CHECKS, local_diagnostics
        guild = self.current_guild()
        for widget in self.diagnostic_labels.values():
            widget.setText("Не проверено")
        def display(results):
            for name, value in results.items():
                self.diagnostic_labels[name].setText(value)
        def local_done(results):
            display(results)
            if self.status == "Подключён" and guild:
                self.job_continuation = lambda: self.network(
                    lambda worker: worker.diagnose_discord(guild), display,
                    lambda _: self.diagnostic_labels[CHECKS[0]].setText("Ошибка проверки Discord"),
                    operation="Диагностика Discord")
        self.submit(lambda: local_diagnostics(self.store, guild), local_done, operation="Диагностика SQLite")

    def export_diagnostics(self):
        path, _ = QFileDialog.getSaveFileName(self, "Экспорт отчёта", "cramer-diagnostics.txt", "Текст (*.txt)")
        if path:
            report = "\n".join(f"{name} · {widget.text()}" for name, widget in self.diagnostic_labels.items())
            self.submit(lambda: Path(path).write_text(f"CRAMER HELPER {VERSION}\n{report}\n", encoding="utf-8"),
                        lambda _: None, operation="Экспорт диагностики")

    def network(self, make, done=lambda _: None, error=None, *, operation=""):
        if connection := getattr(self, "remote_connection", None):
            def completed(result):
                self.store.invalidate()
                done(result)
            self.submit(lambda: asyncio.run(make(RemoteActions(connection))), completed,
                        on_error=error, operation=operation)
            return
        worker = self.worker
        if not worker or not worker.loop or not worker.bot:
            QMessageBox.information(self, SERVICE, "Сначала подключите Discord-бота.")
            return
        def run():
            future = asyncio.run_coroutine_threadsafe(make(worker), worker.loop)
            try:
                return future.result(timeout=45)
            except TimeoutError:
                future.cancel()
                raise ValueError("Discord не ответил вовремя. Повторите операцию.") from None
        self.submit(run, done, on_error=error, operation=operation)

    def set_state(self, state):
        super().set_state(state)
        self.inventory_revision += 1
        if state == "Подключён":
            self.family_snapshot = None
            self.family_sync_note.setText("Discord подключён. Обновление состава…")
            self.inventory_retry.start()
        else:
            self.inventory_retry.stop()
            self.channel_note.setText(f"Discord · {state}. Сохранённые привязки доступны локально.")
            self.family_sync_note.setText(f"Discord · {state}. Показан последний сохранённый состав.")

    def refresh(self):
        if not isinstance(self.store, RemoteStore):
            return self.render_page()
        self.store.render_keys.clear()
        with self.store.render():
            self.render_page()

    def render_page(self):
        current = PAGES[self.stack.currentIndex()]
        if current in ("Каналы и права", "Оформление", "Настройки", "Журнал действий", "Финансы", "Управление данными") and not self.owner_access():
            self.go("Подключения")
            return
        self.rc12_connection_label.setText(f"Discord · {self.status}")
        transport=("API · подключён" if self.store.online else "API · отключён") if isinstance(self.store,RemoteStore) else "SQLite"
        self.rc12_footer_status.setText(f"Discord · {self.status}     {transport}")
        operator=self.inventory.get(self.current_guild(),{}).get("organizer_name","")
        self.rc12_owner_label.setText((operator+" · " if operator else "")+
                                     ("Владелец" if self.owner_access() else "Доступ не подтверждён"))
        self.discord_badge.setText(f"● Discord · {self.status}")
        self.telegram_badge.setText(f"● Telegram · {self.telegram_status}")
        self.discord_badge.setStyleSheet("color:#9be1c3" if self.status == "Подключён" else "color:#aaa9b5")
        self.telegram_badge.setStyleSheet("color:#9be1c3" if self.telegram_status == "Подключён" else "color:#aaa9b5")
        page = PAGES[self.stack.currentIndex()]
        if page == "Главная":
            self.draw_home()
        elif page in self.filters:
            if page == "Состав семьи" and self.profile_key:
                guild, member = self.profile_key
                rows = self.store.directory(guild, member=member)
                if not rows:
                    self.close_profile()
                elif (dict(rows[0]) != self.profile_data or self.profile_status != self.status
                      or self.profile_joined != self.inventory.get(guild, {}).get("member_joined", {}).get(member)):
                    self.show_profile(rows[0])
            else:
                self.draw_list(page)
        elif page == "Финансы":
            self.draw_finance_page()
        elif page == "Рекрутинг":
            self.draw_recruitment()
        elif page == "Календарь":
            self.draw_calendar()
        elif page == "Статистика":
            if self.period.currentData() is not None and self.period_anchor != datetime.now(self.zone()).date():
                self.change_period()
            else:
                self.draw_stats()
        elif page == "Шаблоны":
            self.draw_templates()
        elif page == "Журнал действий":
            self.draw_logs()
        elif page == "Подключения":
            self.connection_status["Discord"].setText(self.status)
            self.connection_status["Telegram"].setText(self.telegram_status)
            self.connection_summaries["Discord"].setText(f"{self.status} · Проверить соединение и права")
            self.connection_summaries["Telegram"].setText(f"{self.telegram_status} · Подключение через BotFather")
        elif page == "Центр настроек":
            cached=self.inventory.get(self.current_guild(),{})
            self.settings_overview["discord"].setText(self.status)
            for key in ("channels","roles"):
                data=cached.get(key)
                self.settings_overview[key].setText("—" if data is None else str(len(data)))

    def metric_card(self, parent, title, value, page=None, position=None):
        if page:
            card=ClickableCard(page if callable(page) else lambda:self.go(page))
            card.setObjectName("card")
            card.setAccessibleName(f"{title} · {value}")
            box=QVBoxLayout(card)
        else:
            card, box = frame()
        box.addWidget(label(title, "title"))
        box.addWidget(label(value, "muted" if isinstance(value, str) and len(value) > 16 else "metric"))
        if position is None:
            parent.addWidget(card, 1)
        else:
            parent.addWidget(card,*position)

    def setup_home(self):
        body = self.bodies["Главная"]
        self.start_button = self.button("Запустить", self.start_bot, True)
        self.stop_button = self.button("Остановить", self.stop_bot)
        self.restart_button = self.button("Перезапустить", self.restart_bot)
        self.controls()
        self.overview_period=self.combo([("Сегодня",1),("Последние 7 дней",7),("Последние 30 дней",30),("Последние 90 дней",90)])
        self.overview_period.setMinimumContentsLength(16)
        self.overview_period.setCurrentIndex(1)
        self.overview_period.currentIndexChanged.connect(lambda:self.refresh())
        self.overview_period.hide()
        self.home_source = label("", "muted")
        self.home_source.setAccessibleName("Источник данных обзора")
        body.addWidget(self.home_source)
        self.home_metrics=QGridLayout()
        body.addLayout(self.home_metrics)
        self.home_details = horizontal(body)
        self.home_bottom=horizontal(body)
        chart, box = frame()
        box.addWidget(label("Фактические посещения", "title"))
        self.home_chart = Bars()
        box.addWidget(self.home_chart)
        self.home_chart_empty=label("Пока нет данных","muted")
        box.addWidget(self.home_chart_empty)
        self.home_bottom.addWidget(chart,3)
        activity,self.home_activity=frame()
        self.home_bottom.addWidget(activity,2)
        recent, self.home_recent = frame()
        body.addWidget(recent)

    def series(self, rows, first, last):
        buckets = {}
        for row in rows:
            if row["state"] == "completed" and not row["statistics_reset"]:
                buckets.setdefault(self.local_date(row["completed_at"] or row["starts"]).date(), []).append(row)
        if not buckets:
            return []
        first = max(first, last - timedelta(days=13))
        return [((day := first + timedelta(days=i)).strftime("%d.%m"),
                 sum(row["present"] for row in buckets.get(day, []))) for i in range((last-first).days + 1)]

    def refresh_overview(self):
        self._overview_until = 0
        if isinstance(self.store, RemoteStore):
            self.store.retry_after = 0
            if not self.store.online:
                self.poll_remote(manual=True)
            else:
                self.store.invalidate()
        self.refresh()

    def reset_event_filters(self, status=""):
        cfg = self.filters["Сборы"]
        for control in cfg["controls"]:
            with QSignalBlocker(control):
                if isinstance(control, QLineEdit):
                    control.clear()
                else:
                    control.setCurrentIndex(0)
        picker = cfg["controls"][0]
        with QSignalBlocker(picker):
            picker.setCurrentIndex(picker.findData(status))
        cfg.update(status=status, event_type="", organizer="", days=0, page=0)

    def open_metric(self, metric):
        if metric == "members":
            self.filters[FAMILY]["search"].clear()
            self.family_role.setCurrentIndex(0)
            self.open_rc12_route("Состав семьи", "Все участники")
        elif metric == "events":
            self.reset_event_filters("upcoming")
            self.open_rc12_route("Мероприятия", "Все мероприятия")
        elif metric == "requests":
            self.recruit_search.clear()
            self.open_rc12_route("Рекрутинг", "Заявки")
        elif metric == "money":
            self.show_due_payments = True
            try:
                self.open_rc12_route("Финансы", "Ведомости")
            finally:
                self.show_due_payments = False

    @cache_render
    def draw_home(self):
        rows = self.store.event_cards(self.current_guild())
        now=datetime.now(self.zone())
        today=now.date()
        guild=self.current_guild()
        directory=list(family_members(self.store.directory(guild), self.store.settings(guild), guild)) if guild else []
        active=[row for row in rows if row["state"]=="active" and row["starts"]>=now.timestamp()]
        upcoming=active[:3]
        requests=sum(row["status"] in ("pending","interview","processing") and not row["archived"]
                     for row in self.store.recruitment_rows(guild))
        known=bool(guild and (not isinstance(self.store,RemoteStore) or self.store.online))
        start_day=today-timedelta(days=(self.overview_period.currentData() or 7)-1)
        start=int(datetime.combine(start_day,datetime.min.time(),self.zone()).timestamp())
        period_events=[row for row in rows if start<=row["starts"]<=now.timestamp()]
        remote = isinstance(self.store, RemoteStore)
        # Use one stable end point while the asynchronous reads complete.
        end = int(now.timestamp())
        if remote:
            if not hasattr(self, "_overview_until") or abs(end - self._overview_until) > 60:
                self._overview_until = end
            end = self._overview_until
        caps=self.store.capt_statistics(guild,start,end) if known else {}
        payouts=self.store.finance_overview(guild) if known and self.owner_access() else {}
        supports_rating=not remote or "rc12-hub" in (self.remote_capabilities or ())
        attendance=self.store.family_rating(guild,start,end,"visits") if known and supports_rating else []
        actions = self.store.audit_details(guild) if known and self.owner_access() else []
        if remote:
            state, stamp = self.store.snapshot_status()
            known = bool(guild and stamp)
            when = datetime.fromtimestamp(stamp).strftime("%d.%m %H:%M:%S") if stamp else ""
            self.home_source.setText(f"{state}  ·  Снимок от {when}" if when else state)
        else:
            self.home_source.setText("Локальная база  ·  " + now.strftime("%H:%M:%S") if known
                                     else "Выберите сервер для просмотра данных семьи.")
        if not known:
            upcoming = []
            attendance = []
        unpaid=payouts.get("reserved") if known else None
        metrics=(("Участники",len(directory) if known else "—","members"),
                 ("Ближайшие события",len(active) if known else "—","events"),
                 ("Открытые заявки",requests if known else "—","requests"),
                 ("К выплате",f"{unpaid:,} $".replace(","," ") if unpaid is not None else "—","money"))
        clear(self.home_metrics)
        columns=4 if self.width()>=1000 else 2
        for i, (title, value, page) in enumerate(metrics):
            self.metric_card(self.home_metrics,title,value,lambda key=page: self.open_metric(key),(i//columns,i%columns))
        for i in range(4):
            self.home_metrics.setColumnStretch(i,int(i<columns))
        first=start_day
        has_history=known and any(row["state"]=="completed" and not row["statistics_reset"] and
                        first<=self.local_date(row["completed_at"] or row["starts"]).date()<=today for row in rows)
        self.home_chart.setVisible(has_history)
        self.home_chart_empty.setText("Пока нет данных" if known else "Данные о посещениях недоступны")
        self.home_chart_empty.setVisible(not has_history)
        if has_history:
            self.home_chart.set_data(self.series(rows,first,today),counts=True)
        clear(self.home_details)
        card, box = frame()
        box.addWidget(label("Ближайшие мероприятия", "title"))
        for event in upcoming:
            text = (f"{self.local_date(event['starts']):%d.%m %H:%M} · {event['title']} · "
                    f"{event['registered']}/{event['capacity']} · "
                    + ("запись закрыта" if dict(event).get("closed") else "регистрация открыта"))
            button=self.button(text, lambda event_id=event["id"]: self.event_dialog(event_id))
            button.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
            button.setToolTip(text)
            box.addWidget(button)
        if not upcoming:
            box.addWidget(label("Предстоящих мероприятий нет" if known else "Список ещё не получен", "muted"))
        box.addStretch()
        box.addWidget(self.button("Все мероприятия",lambda:self.open_rc12_route("Мероприятия")),
                      alignment=Qt.AlignmentFlag.AlignLeft)
        self.home_details.addWidget(card,3)
        card,box=frame()
        box.addWidget(label("Требуют внимания","title"))
        pending_caps=sum(row["event_type"]=="capt" and row["state"]=="completed" and
                         not row.get("capt_approved",False) for row in map(dict,rows))
        for caption,section,tab,amount in (
            ("Заявки на вступление","Рекрутинг","Заявки",requests if known else None),
            ("Повышения","Персонал","Повышения",None),
            ("Ресурсы и апелляции","Персонал","Апелляции",None),
            ("Результаты каптов","Мероприятия","Капты",pending_caps if known else None),
        ):
            row=horizontal(box)
            row.addWidget(label(caption + (f" · {amount}" if amount is not None else "")),1)
            row.addWidget(self.button("Открыть",lambda s=section,t=tab:self.open_rc12_route(s,t)))
        box.addStretch()
        self.home_details.addWidget(card,2)
        clear(self.home_activity)
        self.home_activity.addWidget(label("Активные участники","title"))
        if known:
            self.home_activity.addWidget(label(f"За период  ·  мероприятий {len(period_events)}  ·  побед каптов {caps.get('win','—')}", "muted"))
        for position,participant in enumerate(attendance[:5],1):
            self.home_activity.addWidget(label(f"{position}. {participant['nickname']} · {participant['score']}"))
        if not attendance:
            self.home_activity.addWidget(label("За выбранный период данных пока нет." if known and supports_rating
                                              else "Данные участников пока недоступны.","muted"))
        self.home_activity.addWidget(self.button("Открыть статистику",lambda:self.go("Статистика")),
                                     alignment=Qt.AlignmentFlag.AlignLeft)
        self.home_activity.addStretch()
        clear(self.home_recent)
        head = horizontal(self.home_recent)
        head.addWidget(label("Последние действия", "title"), 1)
        head.addWidget(self.button("Открыть журнал", lambda: self.open_rc12_route("Диагностика","Действия семьи")))
        if not self.owner_access():
            self.home_recent.addWidget(label("История доступна владельцу после подключения.", "muted"))
        elif not known:
            self.home_recent.addWidget(label("История ещё не получена.", "muted"))
        elif not actions:
            self.home_recent.addWidget(label("В журнале пока нет событий.", "muted"))
        else:
            for entry in actions[:3]:
                self.home_recent.addWidget(label(f"{self.local_date(entry['stamp']):%d.%m %H:%M}   {entry['action']}"))
        self.home_recent.addWidget(label(f"Discord · {self.status}     Telegram · {self.telegram_status}", "muted"))

    def row_card(self, parent, title, subtitle, value, action=None, avatar_url="", select=None):
        card = ClickableCard(action)
        card.setAccessibleName(title)
        card.setObjectName("card")
        box = QHBoxLayout(card)
        box.setContentsMargins(16,13,16,13)
        if select is not None:
            picked, callback = select
            checkbox = QCheckBox()
            checkbox.setAccessibleName(f"Выбрать {title}")
            checkbox.setChecked(picked)
            checkbox.toggled.connect(callback)
            box.addWidget(checkbox)
        card.setMinimumHeight(68)
        avatar = label(title.strip()[:1].upper() or "•", "avatar")
        avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        avatar.setFixedSize(40, 40)
        box.addWidget(avatar)
        self.show_avatar(avatar, avatar_url)
        text = QVBoxLayout()
        text.setSpacing(2)
        text.addWidget(label(title, "title"))
        text.addWidget(label(subtitle, "muted"))
        box.addLayout(text, 1)
        if value:
            badge = label(value)
            badge.setStyleSheet("color:#ff5365")
            box.addWidget(badge)
        if action:
            for child in card.findChildren(QLabel):
                child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            button = self.button("›", action)
            button.setAccessibleName(f"Открыть {title}")
            box.addWidget(button)
        parent.addWidget(card)
        return card

    def show_avatar(self, widget, url):
        widget.setToolTip("Аватар Discord недоступен · показаны инициалы")
        if not url or not url.startswith(("https://cdn.discordapp.com/", "https://media.discordapp.net/")):
            return
        from PySide6.QtGui import QPixmap
        if url in self.avatar_cache:
            widget.setPixmap(self.avatar_cache[url])
            widget.setToolTip("Аватар Discord")
            return
        if url in self.avatar_pending:
            self.avatar_pending[url].append(widget)
            return
        if len(self.avatar_pending) >= 16:
            return
        from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest
        if not hasattr(self, "avatar_network"):
            self.avatar_network = QNetworkAccessManager(self)
        request = QNetworkRequest(QUrl(url))
        request.setTransferTimeout(6000)
        reply = self.avatar_network.get(request)
        self.avatar_pending[url] = [widget]

        def finish():
            targets = self.avatar_pending.pop(url, ())
            icon = QPixmap()
            if icon.loadFromData(reply.readAll()):
                icon = icon.scaled(40, 40, Qt.AspectRatioMode.KeepAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)
                if len(self.avatar_cache) > 400:
                    self.avatar_cache.clear()
                self.avatar_cache[url] = icon
                from shiboken6 import isValid
                for target in targets:
                    if isValid(target):
                        target.setPixmap(icon)
                        target.setToolTip("Аватар Discord")
            reply.deleteLater()
        reply.finished.connect(finish)

    def setup_list(self, page):
        from .rc12_ui import panel,table
        body = self.bodies[page]
        metrics=QGridLayout() if page=="Сборы" else None
        if metrics is not None:
            body.addLayout(metrics)
        page_box=panel(body,{"Сборы":"Список мероприятий","История":"Архив мероприятий","Коллеры":"Фильтры"}[page])
        bar = horizontal(page_box)
        search = QLineEdit()
        search.setPlaceholderText("Поиск по нику, статику или имени" if page == "Состав семьи" else "Поиск по названию, нику или статику")
        bar.addWidget(search, 1)
        options = {"search":search,"toolbar":bar,"metrics":metrics}
        if page!="Коллеры":
            controls=QGridLayout()
            page_box.addLayout(controls)
            status=self.combo([("Все статусы",""),("Ближайшие события","upcoming"),("Запланировано","planned"),("Регистрация открыта","active"),
                               ("Регистрация закрыта","closed"),("Ожидает результата","result")] if page=="Сборы" else
                              [("Все статусы",""),("Завершено","completed"),("Отменено","cancelled")])
            kind=self.combo([("Все типы",""),("Обычные сборы","regular"),("Капты","capt")])
            organizer=QLineEdit(placeholderText="Организатор")
            days=self.combo([("За всё время",0),("Сегодня",1),("Последние 7 дней",7),("Последние 30 дней",30)])
            filters=(("Статус",status),("Тип мероприятия",kind),("Организатор",organizer),("Период",days))
            options["controls"] = (status, kind, days, organizer, search)
            for column,(name,widget) in enumerate(filters):
                widget.setAccessibleName(name)
                controls.addWidget(widget,column//2,column%2)
            def read_filters():
                options.update(status=status.currentData(),event_type=kind.currentData(),organizer=organizer.text().strip(),days=days.currentData())
                options["page"]=0
                self.draw_list(page)
            for picker in (status,kind,days):
                picker.currentIndexChanged.connect(read_filters)
            organizer.textChanged.connect(read_filters)
        if page == "История":
            self.history_selected = set()
            tools = QGridLayout()
            page_box.addLayout(tools)
            self.history_select_button = self.button("Выбрать все", self.select_visible_history)
            self.history_delete_button = self.button("Удалить выбранные сборы", lambda: self.history_operation("delete"), True)
            self.history_clear_button = self.button("Очистить историю сборов", self.clear_history_dialog)
            for i,button in enumerate((self.history_select_button,self.history_delete_button,self.history_clear_button,
                                       self.button("Корзина",lambda:self.open_rc12_route("Управление данными","Корзина")))):
                tools.addWidget(button,i//2,i%2)
        content = QVBoxLayout()
        options["body"]=content
        if page == "Коллеры":
            self.caller_filters(page_box, options, body)
        if page == "Сборы":
            listing=table(("Мероприятие","Тип","Дата и время","Состав","Статус","Организатор",""))
            listing.setAccessibleName("Список мероприятий")
            def open_row(index):
                visible=options.get("visible",[])
                if 0<=index<len(visible):
                    self.event_dialog(visible[index]["id"])
            listing.cellActivated.connect(lambda index,_:open_row(index))
            page_box.addWidget(listing)
            options["listing"]=listing
            options["page"]=0
            tools=horizontal(page_box)
            options["previous"]=self.button("Назад",lambda:self.turn_rc12_events(-1))
            options["next"]=self.button("Далее",lambda:self.turn_rc12_events(1))
            options["count"]=label("","muted")
            for widget in (options["previous"],options["count"],options["next"]):
                tools.addWidget(widget)
            tools.addWidget(self.button("Обновить",self.refresh))
            tools.addWidget(self.button("Открыть",lambda:open_row(listing.currentRow()),True))
            tools.addStretch()
        else:
            (body if page=="Коллеры" else page_box).addLayout(content)
        self.filters[page] = options
        search.textChanged.connect(lambda: self.turn_rc12_events(0,reset=True) if page=="Сборы" else self.draw_list(page))

    def turn_rc12_events(self,direction,*,reset=False):
        if "Сборы" in self.filters:
            current=self.filters["Сборы"]
            current["page"]=0 if reset else max(0,current["page"]+direction)
            self.draw_list("Сборы")

    def refresh_family(self):
        guild = self.current_guild()
        if not guild or self.status != "Подключён":
            self.family_sync_note.setText(f"Discord · {self.status}. Показан последний сохранённый состав.")
            return
        self.family_sync_note.setText("Обновление состава Discord…")

        def loaded(counts):
            self.family_sync_note.setText(f"Состав обновлён · участников: {counts[0]}")
            self.refresh()

        self.network(lambda worker: worker.refresh_members(guild), loaded,
                     lambda error: self.family_sync_note.setText(error),
                     operation="Обновление состава семьи")

    def caller_filters(self, body, filters, results):
        top = horizontal(body)
        filters["period"] = self.combo([("Всё время", None), ("Сегодня", 1), ("Неделя", 7),
                                        ("Этот месяц", -2), ("Прошлый месяц", -3), ("Диапазон", -1)])
        filters["period"].setCurrentIndex(filters["period"].findData(-2))
        filters["role"] = self.combo([("Все ранги", "")])
        filters["kind"] = self.combo([("Обычные сборы","regular"),("Капты","capt")])
        filters["sort"] = self.combo([("По имени", "name"), ("По числу сборов", "events"), ("По явке", "rate")])
        for key in ("period", "role", "sort"):
            top.addWidget(filters[key], 1)
        dates = horizontal(body)
        dates.addWidget(filters["kind"])
        for key in ("first", "last"):
            widget = PageDateEdit(QDate.currentDate(), calendarPopup=True)
            widget.setDisplayFormat("dd.MM.yyyy")
            widget.dateChanged.connect(lambda: self.draw_list("Коллеры"))
            filters[key] = widget
            dates.addWidget(widget)
        dates.addStretch()
        actions=horizontal(body)
        actions.addWidget(self.button("Сброс", lambda: self.reset_callers(filters)))
        actions.addWidget(self.button("Назначить / снять роль", self.caller_roles, True))
        actions.addStretch()
        filters["metrics"] = (horizontal(results),horizontal(results))
        for key in ("period", "role", "sort", "kind"):
            filters[key].currentIndexChanged.connect(lambda: self.draw_list("Коллеры"))

    def reset_callers(self, filters):
        filters["search"].clear()
        for key in ("period", "role", "sort", "kind"):
            filters[key].setCurrentIndex(0)
        self.draw_list("Коллеры")

    def caller_roles(self):
        guild = self.current_guild()
        settings = self.store.settings(guild)
        ids = set(settings["access"].get("caller", [])) | {settings["organizer_role"]}
        roles = [(name, key) for key, name in self.inventory.get(guild, {}).get("roles", []) if key in ids]
        members = self.store.directory(guild)
        if not roles or not members:
            if not roles:
                self.guided_warning("Не назначены доступные роли коллеров.", "Настроить роли",
                                    lambda: self.go("Каналы и права"))
            else:
                self.guided_warning("В выбранном составе семьи нет доступных участников.",
                                    "Повторить синхронизацию", self.load_inventory)
            return
        dialog, form = self.form_dialog("Полномочия коллера")
        player = self.combo([(row["name"], row["member"]) for row in members])
        role = self.combo(roles)
        action = self.combo([("Назначить роль", True), ("Снять роль", False)])
        for title, widget in (("Участник", player), ("Роль", role), ("Действие", action)):
            form.addRow(title, widget)
        if self.accept(dialog, form, ok="Продолжить") and self.confirm_dialog(
                "Подтвердить изменение роли", f"{action.currentText()} «{role.currentText()}» для {player.currentText()}?"):
            args = (guild, player.currentData(), role.currentData(), action.currentData())
            self.network(lambda worker: worker.change_caller(*args), lambda _: self.refresh())

    def draw_callers(self, cfg, guild):
        from .compact_stats import CompactTrend
        from .rc12_workspace import Columns
        content = cfg["body"]
        players = list(self.store.directory(guild, callers=True))
        roles = sorted({player["rank"] for player in players if player["rank"]})
        widget = cfg["role"]
        current = widget.currentData()
        if roles != [widget.itemData(i) for i in range(1, widget.count())]:
            widget.blockSignals(True)
            widget.clear()
            widget.addItem("Все ранги", "")
            for role in roles:
                widget.addItem(role, role)
            widget.setCurrentIndex(max(0, widget.findData(current)))
            widget.blockSignals(False)
        period = cfg["period"].currentData()
        for key in ("first", "last"):
            cfg[key].setVisible(period == -1)
        since, until = None, None
        if period == -1:
            try:
                since, until = date_bounds(cfg["first"].date().toPython(), cfg["last"].date().toPython(), self.zone().key)
            except ValueError as exc:
                content.addWidget(label(exc, "muted"))
                return
        elif period in (-2, -3):
            since, end = month_window(self.zone().key, 0 if period == -2 else -1)
            until = end - 1
        elif period:
            today = datetime.now(self.zone()).date()
            since, until = date_bounds(today-timedelta(days=period-1), today, self.zone().key)
        events = []
        for row in self.store.analytics(guild, since, until, projection="callers"):
            if row["event_type"] != cfg["kind"].currentData():
                continue
            current = dict(row)
            if row["state"] == "completed":
                possible, attended, marks = self.store.event_scope(row["id"])
                current.update(eligible=possible or 0, present=attended or 0,
                               scope_known=possible is not None, marks=marks)
            events.append(current)
        events_by_caller = {}
        for event in events:
            events_by_caller.setdefault(event["organizer"], []).append(event)
        query = cfg["search"].text().strip().casefold()
        output = []
        for player in players:
            if widget.currentData() and widget.currentData() != player["rank"]:
                continue
            text = " ".join(str(player[key] or "") for key in ("name", "nickname", "static_id", "real_name"))
            if query not in text.casefold():
                continue
            owned = events_by_caller.get(player["member"], [])
            output.append((player, owned, attendance_rate(owned)))
        visible_events = [event for _, owned, _ in output for event in owned]
        for row in cfg["metrics"]:
            clear(row)
        for index,(title, value) in enumerate((("Всего", len(output)), ("Активных", sum(bool(owned) for _, owned, _ in output)),
                             ("Создано", len(visible_events)), ("Проведено", sum(row["state"]=="completed" for row in visible_events)),
                             ("Отменено", sum(row["state"]=="cancelled" for row in visible_events)),
                             ("Средняя явка", percentage(attendance_rate(visible_events))))):
            self.metric_card(cfg["metrics"][index//3], title, value)
        sort = cfg["sort"].currentData()
        if sort == "events":
            output.sort(key=lambda pair: len(pair[1]), reverse=True)
        elif sort == "rate":
            output.sort(key=lambda pair: pair[2] if pair[2] is not None else -1, reverse=True)
        columns=Columns(content)
        trend=columns.add("Активность по дням",3)
        ranking=columns.add("Рейтинг коллеров",2)
        counters=Counter(self.local_date(row["completed_at"] or row["starts"]).date()
                         for row in visible_events if row["state"]=="completed")
        if counters:
            last=max(counters)
            days=[last-timedelta(days=delta) for delta in reversed(range(min(14,(last-min(counters)).days+1)))]
            trend.addWidget(CompactTrend([(day.strftime("%d.%m"),counters[day]) for day in days]))
        else:
            trend.addWidget(label("За выбранный период нет завершённых мероприятий.","muted"))
        activity = self.store.activity_by_actor(guild)
        records=[]
        for player, owned, rate in output:
            counts = Counter(row["state"] for row in owned)
            stat = player["static_id"] or "—"
            stamp_value = activity.get(player["member"])
            stamp = self.local_date(stamp_value).strftime("%d.%m %H:%M") if stamp_value else "—"
            records.append((player["nickname"] or player["name"],stat,len(owned),counts["completed"],percentage(rate),stamp))
        self.rc12_caller_export=(("Коллер","Static ID","Создано","Проведено","Явка","Активность"),records)
        if records:
            def open_profile(index):
                profile,owned,_=output[index]
                self.caller_dialog(profile,owned)
            listing=self.detail_table(("Коллер","Static ID","Создано","Проведено","Явка","Активность"),
                                      records,accessible_name="Рейтинг коллеров",open_row=open_profile)
            ranking.addWidget(listing)
            ranking.addWidget(self.button("Личная статистика",lambda:open_profile(listing.currentRow())
                                          if listing.currentRow()>=0 else None))
        else:
            ranking.addWidget(label("Коллеры не найдены.", "muted"))

    def export_callers(self):
        self.draw_list("Коллеры")
        report=getattr(self,"rc12_caller_export",None)
        if not report:
            return self.warn("Нет данных для экспорта.")
        path,_=QFileDialog.getSaveFileName(self,"Сохранить отчёт","callers.csv","CSV (*.csv)")
        if path:
            headers,rows=report
            with open(path,"w",encoding="utf-8-sig",newline="") as stream:
                writer=csv.writer(stream,delimiter=";")
                writer.writerow(headers)
                writer.writerows([self.safe_csv(value) for value in row] for row in rows)

    def list_filter_dialog(self, page):
        current = self.filters[page]
        dialog, form = self.form_dialog("Фильтры")
        if page in ("Сборы", "История"):
            status = self.combo([("Все", ""), ("Открыт", "active"), ("Завершён", "completed"), ("Отменён", "cancelled")])
            kind = self.combo([("Все типы",""),("Обычные сборы","regular"),("Капты","capt")])
            kind.setCurrentIndex(max(0,kind.findData(current.get("event_type",""))))
            organizer = QLineEdit(current.get("organizer", ""))
            days = PageSpinBox()
            days.setRange(0, 3650)
            days.setValue(current.get("days", 0))
            days.setSpecialValueText("Всё время")
            status.setCurrentIndex(max(0, status.findData(current.get("status", ""))))
            for name, field in (("Статус", status), ("Тип", kind), ("Организатор", organizer), ("Последние дни", days)):
                form.addRow(name, field)
            if self.accept(dialog, form):
                current.update(status=status.currentData(), event_type=kind.currentData(), organizer=organizer.text(), days=days.value())
        else:
            rank = QLineEdit(current.get("rank", ""))
            form.addRow("Ранг", rank)
            days = PageSpinBox()
            days.setRange(0, 3650)
            days.setSpecialValueText("Всё время")
            days.setValue(current.get("days", 0))
            if page == "Коллеры":
                form.addRow("Последние дни", days)
            if self.accept(dialog, form):
                current.update(rank=rank.text(), days=days.value())
        self.draw_list(page)

    def event_subtitle(self, row):
        state = "Регистрация закрыта" if row["closed"] and row["state"] == "active" else STATES[row["state"]]
        return f"{self.local_date(row['starts']):%d.%m.%Y · %H:%M} · {state} · {row['organizer_name']}"

    @cache_render
    def draw_list(self, page):
        cfg = self.filters[page]
        if page == FAMILY:
            self.draw_family_page()
            return
        query = cfg["search"].text().casefold().strip()
        content = cfg["body"]
        clear(content)
        captures=cfg.get("captures")
        if captures is not None:
            clear(captures)
        guild = self.current_guild()
        if page=="Сборы" and "listing" in cfg:
            from .rc12_ui import replace_table
            tab=getattr(self,"rc12_tab","Все мероприятия")
            requested={"Обычные сборы":"regular","Капты":"capt"}.get(tab)
            rows=[]
            all_rows=self.store.event_cards(guild,history=True)
            counts=Counter()
            stamp=datetime.now(self.zone()).timestamp()
            for row in all_rows:
                ready=row["event_type"]=="capt" and row["state"]=="completed" and not row["capt_approved"]
                if row["state"]!="active" and not ready:
                    continue
                if requested and row["event_type"]!=requested or cfg.get("event_type") and cfg["event_type"]!=row["event_type"]:
                    continue
                state="result" if ready else "closed" if row["closed"] else "planned" if row["starts"]>stamp else "active"
                counts[state]+=1
                if cfg.get("status") == "upcoming":
                    if row["state"] != "active" or row["starts"] < stamp:
                        continue
                elif cfg.get("status") and cfg["status"]!=state:
                    continue
                if cfg.get("organizer","").casefold() not in row["organizer_name"].casefold():
                    continue
                if query not in f"{row['title']} {row['organizer_name']} {row['place']}".casefold():
                    continue
                if cfg.get("days") and self.local_date(row["starts"]).date()<datetime.now(self.zone()).date()-timedelta(days=cfg["days"]-1):
                    continue
                rows.append((row,state))
            clear(cfg["metrics"])
            for i,(title,count) in enumerate((("Запланировано",counts["planned"]),("Регистрация",counts["active"]),
                                                  ("Ждут результата",counts["result"]))):
                self.metric_card(cfg["metrics"],title,count if guild else "—",position=(0,i))
            page_size=20
            cfg["page"]=min(cfg["page"],max(0,(len(rows)-1)//page_size))
            index=cfg["page"]
            visible=rows[index*page_size:(index+1)*page_size]
            if cfg.get("rendered_events")!=visible:
                cfg["rendered_events"]=visible
                table=cfg["listing"]
                current=table.currentRow()
                previous=cfg.get("visible",[])
                selected=previous[current]["id"] if 0<=current<len(previous) else None
                cfg["visible"]=[row for row,_ in visible]
                statuses={"planned":"Запланировано","active":"Регистрация открыта",
                          "closed":"Регистрация закрыта","result":"Ожидает результата"}
                replace_table(table,[(row["title"],"Капт" if row["event_type"]=="capt" else "Сбор",
                self.local_date(row["starts"]).strftime("%d.%m.%Y %H:%M"),f"{row['registered']}/{row['capacity']}",
                statuses[state],row["organizer_name"],"") for row,state in visible])
                for row_index,(row,_) in enumerate(visible):
                    table.setCellWidget(row_index,6,self.button("Открыть",lambda event=row["id"]:self.event_dialog(event)))
                    if row["id"]==selected:
                        table.selectRow(row_index)
            cfg["previous"].setEnabled(index>0)
            cfg["next"].setEnabled((index+1)*page_size<len(rows))
            cfg["count"].setText(f"Всего {len(rows)} · Страница {index+1}" if rows else "Нет мероприятий по выбранным условиям.")
            return
        if page == "Коллеры":
            self.draw_callers(cfg, guild)
            return
        if page in ("Сборы", "История"):
            in_trash = False
            records=[]
            if page == "История":
                self.history_visible = []
            rows = self.store.event_cards(guild, trash=in_trash, history=True)
            if page == "История":
                rows = rows[::-1]
            for row in rows:
                if (row["state"] == "active") != (page == "Сборы"):
                    continue
                if cfg.get("status") and cfg["status"] != row["state"]:
                    continue
                if cfg.get("event_type") and cfg["event_type"] != row["event_type"]:
                    continue
                if cfg.get("organizer", "").casefold() not in row["organizer_name"].casefold():
                    continue
                if cfg.get("days") and self.local_date(row["completed_at"] or row["starts"]).date() < datetime.now(self.zone()).date()-timedelta(days=cfg["days"]-1):
                    continue
                if query not in f"{row['title']} {row['organizer_name']} {row['place']}".casefold():
                    continue
                if page == "История":
                    self.history_visible.append(row["id"])
                    records.append(row)
                    continue
                score = (f"{row['present']}/{row['eligible']}" if row["eligible"] else "—") if page == "История" else f"{row['registered']}/{row['capacity']}"
                picked = None if page != "История" else (
                    row["id"] in self.history_selected,
                    lambda flag, event=row["id"]: self.history_pick(event, flag))
                target=captures if captures is not None and row["event_type"]=="capt" else content
                self.row_card(target, row["title"], self.event_subtitle(row),
                              score, lambda event=row["id"]: self.event_dialog(event, trash=in_trash), select=picked)
            if page == "История":
                self.history_selected.intersection_update(row["id"] for row in rows)
                self.history_select_button.setEnabled(bool(self.history_visible))
                self.history_delete_button.setEnabled(bool(self.history_selected) and self.owner_access())
                self.history_clear_button.setEnabled(any(item["state"] != "active" for item in rows) and self.owner_access())
                if records:
                    cells=[]
                    for row in records:
                        select=QCheckBox(checked=row["id"] in self.history_selected)
                        select.setAccessibleName(f"Выбрать {row['title']}")
                        select.toggled.connect(lambda value,number=row["id"]:self.history_pick(number,value))
                        cells.append((select,row["title"],"Капт" if row["event_type"]=="capt" else "Сбор",
                                      self.local_date(row["starts"]).strftime("%d.%m.%Y %H:%M"),STATES[row["state"]],
                                      self.button("Открыть",lambda number=row["id"]:self.event_dialog(number))))
                    content.addWidget(self.detail_table(("Выбор","Мероприятие","Тип","Дата","Статус",""),cells,
                        accessible_name="Архив мероприятий",open_row=lambda i:self.event_dialog(records[i]["id"])))
        if not content.count():
            content.addWidget(label("Нет завершённых мероприятий" if page=="История" else
                                    "Нет данных по выбранным условиям.", "muted"))
        if captures is not None and not captures.count():
            captures.addWidget(label("Активных каптов нет.","muted"))

    def clear_history_dialog(self):
        guild = self.current_guild()
        self.history_operation("delete", ids=[row["id"] for row in self.store.event_cards(guild)
                                               if row["state"] != "active"] if guild else [])

    def delete_legacy_history(self):
        guild = self.current_guild()
        self.history_operation("delete", ids=[row["id"] for row in self.store.event_cards(guild, trash=True)] if guild else [])

    def select_visible_history(self):
        self.history_selected.update(self.history_visible)
        self.draw_list("История")

    def history_pick(self, event, checked):
        if checked:
            self.history_selected.add(event)
        else:
            self.history_selected.discard(event)
        self.history_delete_button.setEnabled(bool(self.history_selected) and self.owner_access())

    def history_operation(self, action, *, ids=None, done=None):
        guild = self.current_guild()
        if not guild or not self.owner_access():
            return self.warn("Удаление доступно владельцу Cramer.")
        selected = list(ids if ids is not None else self.history_selected)
        if not selected:
            return self.warn("Выберите сборы.")
        bound=self.store.capt_blocking_sheets(guild,selected) if action=="delete" else []
        reason=""
        if bound:
            reason,ok=QInputDialog.getText(self,"Удаление и отмена ведомостей",
                f"Будет отменено ведомостей: {len(bound)}. Прежний TXT устареет. Укажите причину.")
            if not ok or not reason.strip():
                return
        elif not self.confirm_dialog("Удалить сборы",f"Будет удалено мероприятий: {len(selected)}. "
                "Сначала создаётся резервная копия. Аудит и ранее оформленные выплаты сохранятся."):
            return
        def complete(_):
            self.history_selected.difference_update(selected)
            if done:
                done()
            self.refresh()
        self.network(lambda worker: worker.manage_trash(guild,selected,action,cancel_sheets=bound,reason=reason),complete,
                     operation="Окончательное удаление мероприятий")

    def setup_calendar(self):
        from .rc12_workspace import Columns
        columns=Columns(self.bodies["Календарь"],breakpoint=744)
        calendar_box=columns.add("Календарь",3)
        day_box=columns.add("",2)
        tools = horizontal(calendar_box)
        back=self.button("‹",lambda:self.move_month(-1))
        back.setAccessibleName("Предыдущий период календаря")
        tools.addWidget(back)
        tools.addStretch()
        self.month_title = label("", "title")
        tools.addWidget(self.month_title)
        tools.addStretch()
        tools.addWidget(self.button("Сегодня", self.today))
        following=self.button("›",lambda:self.move_month(1))
        following.setAccessibleName("Следующий период календаря")
        tools.addWidget(following)
        filters=horizontal(calendar_box)
        self.calendar_period=self.combo([("Месяц","month"),("Неделя","week")])
        self.calendar_type=self.combo([("Все мероприятия",None),("Обычные сборы","regular"),("Капты","capt")])
        for picker,name in ((self.calendar_period,"Период календаря"),(self.calendar_type,"Тип мероприятия")):
            picker.setAccessibleName(name)
            filters.addWidget(picker,1)
            picker.currentIndexChanged.connect(self.draw_calendar)
        self.calendar_grid=QGridLayout()
        self.calendar_grid.setSpacing(5)
        calendar_box.addLayout(self.calendar_grid)
        self.calendar_day_title=label("События выбранного дня","title")
        day_box.addWidget(self.calendar_day_title)
        self.calendar_details=QVBoxLayout()
        day_box.addLayout(self.calendar_details)

    def move_month(self, step):
        if self.calendar_period.currentData()=="week":
            self.day+=timedelta(days=step*7)
            self.month=self.day.replace(day=1)
        else:
            self.month=(self.month+timedelta(days=32 if step>0 else -1)).replace(day=1)
            self.day=self.month
        self.draw_calendar()

    def today(self):
        self.day = datetime.now(self.zone()).date()
        self.month = self.day.replace(day=1)
        self.draw_calendar()

    def choose_day(self, day):
        self.day = day
        self.month = day.replace(day=1)
        self.draw_calendar()

    @cache_render
    def draw_calendar(self,*_):
        clear(self.calendar_grid)
        clear(self.calendar_details)
        week_mode=self.calendar_period.currentData()=="week"
        start=(self.day if week_mode else self.month)
        first=start-timedelta(days=start.weekday())
        title=(f"{first:%d.%m} – {first+timedelta(days=6):%d.%m.%Y}" if week_mode else
               f"{MONTHS[self.month.month-1]} {self.month.year}")
        self.month_title.setText(title)
        self.calendar_day_title.setText(f"Мероприятия · {self.day:%d.%m.%Y}")
        groups={}
        kind=self.calendar_type.currentData()
        for row in self.store.event_cards(self.current_guild(),history=True):
            if not kind or row["event_type"]==kind:
                groups.setdefault(self.local_date(row["starts"]).date(),[]).append(row)
        for column,name in enumerate(("Пн","Вт","Ср","Чт","Пт","Сб","Вс")):
            heading=label(name,"eyebrow")
            heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.calendar_grid.addWidget(heading,0,column)
            self.calendar_grid.setColumnStretch(column,1)
        for week in range(1,2 if week_mode else 7):
            for column in range(7):
                day=first+timedelta(days=(week-1)*7+column)
                count = len(groups.get(day, []))
                button = self.button(str(day.day) + (f"\n● {count} сбор." if count else ""),
                                     lambda selected=day: self.choose_day(selected))
                button.setObjectName("selectedDay" if day == self.day else "day")
                if count and day != self.day and day.month == self.month.month:
                    button.setStyleSheet("color:#ff6373")
                button.setFixedHeight(42)
                button.setMinimumWidth(0)
                button.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
                button.setEnabled(week_mode or day.month == self.month.month)
                button.setAccessibleName(f"{day:%d.%m.%Y}, сборов {count}")
                self.calendar_grid.addWidget(button, week, column)
        for row in groups.get(self.day, []):
            self.row_card(self.calendar_details, row["title"], self.event_subtitle(row),
                          f"{row['registered']}/{row['capacity']}", lambda event=row["id"]: self.event_dialog(event))
        if not groups.get(self.day):
            self.calendar_details.addWidget(label(f"{self.day:%d.%m.%Y} · сборов нет", "muted"))
        self.calendar_details.addWidget(self.button("Создать на эту дату", lambda: self.event_form(day=self.day), True),
                                        alignment=Qt.AlignmentFlag.AlignRight)

    @staticmethod
    def combo(items):
        widget = ChoiceBox()
        widget.setMinimumContentsLength(7)
        widget.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        for title, value in items:
            widget.addItem(title, value)
        return widget

    def form_dialog(self, title, *, key=None, size=None):
        dialog = fitted_dialog(self, title, self.preferences, key or title, size)
        outer = QVBoxLayout(dialog)
        area = QScrollArea()
        area.setObjectName("dialog-scroll")
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        content.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        form = QFormLayout(content)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setContentsMargins(12, 12, 12, 12)
        dialog.content_form = form
        area.setWidget(content)
        outer.addWidget(area, 1)
        return dialog, form

    def inline_form(self,box):
        form=QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        box.addLayout(form)
        return form

    @staticmethod
    def buttons(dialog, form, *, ok="Сохранить"):
        bar = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bar.button(QDialogButtonBox.StandardButton.Ok).setText(ok)
        bar.button(QDialogButtonBox.StandardButton.Cancel).setText("Отмена")
        bar.accepted.connect(dialog.accept)
        bar.rejected.connect(dialog.reject)
        dialog.layout().addWidget(bar)

    def accept(self, dialog, form, *, ok="Сохранить"):
        self.buttons(dialog, form, ok=ok)
        return dialog.exec() == QDialog.DialogCode.Accepted

    def confirm_dialog(self, title, prompt):
        box = QMessageBox(QMessageBox.Icon.Question, title, prompt, parent=self)
        accept = box.addButton("Подтвердить", QMessageBox.ButtonRole.AcceptRole)
        cancel = box.addButton("Отмена", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.exec()
        return box.clickedButton() is accept

    def warn(self, message):
        QMessageBox.warning(self, SERVICE, str(message))

    def write(self, callback):
        try:
            callback()
        except (ValueError, OSError) as exc:
            self.warn(exc)
            return False
        self.refresh()
        return True

    def show_profile(self, player):
        self.profile_key = (player["guild"], player["member"])
        self.profile_data = {key: value for key, value in dict(player).items() if key not in ("role_map", "family_status")}
        if self.stack.currentIndex()==PAGES.index("Состав семьи"):
            self.rc12_section,self.rc12_tab="Состав семьи","Профиль"
            self.apply_rc12_page("Состав семьи",self.rc12_section,self.rc12_tab)
        self.profile_status = self.status
        content = self.filters["Состав семьи"]["body"]
        clear(content)
        self.set_family_list_visible(False)
        title = player["nickname"] or player["name"]
        identifier=player["static_id"] or ""
        name_parts=title.rpartition("|")
        identity_details=f"Discord ID: {player['member']}"
        if not (identifier and name_parts[1] and name_parts[2].strip()==identifier):
            identity_details=f"Static ID: {identifier or '—'} · "+identity_details
        self.row_card(content,title,identity_details,None,avatar_url=player["avatar"])
        identity, identity_box = frame()
        roles = ", ".join(value[0] for value in json.loads(player["roles"]).values())
        joined = self.inventory.get(player["guild"], {}).get("member_joined", {}).get(player["member"])
        self.profile_joined = joined
        identity_box.addWidget(label(f"Роли · {roles or player['rank'] or 'Нет данных'}"))
        joined_text = self.local_date(joined).strftime("%d.%m.%Y") if joined else "Нет данных Discord"
        identity_box.addWidget(label(f"Вступление на сервер Discord · {joined_text}", "muted"))
        actions=QGridLayout()
        identity_box.addLayout(actions)
        for index,(caption, action) in enumerate((("Редактировать", self.family_identity_dialog),
                                ("Изменить роли", self.family_role_dialog), ("История действий", self.family_log_dialog))):
            button = self.button(caption, lambda method=action: method(player))
            button.setEnabled(caption == "История действий" or self.owner_access())
            actions.addWidget(button,index//2,index%2)
        if self.owner_access():
            from .personnel_ui import edit_baseline
            identity_box.addWidget(self.button("Служебная заметка и история", lambda: self.edit_member_note(player)))
            identity_box.addWidget(self.button("Дата получения ранга",
                lambda: edit_baseline(self, player["guild"], player["member"])))
        content.addWidget(identity)
        metrics = horizontal(content)
        start, end = month_window(self.store.settings(player["guild"])["zone"])
        summaries = self.store.attendance_summary(player["guild"],start,end-1,member=player["member"])
        for key,title in (("regular","Обычные сборы"),("capt","Капты")):
            item = summaries[key]
            card, box = frame()
            box.addWidget(label(title,"title"))
            box.addWidget(label(f"Явка · {percentage(item['rate'])} ({item['attended']} из {item['eligible']})"))
            box.addWidget(label(f"Фактических посещений: {item['visits']} · Без снимка: {item['unknown']}","muted"))
            metrics.addWidget(card,1)
        from .rc12_workspace import Columns
        history_columns = Columns(content)
        box = history_columns.add("История участия", 3)
        history = self.store.report(player["guild"], member=player["member"])
        visited = [row for row in history if row["state"] == "completed" and row["present"]]
        for row in visited[:5]:
            box.addWidget(self.button(f"{row['title']} · {self.local_date(row['starts']):%d.%m.%Y} · Посетил",
                                      lambda event=row["id"]: self.event_dialog(event)))
        if not visited:
            box.addWidget(label("Засчитанных посещений пока нет.", "muted"))
        box.addWidget(self.button("Вся история", lambda: self.profile_history(player)))
        paid=self.store.personal_paid(player["guild"],player["member"])
        summary=history_columns.add("История изменений", 2)
        for entry in self.store.family_history(player["guild"],player["member"])[:4]:
            action=entry["action"].removeprefix(f"Участник {player['member']} · ")
            summary.addWidget(label(f"{self.local_date(entry['stamp']):%d.%m.%Y %H:%M} · {action}","muted"))
        summary.addWidget(self.button("Весь журнал",lambda:self.family_log_dialog(player)))
        summary.addWidget(label("Подтверждённые выплаты","title"))
        for caption,total in zip(("Мероприятия","Капты","Самостоятельные выплаты"),paid):
            summary.addWidget(label(f"{caption} · {total:,} $".replace(","," "),"muted"))
        if player["synced"]:
            status = "Синхронизировано с Discord" if self.status == "Подключён" else "Последние сохранённые данные Discord"
            content.addWidget(label(status, "muted"))

    def close_profile(self):
        self.profile_key = None
        clear(self.family_profile)
        self.set_family_list_visible(True)
        self.draw_family_page()

    def profile_history(self, player):
        dialog, form = self.form_dialog("История игрока", size=(760, 530))
        rows = self.store.report(player["guild"], member=player["member"])
        form.addRow(label(f"Регистраций: {sum(row['registered'] for row in rows)}", "title"))
        def remove(event, title):
            if self.confirm_dialog("Удалить посещение", f"Удалить фактическую отметку игрока в сборе «{title}»?"):
                def changed(_):
                    dialog.accept()
                    self.refresh()
                reason, accepted = QInputDialog.getText(dialog, "Удаление посещения", "Причина (необязательно)")
                if accepted:
                    self.network(lambda worker: worker.attendance_admin(player["guild"], "remove", event, player["member"], reason),
                                 changed, operation="Удаление фактической отметки")
        if rows:
            records = [(row["title"], self.local_date(row["starts"]).strftime("%d.%m.%Y"),
                        STATES[row["state"]], "Да" if row["registered"] else "—",
                        "Да" if row["marked"] else "—",
                        self.button("Исключить", lambda event=row["id"], title=row["title"]: remove(event, title))
                        if row["marked"] and row["state"] == "completed" and self.owner_access() else "—") for row in rows]
            form.addRow(self.detail_table(("Мероприятие", "Дата", "Статус", "Запись", "Отметка", "Действие"),
                                          records, accessible_name="История участия",
                                          open_row=lambda index: self.event_dialog(rows[index]["id"])))
        else:
            form.addRow(label("История участия пуста.", "muted"))
        dialog.exec()

    def caller_dialog(self, profile, events):
        from .compact_stats import CompactTrend, RoundAvatar
        name = profile["nickname"] or profile["name"]
        dialog, form = self.form_dialog(name, size=(860, 580))
        avatar = RoundAvatar(name[:1].upper(), objectName="avatar")
        avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        avatar.setFixedSize(40, 40)
        self.show_avatar(avatar, profile["avatar"] or "")
        form.addRow(avatar, label(name, "title"))
        form.addRow(label(f"Static ID: {profile['static_id'] or '—'} · {profile['rank'] or 'Коллер'}", "muted"))
        completed = [row for row in events if row["state"] == "completed"]
        unique = set().union(*(row["marks"] for row in completed))
        possible = sum(row["eligible"] for row in completed)
        attended = sum(row["present"] for row in completed)
        cards = (("Проведено", len(completed)), ("Обычные сборы", sum(r["event_type"] == "regular" for r in completed)),
                 ("Капты", sum(r["event_type"] == "capt" for r in completed)),
                 ("Средняя явка", percentage(attended/possible if possible else None)),
                 ("Посещений", sum(len(row["marks"]) for row in completed)), ("Уникальных посетителей", len(unique)))
        for offset in (0, 3):
            row = QWidget()
            layout = QHBoxLayout(row)
            layout.setContentsMargins(0, 0, 0, 0)
            for title, value in cards[offset:offset+3]:
                self.metric_card(layout, title, value)
            form.addRow(row)
        unknown = [row for row in completed if not row["scope_known"]]
        unknown_visits = sum(len(row["marks"]) for row in unknown)
        form.addRow(label(f"Явка по снимкам: {attended} из {possible} · Покрытие: "
                          f"{len(completed) - len(unknown)} из {len(completed)} мероприятий · "
                          f"Посещений без снимка: {unknown_visits}", "muted"))
        form.addRow(label("Явка · последние 6 мероприятий с достоверным снимком", "title"))
        items = sorted((row for row in completed if row["eligible"]), key=lambda row: row["starts"])
        form.addRow(CompactTrend([(self.local_date(row["starts"]).strftime("%d.%m\n%H:%M"),
                                    row["present"]*100/row["eligible"]) for row in items], percent=True))
        if not completed:
            form.addRow(label("Завершённых мероприятий за период нет.", "muted"))
        if completed:
            form.addRow(self.statistics_table(completed))
        dialog.exec()

    def setup_stats(self):
        from .rc12_ui import panel
        from .rc12_workspace import Columns
        body = self.bodies["Статистика"]
        filter_box=panel(body,"Фильтры")
        bar = horizontal(filter_box)
        self.period = self.combo([("Сегодня", 0), ("Последние 7 дней", 7), ("Последние 30 дней", 30),
                                  ("Этот месяц", -1), ("Свой период", None), ("Прошлый месяц", -2), ("Вся история", -3)])
        self.period.setCurrentIndex(3)
        self.first_date = PageDateEdit(QDate.currentDate(), calendarPopup=True)
        self.last_date = PageDateEdit(QDate.currentDate(), calendarPopup=True)
        for widget in (self.first_date, self.last_date):
            widget.setDisplayFormat("dd.MM.yyyy")
        self.stats_member = ChoiceBox()
        self.stats_member.setEditable(True)
        self.stats_member.completer().setFilterMode(Qt.MatchFlag.MatchContains)
        self.stats_role = self.combo([("Все роли", None)])
        self.stats_member.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.stats_member.setMinimumContentsLength(13)
        for widget in (self.period, self.stats_member, self.stats_role):
            bar.addWidget(widget, 1)
        tools = horizontal(filter_box)
        self.stats_kind = QLineEdit()
        self.stats_kind.setPlaceholderText("Название сбора")
        self.stats_event_type=self.combo([("Обычные сборы","regular"),("Капты","capt")])
        self.stats_event_type.setAccessibleName("Тип мероприятия в статистике")
        tools.addWidget(self.stats_event_type)
        tools.addWidget(self.first_date)
        tools.addWidget(self.last_date)
        self.capt_metrics = QVBoxLayout()
        self.stats_caller = QLineEdit()
        self.stats_caller.setPlaceholderText("Имя коллера")
        filters=horizontal(filter_box)
        filters.addWidget(self.stats_kind,1)
        filters.addWidget(self.stats_caller,1)
        filters.addWidget(self.button("Новый период",lambda:self.open_rc12_route("Управление данными","Периоды")))
        if self.test_profile:
            tools.addWidget(self.button("Архив TEST",self.test_archive_dialog))
        self.stats_metrics = QVBoxLayout()
        body.addLayout(self.stats_metrics)
        columns=Columns(body)
        box=columns.add("Активность по дням",3)
        self.stats_chart = Bars()
        box.addWidget(self.stats_chart)
        self.stats_chart_empty=label("Пока нет данных","muted")
        box.addWidget(self.stats_chart_empty)
        results_box=columns.add("",2)
        self.stats_title=label("Посещения участников","title")
        results_box.addWidget(self.stats_title)
        self.stats_recent=QVBoxLayout()
        results_box.addLayout(self.stats_recent)
        results_box.addLayout(self.capt_metrics)
        tools = horizontal(results_box)
        tools.addWidget(self.button("Выбрать месяц", self.pick_stats_month))
        tools.addWidget(self.button("Детализация", self.stats_detail))
        results_box.addWidget(self.button("Периоды и очистка",lambda:self.open_rc12_route("Управление данными","Периоды")))
        tools.addStretch()
        self.stats_error = label("", "muted")
        body.addWidget(self.stats_error)
        self.period.currentIndexChanged.connect(self.change_period)
        for widget in (self.first_date, self.last_date):
            widget.dateChanged.connect(self.change_dates)
        for widget in (self.stats_kind, self.stats_caller):
            widget.textChanged.connect(self.draw_stats)
        self.stats_member.currentTextChanged.connect(self.draw_stats)
        self.stats_role.currentIndexChanged.connect(self.draw_stats)
        self.stats_event_type.currentIndexChanged.connect(self.draw_stats)
        self.change_period()

    def change_period(self):
        days = self.period.currentData()
        self.period_anchor = datetime.now(self.zone()).date()
        if days is not None:
            last = self.period_anchor
            if days == -2:
                last = last.replace(day=1)-timedelta(days=1)
            first = (last.replace(day=1) if days in (-1, -2) else date(2000, 1, 1) if days == -3
                     else last-timedelta(days=max(0, days-1)))
            for widget, value in ((self.first_date, first), (self.last_date, last)):
                widget.blockSignals(True)
                widget.setDate(QDate(value.year, value.month, value.day))
                widget.blockSignals(False)
        self.draw_stats()

    def pick_stats_month(self):
        today = datetime.now(self.zone()).date()
        value, accepted = QInputDialog.getText(self, "Выбор месяца", "Месяц и год (ММ.ГГГГ)", text=today.strftime("%m.%Y"))
        if not accepted:
            return
        try:
            first = datetime.strptime(value.strip(), "%m.%Y").date()
        except ValueError:
            return self.warn("Введите месяц и год в формате ММ.ГГГГ.")
        last = first.replace(day=calendar.monthrange(first.year, first.month)[1])
        for widget, value in ((self.first_date, first), (self.last_date, last)):
            with QSignalBlocker(widget):
                widget.setDate(QDate(value.year, value.month, value.day))
        self.change_dates()

    def change_dates(self):
        self.period.blockSignals(True)
        self.period.setCurrentIndex(self.period.findData(None))
        self.period.blockSignals(False)
        self.draw_stats()

    def stats_data(self):
        zone = self.zone()
        first, last = self.first_date.date().toPython(), self.last_date.date().toPython()
        begin, end = date_bounds(first, last, zone.key)
        guild = self.current_guild()
        begin = max(begin,self.store.statistics_period(guild))
        kind, caller = self.stats_kind.text().casefold(), self.stats_caller.text().casefold()
        category = "capt" if self.stats_event_type.currentIndex() else "regular"
        member = self.stats_member.currentData()
        if self.stats_member.findText(self.stats_member.currentText()) < 0:
            member = None
            if self.stats_member.currentText().strip():
                raise ValueError("Выберите участника из результатов поиска.")
        rows = [row for row in self.store.analytics(guild, begin, end, role=self.stats_role.currentData(), member=member) if row["state"] == "completed"
                and (not category or row["event_type"] == category)
                and kind in row["title"].casefold() and caller in row["organizer_name"].casefold()]
        people = []
        scoped = []
        for event in rows:
            eligible, present, marks = self.store.event_scope(
                event["id"], role=self.stats_role.currentData(), member=member, statistics=True)
            if member and not eligible and not marks:
                continue
            people.extend({"member": marker, "id": event["id"]} for marker in marks)
            scoped.append(dict(event) | {"scope_known": eligible is not None, "eligible": eligible or 0,
                                         "present": present or 0, "actual_marks": len(marks)})
        rows = scoped
        return rows, people, first, last

    @cache_render
    def draw_stats(self, *_):
        guild = self.current_guild()
        role = self.stats_role.currentData()
        settings = self.store.settings(guild)
        selected = settings.get("statistics_roles") or []
        available = self.inventory.get(guild, {}).get("roles", [])
        options = [("Все роли", None)] + [(name, identifier) for identifier, name in available
                                                     if not selected or identifier in selected]
        if options != [(self.stats_role.itemText(i), self.stats_role.itemData(i)) for i in range(self.stats_role.count())]:
            with QSignalBlocker(self.stats_role):
                self.stats_role.clear()
                for name, identifier in options:
                    self.stats_role.addItem(name, identifier)
                self.stats_role.setCurrentIndex(max(0, self.stats_role.findData(role)))
        choices = [("Все участники", None)] + [
            ((row["nickname"] or row["name"]) + (f" · {row['static_id']}" if row["static_id"] else ""), row["member"])
            for row in self.store.directory(self.current_guild())]
        current_items = [(self.stats_member.itemText(i), self.stats_member.itemData(i))
                         for i in range(self.stats_member.count())]
        if choices != current_items:
            selected = self.stats_member.currentData()
            self.stats_member.blockSignals(True)
            self.stats_member.clear()
            for title, value in choices:
                self.stats_member.addItem(title, value)
            self.stats_member.setCurrentIndex(max(0, self.stats_member.findData(selected)))
            self.stats_member.blockSignals(False)
        clear(self.stats_metrics)
        clear(self.capt_metrics)
        clear(self.stats_recent)
        try:
            rows, people, first, last = self.stats_data()
        except ValueError as exc:
            self.stats_error.setText(str(exc))
            self.stats_chart.set_data([])
            self.stats_chart.hide()
            self.stats_chart_empty.show()
            return
        known = [row for row in rows if row["scope_known"]]
        eligible = sum(row["eligible"] for row in known)
        present = sum(row["present"] for row in known)
        note = f"{present} из {eligible} возможных посещений" if eligible else "Нет данных о возможных посещениях."
        if len(known) != len(rows):
            note += f" Без достоверного снимка: {len(rows) - len(known)}."
        self.stats_error.setText(note)
        values = (("Проведено", len(rows)),("Допущено к участию (по истории)",eligible),("Сборы без данных о допуске",len(rows)-len(known)),
                  ("Средняя явка", percentage(present / eligible if eligible else None)),
                  ("Уникальные посетители",len({row["member"] for row in people})),("Всего посещений",len(people)))
        for start in (0, 3):
            column = QHBoxLayout()
            self.stats_metrics.addLayout(column)
            for title, value in values[start:start+3]:
                self.metric_card(column, title, value)
        self.stats_chart.setAccessibleName("Фактические посещения по датам")
        day_counts = Counter()
        for row in rows:
            day_counts[self.local_date(row["completed_at"] or row["starts"]).date()] += row["actual_marks"]
        chart_first = max(first, last - timedelta(days=13))
        days = [chart_first + timedelta(days=i) for i in range((last-chart_first).days+1)]
        self.stats_chart.set_data([(day.strftime("%d.%m"), day_counts[day]) for day in days] if rows else [], counts=True)
        self.stats_chart.setVisible(bool(rows))
        self.stats_chart_empty.setVisible(not rows)
        self.stats_title.setText("Результаты каптов" if self.stats_event_type.currentData()=="capt" else "Посещения участников")
        if rows:
            labels={p["member"]:p["nickname"] or p["name"] for p in self.store.directory(guild)}
            visits=Counter(item["member"] for item in people)
            if visits:
                self.stats_recent.addWidget(self.detail_table(("Участник","Посещения"),
                    [(labels.get(member,f"Discord ID {member}"),count) for member,count in visits.most_common(10)],
                    accessible_name="Посещения участников"))
        else:
            self.stats_recent.addWidget(label("За выбранный период нет завершённых мероприятий.","muted"))
        if self.stats_event_type.currentIndex() and guild and rows:
            begin, end = date_bounds(first,last,self.zone().key)
            info = self.store.capt_statistics(guild,begin,end,events=[row["id"] for row in rows],
                                              member=self.stats_member.currentData())
            known_wins=info["win"]+info["loss"]
            self.capt_metrics.addWidget(label(f"Победы: {info['win']} · Поражения: {info['loss']} · "
                f"Побед: {percentage(info['win']/known_wins if known_wins else None)} · Без исхода: {info['unknown']}"))
            self.capt_metrics.addWidget(label(f"Киллы: {info['kills']} · Подтверждено к оплате: {info['confirmed_kills']} · "
                                              f"Урон: {info['damage'] if info['damage_records'] else 'нет данных'} · "
                                              f"Начислено: {info['accrued']:,} $ · Оплачено: {info['paid']:,} $"))
            if info["players"]:
                self.capt_metrics.addWidget(self.detail_table(("Игрок","Киллы","В победах"),
                    [(p["name"],p["kills"],p["winning_kills"]) for p in info["players"]][:20],
                    accessible_name="Рейтинг каптов"))

    def export_stats(self):
        try:
            rows, _, _, _ = self.stats_data()
        except ValueError as exc:
            self.warn(exc)
            return
        destination, _ = QFileDialog.getSaveFileName(self, "Сохранить отчёт", "cramer-report.csv", "CSV (*.csv)")
        if destination:
            with open(destination, "w", encoding="utf-8-sig", newline="") as stream:
                writer = csv.writer(stream, delimiter=";")
                writer.writerow(("Сбор", "Дата", "Коллер", "Доступно", "Посетили"))
                for row in rows:
                    writer.writerow([self.safe_csv(value) for value in (row["title"], self.local_date(row["starts"]).isoformat(),
                                     row["organizer_name"], row["eligible"], row["present"])])

    @staticmethod
    def safe_csv(value):
        return "'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")) else value

    def detail_table(self, headers, rows, *, accessible_name, open_row=None):
        table = QTableWidget(len(rows), len(headers))
        table.setAccessibleName(accessible_name)
        table.setHorizontalHeaderLabels(headers)
        table.setAlternatingRowColors(True)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        table.verticalHeader().hide()
        table.verticalHeader().setDefaultSectionSize(44)
        table.horizontalHeader().setMinimumSectionSize(30)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        for index, values in enumerate(rows):
            for column, value in enumerate(values):
                if isinstance(value, QWidget):
                    table.setCellWidget(index, column, value)
                else:
                    item = QTableWidgetItem(str(value))
                    item.setToolTip(str(value))
                    table.setItem(index, column, item)
        table.setMinimumHeight(34 + min(len(rows), 6) * 44)
        if open_row:
            table.cellActivated.connect(lambda index, _: open_row(index))
        return table

    def statistics_table(self, rows):
        values = [(row["title"], "Капт" if row["event_type"] == "capt" else "Сбор",
                   self.local_date(row["starts"]).strftime("%d.%m.%Y"), row["organizer_name"],
                   row.get("actual_marks", len(row.get("marks", ()))),
                   row["eligible"] if row.get("scope_known") else "Нет данных",
                   percentage(attendance_rate([row])), row["capacity"] or "Без лимита") for row in rows]
        return self.detail_table(
            ("Мероприятие", "Тип", "Дата", "Организатор", "Отметки", "Допуск", "Явка", "Мест"),
            values, accessible_name="История мероприятий",
            open_row=lambda index: self.event_dialog(rows[index]["id"]))

    def stats_detail(self):
        try:
            rows, _, _, _ = self.stats_data()
        except ValueError as exc:
            self.warn(exc)
            return
        dialog, form = self.form_dialog("Детализация", size=(900, 490))
        if rows:
            form.addRow(label("Выберите строку и нажмите Enter или дважды щёлкните, чтобы открыть мероприятие.", "muted"))
            form.addRow(self.statistics_table(rows))
        else:
            form.addRow(label("За этот период завершённых сборов нет.", "muted"))
        dialog.exec()

    def confirm_static_ids(self, roster):
        candidates = {row["member"]: row["suggested_static"] for row in roster if row.get("suggested_static")}
        detail = "\n".join(f"{row['nickname']}: {candidates[row['member']]}" for row in roster if row["member"] in candidates)
        if candidates and not self.confirm_dialog("Дополнить Static ID",
                "Использовать актуальные Static ID из профилей Discord только для этой выплаты?\n" + detail):
            return None
        return candidates

    def contract_dialog(self, event, defaults=None):
        guild, number = event["guild"], event["id"]
        def save(result):
            text, created = result
            suggested = re.sub(r'[<>:"/\\|?*]+', "_", event["title"]).strip(". ") or "contract"
            path, _ = QFileDialog.getSaveFileName(self, "Сохранить выплату за контракт", suggested + ".txt", "Текст (*.txt)")
            if not path:
                return
            target = Path(path)
            if target.suffix.lower() != ".txt":
                target = target.with_suffix(".txt")
            try:
                with target.open("x", encoding="utf-8", newline="") as stream:
                    stream.write(text)
            except OSError:
                self.warn("Не удалось сохранить файл. Выберите новое имя в доступной папке.")
                return
            if self.confirm_dialog("Выплата за контракт",
                                   ("Файл сохранён." if created else "Сохранена копия ранее сформированной выплаты.")
                                   + " Открыть файл?"):
                if sys.platform == "win32":
                    QProcess.startDetached("notepad.exe", [str(target)])
                else:
                    QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))
        if defaults is None:
            return self.read_for_dialog("finance_defaults",(guild,number),{"kind":"contract"},
                                        lambda result:self.contract_dialog(event,result))
        _, roster, _ = defaults
        approved = self.confirm_static_ids(roster)
        if approved is None:
            return
        self.network(lambda worker: worker.export_contract(guild, number, static_ids=approved), save, self.warn,
                     operation="Формирование выплаты за контракт")

    def add_late_dialog(self, event, dialog, players=None):
        guild, number = event["guild"], event["id"]
        if players is None:
            return self.read_for_dialog("directory",(guild,),{},lambda rows:self.add_late_dialog(event,dialog,rows))
        if not players:
            self.warn("Обновите состав Discord.")
            return
        names = [f"{row['nickname'] or row['name']} · {row['static_id'] or 'Static ID отсутствует'} ({row['member']})"
                 for row in players]
        name, accepted = QInputDialog.getItem(dialog,"Добавить участника","Участник",names,0,False)
        if accepted:
            member = players[names.index(name)]["member"]
            self.network(lambda worker: worker.add_late_member(guild, number, member),
                         lambda _: (dialog.accept(), self.refresh()), self.warn,
                         operation="Ручное добавление участника")

    def event_dialog(self, event, *, trash=False, data=None):
        guild = self.current_guild()
        if data is None:
            def load():
                row = next((item for item in self.store.event_cards(guild,trash=trash) if item["id"]==event),None)
                if not row:
                    return ()
                capt = (self.store.capt_detail(guild,event) if not trash and row["state"]=="completed"
                        and row["event_type"]=="capt" else None)
                return row,self.store.event_scope(event),self.store.registration(event),capt,list(self.store.event_detail(event))
            return self.load_dialog_data(load,lambda result:self.event_dialog(event,trash=trash,data=result)
                                         if self.current_guild()==guild else None)
        if not data:
            return
        row, (eligible,present,marks), config, capt, roster = data
        dialog, form = self.form_dialog(row["title"], key="event-details", size=(880, 620))
        form.addRow(label(row["title"], "title"))
        form.addRow(label(self.event_subtitle(row), "muted"))
        if row["place"]:
            form.addRow("Место", label(row["place"]))
        if row["description"]:
            form.addRow("Описание", label(row["description"]))
        values = (("Допущено", eligible if eligible is not None else "Нет данных"),
                  ("Записалось", row["registered"]+row["reserve"]), ("Отметилось", len(marks)),
                  ("Основной состав", row["registered"]), ("Резерв", row["reserve"]),
                  ("Явка", percentage(present / eligible if eligible else None)))
        for offset in (0, 3):
            metrics = QWidget()
            grid = QHBoxLayout(metrics)
            grid.setContentsMargins(0, 0, 0, 0)
            for title, value in values[offset:offset+3]:
                self.metric_card(grid, title, value)
            form.addRow(metrics)
        form.addRow(label(f"Фактическая посещаемость: {present} из {eligible}" if eligible else
                          "Точный процент недоступен: нет достоверного снимка или допущенных игроков.", "muted"))
        if row["message"]:
            url = QUrl(f"https://discord.com/channels/{row['guild']}/{row['channel']}/{row['message']}")
            form.addRow(self.button("Открыть в Discord", lambda: QDesktopServices.openUrl(url)))
        if not trash:
            form.addRow(self.button("Копировать в новый сбор", lambda: (dialog.accept(),self.copy_rc12_event(row,config))))
        def action(key, text):
            if self.confirm_dialog(text, f"{text} для сбора «{row['title']}»?"):
                async def apply(worker):
                    await worker.desktop_action(event, key)
                self.network(apply, lambda _: (dialog.accept(), self.refresh()))
        if trash and self.owner_access():
            form.addRow(self.button("Восстановить",lambda:self.restore_rc12_event(guild,event,dialog)))
        if row["state"] == "active" and not trash:
            top = QWidget()
            controls = QHBoxLayout(top)
            controls.setContentsMargins(0, 0, 0, 0)
            controls.addWidget(self.button("Добавить участника", lambda: self.add_late_dialog(row, dialog)))
            controls.addWidget(self.button("Редактировать", lambda: (dialog.accept(),self.event_form(dict(row) | config, event=event))))
            complete = (lambda: self.capt_finish_dialog(row["guild"],event,done=dialog.accept)) if row["event_type"]=="capt" else (
                lambda: action("completed","Завершить"))
            controls.addWidget(self.button("Завершить капт" if row["event_type"]=="capt" else "Завершить",complete,True))
            form.addRow(top)
            registration = QWidget()
            buttons = QHBoxLayout(registration)
            buttons.setContentsMargins(0, 0, 0, 0)
            if not row["closed"]:
                buttons.addWidget(self.button("Закрыть бесшумно", lambda: action("quiet", "Закрыть бесшумно")))
                if row["event_type"]=="capt" or not config.get("rc4_finish_minutes"):
                    optional=QMenu(dialog)
                    optional.addAction("Закрыть с тегом",lambda:action("tag","Закрыть с тегом"))
                    more=QPushButton("Дополнительно")
                    more.setMenu(optional)
                    buttons.addWidget(more)
            elif row["starts"] > datetime.now(self.zone()).timestamp():
                buttons.addWidget(self.button("Открыть регистрацию", lambda: action("open", "Открыть регистрацию")))
            buttons.addStretch()
            buttons.addWidget(self.button("Отменить сбор", lambda: action("cancelled", "Отменить сбор")))
            form.addRow(registration)
        if row["state"] != "active" and not trash:
            if row["state"] == "completed":
                if row["event_type"] == "capt":
                    from .capt_results import OUTCOMES
                    form.addRow(label(OUTCOMES.get(capt["outcome"],"Ожидает исхода"),"title"))
                    if self.owner_access():
                        form.addRow(self.button("Проверка результатов",lambda: self.capt_review_dialog(row["guild"],event),True))
                else:
                    form.addRow(self.button("Выплата за контракт", lambda: self.contract_dialog(row), True))
            if self.owner_access():
                form.addRow(self.button("Удалить сбор", lambda: self.history_operation("delete", ids=[event], done=dialog.accept)))
        results={p["member"]:p["kills"] for p in capt["players"]} if capt else {}
        for reserved, title in (((False,"Основной состав"),(True,"Резерв")) if row["event_type"]=="capt" else ((False,"Основной состав"),)):
            form.addRow(label(title, "title"))
            players = [dict(player) for player in roster if bool(player["reserved"]) == reserved]
            if not players:
                form.addRow(label("В этом списке пока никого нет.", "muted"))
                continue
            values = []
            for player in players:
                from .compact_stats import RoundAvatar
                avatar = RoundAvatar(player["name"][:1].upper(), objectName="avatar")
                avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
                avatar.setFixedSize(40, 40)
                self.show_avatar(avatar, player.get("avatar") or "")
                actions = QPushButton("Действия")
                menu = QMenu(actions)
                member = player["member"]
                if member in marks and self.owner_access():
                    def exclude(_checked=False, member=member):
                        reason, ok = QInputDialog.getText(dialog, "Исключить отметку", "Причина")
                        if ok and self.confirm_dialog("Исключить отметку", "Отметка будет исключена из статистики. Контракт сохранится."):
                            self.network(lambda worker: worker.attendance_admin(row["guild"], "remove", event, member, reason),
                                         lambda _: (dialog.accept(), self.refresh()), operation="Исключение отметки")
                    menu.addAction("Исключить отметку", exclude)
                if row["state"] == "active":
                    menu.addAction("Удалить из записи", lambda _checked=False, member=member: action(f"kick:{member}", "Удалить игрока"))
                actions.setMenu(menu)
                actions.setEnabled(bool(menu.actions()))
                values.append((avatar, player["name"], player["static_id"] or "Не указан",
                               player.get("rank") or "—", "Готов" if player["ready"] else "—",
                               "Посетил" if member in marks else "—",
                               *((results.get(member) if results.get(member) is not None else "—",) if capt else ()),actions))
            table = self.detail_table(("Фото", "Ник", "Static ID", "Роль", "Готовность", "Отметка", *(("Киллы",) if capt else ()), "Действия"),
                                      values, accessible_name=title)
            table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
            table.setColumnWidth(0, 52)
            if row["event_type"] == "regular":
                roster_box = QVBoxLayout()
                roster_box.addWidget(table)
                roster_box.addStretch(1)
                form.addRow(roster_box)
                _EventRosterFit(dialog, table)
            else:
                form.addRow(table)
        dialog.exec()

    def event_fields(self, form, data, *, access=None, timers=None, rates=None):
        access=access if access is not None else form
        timers=timers if timers is not None else form
        rates=rates if rates is not None else form
        values = {}
        for key, title, limit in (("title", "Название", 150), ("place", "Место", 250)):
            item = QLineEdit(data.get(key, ""))
            item.setMaxLength(limit)
            form.addRow(title, item)
            values[key] = item
        desc = QTextEdit()
        desc.setPlainText(data.get("description", ""))
        desc.setFixedHeight(85)
        form.addRow("Описание", desc)
        values["description"] = desc
        for key, title, default, minimum in (("capacity", "Основных мест", 20 if data.get("event_type")=="capt" else 30, 1),
                                               ("reserve_limit", "Лимит резерва", -1, -1)):
            widget = PageSpinBox()
            widget.setRange(minimum, 500)
            value = data.get(key, default)
            widget.setValue(default if value is None else value)
            if key == "reserve_limit":
                widget.setSpecialValueText("Без ограничения")
            form.addRow(title, widget)
            values[key] = widget
        guild = data.get("guild") or self.current_guild()
        inventory = self.inventory.get(guild, {})
        settings = self.store.settings(guild)
        choices = inventory.get("roles", [])
        selected_roles = data.get("roles", settings.get("family_roles", []))
        values["roles"] = self.role_picker(choices, selected_roles, guild=guild)
        access.addRow("Кто может участвовать", values["roles"])
        event_type = self.combo([("Обычный сбор", "regular"), ("Капт", "capt")])
        event_type.setCurrentIndex(max(0,event_type.findData(data.get("event_type","regular"))))
        event_type.setEnabled(not data.get("id") and "event_type" not in data)
        values["event_type"] = event_type
        form.addRow("Тип публикации", event_type)
        cutoff = PageSpinBox()
        cutoff.setRange(-1, 1440)
        cutoff.setSpecialValueText("В момент начала")
        minutes = settings["registration_close_before"] if settings["auto_registration_close"] else -1
        if data.get("starts"):
            minutes = max(0, (data["starts"]-data["closes"])//60) if data.get("closes") is not None else -1
        cutoff.setValue(data.get("close_before", minutes))
        values["close_before"] = cutoff
        if data.get("id") and not data.get("rc4_finish_minutes"):
            timers.addRow("Закрыть регистрацию до начала, мин", cutoff)
        else:
            cutoff.hide()
            finish=self.combo([("5 минут",5),("10 минут",10)])
            finish.setCurrentIndex(int(data.get("rc4_finish_minutes",5)==10))
            values["finish_minutes"]=finish
            timers.addRow("Завершение после закрытия",finish)
        def reserve_visibility():
            field=values["reserve_limit"]
            field.setVisible(event_type.currentData()=="capt")
            companion=form.labelForField(field)
            if companion:
                companion.setVisible(field.isVisibleTo(form.parentWidget()))
        event_type.currentIndexChanged.connect(reserve_visibility)
        reserve_visibility()
        if not data.get("id"):
            individual = QCheckBox("Индивидуальные ставки")
            individual.setChecked(data.get("capt_rates") is not None)
            rates.addRow("Выплаты за капт", individual)
            values["capt_custom_rates"] = individual
            globals_ = settings["capt_rate"], settings["capt_damage_rate"]
            for key, title, amount in zip(("capt_kill_rate", "capt_damage_rate"),
                    ("За килл", "За 500 урона при 0 киллов"), data.get("capt_rates") or globals_):
                rate = PageSpinBox()
                rate.setRange(0, 1_000_000_000)
                rate.setValue(amount)
                rates.addRow(title, rate)
                values[key] = rate
            def rate_visibility():
                capt = event_type.currentData() == "capt"
                rates.setRowVisible(individual, capt)
                for key in ("capt_kill_rate", "capt_damage_rate"):
                    rates.setRowVisible(values[key], capt and individual.isChecked())
            def reset_rates(checked):
                if not checked:
                    values["capt_kill_rate"].setValue(globals_[0])
                    values["capt_damage_rate"].setValue(globals_[1])
                rate_visibility()
            event_type.currentIndexChanged.connect(rate_visibility)
            individual.toggled.connect(reset_rates)
            rate_visibility()
        notify_choices = choices
        for key, title, options in (
            ("role", "Кого уведомить", notify_choices),
            ("voice", "Голосовой канал", inventory.get("voice", [])),
            ("channel", "Канал публикации", inventory.get("channels", [])),
        ):
            fallback = data.get(key, 0)
            if key=="channel" and not fallback:
                fallback=settings["channels"].get("capt" if data.get("event_type")=="capt" else "public",0)
            selected = [(option[0],option[1]) for option in options
                        if key!="channel" or len(option)<3 or option[2]]
            if fallback and fallback not in dict(selected):
                selected.append((fallback, f"Недоступный выбор · ID {fallback}"))
            item = self.combo([("Не выбран", 0), *((name, value) for value,name in selected)])
            item.setCurrentIndex(max(0, item.findData(fallback)))
            access.addRow(title, item)
            values[key] = item
            if key=="channel":
                item.setEnabled(not data.get("id"))
        def defaults_for_type():
            capt = event_type.currentData() == "capt"
            roles = settings.get("capt_notification_roles" if capt else "notification_roles", [])
            voice = settings["channels"].get("capt_voice" if capt else "voice", 0)
            for key, identifier in (("role", roles[0] if roles else 0), ("voice", voice),
                                    ("channel",settings["channels"].get("capt" if capt else "public",0))):
                picker = values[key]
                index = picker.findData(identifier)
                if index < 0 and identifier:
                    picker.addItem(f"Недоступный выбор · ID {identifier}", identifier)
                    index = picker.count() - 1
                picker.setCurrentIndex(max(0,index))
        if not data.get("id"):
            if not any(key in data for key in ("role","voice","channel")):
                defaults_for_type()
            event_type.currentIndexChanged.connect(defaults_for_type)
        return values

    @staticmethod
    def collect_fields(widgets):
        values = {}
        for key, widget in widgets.items():
            if isinstance(widget, QLineEdit):
                values[key] = widget.text().strip()
            elif isinstance(widget, QTextEdit):
                values[key] = widget.toPlainText().strip()
            elif isinstance(widget, QSpinBox):
                values[key] = widget.value()
            elif isinstance(widget, QComboBox):
                values[key] = widget.currentData()
            elif isinstance(widget, MultiChoice):
                values[key] = GarpiWindow.checked_roles(widget)
            else:
                values[key] = widget.isChecked()
        if not values["title"] or len(values["description"]) > 1500:
            raise ValueError("Укажите название. Описание — до 1500 символов.")
        values["kind"] = values["title"][:80]
        values["reserve_limit"] = None if values["reserve_limit"] < 0 else values["reserve_limit"]
        if "capt_custom_rates" in values:
            individual = values.pop("capt_custom_rates")
            rates = values.pop("capt_kill_rate"), values.pop("capt_damage_rate")
            if individual and values["event_type"] == "capt":
                values["capt_rates"] = rates
        return values

    def event_form(self, data=None, *, event=None, day=None):
        return self.open_rc12_event(data,event=event,day=day)

    @staticmethod
    def event_editor_state(widgets,start):
        result=[]
        for widget in widgets.values():
            if isinstance(widget,QLineEdit):
                result.append(widget.text())
            elif isinstance(widget,QTextEdit):
                result.append(widget.toPlainText())
            elif isinstance(widget,QSpinBox):
                result.append(widget.value())
            elif isinstance(widget,QComboBox):
                result.append(widget.currentData())
            elif isinstance(widget,MultiChoice):
                result.append(tuple(widget.selected))
            else:
                result.append(widget.isChecked())
        return result,start.dateTime().toSecsSinceEpoch()

    def event_preview(self, guild, fields, event):
        from .render import publication_buttons, event_embed, event_kind, guild_style, status_text
        settings = self.store.settings(guild)
        cached = self.inventory.get(guild, {})
        current = dict(self.store.event(event, guild)) if event else {"id": 0, "organizer": 0, "state": "active"}
        config = {"closed":False} | ({"rc4_finish_minutes":fields.get("finish_minutes",5)} if not event else {}) | (
            self.store.registration(event) if event else {}) | fields
        if fields["event_type"] == "capt":
            rates = self.store.capt_detail(guild,event) if event else None
            config["display_rates"] = ((rates["rate"],rates["damage_rate"]) if rates else
                                       fields.get("capt_rates") or (settings["capt_rate"],settings["capt_damage_rate"]))
        entry = current | fields
        players = [dict(row) for row in self.store.lineup(event)] if event else []
        kind = event_kind(entry, config)
        style = guild_style(settings, kind)
        embed = event_embed(entry, config, players, style)
        names = {str(row["member"]): row["name"] for row in players}
        names[str(entry["organizer"])] = (next((row["organizer_name"] for row in self.store.event_cards(guild)
                                               if row["id"] == event), None)
                                           or cached.get("organizer_name") or "Владелец приложения Discord")
        roles = {str(identifier): name for identifier, name in cached.get("roles", [])}
        channels = {str(identifier): name for identifier, name in cached.get("voice", [])}
        def display(markdown):
            text = re.sub(r"<t:(\d+):[^>]+>", lambda match: self.local_date(int(match[1])).strftime("%d.%m.%Y · %H:%M"), markdown)
            text = re.sub(r"<@&(\d+)>", lambda match: "@" + roles.get(match[1], "Роль Discord"), text)
            text = re.sub(r"<#(\d+)>", lambda match: channels.get(match[1], "Голосовой канал недоступен"), text)
            return re.sub(r"<@(\d+)>", lambda match: "@" + names.get(match[1], "Участник Discord"), text).replace("**", "")
        dialog, form = self.form_dialog("Предпросмотр Discord", key="event-preview", size=(640, 670))
        description = label("Cramer · Предпросмотр", "muted")
        form.addRow(description)
        card, box = frame()
        card.setObjectName("discordPreviewCard")
        card.setStyleSheet(f"#discordPreviewCard {{ border-left: 4px solid #{embed.colour.value:06x}; }}")
        if status := status_text(style, kind):
            box.addWidget(label(status))
        if fields["role"]:
            configured=settings.get("capt_notification_roles" if fields["event_type"]=="capt" else "notification_roles",[])
            if event:
                identifiers=config.get("notification_roles",[]) if current["role"]==fields["role"] else []
            else:
                identifiers=configured if configured and configured[0]==fields["role"] else []
            identifiers=identifiers or [fields["role"]]
            box.addWidget(label(" ".join("@"+roles.get(str(identifier),f"Роль Discord · ID {identifier}")
                                         for identifier in identifiers)))
        box.addWidget(label(embed.title, "title"))
        body = label(display(embed.description or ""))
        body.setTextFormat(Qt.TextFormat.PlainText)
        box.addWidget(body)
        if fields["place"] and "place" not in style["fields"]:
            box.addWidget(label(f"Место · {fields['place']}"))
        if config.get("closes") is not None and not config["closed"]:
            box.addWidget(label(f"Закрытие записи · {self.local_date(config['closes']):%d.%m.%Y · %H:%M}"))
        form.addRow(card)
        controls = QWidget()
        row = QGridLayout(controls)
        specs=publication_buttons(kind,style,modern=fields["event_type"] if config.get("rc4_finish_minutes") else None,
                                  capture=fields["event_type"]=="capt")
        if fields["event_type"]!="capt":
            specs.append(("roster","Состав",2,None))
        for index, (_, title, _, _) in enumerate(specs):
            button = QPushButton(title)
            button.setEnabled(False)
            row.addWidget(button, index//2, index%2)
        form.addRow(controls)
        self.buttons(dialog, form, ok="Опубликовать" if not event else "Сохранить")
        dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Cancel).setText("Назад")
        return bool(dialog.exec())

    def quit_from_tray(self):
        if self.rc12_leave_form() and (not self.rc12_editor or self.rc12_leave_event()):
            self.quit()

    def closeEvent(self,event):
        if not self.rc12_leave_form():
            event.ignore()
            return
        if self.rc12_editor and not self.rc12_leave_event():
            event.ignore()
            return
        if self.preferences.value("window/remember",True,type=bool):
            self.preferences.setValue("window/geometry",self.saveGeometry())
        super().closeEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self,"settings_nav"):
            self.update_settings_navigation(False)
            self.rc12_sidebar_layout()
        self.layout_settings_cards()
        if hasattr(self,"home_details"):
            from PySide6.QtWidgets import QBoxLayout
            direction=QBoxLayout.Direction.TopToBottom if self.width()-self.main_sidebar.width()<560 else QBoxLayout.Direction.LeftToRight
            for box in (self.home_details,self.home_bottom):
                box.setDirection(direction)
            self.rc12_header_layout.setDirection(QBoxLayout.Direction.TopToBottom if self.width()<910 else
                                                 QBoxLayout.Direction.LeftToRight)
        if hasattr(self,"home_details") and self.stack.currentIndex()==PAGES.index("Главная"):
            if (event.oldSize().width()<1000)!=(event.size().width()<1000):
                self.draw_home()
        if hasattr(self,"design_mode"):
            self.layout_design_preview()

    def layout_settings_cards(self):
        from PySide6.QtWidgets import QBoxLayout
        available=self.width()-self.main_sidebar.width()
        if self.settings_sidebar.isVisible():
            available-=self.settings_sidebar.width()
        direction=QBoxLayout.Direction.TopToBottom if available<670 else QBoxLayout.Direction.LeftToRight
        for name in ("channel_columns","design_columns"):
            if columns:=getattr(self,name,None):
                columns.setDirection(direction)

    @property
    def rendered_template_columns(self):
        from PySide6.QtWidgets import QBoxLayout
        return 2 if self.template_columns.columns.direction() == QBoxLayout.Direction.LeftToRight else 1

    @cache_render
    def draw_templates(self):
        guild = self.current_guild()
        for layout in self.template_groups.values():
            clear(layout)
        for name,data in self.store.templates(guild or 0).items():
            card, box = frame()
            box.addWidget(label(f"◇  {name}", "title"))
            box.addWidget(label(f"Мест: {data.get('capacity',30)} · Место: {data.get('place','—')}", "muted"))
            buttons = horizontal(box)
            for text, callback in (
                ("Редактировать", lambda n=name,v=data: self.template_dialog(n, v)),
                ("Копировать", lambda n=name,v=data: self.template_dialog(None, dict(v)|{"title": f"{n} — копия"})),
                ("Удалить", lambda n=name,v=data: self.delete_template(n,v)),
            ):
                buttons.addWidget(self.button(text, callback))
            buttons.addWidget(self.button("Использовать", lambda config=dict(data): self.event_form(config), True))
            self.template_groups.get(data.get("event_type"),self.template_groups["regular"]).addWidget(card)
        for layout in self.template_groups.values():
            if not layout.count():
                layout.addWidget(label("Шаблонов пока нет.","muted"))

    def template_dialog(self, name=None, data=None):
        if not (guild := self.current_guild()):
            self.warn("Сначала выберите сервер.")
            return
        dialog, form = self.form_dialog("Шаблон сбора")
        fields = self.event_fields(form, data or {})
        status = label("", "muted")
        status.setTextFormat(Qt.TextFormat.PlainText)
        form.addRow(status)
        bar = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        bar.button(QDialogButtonBox.StandardButton.Save).setText("Сохранить")
        bar.button(QDialogButtonBox.StandardButton.Cancel).setText("Отмена")
        dialog.layout().addWidget(bar)
        bar.rejected.connect(dialog.reject)

        def failed(error):
            dialog.setEnabled(True)
            status.setText(str(error))
            dialog.findChild(QScrollArea).ensureWidgetVisible(status)

        def saved(_):
            dialog.accept()
            self.draw_templates()

        def save():
            try:
                values = self.collect_fields(fields)
                if len(values["title"]) > 80:
                    raise ValueError("Название шаблона — до 80 символов.")
                if isinstance(self.store, RemoteStore) and "v42-checked-writes" not in (self.remote_capabilities or ()):
                    raise ValueError("Для безопасной записи шаблонов требуется обновлённый сервер.")
            except ValueError as exc:
                return failed(exc)
            status.setText("Проверяем запись…")
            dialog.setEnabled(False)
            store = self.store
            self.store_write(lambda: store.edit_template(guild, values["title"], values, previous=name,
                             expected=data if name else None, create_only=not name), saved, on_error=failed)

        bar.accepted.connect(save)
        dialog.exec()

    def delete_template(self, name, expected=None):
        guild = self.current_guild()
        if guild and self.confirm_dialog("Удалить шаблон", f"Удалить «{name}»? Сборы сохранятся."):
            self.store_write(lambda: self.store.edit_template(guild, name, delete=True, expected=expected),
                             lambda _: self.draw_templates())

    def role_picker(self, options, selected=(), *, guild=None):
        guild = guild or self.current_guild()
        return MultiChoice(((key, name) for key, name in options if key != guild),
                           [key for key in selected if key != guild],
                           colors=self.inventory.get(guild, {}).get("role_colors"))

    @staticmethod
    def checked_roles(widget):
        return list(widget.selected)

    def setup_channels(self):
        from .discord_logs import LOG_CHANNELS
        from .rc12_workspace import Columns,form_for
        body = self.bodies["Каналы и права"]
        self.server_title = label("—", "muted",)
        self.server_title.hide()
        cards={}
        self.rc12_channel_extras={}
        for name in ("Каналы","Голосовые","Панели","Журналы","Роли семьи","Приоритеты"):
            card=QWidget()
            root=QVBoxLayout(card)
            root.setContentsMargins(0,0,0,0)
            body.addWidget(card)
            columns=Columns(root)
            titles={"Каналы":("Мероприятия","Рекрутинг"),
                    "Голосовые":("Мероприятия","Собеседования"),
                    "Панели":("Family Hub","Другие панели"),
                    "Журналы":("Служебный аудит","Журналы сервиса"),
                    "Роли семьи":("Основные роли","Доступ руководства"),
                    "Приоритеты":("Обычные сборы","Капты")}
            left,right=(columns.add(title) for title in titles[name])
            cards[name]=card,left,right
            self.rc12_channel_extras[name]=right
            if name=="Каналы":
                secondary=Columns(root)
                self.rc12_channel_groups=(right,secondary.add("Персонал"),secondary.add("Публикации и выплаты"))

        self.rc12_route_controls={name:card for name,(card,_,_) in cards.items()}
        self.rc12_channel_bodies={name:root for name,card in self.rc12_route_controls.items()
                                  if (root:=card.layout()) is not None}
        self.channels={}
        groups={"public":"Каналы","capt":"Каналы","history":"Каналы","control":"Каналы","stats":"Панели",
                "dashboard":"Панели","audit":"Журналы","voice":"Голосовые","capt_voice":"Голосовые"}
        headings={"control":"Служебный канал и файлы оформления","dashboard":"Канал Family Hub"}
        events_box=cards["Каналы"][1]
        main_channels=QGridLayout()
        events_box.addLayout(main_channels)
        additional=QWidget()
        additional_box=QVBoxLayout(additional)
        additional_box.setContentsMargins(0,0,0,0)
        additional.hide()
        advanced=self.button("Дополнительные / прежние привязки",lambda:additional.setVisible(not additional.isVisible()))
        advanced.setCheckable(True)
        events_box.addWidget(advanced)
        events_box.addWidget(additional)
        for key in groups:
            box=additional_box if key in ("history","control") else cards[groups[key]][2 if key=="stats" else 1]
            caption=label(headings.get(key,CHANNEL_KEYS[key]))
            picker=self.channels[key]=self.combo([])
            picker.setEditable(True)
            picker.completer().setFilterMode(Qt.MatchFlag.MatchContains)
            picker.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
            if key in ("public","capt"):
                index=int(key=="capt")
                main_channels.addWidget(caption,0,index)
                main_channels.addWidget(picker,1,index)
            else:
                box.addWidget(caption)
                box.addWidget(picker)
        self.rc12_priority_columns=cards["Приоритеты"][1:]
        service_box=cards["Журналы"][1]
        self.log_channels={}
        legacy=QWidget()
        legacy.setVisible(False)
        body.addWidget(legacy)
        legacy_box=QVBoxLayout(legacy)
        legacy.hide()
        for key,title in LOG_CHANNELS.items():
            picker=self.log_channels[key]=self.combo([])
            picker.setAccessibleName(title)
            legacy_box.addWidget(picker)
        self.log_route_note=label("Пустой выбор отключает соответствующий журнал.","muted")
        legacy_box.addWidget(self.log_route_note)
        service_box.addWidget(self.button("Открыть журнал",lambda:self.open_rc12_route("Диагностика","Действия семьи")))
        panel_box=cards["Панели"][1]
        panel_box.addWidget(self.button("Макет и настройки",lambda:self.open_rc12_route("Discord","Family Hub")))
        panel_box.addWidget(self.button("Опубликовать / обновить",self.publish_family_hub))
        cards["Панели"][2].addWidget(self.button("Опубликовать статистику",self.publish_statistics_panel))
        cards["Панели"][2].addWidget(self.button("Анкета и панель",lambda:self.open_rc12_route("Рекрутинг","Анкета и панель")))
        self.role_forms=form_for(cards["Роли семьи"][1])
        self.access_forms=form_for(cards["Роли семьи"][2])
        self.role_pickers={}
        self.channel_note = label("Подключите Discord для загрузки серверов, каналов и ролей.", "muted")
        body.addWidget(self.channel_note)
        recovery = horizontal(body)
        self.channel_retry = self.button("Повторить загрузку", self.load_inventory)
        self.channel_copy = self.button("Копировать подробности", self.copy_channel_details)
        for item in (self.channel_retry, self.channel_copy):
            recovery.addWidget(item)
            item.hide()
        recovery.addStretch()

    def rank_priorities(self, *, capt=False, area=None):
        from .rc12_workspace import form_for,guarded
        guild = self.current_guild()
        if not guild:
            if area is not None:
                area.layout_box.addWidget(label("Выберите Discord-сервер.","muted"))
                return
            self.warn("Выберите сервер Discord.")
            return
        inventory = self.inventory.get(guild, {})
        roles = dict(inventory.get("roles", []))
        colors = inventory.get("role_colors", {})
        current = self.store.settings(guild)
        prefix = "capt_priorities" if capt else "rank_priorities"
        ordered = list(current.get(prefix, []))
        dialog=None
        if area is None:
            dialog,form=self.form_dialog("Приоритеты каптов" if capt else "Приоритеты обычных сборов",key="rank-priorities",size=(650,570))
            form.addRow("Сервер",label(self.server.currentText()))
        else:
            form=form_for(area.layout_box)
        enabled = QCheckBox("Использовать приоритеты рангов")
        enabled.setChecked(current.get(prefix + "_enabled", False))
        form.addRow(enabled)
        listing = QListWidget()
        listing.setMinimumHeight(220)
        form.addRow("Порядок ролей", listing)
        picker = self.combo([(name, role) for role, name in roles.items()])
        picker.setEditable(True)
        picker.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        picker.completer().setFilterMode(Qt.MatchFlag.MatchContains)
        form.addRow("Поиск роли", picker)

        def redraw(selected=0):
            listing.clear()
            for index, role in enumerate(ordered, 1):
                name = roles.get(role) or f"Недоступная роль · ID {role}"
                item = QListWidgetItem(f"{index}. ● {name}")
                item.setForeground(QColor(colors.get(role, "#d9d9e0") if role in roles else "#ff5365"))
                listing.addItem(item)
            if ordered:
                listing.setCurrentRow(min(selected, len(ordered)-1))

        def move(step):
            old = listing.currentRow()
            new = old + step
            if old >= 0 and 0 <= new < len(ordered):
                ordered[old], ordered[new] = ordered[new], ordered[old]
                redraw(new)

        def remove():
            row = listing.currentRow()
            if row >= 0:
                ordered.pop(row)
                redraw(row)

        def add():
            role = picker.currentData()
            if role in roles and role not in ordered:
                ordered.append(role)
                redraw(len(ordered)-1)

        tools=QHBoxLayout()
        for text, callback in (("Добавить роль",add),("↑" if area else "Выше",lambda:move(-1)),
                              ("↓" if area else "Ниже",lambda:move(1)),("×" if area else "Удалить из списка",remove)):
            control=self.button(text,callback)
            control.setAccessibleName({"↑":"Переместить роль выше","↓":"Переместить роль ниже","×":"Удалить роль"}.get(text,text))
            tools.addWidget(control)
        form.addRow(tools)

        def reload_roles():
            def loaded(items):
                self.receive_inventory(items)
                item = self.inventory.get(guild, {})
                roles.clear()
                roles.update(item.get("roles", []))
                colors.clear()
                colors.update(item.get("role_colors", {}))
                picker.clear()
                for role, name in roles.items():
                    picker.addItem(name, role)
                redraw(listing.currentRow())
            self.network(lambda worker: worker.inventory(), guarded(area,loaded), self.warn,
                         operation="Обновление ролей приоритета")
        form.addRow(self.button("Обновить роли", reload_roles))
        form.addRow(label("Остальные роли имеют обычный приоритет.", "muted"))
        redraw()
        initial=enabled.isChecked(),list(ordered)
        status=label("","muted")
        def save(*,finished=None):
            applied=enabled.isChecked(),list(ordered)
            options = {"capt": True} if capt else {}
            def saved(_):
                nonlocal initial
                initial=applied
                status.setText("Приоритеты сохранены.")
                self.channel_feedback("Приоритеты рангов сохранены.")
                if finished:
                    finished()
            self.network(lambda worker: worker.save_rank_priorities(guild,*applied,**options),
                         guarded(area,saved), self.warn,
                         operation="Сохранение приоритетов рангов")
        if dialog is not None:
            if self.accept(dialog,form,ok="Сохранить"):
                save()
        else:
            form.addRow(status)
            area.settings_action=lambda commit,done:save(finished=done)
            area.guard(lambda:(enabled.isChecked(),ordered)!=initial,save)

    def copy_channel_details(self):
        technical = self.read_log()
        trace = technical[technical.rfind("Ошибка локальной операции"):] if "Ошибка локальной операции" in technical else ""
        QApplication.clipboard().setText(self.channel_note.text() + ("\n\n"+trace if trace else ""))

    def channel_feedback(self, message, *, failed=False, retry=False):
        self.channel_note.setText(message)
        self.channel_retry.setVisible(failed and retry)
        self.channel_copy.setVisible(failed)

    def invite_bot(self):
        self.network(lambda worker: worker.invitation(), lambda url: QDesktopServices.openUrl(QUrl(url)))

    def toggle_current_guild(self):
        guild = self.current_guild()
        if not guild or guild not in self.inventory:
            self.warn("Подключите Discord и выберите доступный сервер.")
            return
        enabled = not self.store.guild_enabled(guild)
        verb = "Восстановить" if enabled else "Отключить"
        if self.confirm_dialog(f"{verb} сервер", f"{verb} обслуживание сервера? Данные и каналы сохранятся."):
            self.network(lambda worker: worker.toggle_guild(guild, enabled), lambda _: self.load_inventory())

    def load_inventory(self, quiet=False):
        worker = self.worker
        if self.exit_requested:
            return
        if not getattr(self, "remote_connection", None) and (not worker or not worker.loop or not worker.bot):
            if not quiet:
                self.channel_note.setText("Подключите Discord для синхронизации.")
            return
        if self.job is not None:
            self.inventory_retry.start()
            return
        self.inventory_retry.stop()
        revision = self.inventory_revision
        self.channel_note.setText("Загрузка серверов, каналов и ролей…")

        def current():
            return self.worker is worker and self.inventory_revision == revision

        def loaded(items):
            if current():
                self.receive_inventory(items)

        def failed(message):
            if current():
                self.family_sync_note.setText(f"Discord · {message} Показан последний сохранённый состав.")
                self.channel_feedback(message, failed=True, retry=True)

        self.network(lambda active_worker: active_worker.inventory(), loaded, failed, operation="Загрузка каналов и ролей")

    def receive_inventory(self, items):
        previous = self.current_guild()
        inventory = {}
        for row in items:
            key = row["id"]
            cached = self.inventory.get(key)
            if cached and not row.get("available", True):
                row = row | {name: cached[name] for name in ("channels", "voice", "roles", "channel_groups", "role_colors") if name in cached}
            inventory[key] = row
        self.inventory = inventory
        from .remote_desktop import RemoteStore
        if isinstance(self.store,RemoteStore):
            saved=self.store.cached("guild_info")
            guild_ids=self.store.cached("guild_ids")
        else:
            saved=self.store.guild_info()
            guild_ids=self.store.guild_ids()
        options = {key: self.inventory.get(key, {}).get("name") or
                   saved.get(key, {}).get("name") or f"Discord ID {key}"
                   for key in dict.fromkeys((*self.inventory, *guild_ids))}
        self.server.blockSignals(True)
        self.server.clear()
        for key, name in options.items():
            enabled=self.store.cached("guild_enabled",key) if isinstance(self.store,RemoteStore) else self.store.guild_enabled(key)
            suffix = " · отключён" if not enabled else (
                " · вне сети" if not self.inventory.get(key, {}).get("available", key in self.inventory) else "")
            self.server.addItem(name + suffix, key)
        if not options:
            self.server.addItem("Нет серверов", 0)
        self.server.setCurrentIndex(max(0, self.server.findData(previous)))
        self.server.blockSignals(False)
        self.apply_server()
        warnings = [row["warning"] for row in items if row.get("warning")]
        item = self.inventory.get(self.current_guild(), {})
        self.family_sync_note.setText(item.get("warning") or (
            "" if self.status == "Подключён" and item.get("available") else
            "Discord недоступен. Показан последний сохранённый состав."))
        self.channel_feedback("\n".join(warnings) or ("Каналы, роли и состав загружены." if items else
                              "Подключите Discord. После подключения здесь появятся серверы с ботом."),
                              failed=bool(warnings), retry=bool(warnings))

    def select_server(self, *_):
        if self.selected!=self.server.currentData() and not self.rc12_leave_form():
            with QSignalBlocker(self.server):
                self.server.setCurrentIndex(self.server.findData(self.selected))
            return
        if self.rc12_editor and self.selected != self.server.currentData():
            if not self.rc12_leave_event():
                with QSignalBlocker(self.server):
                    self.server.setCurrentIndex(self.server.findData(self.selected))
                return
            self.open_rc12_route("Мероприятия")
        self.apply_server()
        if self.status == "Подключён":
            self.load_inventory(quiet=True)

    def apply_server(self):
        previous=self.selected
        self.selected=self.server.currentData() or 0
        if hasattr(self,"rc12_compose"):
            self.rc12_change_guild(previous,self.selected)
        self.preferences.setValue("selected_guild", self.selected)
        if self.profile_key and self.profile_key[0] != self.selected:
            self.close_profile()
        if hasattr(self, "server_title"):
            self.server_title.setText(self.server.currentText())
        if hasattr(self, "history_selected"):
            self.history_selected.clear()
        self.fill_channels()
        self.fill_design_servers()
        self.change_period()
        if previous!=self.selected and hasattr(self,"rc12_section"):
            target=SECTIONS[self.rc12_section].get(self.rc12_tab)
            if target in self.rc12_work_pages or target=="Каналы и права":
                self.rc12_reload_area()
        self.refresh()

    def fill_channels(self):
        guild = self.current_guild()
        same = getattr(self, "_channel_guild", None) == guild
        draft_channels = {key: picker.currentData() for key,picker in self.channels.items()} if same else {}
        draft_roles = {key: self.checked_roles(item) for key,item in self.role_pickers.items()} if same else {}
        self._channel_guild = guild
        inventory = self.inventory.get(guild, {})
        settings = self.store.settings(guild)
        self.rc12_saved_channels=dict(settings["channels"])
        self.rc12_saved_roles={}
        self.fill_log_channels(guild,inventory,same)
        for key, picker in self.channels.items():
            blocker = QSignalBlocker(picker)
            picker.clear()
            picker.addItem("Не выбран" if key in ("public", "control") else "Не используется", 0)
            source = inventory.get("voice" if key in ("voice", "capt_voice") else "channels", [])
            groups = inventory.get("channel_groups", {})
            options = [(entry[0], (f"{groups[entry[0]]} / " if groups.get(entry[0]) else "") +
                        ("#" if key not in ("voice", "capt_voice") else "") + entry[1]) for entry in source]
            configured = draft_channels.get(key, settings["channels"].get(key, 0))
            for channel, name in options:
                picker.addItem(name, channel)
            unavailable = bool(configured and picker.findData(configured) < 0)
            if unavailable:
                picker.addItem(f"Недоступный сохранённый канал · ID {configured}", configured)
                picker.model().item(picker.count()-1).setEnabled(False)
            picker.setToolTip("Сохранённая привязка недоступна. Проверьте права бота или выберите другой канал."
                              if unavailable else "Введите название канала или категории для поиска.")
            picker.setCurrentIndex(max(0, picker.findData(configured)))
            del blocker
        for form in (self.role_forms,self.access_forms):
            while form.rowCount():
                form.removeRow(0)
        for key, title in ROLE_KEYS.items():
            settings_keys = {"family": "family_roles", "notify": "notification_roles", "capt_notify": "capt_notification_roles", "statistics": "statistics_roles"}
            selected = settings.get(settings_keys[key], []) if key in settings_keys else settings["access"].get(key, [])
            if key == "caller" and settings["organizer_role"]:
                selected = [*selected, settings["organizer_role"]]
            self.rc12_saved_roles[key]=sorted(set(selected)-{guild})
            selected = [role for role in draft_roles.get(key, selected) if role != guild]
            options = [(role,name) for role,name in inventory.get("roles", []) if role != guild]
            item = self.role_picker(options, selected, guild=guild)
            item.setAccessibleName(title)
            self.role_pickers[key] = item
            (self.role_forms if key in settings_keys else self.access_forms).addRow(title,item)

    def fill_log_channels(self,guild,inventory,same):
        from .discord_logs import LOG_CHANNELS
        current={key:picker.currentData() or 0 for key,picker in self.log_channels.items()}
        previous=getattr(self,"log_route_baseline",{})
        edited=same and any(value!=previous.get(key,0) for key,value in current.items())
        if not edited:
            self.log_route_baseline=(inventory.get("log_routes",{}) if isinstance(self.store,RemoteStore) else
                                     self.store.discord_routes(guild))
            current=self.log_route_baseline
        missing=[]
        groups=inventory.get("channel_groups",{})
        for key,picker in self.log_channels.items():
            with QSignalBlocker(picker):
                picker.clear()
                picker.addItem("Не используется",0)
                for identifier,name,*_ in inventory.get("channels",[]):
                    group=groups.get(identifier)
                    picker.addItem(f"{group} / #{name}" if group else f"#{name}",identifier)
                configured=current.get(key,0)
                if configured and picker.findData(configured)<0:
                    picker.addItem(f"Недоступный канал · ID {configured}",configured)
                    picker.model().item(picker.count()-1).setEnabled(False)
                    missing.append(LOG_CHANNELS[key])
                picker.setCurrentIndex(picker.findData(configured))
        self.log_route_note.setText(
            f"{', '.join(missing)}: канал недоступен. Проверьте права бота или выберите другой канал."
            if missing else "Пустой выбор отключает соответствующий журнал.")

    def configure_log_routes(self,*,save):
        guild=self.current_guild()
        if not guild or not self.inventory.get(guild,{}).get("available") or self.status!="Подключён":
            self.log_route_note.setText("Подключите бота и выберите доступный Discord-сервер.")
            return
        selected={key:picker.currentData() or 0 for key,picker in self.log_channels.items()}
        def complete(result):
            if guild!=self.current_guild():
                return
            if save:
                self.log_route_baseline=result
                self.inventory[guild]["log_routes"]=result
                self.log_route_note.setText("Каналы логов сохранены.")
            else:
                self.log_route_note.setText("\n".join(result) or (
                    "Права журналов проверены." if any(selected.values()) else "Оба журнала отключены."))
        def failed(message):
            if guild==self.current_guild():
                self.log_route_note.setText(message)
        expected=dict(self.log_route_baseline)
        self.network(lambda worker:worker.save_log_routes(guild,expected,selected) if save else
                     worker.check_log_routes(guild,selected),complete,failed,operation="Каналы журналов Discord")

    def channel_values(self):
        if any(item.currentText() != item.itemText(item.currentIndex()) for item in self.channels.values()):
            raise ValueError("Выберите канал из выпадающего списка или снимите привязку.")
        return {key: item.currentData() or 0 for key, item in self.channels.items()}

    def check_permissions(self, *, continuation=None):
        guild = self.current_guild()
        try:
            requested = self.channel_values()
        except ValueError as exc:
            self.warn(exc)
            return
        if not guild:
            self.warn("Выберите сервер Discord.")
            return
        if not any(requested.values()):
            if continuation:
                continuation()
            else:
                self.channel_feedback("Выберите хотя бы один канал для проверки.", failed=True)
            return
        roles = {key: self.checked_roles(item) for key,item in self.role_pickers.items()}
        def checked(result):
            self.channel_feedback("\n".join(result) or "Права настроенных каналов проверены.", failed=bool(result))
            if continuation:
                continuation()
        self.network(lambda worker: worker.check_routes(guild, requested, roles), checked,
                     lambda error: self.channel_feedback(error, failed=True), operation="Проверка прав")

    def save_channels(self, *, continuation=None):
        guild = self.current_guild()
        if self.job is not None:
            self.channel_feedback("Сохранение начнётся после текущей операции.")
            def retry():
                if self.current_guild() == guild:
                    self.save_channels(continuation=continuation)
            self.job_continuation = retry
            return
        try:
            values = self.channel_values()
        except ValueError as exc:
            self.warn(exc)
            return
        roles = {key: self.checked_roles(item) for key, item in self.role_pickers.items()}
        if not guild or not self.inventory.get(guild, {}).get("available", guild in self.inventory):
            self.warn("Загрузите данные выбранного сервера Discord.")
            return
        if not (values["public"] or values["capt"]):
            self.channel_feedback("Выберите канал обычных сборов или каптов.", failed=True)
            return
        unique = [value for value in values.values() if value]
        if len(set(unique)) != len(unique):
            self.warn("Для разделов требуются разные каналы.")
            return

        if (not self.worker and not getattr(self, "remote_connection", None)) or self.status != "Подключён":
            self.guided_warning("Discord-бот не подключён. Привязки остаются сохранёнными.",
                                "Подключения", lambda: self.go("Подключения"))
            return
        self.channel_feedback("Синхронизация…")
        def finished(result):
            self.refresh()
            if guild != self.current_guild():
                return
            counts = result["counts"]
            message = "Настройки сохранены."
            if counts is not None:
                message += f" Синхронизация завершена. Загружено участников: {counts[0]}. Загружено коллеров: {counts[1]}."
            warnings = result["warnings"]
            self.rc12_saved_channels=values
            self.rc12_saved_roles={key:sorted(set(entries)) for key,entries in roles.items()}
            self.channel_feedback("\n".join([message, *warnings]), failed=bool(warnings), retry=bool(warnings))
            if continuation:
                self.job_continuation = continuation
        def failed(error):
            if guild == self.current_guild():
                self.channel_feedback(error, failed=True, retry=True)
        self.network(lambda worker: worker.save_routes(guild, values, roles), finished,
                     failed, operation="Сохранение привязок и синхронизация")

    def guided_warning(self, message, action, callback):
        dialog = QMessageBox(QMessageBox.Icon.Warning, SERVICE, message, parent=self)
        button = dialog.addButton(action, QMessageBox.ButtonRole.ActionRole)
        close = dialog.addButton("Закрыть", QMessageBox.ButtonRole.RejectRole)
        dialog.setEscapeButton(close)
        dialog.exec()
        if dialog.clickedButton() is button:
            callback()

    def open_route_settings(self, key):
        self.go("Каналы и права")
        self.channels[key].setFocus()

    def route_error(self, key, error):
        tone = "Выбрать канал" if key == "public" else "Перейти к настройкам"
        self.guided_warning(error, tone, lambda: self.open_route_settings(key))

    def ready_to_publish(self, guild, key, continuation=None):
        if guild != self.current_guild() or not guild:
            self.guided_warning("Выберите сервер, для которого сохранены настройки.", "Выбрать сервер",
                                lambda: self.server.setFocus())
            return False
        if (not self.worker and not getattr(self, "remote_connection", None)) or self.status != "Подключён":
            self.guided_warning("Discord-бот не подключён.", "Подключения", lambda: self.go("Подключения"))
            return False
        saved_routes = self.store.settings(guild)["channels"]
        if not self.owner_access():
            if saved_routes.get(key):
                return True
            self.warn("Канал публикации должен настроить владелец системы.")
            return False
        try:
            pending = self.channel_values()
        except ValueError as error:
            self.route_error(key, str(error))
            return False
        if any(value != saved_routes.get(name, 0) for name,value in pending.items()) and pending[key]:
            if continuation:
                dialog = QMessageBox(QMessageBox.Icon.Warning, SERVICE,
                                     "Настройки каналов изменены. Сохраните изменения перед продолжением", parent=self)
                save = dialog.addButton("Сохранить и продолжить", QMessageBox.ButtonRole.AcceptRole)
                cancel = dialog.addButton("Отмена", QMessageBox.ButtonRole.RejectRole)
                dialog.setEscapeButton(cancel)
                dialog.exec()
                if dialog.clickedButton() is save:
                    self.save_channels(continuation=continuation)
            return False
        saved = pending[key]
        if not saved:
            target = {"control":"канал управления", "capt":"канал каптов"}.get(key,"канал обычных сборов")
            self.route_error(key, f"Не выбран {target}.")
            return False
        return True

    def publish_panel(self):
        guild = self.current_guild()
        def publish():
            if self.confirm_dialog("Панель управления", "Опубликовать или обновить закрытую панель?"):
                self.network(lambda worker: worker.publish_control(guild),
                             lambda _: QMessageBox.information(self, SERVICE, "Панель управления опубликована."),
                             lambda error: self.route_error("control", error), operation="Публикация панели")
        if self.ready_to_publish(guild, "control", publish):
            publish()

    def setup_design(self):
        from .render import KINDS
        body = self.bodies["Оформление"]
        toolbar = horizontal(body)
        self.design_kind = self.combo([(name, key) for key, name in KINDS.items()])
        kind_box = QVBoxLayout()
        kind_box.addWidget(label("Тип сообщения"))
        kind_box.addWidget(self.design_kind)
        toolbar.addLayout(kind_box, 1)
        self.design_presets = self.combo([])
        preset_box = QVBoxLayout()
        preset_box.addWidget(label("Шаблон оформления"))
        preset_box.addWidget(self.design_presets)
        toolbar.addLayout(preset_box, 1)
        buttons=QGridLayout()
        body.addLayout(buttons)
        for index,(caption, callback) in enumerate((
                ("Загрузить", self.load_variant), ("Копировать", self.save_variant), ("Удалить", self.delete_variant))):
            buttons.addWidget(self.button(caption, callback, caption == "Сохранить"),index//3,index%3)
        self.design_notice = label("", "muted")
        body.addWidget(self.design_notice)
        columns = self.design_columns = horizontal(body)
        editor, box = frame()
        columns.addWidget(editor, 1)
        box.addWidget(label("Редактор оформления", "title"))
        form = QFormLayout()
        box.addLayout(form)
        self.style_fields = {}
        self.style_assets = {}
        self.style_images = {}
        self.style_drafts = {}
        self.style_key = None
        self.style_loaded = None
        self.style_parts = []
        self.style_buttons = []
        self.style_icons = {}
        self.style_fields["color"] = QLineEdit("#ff5365")
        palette = horizontal(box)
        palette.addWidget(label("Цвет полосы"))
        for tone in ("#ff9900", "#ff5365", "#5865f2", "#248046", "#eeeeee"):
            swatch = self.button(" ", lambda value=tone: self.style_fields["color"].setText(value))
            swatch.setAccessibleName(f"Цвет {tone}")
            swatch.setFixedSize(31, 31)
            swatch.setStyleSheet(f"background:{tone};border-radius:7px")
            palette.addWidget(swatch)
        palette.addWidget(self.button("Другой цвет", self.choose_style_color))
        self.style_fields["color"].textChanged.connect(self.style_preview)
        self.style_fields["color"].hide()
        self.style_parts_box = QVBoxLayout()
        box.addLayout(self.style_parts_box)
        self.style_buttons_box = QVBoxLayout()
        box.addLayout(self.style_buttons_box)
        advanced = QWidget()
        advanced_box = QVBoxLayout(advanced)
        advanced_box.setContentsMargins(0,0,0,0)
        form = QFormLayout()
        advanced_box.addLayout(form)
        self.style_sources = {}
        for key, title in (("family", "Название семьи"), ("heading", "Заголовок"),
                           ("description", "Описание"), ("footer", "Подпись"), ("status", "Статус"),
                           ("logo", "Логотип HTTPS"), ("banner", "Баннер HTTPS")):
            field = QLineEdit()
            field.setMaxLength(1500 if key == "description" else 500)
            self.style_fields[key] = field
            field.textChanged.connect(self.style_preview)
            if key in ("heading", "description"):
                source = self.combo([("Из сбора / сообщения", "dynamic"), ("Свой текст", "literal"),
                                     ("Шаблон с переменными", "template")])
                self.style_sources[key] = source
                source.currentIndexChanged.connect(lambda _index, item=field, mode=source:
                                                   (item.setVisible(mode.currentData() != "dynamic"), self.style_preview()))
                form.addRow(f"{title} · источник", source)
            form.addRow(title, field)
        self.style_date = self.combo([("Дата и время", "F"), ("Короткая дата", "f"), ("Относительное время", "R"),
                                      ("Только время", "t")])
        self.style_format = self.combo([("Нумерованный", "numbered"), ("Маркеры", "bullets")])
        self.style_count = QCheckBox("Показывать количество участников")
        form.addRow("Формат даты", self.style_date)
        form.addRow("Формат списка", self.style_format)
        form.addRow(self.style_count)
        for key, title in (("organizer", "Организатор"), ("present", "Присутствовал"),
                           ("absent", "Отсутствовал"), ("unknown", "Не отмечен")):
            item = QLineEdit()
            item.setMaxLength(16)
            self.style_icons[key] = item
            item.textChanged.connect(self.style_preview)
            form.addRow("Значок · " + title, item)
        box.addWidget(self.button("Расширенные настройки", lambda: advanced.setVisible(advanced.isHidden())))
        box.addWidget(advanced)
        advanced.hide()
        for key, title in (("logo", "Логотип"), ("banner", "Баннер")):
            row = horizontal(box)
            row.addWidget(self.button(title + " с компьютера", lambda key=key: self.style_upload(key)))
            row.addWidget(self.button("Убрать", lambda key=key: self.remove_style_image(key)))
        box.addWidget(self.button("Сброс", self.style_reset))
        preview, right = frame()
        columns.addWidget(preview, 1)
        self.design_editor,self.design_sample=editor,preview
        self.design_mode=self.button("Предпросмотр",self.toggle_design_view)
        box.insertWidget(0,self.design_mode)
        self.design_edit=self.button("К редактору",self.toggle_design_view)
        right.addWidget(self.design_edit)
        self.design_sample_only=False
        self.layout_design_preview()
        right.addWidget(label("Предпросмотр", "title"))
        right.addWidget(label("Пример сообщения", "muted"))
        self.preview_status = label("", "title")
        right.addWidget(self.preview_status)
        self.preview_logo = label("")
        right.addWidget(self.preview_logo)
        self.design_preview = label("")
        right.addWidget(self.design_preview)
        self.preview_banner = label("")
        right.addWidget(self.preview_banner)
        self.design_buttons = horizontal(right)
        right.addStretch()
        for widget in (self.style_date, self.style_format):
            widget.currentIndexChanged.connect(self.style_preview)
        self.style_count.toggled.connect(self.style_preview)
        self.design_kind.currentIndexChanged.connect(self.style_load)
        self.style_load()

    def toggle_design_view(self):
        self.design_sample_only=not self.design_sample_only
        self.layout_design_preview()

    def layout_design_preview(self):
        narrow=self.width()<1100
        self.design_mode.setVisible(narrow)
        self.design_edit.setVisible(narrow)
        self.design_editor.setVisible(not narrow or not self.design_sample_only)
        self.design_sample.setVisible(not narrow or self.design_sample_only)

    def fill_design_servers(self):
        self.style_load()

    def choose_style_color(self):
        color = QColorDialog.getColor(QColor(self.style_fields["color"].text()), self, "Цвет полосы")
        if color.isValid():
            self.style_fields["color"].setText(color.name())

    def current_style(self):
        style = {key: field.text().strip() for key, field in self.style_fields.items()}
        sources = {key: mode.currentData() for key,mode in self.style_sources.items()}
        for key, default in (("heading","{title}"), ("description","{description}")):
            if sources[key] == "dynamic":
                style[key] = default
        style.update(fields=[key for key,visible,_ in self.style_parts if visible.isChecked()],
                     field_order=[key for key,_,_ in self.style_parts],
                     labels={key: field.text().strip() for key,_,field in self.style_parts
                             if field.text().strip() and field.text() != field.placeholderText()},
                     date=self.style_date.currentData(), format=self.style_format.currentData(),
                     count=self.style_count.isChecked(), sources=sources,
                     icons={key: item.text().strip() for key,item in self.style_icons.items()},
                     buttons=[{"label": name.text().strip(), "style": shade.currentData(), "emoji": emoji.text().strip()}
                              for name,shade,emoji in self.style_buttons],
                     local_images=dict(self.style_images))
        style["assets"] = {key: asset for key, asset in self.style_assets.items() if style.get(key) == asset["url"]}
        return style

    def style_preview(self, *_):
        if not hasattr(self, "design_preview"):
            return
        from .render import button_specs, defaults, preview_embed, status_text
        kind = self.design_kind.currentData()
        style = defaults(kind) | self.current_style()
        embed = preview_embed(kind, style)
        lines = [embed.title, embed.description or ""]
        lines.extend(f"{field.name}: {field.value}" for field in embed.fields)
        lines.append(embed.footer.text or "")
        text = "\n".join(line for line in lines if line)
        for number, name in enumerate(("Организатор", "Участник", "Резервист"), 1):
            text = text.replace(f"<@{number}>", f"@{name}")
        text = re.sub(r"<t:\d+:[A-Za-z]>", "3 декабря, 20:30", text)
        self.preview_status.setText(status_text(style, kind) or "")
        self.preview_status.setVisible(bool(self.preview_status.text()))
        self.design_preview.setText(text.replace("**", ""))
        color = f"#{int(embed.colour):06x}"
        self.design_preview.setStyleSheet(f"background:#303036;border-left:4px solid {color};padding:16px")
        for key, widget in (("logo", self.preview_logo), ("banner", self.preview_banner)):
            filename = self.style_images.get(key)
            pixmap = QPixmap(str(self.directory/"design-images"/filename)) if filename else QPixmap()
            if not pixmap.isNull():
                widget.setPixmap(pixmap.scaled(260, 105 if key == "banner" else 50, Qt.AspectRatioMode.KeepAspectRatio))
            widget.setVisible(not pixmap.isNull())
        clear(self.design_buttons)
        colors = {1: "#5865f2", 2: "#4e5058", 3: "#248046", 4: "#da373c"}
        for _, title, shade, emoji in button_specs(kind, style):
            widget = label(((emoji or "") + " " + title).strip())
            widget.setStyleSheet(f"padding:5px;background:{colors.get(shade, colors[2])};border-radius:6px")
            self.design_buttons.addWidget(widget)

    def style_load(self, *_):
        from .render import guild_style
        key = self.current_guild(), self.design_kind.currentData()
        if self.style_key == key:
            return
        if self.style_key is not None:
            edited = self.current_style()
            if edited != self.style_loaded:
                self.style_drafts[self.style_key] = edited
                self.design_notice.setText("Несохранённые изменения оставлены в черновике.")
        self.style_key = key
        settings = self.store.settings(key[0])
        self.apply_style(guild_style(settings, key[1]))
        self.style_loaded = self.current_style()
        if key in self.style_drafts:
            self.apply_style(self.style_drafts[key])
        self.populate_variants()

    def populate_variants(self):
        settings = self.store.settings(self.current_guild())
        self.design_presets.clear()
        self.design_presets.addItem("Стандартное оформление", None)
        for name in settings.get("design_variants", {}).get(self.design_kind.currentData(), {}):
            self.design_presets.addItem(name, name)

    def apply_style(self, data):
        from .render import ACTION_NAMES, CONTROL_ORDER, FIELD_NAMES, PUBLIC_ACTIONS, PUBLIC_LEGACY_SLOTS, PUBLIC_ORDER
        kind = self.design_kind.currentData()
        self.style_assets = dict(data.get("assets", {}))
        self.style_images = dict(data.get("local_images", {}))
        self.style_parts = []
        self.style_buttons = []
        for key, field in self.style_fields.items():
            field.blockSignals(True)
            field.setText(data.get(key, ""))
            field.blockSignals(False)
        for key, widget in self.style_sources.items():
            value = data.get("sources", {}).get(key)
            if not value:
                value = "dynamic" if data[key] == ("{title}" if key == "heading" else "{description}") else "template"
            widget.setCurrentIndex(max(0,widget.findData(value)))
            self.style_fields[key].setVisible(value != "dynamic")
        for widget,key in ((self.style_date,"date"),(self.style_format,"format")):
            widget.setCurrentIndex(max(0,widget.findData(data[key])))
        self.style_count.setChecked(data["count"])
        for key, field in self.style_icons.items():
            field.setText(data["icons"].get(key, ""))
        available = CONTROL_ORDER if kind == "control" else (*PUBLIC_ORDER,"place","voice","free","state") if kind != "reminder" else ()
        clear(self.style_parts_box)
        for key in dict.fromkeys((*data.get("field_order", []),*data["fields"],*available)):
            if key not in available:
                continue
            row = QWidget()
            line = QHBoxLayout(row)
            line.setContentsMargins(0,0,0,0)
            show = QCheckBox()
            show.setAccessibleName(FIELD_NAMES[key])
            show.setChecked(key in data["fields"])
            field = QLineEdit(data["labels"].get(key) or FIELD_NAMES[key])
            field.setMaxLength(50)
            field.setPlaceholderText(FIELD_NAMES[key])
            show.toggled.connect(self.style_preview)
            field.textChanged.connect(self.style_preview)
            line.addWidget(show)
            line.addWidget(field, 1)
            for symbol, offset in (("↑",-1),("↓",1)):
                button = self.button(symbol, lambda key=key, offset=offset: self.move_style_field(key,offset))
                button.setAccessibleName(f"{symbol} {FIELD_NAMES[key]}")
                line.addWidget(button)
            self.style_parts_box.addWidget(row)
            self.style_parts.append((key,show,field))
        clear(self.style_buttons_box)
        titles = ACTION_NAMES if kind == "control" else tuple(x[1] for x in PUBLIC_ACTIONS) if kind in ("public","closed") else ()
        if titles:
            self.style_buttons_box.addWidget(label("Названия кнопок", "title"))
        for i,title in enumerate(titles):
            slot = PUBLIC_LEGACY_SLOTS[i] if kind in ("public", "closed") and len(data["buttons"]) == 5 else i
            option = data["buttons"][slot] if slot < len(data["buttons"]) else {}
            row = horizontal(self.style_buttons_box)
            name = QLineEdit(option.get("label") or "")
            name.setPlaceholderText(title)
            name.setMaxLength(80)
            if title == "Я готов":
                name.setText(title)
                name.setReadOnly(True)
            shade = self.combo([("Цвет по умолчанию",None),("Синий",1),("Серый",2),("Зелёный",3),("Красный",4)])
            shade.setCurrentIndex(max(0,shade.findData(option.get("style"))))
            emoji = QLineEdit(option.get("emoji") or "")
            emoji.setPlaceholderText("Эмодзи")
            emoji.setMaxLength(32)
            row.addWidget(name, 1)
            row.addWidget(shade)
            row.addWidget(emoji)
            name.textChanged.connect(self.style_preview)
            shade.currentIndexChanged.connect(self.style_preview)
            emoji.textChanged.connect(self.style_preview)
            self.style_buttons.append((name,shade,emoji))
        self.style_preview()

    def move_style_field(self, key, offset):
        index = next(i for i,item in enumerate(self.style_parts) if item[0] == key)
        target = index+offset
        if not 0 <= target < len(self.style_parts):
            return
        self.style_parts[index], self.style_parts[target] = self.style_parts[target], self.style_parts[index]
        row = self.style_parts_box.takeAt(index).widget()
        self.style_parts_box.insertWidget(target,row)
        self.style_preview()

    def validate_style(self):
        style = self.current_style()
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", style["color"]) or not style["heading"] or not style["family"]:
            raise ValueError("Укажите название, заголовок и цвет в формате #FF5365.")
        for key in ("logo", "banner"):
            if style[key] and not style[key].startswith("https://"):
                raise ValueError("Ссылка на изображение должна начинаться с HTTPS.")
        import discord
        for option in style["buttons"]:
            if option["emoji"]:
                emoji = discord.PartialEmoji.from_str(option["emoji"])
                if emoji.id is None and not any(ord(char) >= 0x2300 for char in emoji.name):
                    raise ValueError("Укажите Unicode-эмодзи или Discord-эмодзи в формате <:имя:ID>.")
        return style

    def style_reset(self):
        from .render import defaults
        if self.confirm_dialog("Сброс оформления", "Вернуть стандартный вид в редакторе?"):
            self.apply_style(defaults(self.design_kind.currentData()))

    def load_variant(self):
        from .render import defaults
        kind = self.design_kind.currentData()
        name = self.design_presets.currentData()
        data = self.store.settings(self.current_guild()).get("design_variants", {}).get(kind, {}).get(name, {})
        if self.current_style() != self.style_loaded and not self.confirm_dialog("Оформление", "Заменить несохранённые изменения?"):
            return
        self.apply_style(defaults(kind) | data)

    def save_variant(self):
        name, ok = QInputDialog.getText(self, "Копировать оформление", "Название варианта")
        if ok and name.strip():
            self.change_variant(name.strip()[:80], delete=False)

    def delete_variant(self):
        name = self.design_presets.currentData()
        if name and self.confirm_dialog("Удалить вариант", f"Удалить «{name}»?"):
            self.change_variant(name, delete=True)

    def change_variant(self, name, *, delete):
        guild, kind = self.current_guild(), self.design_kind.currentData()
        if not guild:
            self.warn("Выберите сервер.")
            return
        try:
            style = None if delete else self.validate_style()
        except ValueError as exc:
            return self.warn(exc)
        def update():
            variants = self.store.settings(guild).get("design_variants", {})
            collection = variants.setdefault(kind,{})
            if delete:
                collection.pop(name,None)
            else:
                collection[name] = style
            self.store.update_settings(guild,design_variants=variants)
        def saved(_):
            self.populate_variants()
            self.design_presets.setCurrentText(name)
        self.store_write(update,saved)

    def style_revert(self):
        if self.style_loaded is not None:
            self.style_drafts.pop(self.style_key,None)
            self.apply_style(self.style_loaded)
            self.design_notice.setText("Черновик оформления отменён.")

    def style_save(self):
        guild, kind = self.current_guild(), self.design_kind.currentData()
        if not guild:
            return self.warn("Выберите сервер.")
        try:
            style = self.validate_style()
        except ValueError as exc:
            return self.warn(exc)
        def update():
            designs = self.store.settings(guild).get("designs", {})
            self.store.update_settings(guild,designs=designs | {kind:style})
        def saved(_):
            self.style_loaded = self.current_style()
            self.style_drafts.pop((guild,kind), None)
            self.design_notice.setText("Оформление сохранено.")
            worker = self.worker
            if worker and worker.loop and worker.bot:
                async def refresh_cards():
                    events = await worker.bot.call("events",guild)
                    worker.bot.dirty.update(row["id"] for row in events if row["message"])
                asyncio.run_coroutine_threadsafe(refresh_cards(),worker.loop)
            QMessageBox.information(self,SERVICE,"Оформление сохранено.")
        self.store_write(update,saved)

    def remove_style_image(self, key):
        self.style_images.pop(key, None)
        self.style_assets.pop(key, None)
        self.style_fields[key].clear()
        self.style_preview()

    def style_upload(self, key):
        if getattr(self, "remote_connection", None):
            return self.warn("Локальные файлы оформления следует перенести на VPS при установке.")
        import hashlib
        from PySide6.QtGui import QImageReader
        path, _ = QFileDialog.getOpenFileName(self, "Изображение", "", "Изображения (*.png *.jpg *.jpeg *.webp)")
        if not path:
            return
        source = Path(path)
        reader = QImageReader(path)
        size = reader.size()
        extension = bytes(reader.format()).decode("ascii", errors="ignore").lower()
        if (source.stat().st_size > 8*1024*1024 or not reader.canRead() or extension not in
                ("png","jpeg","jpg","webp") or not size.isValid() or max(size.width(),size.height()) > 8000):
            self.warn("Выберите PNG, JPEG или WEBP до 8 МБ и 8000 пикселей.")
            return
        payload = source.read_bytes()
        filename = hashlib.sha256(payload).hexdigest() + "." + extension
        directory = self.directory / "design-images"
        directory.mkdir(exist_ok=True)
        (directory/filename).write_bytes(payload)
        self.remove_style_image(key)
        self.style_images[key] = filename
        self.style_preview()

    def style_test(self):
        guild, kind = self.current_guild(), self.design_kind.currentData()
        channels = self.inventory.get(guild, {}).get("channels", [])
        if not channels:
            self.warn("Нет доступных каналов. Подключите Discord и обновите список серверов.")
            return
        dialog, form = self.form_dialog("Отправить тестовую карточку")
        picker = self.combo([(name, key) for key,name,_,_ in channels])
        form.addRow("Канал", picker)
        if self.accept(dialog, form, ok="Отправить тест"):
            try:
                style = self.validate_style()
            except ValueError as exc:
                self.warn(exc)
                return
            self.network(lambda worker: worker.test_embed(guild, picker.currentData(), kind, style),
                         lambda _: QMessageBox.information(self, SERVICE, "Тестовая карточка отправлена."))

    def setup_connections(self):
        from .rc12_workspace import Columns
        body = self.bodies["Подключения"]
        tabs = QTabWidget()
        columns=Columns(body)
        discord_box=columns.add("Discord",3)
        telegram_box=columns.add("Telegram",2)
        self.connection_status = {}
        self.connection_summaries = {}
        for platform,text,box in (("Discord","Проверить соединение и права",discord_box),
                                  ("Telegram","Необязательное подключение через BotFather",telegram_box)):
            summary = label(text, "muted")
            self.connection_summaries[platform] = summary
            box.addWidget(summary)
        discord_box.addWidget(self.button("Ввести / заменить токен",lambda:self.configure_token("discord")))
        controls=QGridLayout()
        for index,button in enumerate((self.start_button,self.stop_button,self.restart_button,
                                       self.button("Отключить / восстановить сервер",self.toggle_current_guild))):
            controls.addWidget(button,index//2,index%2)
        discord_box.addLayout(controls)
        telegram_box.addWidget(self.button("Настроить Telegram",lambda:self.connection_dialog("Telegram")))
        self.connection_tabs = tabs
        self.connection_popup = fitted_dialog(self, "Подключения", self.preferences, "connections", (680,380))
        QVBoxLayout(self.connection_popup).addWidget(tabs)
        self.local_connection_buttons = []
        for platform, guide in (
            ("Discord", "Developer Portal → Bot → Server Members Intent. Добавьте бота с областями bot и applications.commands."),
            ("Telegram", "@BotFather → /newbot. Для привязки используйте /код_привязки в Discord и /link КОД в Telegram."),
        ):
            pane = QWidget()
            box = QVBoxLayout(pane)
            card, content = frame()
            content.addWidget(label(platform, "title"))
            status = label("Не подключён", "muted")
            self.connection_status[platform] = status
            content.addWidget(status)
            content.addWidget(label(guide, "muted"))
            buttons = horizontal(content)
            for title,action,callback in (
                ("Ввести токен","token",lambda platform=platform:self.configure_token(platform.lower())),
                ("Запустить","start",self.start_bot),("Остановить","stop",self.stop_bot)):
                button = self.button(title,callback,action=="token")
                buttons.addWidget(button)
                self.local_connection_buttons.append((button,action))
            if platform == "Discord":
                buttons.addWidget(self.button("Проверить каналы", lambda: self.go("Каналы и права")))
            else:
                buttons.addWidget(self.button("Проверить состояние", lambda: QMessageBox.information(self, SERVICE, self.telegram_status)))
            box.addWidget(card)
            box.addStretch()
            tabs.addTab(pane, platform)

    def connection_dialog(self, platform):
        self.controls()
        if platform == "Диагностика":
            self.go("Каналы и права")
            return
        self.connection_tabs.setCurrentIndex(platform == "Telegram")
        self.connection_popup.exec()

    def settings_card(self, parent, title, text, callback):
        card, box = frame(True)
        text_box = QVBoxLayout()
        text_box.addWidget(label(title, "title"))
        text_box.addWidget(label(text, "muted"))
        box.addLayout(text_box, 1)
        box.addWidget(self.button("Настроить", callback))
        card.setMinimumHeight(116)
        parent.addWidget(card)

    def setup_settings(self):
        body = self.bodies["Настройки"]
        self.settings_card(body, "Капты", "Ставка за килл и роли проверки", self.capt_settings)
        self.settings_card(body, "Владелец системы", "Discord User ID", self.system_owner_dialog)
        self.settings_card(body, "Профиль Discord-бота", "Имя Cramer и аватар Discord", self.discord_identity)
        from .personnel_ui import TITLES,open_settings
        for area, description in (("logs","Журналы Discord"),("promotion","Ранги, требования и обязанности"),
                                  ("discipline","Шаблоны, передача ресурсов и апелляции"),
                                  ("publication","Каналы, роли и уведомления")):
            self.settings_card(body,TITLES[area],description,lambda area=area:open_settings(self,area))
        self.in_tray = QCheckBox()
        self.in_tray.setChecked(self.preferences.value("tray", True, type=bool))
        for title, text, callback in (
            ("Запуск", "Системный трей · Автозапуск Windows и бота", self.startup_settings),
            ("Резервное копирование", "Автоматическая копия · Сохранение и восстановление", self.backup_settings),
            ("Время и уведомления", "Часовой пояс · Интервалы напоминаний · Тестовый режим", self.reminder_settings),
            ("Обновления", "Проверка опубликованной сборки на GitHub", self.updates),
            ("О программе", "Cramer Helper", lambda: QMessageBox.information(self, "О программе",
                                                                          f"Cramer Helper {VERSION}")),
        ):
            self.settings_card(body, title, text, callback)
        self.settings_status = label("", "muted")
        body.addWidget(self.settings_status)

    def system_owner_dialog(self):
        if not self.owner_access():
            return
        guild = self.current_guild()
        dialog, form = self.form_dialog("Владелец системы")
        current = self.store.owner_id()
        identifier = QLineEdit(str(current) if current else "")
        form.addRow("Discord User ID", identifier)
        form.addRow(label("Пока ID не задан, владельцем является владелец приложения Discord. "
                          "При переносе доступа Windows требует запуск от учётных данных приложения нового владельца.", "muted"))
        if self.accept(dialog, form):
            value = identifier.text().strip()
            if not value.isascii() or not value.isdecimal() or not 0 < int(value) < 2**63:
                self.warn("Введите корректный Discord User ID.")
                return
            if self.confirm_dialog("Доступ владельца", "Сохранить указанный Discord User ID как владельца системы?"):
                self.network(lambda worker: worker.set_system_owner(guild, int(value)),
                             lambda _: self.load_inventory(), self.warn, operation="Назначение владельца")

    def startup_settings(self,box=None,*,area=None):
        dialog, form = self.form_dialog("Запуск") if box is None else (None,self.inline_form(box))
        tray = QCheckBox("Сворачивать в трей")
        tray.setChecked(self.in_tray.isChecked())
        auto = QCheckBox("Запускать бота при открытии приложения")
        auto.setChecked(self.preferences.value("autostart_bot", False, type=bool))
        windows = QCheckBox("Запускать приложение при входе в Windows")
        windows.setEnabled(sys.platform == "win32" and not self.test_profile and not self.smoke)
        windows.setChecked(windows.isEnabled() and self.run_registry().contains("MajesticFamilyControl"))
        reconnect = QCheckBox("Автоматически переподключать Discord")
        reconnect.setChecked(self.preferences.value("reconnect", True, type=bool))
        for widget in (tray, auto, windows, reconnect):
            form.addRow(widget)
        status=label("","muted")
        def values():
            return tuple(option.isChecked() for option in (tray,auto,windows,reconnect))
        baseline=values()

        def save():
            nonlocal baseline
            def flags(snapshot):
                return dict(tray=snapshot[0], autostart_bot=snapshot[1], reconnect=snapshot[3])
            pending = values()
            try:
                save_preferences(self.preferences, flags(baseline), flags(pending))
            except ValueError as error:
                status.setText(str(error))
                self.settings_status.setText(status.text())
                return False
            self.in_tray.setChecked(pending[0])
            baseline = (pending[0], pending[1], baseline[2], pending[3])
            if windows.isEnabled() and pending[2] != baseline[2]:
                try:
                    self.toggle_autostart(pending[2])
                except (ValueError, OSError) as error:
                    status.setText(f"Параметры приложения сохранены. {error}")
                    self.settings_status.setText(status.text())
                    return False
            baseline = pending
            status.setText("Настройки запуска сохранены.")
            self.settings_status.setText(status.text())
            return True
        if area:
            area.guard(lambda:values()!=baseline,save)
        if area is not None:
            self.rc12_footer(("Отменить",self.rc12_reload_area,False),("Сохранить настройки",save,True))
            form.addRow(status)
        elif box is not None:
            form.addRow(self.button("Сохранить",save,True))
            form.addRow(status)
        else:
            form.addRow(status)
            self.buttons(dialog, form)
            while dialog.exec() == QDialog.DialogCode.Accepted:
                if save() is not False:
                    break

    def daily_backup(self):
        if not self.preferences.value("daily_backup", False, type=bool):
            return
        folder = self.directory / "backups"
        folder.mkdir(exist_ok=True)
        target = folder / f"cramer-{datetime.now(self.zone()).date().isoformat()}.sqlite3"
        if not target.exists():
            self.backup_snapshot(target)

    def publish_family_hub(self):
        guild=self.current_guild()
        if guild and self.confirm_dialog("Family Hub","Опубликовать в сохранённом канале дашборда?"):
            self.network(lambda worker:worker.publish_family_hub(guild),operation="Family Hub")

    def publish_statistics_panel(self):
        guild=self.current_guild()
        if guild and self.confirm_dialog("Статистика", "Опубликовать панель в настроенном канале статистики?"):
            self.network(lambda worker:worker.publish_statistics(guild),operation="Панель статистики")

    def new_statistics_period(self):
        guild=self.current_guild()
        if not guild or not self.owner_access():
            return self.warn("Укажите сервер. Действие доступно владельцу.")
        if not self.confirm_dialog("Новый период статистики",
                                   "Сохранить проверенную копию и начать новый период? Прежняя история останется доступной."):
            return
        self.network(lambda worker:worker.reset_statistics_period(guild),
                     lambda _:self.refresh(),operation="Новый период статистики")

    def test_archive_dialog(self):
        guild=self.current_guild()
        if not self.test_profile or guild!=self.test_profile.guild_id or not self.owner_access():
            return self.warn("Архив доступен владельцу в режиме TEST.")
        self.read_for_dialog("event_cards",(guild,),{},lambda events:
            self.read_for_dialog("finance_history",(guild,),{},lambda rows:self.draw_test_archive(guild,events,rows)))

    def draw_test_archive(self,guild,events,rows):
        dialog,form=self.form_dialog("Архив тестовых записей",size=(760,640))
        form.addRow(label("Выберите записи. Перед переносом приложение проверит восстановление из копии.","muted"))
        choices=[]
        for event in list(events)[-30:]:
            if event["state"] not in ("completed","cancelled"):
                continue
            check=QCheckBox(f"{event['title']} · {self.local_date(event['starts']):%d.%m %H:%M}")
            choices.append((check,"event_history",event["id"]))
            form.addRow(check)
        for row in rows[:12]:
            if row["source"] not in ("event","capt","calculator") or row["state"]=="paid":
                continue
            check=QCheckBox(f"Выплата · {row['title']} · {self.local_date(row['stamp']):%d.%m %H:%M}")
            choices.append((check,row["source"],row["number"]))
            form.addRow(check)
        def archive():
            events=[number for check,source,number in choices if check.isChecked() and source=="event_history"]
            finances=[(source,number) for check,source,number in choices if check.isChecked() and source!="event_history"]
            count=len(events)+len(finances)
            if not count:
                return self.warn("Выберите тестовые записи.")
            if self.confirm_dialog("Архив TEST",f"Архивировать выбранные записи ({count})?"):
                self.network(lambda worker:worker.archive_test_rows(guild,events,finances),
                             lambda _: (dialog.accept(),self.refresh()),operation="Архив TEST")
        form.addRow(self.button("Архивировать выбранное",archive,True))
        dialog.exec()

    def backup_settings(self,box=None,*,area=None):
        if getattr(self, "remote_connection", None):
            if box is not None:
                box.addWidget(label("Копии серверной базы создаются и проверяются в Cramer Server Manager.","muted"))
                return
            return self.warn("Резервные копии серверной базы управляются на VPS.")
        dialog, form = self.form_dialog("Резервное копирование") if box is None else (None,self.inline_form(box))
        auto = QCheckBox("Создавать одну копию в день при запуске")
        auto.setChecked(self.preferences.value("daily_backup", False, type=bool))
        form.addRow(auto)
        form.addRow(self.button("Сохранить копию", self.backup))
        form.addRow(self.button("Восстановить из копии", self.restore_database))
        status=label("","muted")
        original=auto.isChecked()

        def save():
            nonlocal original
            try:
                save_preferences(self.preferences, {"daily_backup": original}, {"daily_backup": auto.isChecked()})
            except ValueError as error:
                status.setText(str(error))
                self.settings_status.setText(status.text())
                return False
            self.daily_backup()
            self.settings_status.setText("Параметры резервного копирования сохранены.")
            status.setText(self.settings_status.text())
            original=auto.isChecked()
        if area:
            area.guard(lambda:auto.isChecked()!=original,save)
        if area is not None:
            self.rc12_footer(("Отменить",self.rc12_reload_area,False),("Сохранить настройки",save,True))
            form.addRow(status)
        elif box is not None:
            form.addRow(self.button("Сохранить",save,True))
            form.addRow(status)
        else:
            form.addRow(status)
            self.buttons(dialog, form)
            while dialog.exec() == QDialog.DialogCode.Accepted:
                if save() is not False:
                    break

    def restore_database(self):
        if getattr(self, "remote_connection", None):
            return self.warn("Восстановление серверной базы выполняется на VPS после остановки службы.")
        if not self.owner_access():
            self.warn("Восстановление доступно владельцу Cramer.")
            return
        if self.job:
            self.warn("Перед восстановлением остановите ботов и дождитесь текущих операций.")
            return
        path, _ = QFileDialog.getOpenFileName(self, "Выберите копию", "", "SQLite (*.sqlite3)")
        if path and self.confirm_dialog("Восстановление", "Заменить базу после сохранения копии текущих данных?"):
            def restore_stopped():
                if self.worker:
                    QTimer.singleShot(250, self, restore_stopped)
                elif not self.exit_requested:
                    def restore_copy():
                        if self.test_profile:
                            if not Path(path).resolve().is_relative_to(self.directory.resolve()):
                                raise ValueError("Выберите копию из каталога профиля TEST.")
                            self.test_profile.check_database(path)
                        self.store.restore(path)
                    self.submit(restore_copy, lambda _: self.settings_status.setText("База восстановлена."))
            if self.worker:
                self.stop_bot()
            restore_stopped()

    def reminder_settings(self,box=None,group=None,*,area=None,snapshot=None):
        guild = self.current_guild()
        if not guild:
            if box is not None:
                box.addWidget(label("Выберите сервер Discord.","muted"))
                return
            self.warn("Выберите сервер в разделе «Каналы и права».")
            return
        if area is not None and isinstance(self.store, RemoteStore) and snapshot is None:
            from .rc12_workspace import guarded
            loading = label("Получение настроек сервера…","muted")
            box.addWidget(loading)
            def loaded(data):
                if not isinstance(data,dict) or not {"zone","intervals","test","auto_registration_close",
                                                      "registration_close_before"} <= data.keys():
                    loading.setText("Сервер вернул неполные настройки. Переоткройте раздел.")
                    return
                loading.hide()
                self.reminder_settings(box, group, area=area, snapshot=data)
            def read():
                if not area.active:
                    return
                if self.job is not None:
                    self.job_continuation=read
                    return
                self.submit(lambda:self.store.fresh("settings",guild), guarded(area,loaded),
                            on_error=guarded(area,loading.setText),operation="Чтение настроек")
            read()
            return
        dialog=None
        if area is None:
            dialog,form=self.form_dialog("Время и уведомления") if box is None else (None,self.inline_form(box))
            notification_form=registration_form=finish_form=form
        else:
            from .rc12_workspace import Columns,form_for
            columns=Columns(box)
            if group=="Мероприятия":
                left=columns.add("Регистрация",3)
                form=registration_form=form_for(left)
                right=columns.add("Завершение",2)
                finish_form=form_for(right)
                right.addWidget(label("Как работает таймер","title"))
                right.addWidget(label("Таймер запускается после закрытия записи. Повторное открытие отменяет таймер.","muted"))
                notification_form=None
            else:
                form=notification_form=form_for(columns.add("Время и уведомления",3))
                check=columns.add("Проверка",2)
                check.addWidget(label("Интервалы считаются в минутах до начала мероприятия.","muted"))
                registration_form=finish_form=None
        current = snapshot if snapshot is not None else self.store.settings(guild)
        zone = QLineEdit(current["zone"])
        intervals = QLineEdit(", ".join(map(str, current["intervals"])))
        test = QCheckBox("Тестовый режим")
        test.setChecked(current["test"])
        reminders = QCheckBox("Личные уведомления Discord")
        reminders.setChecked(current.get("private_reminders_enabled", False))
        if notification_form is not None:
            notification_form.addRow("Часовой пояс IANA", zone)
            notification_form.addRow(reminders)
            notification_form.addRow("Напоминания, минут", intervals)
            notification_form.addRow(test)
        automatic = QCheckBox("Закрывать регистрацию автоматически")
        automatic.setChecked(current["auto_registration_close"])
        if registration_form is not None:
            registration_form.addRow(automatic)
        finish = {}
        for kind, caption in (("regular", "Автозавершение сборов"), ("capt", "Автозавершение каптов")):
            option = QCheckBox(caption)
            option.setChecked(current.get("auto_finish_" + kind, False))
            if finish_form is not None:
                finish_form.addRow(option)
            finish["auto_finish_" + kind] = option
        timing = {}
        for key, title in (("registration_close_before", "Закрыть регистрацию за, мин"),):
            spin = PageSpinBox()
            spin.setRange(0, 1440)
            spin.setValue(current[key])
            timing[key] = spin
            if registration_form is not None:
                registration_form.addRow(title, spin)
        status=label("","muted")
        def values():
            return (zone.text(),intervals.text(),reminders.isChecked(),test.isChecked(),automatic.isChecked(),
                    *(option.isChecked() for option in finish.values()),*(spin.value() for spin in timing.values()))
        baseline=values()

        def save():
            if guild!=self.current_guild():
                status.setText("Выбран другой сервер. Откройте этот раздел заново.")
                return
            try:
                numbers=current["intervals"]
                if notification_form is not None:
                    ZoneInfo(zone.text().strip())
                    numbers = sorted({int(value) for value in intervals.text().split(",")}, reverse=True)
                    if len(numbers)>20 or any(not 0<=value<=10080 for value in numbers):
                        raise ValueError()
            except (ValueError, KeyError):
                error="Укажите часовой пояс IANA и до 20 интервалов от 0 до 10080 минут."
                status.setText(error) if box is not None else self.warn(error)
                return
            options = {"zone":zone.text().strip(),"intervals":numbers,"private_reminders_enabled":reminders.isChecked(),
                       "test":test.isChecked(),"auto_registration_close":automatic.isChecked()}
            options.update({key:box.isChecked() for key,box in finish.items()})
            options.update({key:spin.value() for key,spin in timing.items()})
            if group=="Мероприятия":
                for key in ("zone","intervals","private_reminders_enabled","test"):
                    options.pop(key)
            elif group=="Напоминания":
                options={key:options[key] for key in ("zone","intervals","private_reminders_enabled","test")}
            if area is not None and (area.pending or not area.active):
                return
            submitted=values()
            expected={key:current.get(key,False) for key in options}

            def failed(reason):
                if area is not None:
                    area.pending=False
                    if not area.active:
                        return
                if box is not None:
                    status.setText(str(reason))
                else:
                    self.warn(str(reason))

            def saved(result):
                nonlocal baseline
                if not isinstance(result,dict) or result != options:
                    return failed("Сервер не подтвердил запись. Проверьте настройки повторно.")
                if area is not None:
                    area.pending=False
                    if not area.active:
                        return
                if guild!=self.current_guild():
                    return
                current.update(result)
                baseline=submitted
                message="Настройки автоматизации сохранены."
                self.settings_status.setText(message)
                if box is not None:
                    status.setText(message if values()==baseline else "Есть более новые несохранённые изменения.")
                self.change_period()

            if isinstance(self.store,RemoteStore) and "v42-automation" not in (self.remote_capabilities or ()):
                return failed("Сервер не поддерживает проверку записи автоматизации. Ввод сохранён в форме.")
            if area is not None:
                area.pending=True
                status.setText("Запись и проверка настроек…")
            self.store_write(lambda:self.store.save_automation(guild,options,expected),saved,on_error=failed)
        if area:
            area.guard(lambda:values()!=baseline,save)
        if area is not None:
            self.rc12_footer(("Отменить",self.rc12_reload_area,False),("Сохранить настройки",save,True))
            (check if group=="Напоминания" else right).addWidget(status)
        elif box is not None:
            form.addRow(self.button("Сохранить",save,True))
            form.addRow(status)
        elif self.accept(dialog,form):
            save()

    def discord_identity(self,*,area=None):
        from .rc12_workspace import Columns,form_for,guarded
        guild = self.current_guild()
        if not guild:
            if area is not None:
                area.layout_box.addWidget(label("Выберите сервер Discord.","muted"))
                return
            self.warn("Выберите сервер Discord.")
            return
        dialog=None
        if area is None:
            dialog,form=self.form_dialog("Профиль Discord-бота")
        else:
            columns=Columns(area.layout_box)
            form=form_for(columns.add("Профиль",3))
            preview=columns.add("Предпросмотр",2)
        avatar = QLineEdit()
        avatar.setReadOnly(True)
        inventory=self.inventory.get(guild,{})
        name = QLineEdit(inventory.get("bot_name",""),placeholderText="Имя Discord-бота")
        name.setMaxLength(32)
        form.addRow("Имя Discord-бота", name)
        form.addRow("Файл аватара", avatar)
        def choose():
            path, _ = QFileDialog.getOpenFileName(self, "Аватар Discord-бота", "", "Изображения (*.png *.jpg *.jpeg)")
            if path:
                avatar.setText(path)
        form.addRow(self.button("Выбрать изображение", choose))
        form.addRow(label("Имя и аватар изменятся для этого бота на всех подключённых серверах.", "muted"))
        status=label("","muted")
        if area is not None:
            thumbnail=label("","avatar")
            thumbnail.setFixedSize(54,54)
            thumbnail.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.show_avatar(thumbnail,inventory.get("bot_avatar",""))
            preview.addWidget(thumbnail)
            display=label(name.text() or "Имя пока недоступно","title")
            preview.addWidget(display)
            preview.addWidget(label("Бот", "muted"))
            preview.addWidget(status)
            name.textChanged.connect(lambda value:display.setText(value or "Имя пока недоступно"))
            def preview_avatar(value):
                pix=QPixmap(value)
                if not pix.isNull():
                    thumbnail.setPixmap(pix.scaled(54,54,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
            avatar.textChanged.connect(preview_avatar)
        initial=(name.text(),avatar.text())

        def save():
            try:
                path=Path(avatar.text()) if avatar.text() else None
                if path and path.stat().st_size>8*1024**2:
                    return self.warn("Выберите изображение до 8 МБ.")
                data=path.read_bytes() if path else None
            except OSError:
                self.warn("Не удалось прочитать файл аватара.")
                return
            username = name.text().strip()
            if len(username) < 2:
                self.warn("Имя Discord должно содержать от 2 до 32 символов.")
                return
            if area is not None and not self.confirm_dialog("Сохранить профиль бота","Применить имя и аватар на всех серверах этого бота?"):
                return
            def saved(message):
                nonlocal initial
                self.settings_status.setText(message)
                status.setText(message)
                initial=(name.text(),avatar.text())
            self.network(lambda worker: worker.update_bot_identity(guild, username, data),
                         guarded(area,saved), self.warn,
                         operation="Обновление профиля Discord-бота")
        if area is None:
            if self.accept(dialog,form):
                save()
        else:
            area.guard(lambda:(name.text(),avatar.text())!=initial,save)
            self.rc12_footer(("Отменить",self.rc12_reload_area,False),("Сохранить настройки",save,True))

    def updates(self,callback=None):
        def version_key(value):
            match=re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)(?:-rc\.(\d+))?",value)
            if match:
                major,minor,patch,candidate=match.groups()
                return int(major),int(minor),int(patch),candidate is None,int(candidate or 0)
            return (-1,)
        def latest():
            try:
                with urlopen("https://api.github.com/repos/pdanik02-debug/Bot/releases?per_page=30",timeout=8) as result:
                    releases=[item["tag_name"] for item in json.load(result) if not item["draft"]]
                    newer=[item for item in releases if version_key(item)>version_key(VERSION)]
                    return max(newer,key=version_key,default=None)
            except (OSError,ValueError,KeyError):
                raise ValueError("GitHub недоступен. Откройте страницу релизов из README.") from None
        def show(version):
            message=f"Доступно обновление {version}." if version else "Установлен актуальный выпуск."
            (callback or self.settings_status.setText)(message)
        self.submit(latest,show)

    def setup_logs(self):
        from .rc12_ui import panel
        body = self.bodies["Журнал действий"]
        tools = horizontal(body)
        self.log_search = QLineEdit()
        self.log_search.setPlaceholderText("Поиск: участник, статик, дата, действие или сбор")
        self.log_level = self.combo([("Все уровни", ""), ("Ошибки", "ERROR"), ("Предупреждения", "WARNING"), ("Сведения", "INFO")])
        tools.addWidget(self.log_search, 1)
        tools.addWidget(self.log_level)
        self.log_filter_bar = QWidget()
        self.log_filter_bar.setObjectName("logFilterBar")
        log_filters = QGridLayout(self.log_filter_bar)
        log_filters.setContentsMargins(0,0,0,0)
        self.log_action = self.combo([("Все действия", ""), ("Создание", "Создан"), ("Редактирование", "Измен"),
                                      ("Регистрация", "Запись"), ("Выход", "Выход"), ("Отметки", "Отметка"),
                                      ("Удаление", "удалён"), ("Роли и права", "рол")])
        self.log_event = QLineEdit()
        self.log_event.setPlaceholderText("Название сбора")
        self.log_date = PageDateEdit(QDate.currentDate(), calendarPopup=True)
        self.log_date.setDisplayFormat("dd.MM.yyyy")
        self.log_date_enabled = QCheckBox("Дата")
        self.log_date.setEnabled(False)
        self.log_date_enabled.toggled.connect(self.log_date.setEnabled)
        for index,widget in enumerate((self.log_action, self.log_event,self.log_date_enabled,self.log_date)):
            log_filters.addWidget(widget,index//2,index%2)
        body.addWidget(self.log_filter_bar)
        self.log_tabs = QTabWidget()
        self.log_widgets = []
        for title in ("Действия семьи", "Технический журнал"):
            pane = QWidget()
            outer = QVBoxLayout(pane)
            content = panel(outer,title)
            content.setSpacing(8)
            listing=QVBoxLayout()
            content.addLayout(listing)
            self.log_widgets.append(listing)
            self.log_tabs.addTab(pane, title)
        self.log_tabs.tabBar().hide()
        body.addWidget(self.log_tabs)
        self.log_search.textChanged.connect(self.draw_logs)
        self.log_tabs.currentChanged.connect(self.draw_logs)
        self.log_level.currentIndexChanged.connect(self.draw_logs)
        self.log_action.currentIndexChanged.connect(self.draw_logs)
        self.log_event.textChanged.connect(self.draw_logs)
        self.log_date.dateChanged.connect(self.draw_logs)
        self.log_date_enabled.toggled.connect(self.draw_logs)

    def audit_rows(self):
        guild = self.current_guild()
        members = {row["member"]: dict(row) for row in self.store.directory(guild)}
        rows = self.store.audit_details(guild)
        return [(dict(row), members.get(row["actor"])) for row in rows]

    def log_entries(self):
        term = self.log_search.text().casefold()
        if self.log_tabs.currentIndex():
            return [(line, "", None, None, "") for line in self.read_log().splitlines()[::-1] if term in line.casefold()
                    and (not self.log_level.currentData() or f" {self.log_level.currentData()} " in line)]
        results = []
        for row, player in self.audit_rows():
            local = self.local_date(row["stamp"])
            stamp = local.strftime("%d.%m.%Y %H:%M")
            description = row["action"]
            event = row["event"]
            if self.log_date_enabled.isChecked() and local.date() != self.log_date.date().toPython():
                continue
            if self.log_action.currentData().casefold() not in description.casefold():
                continue
            if self.log_event.text().casefold().strip() not in (row["title"] or "").casefold():
                continue
            if row["title"]:
                description += f" · {row['title']}"
            title = f"{row['actor_name']} · {description}"
            subtitle = f"{stamp} · Статик: {row['static_id'] or '—'}"
            text = f"{title} {subtitle}".casefold()
            if not all(word in text for word in term.split()):
                continue
            results.append((title, subtitle, player, event, row["avatar"]))
        return results

    def open_audit_player(self, player):
        self.go("Состав семьи")
        self.show_profile(player)

    def open_audit_event(self, event):
        if self.store.event(event, self.current_guild()):
            self.event_dialog(event)
        elif self.store.event(event, self.current_guild(), include_hidden=True):
            self.event_dialog(event, trash=True)
        else:
            self.warn("Сбор окончательно удалён. Запись журнала сохранена.")

    @cache_render
    def draw_logs(self, *_):
        technical = self.log_tabs.currentIndex() == 1
        self.log_level.setVisible(technical)
        self.log_filter_bar.setVisible(not technical)
        content = self.log_widgets[self.log_tabs.currentIndex()]
        clear(content)
        entries=self.log_entries()
        if not entries:
            content.addWidget(label("Записей нет","muted"))
            return
        values=[]
        for text,stamp,player,event,_ in entries:
            if technical:
                parsed=re.match(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}(?:,\d+)?) (\w+) (.*)$",text)
                values.append(parsed.groups() if parsed else ("—","—",text))
            else:
                actor,_,action=text.partition(" · ")
                values.append((stamp,actor,action))
        def details(index):
            text,stamp,player,event,_=entries[index]
            dialog,form=self.form_dialog("Подробности записи",size=(650,390))
            form.addRow(label(text))
            if stamp:
                form.addRow(label(stamp,"muted"))
            if player:
                form.addRow(self.button("Личное дело",lambda:(dialog.accept(),self.open_audit_player(player))))
            if event:
                form.addRow(self.button("Мероприятие",lambda:(dialog.accept(),self.open_audit_event(event))))
            dialog.exec()
        view=self.detail_table(("Время","Уровень","Запись") if technical else ("Время","Участник","Действие"),
                               values,accessible_name="Технический журнал" if technical else "Действия семьи",open_row=details)
        content.addWidget(view)
        tools=horizontal(content)
        tools.addWidget(self.button("Детали" if technical else "Открыть",
                                   lambda:details(view.currentRow()) if view.currentRow()>=0 else None))
        tools.addWidget(self.button("Скопировать подробности",
            lambda:QApplication.clipboard().setText(" ".join(entries[view.currentRow()][:2])) if view.currentRow()>=0 else None))

    def export_logs(self):
        path, _ = QFileDialog.getSaveFileName(self, "Экспорт журнала", "cramer-log.csv", "CSV (*.csv)")
        if path:
            with open(path, "w", encoding="utf-8-sig", newline="") as stream:
                writer = csv.writer(stream, delimiter=";")
                writer.writerow(("Запись", "Время"))
                writer.writerows((self.safe_csv(text), stamp) for text, stamp, *_ in self.log_entries())
