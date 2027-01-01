"""Capture the real Qt journal page against controlled SSH responses, without network access."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from time import monotonic,sleep
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication
from majestic.app import configure_fonts
from majestic.server_manager import ManagerWindow
from majestic.ui import STYLE


def capture(folder):
    folder.mkdir(parents=True, exist_ok=True)
    app=QApplication([])
    configure_fonts(app)
    app.setStyleSheet(STYLE)
    with tempfile.TemporaryDirectory() as temp:
        settings=QSettings(str(Path(temp)/"demo.ini"),QSettings.Format.IniFormat)
        with patch("majestic.server_manager.QSettings",return_value=settings):
            window=ManagerWindow(auto_connect=False)
        window.resize(1140,730)
        window.target.setText("cramer-operator@lab.example")
        window.port.setText("22")
        window.nav.setCurrentRow(5)
        window.setWindowTitle("Cramer Manager · учебный пример")
        window.show()
        events = [{"timestamp":1798380110,"level":6,"message":"Started cramer.service."},
                  {"timestamp":1798380310,"level":3,"message":"Ошибка операции API (TimeoutError)"}]
        for name,code,stderr,rows in [
                ("auth",255,b"Permission denied (publickey).",None),
                ("access",1,b"sudo: a password is required",None),
                ("empty",0,b"",[]),("success",0,b"",events)]:
            response = subprocess.CompletedProcess([],code,json.dumps({"protocol":1,"result":rows}).encode(),stderr)
            with patch("majestic.manager_protocol.subprocess.run",return_value=response):
                window.load_logs.click()
                end = monotonic()+10
                while window.job and monotonic()<end:
                    app.processEvents()
                    sleep(.005)
                app.processEvents()
                if window.job or bool(code)!=window.log_failed or window.log_table.rowCount()!=len(rows or []):
                    raise RuntimeError(name)
                window.status.setText("Учебный пример · без подключения к VPS")
                app.processEvents()
                if not window.grab().save(str(folder/(name+".png"))):
                    raise RuntimeError(name)


if __name__=="__main__":
    capture(Path(sys.argv[1]))
