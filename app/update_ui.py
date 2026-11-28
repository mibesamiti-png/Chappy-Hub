"""Nonblocking GUI update checks. Applying updates requires a clean restart."""
import json
import os
import sys
from pathlib import Path
from PySide6.QtCore import QObject, QProcess, QTimer, QDateTime
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox, QPushButton

CHECK_INTERVAL_MS = 10 * 60 * 1000
CHECK_TIMEOUT_MS = 20 * 1000
RESTART_EXIT_CODE = 42

class UpdateUI(QObject):
    def __init__(self, window, root):
        super().__init__(window)
        self.window = window
        self.root = Path(root).resolve()
        self.manual = False
        self.closing = False
        self.label = QLabel("更新：未確認", window)
        self.button = QPushButton("更新確認", window)
        window.statusBar().addPermanentWidget(self.label)
        window.statusBar().addPermanentWidget(self.button)
        self.button.clicked.connect(lambda: self.check(True))
        self.process = QProcess(self)
        self.process.setWorkingDirectory(str(self.root))
        self.process.finished.connect(self.finished)
        self.process.errorOccurred.connect(self.process_error)
        self.timeout = QTimer(self)
        self.timeout.setSingleShot(True)
        self.timeout.timeout.connect(self.timed_out)
        self.timer = QTimer(self)
        self.timer.setInterval(CHECK_INTERVAL_MS)
        self.timer.timeout.connect(lambda: self.check(False))
        if self.automatic_enabled():
            self.timer.start()

    def automatic_enabled(self):
        return ("--offline" not in sys.argv and
                not (self.root / ".hub-auto-update-disabled").exists())

    def check(self, manual=False):
        if self.closing or (not manual and not self.automatic_enabled()):
            return
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.manual = self.manual or manual
            return
        self.manual = manual
        self.label.setText("更新確認中…")
        self.button.setEnabled(False)
        self.process.start(sys.executable, ["-m", "app.update_check"])
        self.timeout.start(CHECK_TIMEOUT_MS)

    def timed_out(self):
        self.label.setText("更新確認：タイムアウト")
        self.process.kill()

    def process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.timeout.stop()
            self.button.setEnabled(True)
            self.label.setText("更新確認：起動失敗")

    def finished(self, code, status):
        self.timeout.stop()
        self.button.setEnabled(True)
        if self.closing:
            return
        stamp = QDateTime.currentDateTime().toString("HH:mm")
        try:
            result = json.loads(bytes(self.process.readAllStandardOutput()).decode("utf-8"))
            if code != 0 or "error" in result:
                raise RuntimeError(result.get("error", "更新確認に失敗しました"))
            if not result["available"]:
                self.label.setText(f"最新版です ({stamp})" if result["published"]
                                   else f"配信なし ({stamp})")
                return
            self.label.setText(f"v{result['published']} 更新あり ({stamp})")
            if self.manual:
                choice = QMessageBox.question(
                    self.window, "Chappy Hub 更新",
                    f"v{result['published']} が公開されています。\n"
                    "会話や作業が中断されない状態で、今すぐ再起動して更新しますか？",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No)
                if choice == QMessageBox.StandardButton.Yes:
                    self.restart()
        except Exception as exc:
            self.label.setText(f"更新確認失敗 ({stamp})")
            self.label.setToolTip(str(exc))
            if self.manual:
                QMessageBox.warning(self.window, "更新確認", str(exc))

    def restart(self):
        if os.environ.get("CHAPPY_HUB_RESTART_SUPPORTED") != "1":
            QMessageBox.information(self.window, "更新",
                "run.bat から起動してください。終了後に update.bat で更新することもできます。")
            return
        app = QApplication.instance()
        app.setQuitOnLastWindowClosed(False)
        if self.window.close():
            app.exit(RESTART_EXIT_CODE)
        else:
            app.setQuitOnLastWindowClosed(True)

    def stop(self):
        self.closing = True
        self.timer.stop()
        self.timeout.stop()
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
            self.process.waitForFinished(1000)
