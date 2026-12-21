"""Capture the RC11 setting dialogs actually drawn by Qt."""
import argparse
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtWidgets import QApplication, QDialogButtonBox, QScrollArea
from majestic.app import configure_fonts
from majestic.personnel import RANKS
from majestic.personnel_ui import settings_dialog
from majestic.store import Store
from majestic.ui import GarpiWindow, STYLE


def capture(folder):
    app = QApplication([])
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    configure_fonts(app)
    folder.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as temp:
        directory = Path(temp)
        store = Store(directory/"cramer.sqlite3")
        store.update_settings(11,family_roles=[30])
        store.save_discord_routes(11,2,{},{"membership_log":43,"recruitment_log":44})
        store.save_people_config(11,2,"promotion",{"family":30,"review":42,"audit":41,
            "ranks":{str(index):100+index for index in range(1,10)}},0)
        store.save_people_config(11,2,"publication",{"panel":60,"audit":61,"destinations":[63]},0)
        window = GarpiWindow(store,directory,smoke=True)
        window.timer.stop()
        window.resize(1050,650)
        window.show()
        inventory={"id":11,"name":"CRAMER · изолированный стенд","available":True,"owner_access":True,
            "channels":[(code,title,True,[]) for code,title in (
                (41,"журнал-персонала"),(42,"заявки-на-повышение"),(43,"логи-входов"),(44,"логи-рекрутинга"),
                (50,"дисциплина"),(51,"проверка-передачи"),(60,"управление-ботом"),(61,"журнал-публикаций"),
                (63,"новости-семьи"))],
            "voice":[],"roles":[(30,"CRAMER"),*[(100+index,RANKS[index]) for index in range(1,10)]]}
        window.receive_inventory([inventory])
        window.go("Настройки")
        for number,area in enumerate(("logs","promotion","discipline","publication"),1):
            baseline=store.combined_log_routes(11) if area=="logs" else store.people_config(11,area)
            dialog=settings_dialog(window,11,area,inventory,baseline)
            dialog.show()
            for _ in range(4):
                app.processEvents()
            scroll=dialog.findChild(QScrollArea)
            bar=dialog.findChild(QDialogButtonBox)
            if not bar.isVisible() or bar.geometry().bottom()>dialog.rect().bottom():
                raise RuntimeError(f"{area}: кнопки скрыты за пределами окна")
            if scroll.horizontalScrollBar().maximum():
                raise RuntimeError(f"{area}: горизонтальная прокрутка")
            vertical=scroll.verticalScrollBar()
            positions=[0]
            step=max(1,scroll.viewport().height()-48)
            while positions[-1]<vertical.maximum():
                positions.append(min(vertical.maximum(),positions[-1]+step))
            for page,offset in enumerate(positions,1):
                vertical.setValue(offset)
                app.processEvents()
                if not dialog.grab().save(str(folder / f"W{number:02d}-{page}.png")):
                    raise RuntimeError(f"Не удалось снять {area}")
            dialog.reject()
        window.hide()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("output",type=Path)
    capture(parser.parse_args().output)
