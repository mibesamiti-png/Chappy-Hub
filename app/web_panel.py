from pathlib import Path

from PySide6.QtCore import QUrl, Signal
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QWidget, QVBoxLayout


CHATGPT_URL = "https://chatgpt.com/"


class WebPanel(QWidget):
    page_loaded = Signal(bool)
    download_requested = Signal(object)

    def __init__(self, profile_dir: Path, parent=None):
        super().__init__(parent)

        profile_dir.mkdir(parents=True, exist_ok=True)
        storage_dir = profile_dir / "storage"
        cache_dir = profile_dir / "cache"
        storage_dir.mkdir(parents=True, exist_ok=True)
        cache_dir.mkdir(parents=True, exist_ok=True)

        # 名前付きProfile + 永続パスでCookie / Web Storageを保持する。
        self.profile = QWebEngineProfile("ChappyHubProfile", self)
        self.profile.setPersistentStoragePath(str(storage_dir))
        self.profile.setCachePath(str(cache_dir))
        # ChatGPTはブラウザ言語を参照するため、日本語を最優先にする。
        self.profile.setHttpAcceptLanguage("ja-JP,ja;q=0.9,en-US;q=0.5,en;q=0.3")
        self.profile.setPersistentCookiesPolicy(
            QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies
        )

        self.web_view = QWebEngineView(self)
        self.web_page = QWebEnginePage(self.profile, self.web_view)
        self.web_view.setPage(self.web_page)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.web_view)

        self.web_view.loadFinished.connect(self.page_loaded.emit)
        self.profile.downloadRequested.connect(
            self.download_requested.emit
        )

    def page(self) -> QWebEnginePage:
        return self.web_page

    def load_chatgpt(self):
        self.web_view.load(QUrl(CHATGPT_URL))

    def reload(self):
        self.web_view.reload()

    def back(self):
        self.web_view.back()

    def forward(self):
        self.web_view.forward()
