"""Explicit official Codex startup probe, separate from the legacy browser."""
import json
import os
import shutil

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QApplication, QDialog, QFileDialog, QHBoxLayout, QLabel,
    QLineEdit, QPlainTextEdit, QPushButton, QVBoxLayout,
)
from app.codex_probe import CodexProbe, ProbeError, native_executable


class ProbeWorker(QThread):
    result_ready = Signal(dict)

    def __init__(self, executable, parent=None):
        super().__init__(parent)
        self.executable = executable

    def run(self):
        try:
            with CodexProbe([str(self.executable), "app-server", "--listen", "stdio://"]) as client:
                client.initialize()
                report = client.summary()
            report["ok"] = True
        except ProbeError as exc:
            # ProbeError messages are fixed local diagnostic strings.
            report = {"ok": False, "error": str(exc), "inference_verified": False}
        except OSError:
            report = {"ok": False, "error": "process_start_or_io_failed", "inference_verified": False}
        except Exception:
            report = {"ok": False, "error": "unexpected_probe_error", "inference_verified": False}
        self.result_ready.emit(report)


class CodexProbeDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Chappy Hub — 公式Codex接続テスト")
        self.resize(640, 440)
        self.worker = None
        self.last_report = None
        layout = QVBoxLayout(self)
        note = QLabel("公式Codex CLIを先にインストールし、CLI側でChatGPTにログインしてください。"
                      "この画面は接続・認証状態・モデル一覧の件数だけを確認します。"
                      "推論、ログイン操作、APIキー取得は行いません。")
        note.setWordWrap(True)
        layout.addWidget(note)
        row = QHBoxLayout()
        self.path_edit = QLineEdit()
        self.path_edit.setReadOnly(True)
        candidate = shutil.which("codex.exe" if os.name == "nt" else "codex")
        if candidate:
            self.path_edit.setText(candidate)
        self.browse_btn = QPushButton("公式実行ファイルを選択")
        self.browse_btn.clicked.connect(self.choose)
        row.addWidget(self.path_edit, 1)
        row.addWidget(self.browse_btn)
        layout.addLayout(row)
        self.status = QLabel("未接続")
        layout.addWidget(self.status)
        self.start_btn = QPushButton("公式接続テスト（1回）")
        self.start_btn.clicked.connect(self.start)
        layout.addWidget(self.start_btn)
        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        layout.addWidget(self.output, 1)
        self.copy_btn = QPushButton("診断結果をコピー")
        self.copy_btn.setEnabled(False)
        self.copy_btn.clicked.connect(self.copy_report)
        layout.addWidget(self.copy_btn)

    def choose(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "インストール済みの公式Codex実行ファイル", "",
            "実行ファイル (*.exe);;すべてのファイル (*)" if os.name == "nt" else "すべてのファイル (*)")
        if path:
            self.path_edit.setText(path)

    def start(self):
        if self.worker is not None:
            return
        self.last_report = None
        self.copy_btn.setEnabled(False)
        self.output.clear()
        try:
            executable = native_executable(self.path_edit.text())
        except (OSError, ProbeError):
            self.status.setText("公式Codex実行ファイルが見つかりません。codex.exe等を選択してください。")
            return
        self.start_btn.setEnabled(False)
        self.browse_btn.setEnabled(False)
        self.status.setText("接続確認中（最大45秒程度＋終了処理）")
        self.worker = ProbeWorker(executable, self)
        self.worker.result_ready.connect(self.show_report)
        self.worker.finished.connect(self.worker_finished)
        self.worker.start()

    def show_report(self, report):
        self.last_report = report
        self.output.setPlainText(json.dumps(report, indent=2, ensure_ascii=False))
        self.status.setText("接続確認完了（推論未検証）" if report.get("ok") else "接続確認失敗")
        self.copy_btn.setEnabled(True)

    def worker_finished(self):
        worker = self.worker
        self.worker = None
        if worker is not None:
            worker.deleteLater()
        self.start_btn.setEnabled(True)
        self.browse_btn.setEnabled(True)

    def copy_report(self):
        if self.last_report is not None:
            QApplication.clipboard().setText(self.output.toPlainText())

    def done(self, result):
        if self.worker is not None:
            return
        super().done(result)

    def closeEvent(self, event):
        if self.worker is not None:
            event.ignore()
            return
        super().closeEvent(event)
