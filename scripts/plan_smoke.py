"""Offline UI acceptance in the packaged Manager. No SSH process or production settings."""
from pathlib import Path
from time import monotonic, sleep
from scripts.manager_inspect import DEPENDENCY, EXPECTED


class OfflineOperator:
    def request(self,operation):
        if operation!="overview":
            raise AssertionError("Expected read-only overview")
        return {"active":"v4.1.0-rc.13.1","systemd":"active"}


class OfflinePeer:
    attempts = 0

    def call(self, operation, tag):
        if operation!="preflight" or tag!="v4.1.0-rc.13.1":
            raise AssertionError("Unexpected request")
        self.attempts += 1
        sleep(.35)
        if self.attempts == 1:
            raise TimeoutError()
        return dict(helper={"sha":"e9eef8e2f4f30616f23fdf585773e1782957c6736f798193d6f38bc534ae512a",
                            "safe":True}, previous={}, dependency={"sha":DEPENDENCY,"safe":True},
                    system="ubuntu",ubuntu="24.04",python="3.12.3",version="4.1.0-rc.13",
                    api=True,writable=True,recovery=False)


def check(app,window):
    def require(ok):
        if not ok:
            raise RuntimeError("Maintenance plan acceptance failed")

    def capture(name):
        app.processEvents()
        require(window.grab().save(str(Path.cwd()/(name+".png"))))

    peer = OfflinePeer()
    page = window.maintenance
    page.factory = lambda *_:peer
    window.resize(1180,825)
    window.nav.setCurrentRow(6)
    window.tag.setText("v4.1.0-rc.13.1")
    page.host.setText("root@lab.example")
    page.port.setText("22")
    page.host.setReadOnly(True)
    page.port.setReadOnly(True)
    window.profiles.clear()
    # Keep a visible fixture label in the window itself on every capture.
    window.nav.item(6).setText("Тест · без VPS")
    for button,name in ((page.plan_button,"timeout"),(page.retry_button,"plan")):
        app.processEvents()
        require(button.isVisible() and button.isEnabled())
        button.click()
        require(window.job is not None and page.tabs.currentIndex()==2 and not page.plan_button.isEnabled())
        deadline = monotonic()+12
        if name=="timeout":
            capture("progress")
        while window.job is not None and monotonic()<deadline:
            app.processEvents()
            sleep(.005)
        app.processEvents()
        require(window.job is None and page.plan_button.isEnabled())
        if name=="timeout":
            require("SSH_TIMEOUT" in page.plan_status.text() and not page.install.isEnabled())
        else:
            require("План готов" in page.plan_status.text() and page.progress.value()==7)
            require(EXPECTED in page.instructions.toPlainText() and peer.attempts==2)
        capture(name)
    report = page.report_data()
    require(report["runs"][-1]["backup_state"]=="planned" and not page.undo.isEnabled())
    require("SSH_TIMEOUT" in report["errors"][0]["detail"])
    require(report["target"]["sha"]==EXPECTED)
    window.connection_factory = lambda *_:OfflineOperator()
    window.target.setText("cramer-operator@lab.example")
    window.port.setText("22")
    page.use_operator()
    page.plan_button.click()
    deadline = monotonic()+10
    while window.job is not None and monotonic()<deadline:
        app.processEvents()
        sleep(.005)
    app.processEvents()
    require(window.job is None and "OPERATOR_LIMIT" in page.plan_status.text())
    require(not page.install.isEnabled() and page.retry_button.isEnabled())
    capture("operator")
    return 0
