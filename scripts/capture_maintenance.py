"""Render the maintenance page using isolated examples. Never start an SSH session."""
from pathlib import Path
import sys
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from PySide6.QtWidgets import QApplication
from majestic.app import configure_fonts
from majestic.maintenance import diagnose
from majestic.server_manager import ManagerWindow
from majestic.ui import STYLE
from scripts.manager_inspect import DEPENDENCY, classify


def capture(folder):
    folder.mkdir(parents=True, exist_ok=True)
    app = QApplication([])
    configure_fonts(app)
    app.setStyleSheet(STYLE)
    window = ManagerWindow(auto_connect=False)
    window.resize(1180,790)
    window.nav.setCurrentRow(6)
    view = window.maintenance
    view.host.setText("root@lab.example")
    view.port.setText("22")
    window.tag.setText("v4.1.0-rc.13.1")
    events = [classify({"MESSAGE":msg,"SYSLOG_IDENTIFIER":ident,"PRIORITY":str(level),
                        "__REALTIME_TIMESTAMP":str(1798380110000000-index*5000000)})
              for index,(msg,ident,level) in enumerate([
                  ("staging ошибка поля «tag»","cramer-manager",3),
                  ("backup success","cramer-manager",6),("restore success","cramer-manager",6),
                  ("Accepted publickey","sshd",6),("update started","cramer-manager",6),
                  ("disconnect","sshd",6)])]
    peer = Mock()
    peer.call.return_value = dict(system="ubuntu",ubuntu="24.04",python="3.12.3",api=True,
        version="4.1.0-rc.13",ssh=True,cramer=True,writable=True,previous={},recovery=False,
        helper=dict(sha="eb1e8c85bfd4d3842965a554ab9ad3d0a80a37004631fe96e4d035235e318f3e",
                    time="2026-12-15 12:00:00 UTC",safe=True),
        dependency=dict(sha=DEPENDENCY,safe=True),tags=["v4.1.0-rc.13","v4.1.0-rc.14"],
        switching=False,backup_error=False,events=events)
    with patch("majestic.maintenance.release_check",side_effect=ValueError("OFFLINE")):
        view.present(diagnose(peer,window.tag.text()))
    window.show()
    window.status.setText("Учебный пример · локальные данные · без подключения к VPS")
    app.processEvents()
    view.table.selectRow(next(i for i,row in enumerate(view.report) if row[0]==window.tag.text()))
    for index,name in enumerate(("diagnostics","logs","repair")):
        view.tabs.setCurrentIndex(index)
        app.processEvents()
        if not window.grab().save(str(folder/(name+".png"))):
            raise ValueError("Screenshot failed")


if __name__ == "__main__":
    capture(Path(sys.argv[1]))
