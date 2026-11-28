# CHAPPY_HUB_TARGET: app/web_panel.py
# CHAPPY_HUB_RESTART: true
from pathlib import Path

from PySide6.QtCore import QUrl, Signal
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QWidget, QVBoxLayout


CHATGPT_URL = "https://chatgpt.com/"


class JapaneseWebEngineView(QWebEngineView):
    """Qt WebEngineの標準右クリックメニューを日本語化する。"""

    _CONTEXT_MENU_TRANSLATIONS = {
        "back": "戻る",
        "forward": "進む",
        "reload": "再読み込み",
        "stop": "読み込みを停止",
        "cut": "切り取り",
        "copy": "コピー",
        "paste": "貼り付け",
        "paste and match style": "書式なしで貼り付け",
        "undo": "元に戻す",
        "redo": "やり直す",
        "select all": "すべて選択",
        "unselect": "選択を解除",
        "open link in this window": "リンクをこのウィンドウで開く",
        "open link in new window": "リンクを新しいウィンドウで開く",
        "open link in new tab": "リンクを新しいタブで開く",
        "open link in new background tab": "リンクをバックグラウンドの新しいタブで開く",
        "copy link": "リンクをコピー",
        "copy link address": "リンクのアドレスをコピー",
        "copy link location": "リンクのアドレスをコピー",
        "save link as...": "リンク先を名前を付けて保存...",
        "download link": "リンク先を保存",
        "download linked file": "リンク先を保存",
        "copy image": "画像をコピー",
        "copy image address": "画像のアドレスをコピー",
        "copy image url": "画像のアドレスをコピー",
        "save image as...": "画像を名前を付けて保存...",
        "download image": "画像を保存",
        "open image in new tab": "画像を新しいタブで開く",
        "copy video address": "動画のアドレスをコピー",
        "copy audio address": "音声のアドレスをコピー",
        "save video as...": "動画を名前を付けて保存...",
        "save audio as...": "音声を名前を付けて保存...",
        "download video": "動画を保存",
        "download audio": "音声を保存",
        "play": "再生",
        "pause": "一時停止",
        "mute": "ミュート",
        "unmute": "ミュート解除",
        "loop": "ループ再生",
        "show controls": "コントロールを表示",
        "hide controls": "コントロールを非表示",
        "save page as...": "ページを名前を付けて保存...",
        "save page": "ページを保存",
        "view page source": "ページのソースを表示",
        "view source": "ソースを表示",
        "inspect": "検証",
        "inspect element": "要素を検証",
        "print...": "印刷...",
        "print": "印刷",
    }

    @staticmethod
    def _normalize_menu_text(text):
        value = (text or "").replace("&", "").strip()
        value = value.replace("…", "...")
        if "\t" in value:
            value = value.split("\t", 1)[0].strip()
        return value

    @classmethod
    def _translated_action_text(cls, text):
        original = cls._normalize_menu_text(text)
        lowered = original.lower()

        translated = cls._CONTEXT_MENU_TRANSLATIONS.get(
            lowered
        )
        if translated:
            return translated

        # 選択テキストによって後半が変わる動的メニュー。
        dynamic_prefixes = (
            (
                "search google for ",
                "Googleで検索: ",
            ),
            (
                "search the web for ",
                "ウェブで検索: ",
            ),
            (
                "search web for ",
                "ウェブで検索: ",
            ),
        )

        for english, japanese in dynamic_prefixes:
            if lowered.startswith(english):
                suffix = original[len(english):].strip()
                return japanese + suffix

        return None

    @classmethod
    def _translate_menu(cls, menu):
        for action in menu.actions():
            submenu = action.menu()
            if submenu is not None:
                cls._translate_menu(submenu)

            translated = cls._translated_action_text(
                action.text()
            )
            if translated:
                action.setText(
                    translated
                )

    def contextMenuEvent(self, event):
        menu = self.createStandardContextMenu()

        try:
            self._translate_menu(menu)
            menu.exec(
                event.globalPos()
            )
        finally:
            menu.deleteLater()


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
        self.profile = QWebEngineProfile(
            "ChappyHubProfile",
            self,
        )
        self.profile.setPersistentStoragePath(
            str(storage_dir)
        )
        self.profile.setCachePath(
            str(cache_dir)
        )

        # QtWebEngineはChromium内部プロセスを使うため完全に軽量にはならないが、
        # キャッシュ肥大化は抑える。これは主にキャッシュ容量の上限。
        try:
            self.profile.setHttpCacheMaximumSize(
                128 * 1024 * 1024
            )
        except Exception:
            pass

        # ChatGPTはブラウザ言語を参照するため、日本語を最優先にする。
        self.profile.setHttpAcceptLanguage(
            "ja-JP,ja;q=0.9,en-US;q=0.5,en;q=0.3"
        )
        self.profile.setPersistentCookiesPolicy(
            QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies
        )

        self.web_view = JapaneseWebEngineView(
            self
        )
        self.web_page = QWebEnginePage(
            self.profile,
            self.web_view,
        )
        self.web_view.setPage(
            self.web_page
        )

        layout = QVBoxLayout(
            self
        )
        layout.setContentsMargins(
            0,
            0,
            0,
            0,
        )
        layout.addWidget(
            self.web_view
        )

        self.web_view.loadFinished.connect(
            self.page_loaded.emit
        )
        self.profile.downloadRequested.connect(
            self.download_requested.emit
        )

    def page(self) -> QWebEnginePage:
        return self.web_page

    def load_chatgpt(self):
        self.web_view.load(
            QUrl(CHATGPT_URL)
        )

    def reload(self):
        self.web_view.reload()

    def back(self):
        self.web_view.back()

    def forward(self):
        self.web_view.forward()

    def shutdown(self):
        """更新再起動時にQtWebEngineの子プロセスを残しにくくする。"""
        try:
            self.web_view.stop()
        except Exception:
            pass

        try:
            self.web_view.setUrl(
                QUrl("about:blank")
            )
        except Exception:
            pass

        try:
            self.web_page.deleteLater()
        except Exception:
            pass

        try:
            self.web_view.deleteLater()
        except Exception:
            pass

        try:
            self.profile.deleteLater()
        except Exception:
            pass
