"""Render the shipped Qt windows with isolated fixtures for visual inspection."""
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from PySide6.QtWidgets import QApplication
from majestic.app import configure_fonts
from majestic.server_manager import ManagerWindow
from majestic.server_api import VERSION
from majestic.ui import STYLE

app=QApplication([])
configure_fonts(app)
app.setStyleSheet(STYLE)
folder=Path(sys.argv[1])
folder.mkdir(parents=True,exist_ok=True)
window=ManagerWindow(auto_connect=False)
window.resize(int(sys.argv[2]),int(sys.argv[3]))
window.target.setText("operator@test.example")
window.port.setText("22")
window.status.setText("Изолированный стенд · демонстрационные показатели")
snapshot={"active":"v4.0.0-rc.6","systemd":"active","health":{"api_ms":2.05,"server_ms":0.08,
    "discord":"Подключён","gateway_ms":47.5},"disk_free":4*1024**3,
    "last_backup":[{"file":"20261213T201522.123456Z.tar.gz","bytes":321987}],"switch_enabled":False}
window.display_overview(snapshot)
window.rows(window.backup_table,[(snapshot["last_backup"][0]["file"],"314 КиБ","PASS")])
window.rows(window.diagnosis,window.overview_rows(snapshot)+[("Сетевой RTT ICMP","21.2 мс"),("CPU","0.22"),("RAM","712 МиБ")])
window.rows(window.log_table,[("13.12.2026 20:15:22",6,"Запуск службы"),("13.12.2026 20:15:25",5,"Текст скрыт")])
window.log_result("Учебный пример · два события")
window.release_notes.setPlainText(f"v{VERSION} · Проверка пакета Ubuntu\nSHA-256 получен из манифеста релиза\n\n"
                                  "Приватное меню выплат, диагностика задержки, Server Manager.")
window.update_checks.update({"Подключение":"PASS","SHA-256":"PASS","Staging":"PASS","Копия и восстановление":"PASS"})
window.paint_checks()
window.backup_table.selectRow(0)
window.previous.setText("v4.0.0-rc.6")
window.archive.setText(snapshot["last_backup"][0]["file"])
window.show()
for index, name in enumerate(("overview","updates","backups","rollback","diagnostics","logs")):
    window.nav.setCurrentRow(index)
    app.processEvents()
    if not window.grab().save(str(folder/(name+".png"))):
        raise SystemExit(1)
