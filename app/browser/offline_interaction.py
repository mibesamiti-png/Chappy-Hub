"""Manual offline interaction lab; no connection to the main browser."""
import json

from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (
    QApplication, QDialog, QLabel, QHBoxLayout, QVBoxLayout,
    QPlainTextEdit, QPushButton,
)
from PySide6.QtWebEngineCore import (
    QWebEnginePage, QWebEngineProfile, QWebEngineUrlRequestInterceptor,
)
from PySide6.QtWebEngineWidgets import QWebEngineView

HTML = """<!doctype html><html lang="ja"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; form-action 'none'; connect-src 'none'; base-uri 'none'">
<style>
body {font: 16px sans-serif; margin: 24px; color: #222; background: #fff}
textarea {display:block; box-sizing:border-box; width:100%; min-height:90px; font:inherit}
button {margin:12px 6px 0 0; padding:8px 14px}
</style></head><body>
<h2>オフライン操作テスト</h2>
<p>入力欄をクリックし、「テスト入力」と入力してください。</p>
<textarea id="sample-editor" aria-label="テスト入力欄"></textarea>
<button id="sample-action" type="button">ローカル記録</button>
<button id="disabled-action" type="button" disabled>無効ボタン</button>
<p id="result">記録回数：0</p>
<script>
const editor = document.getElementById('sample-editor');
const action = document.getElementById('sample-action');
const disabled = document.getElementById('disabled-action');
const result = document.getElementById('result');
const stats = {focus:0,input:0,click:0,disabledClick:0,lastMatch:false};
editor.addEventListener('focus',()=>stats.focus++);
editor.addEventListener('input',()=>stats.input++);
action.addEventListener('click',()=>{
    stats.click++;
    stats.lastMatch = editor.value === 'テスト入力';
    result.textContent = '記録回数：' + stats.click;
});
disabled.addEventListener('click',()=>stats.disabledClick++);
window.fixtureStats=()=>({...stats, currentMatch:editor.value==='テスト入力',
    disabled:disabled.disabled});
</script></body></html>"""


class OfflineOnly(QWebEngineUrlRequestInterceptor):
    def interceptRequest(self, info):
        if info.requestUrl().scheme() not in ("about", "data"):
            info.block(True)


class OfflineInteractionDialog(QDialog):
    """User-operated fixture, isolated from real chats and profiles."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Chappy Hub — オフライン操作テスト")
        self.resize(760, 640)
        layout = QVBoxLayout(self)
        note = QLabel(
            "人工画面専用です。文字入力・編集・無効ボタン・ローカル記録を手動で試し、"
            "結果を取得してください。外部への送信はありません。"
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        self.view = QWebEngineView(self)
        self.profile = QWebEngineProfile(self)
        self.interceptor = OfflineOnly(self.profile)
        self.profile.setUrlRequestInterceptor(self.interceptor)
        self.page = QWebEnginePage(self.profile, self.view)
        self.view.setPage(self.page)
        self.view.setZoomFactor(1.0)
        layout.addWidget(self.view, 1)
        buttons = QHBoxLayout()
        self.reset_btn = QPushButton("初期化", self)
        self.capture_btn = QPushButton("結果を取得", self)
        self.copy_btn = QPushButton("結果をコピー", self)
        for button in (self.reset_btn, self.capture_btn, self.copy_btn):
            buttons.addWidget(button)
        layout.addLayout(buttons)
        self.report = QPlainTextEdit(self)
        self.report.setReadOnly(True)
        self.report.setMaximumHeight(150)
        layout.addWidget(self.report)
        self.reset_btn.clicked.connect(self.reset_fixture)
        self.capture_btn.clicked.connect(self.capture)
        self.copy_btn.clicked.connect(self.copy_report)
        self.page.loadFinished.connect(self.loaded)
        self._generation = 0
        self.reset_fixture()

    def reset_fixture(self):
        self._generation += 1
        self.capture_btn.setEnabled(False)
        self.copy_btn.setEnabled(False)
        self.report.clear()
        self.view.setHtml(HTML, QUrl("about:blank"))

    def loaded(self, ok):
        self.capture_btn.setEnabled(bool(ok))
        if not ok:
            self.report.setPlainText("人工画面を読み込めませんでした。")

    def capture(self):
        generation = self._generation
        self.copy_btn.setEnabled(False)
        self.page.runJavaScript("JSON.stringify(window.fixtureStats())",
                                lambda raw: self.show_result(raw, generation))

    def show_result(self, raw, generation):
        if generation != self._generation:
            return
        try:
            stats = json.loads(raw)
            # Whitelist fixed keys and types; never include typed text.
            counts = {key: stats[key] for key in ("focus", "input", "click", "disabledClick")}
            flags = {key: stats[key] for key in ("lastMatch", "currentMatch", "disabled")}
            if any(type(v) is not int or v < 0 for v in counts.values()):
                raise ValueError("invalid counter")
            if any(type(v) is not bool for v in flags.values()):
                raise ValueError("invalid flag")
            report = {
                "scope": "manual_offline_fixture",
                "counts": counts,
                "flags": flags,
                "checks": {
                    "focus": counts["focus"] > 0,
                    "input": counts["input"] > 0,
                    "expected_text": flags["currentMatch"],
                    "single_local_click": counts["click"] == 1 and flags["lastMatch"],
                    "disabled_no_event": flags["disabled"] and counts["disabledClick"] == 0,
                },
            }
            self.report.setPlainText(json.dumps(report, ensure_ascii=False, indent=2))
            self.copy_btn.setEnabled(True)
        except (TypeError, ValueError, KeyError):
            self.report.setPlainText("人工画面の結果取得に失敗しました。")

    def copy_report(self):
        if self.copy_btn.isEnabled():
            QApplication.clipboard().setText(self.report.toPlainText())
