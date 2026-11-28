from pathlib import Path
from hub_update import current as installed_version
import json
import os
import subprocess
import sys

from PySide6.QtCore import Qt, QUrl, QStandardPaths
from PySide6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QSplitter,
    QMessageBox,
    QFileDialog,
)

from app.web_panel import WebPanel
from app.update_ui import UpdateUI
from app.control_panel import ControlPanel
from app.browser.chatgpt_adapter import ChatGPTAdapter
from app.library.manual_queue import ManualQueue, chat_key
from app.storage.atomic import atomic_text
from app.presets.manager import PresetManager
from app.storage.settings import SettingsManager
from app.logging_setup import setup_logging
from app.library.chat_manager import ChatManager
from app.library.project_manager import ProjectManager
from app.library.memo_manager import MemoManager
from app.library.people_manager import PeopleManager
from app.library.backup_manager import BackupManager
from app.library.activity_history import ActivityHistoryManager


class MainWindow(QMainWindow):
    def __init__(self, project_root: Path):
        super().__init__()
        self.project_root = project_root

        app_data = QStandardPaths.writableLocation(
            QStandardPaths.AppDataLocation
        )
        self.data_dir = Path(app_data)
        self.logs_dir = self.data_dir / "logs"
        self.backup_dir = self.data_dir / "backups"

        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self.backup_dir.mkdir(parents=True, exist_ok=True)

        self.logger = setup_logging(self.logs_dir)
        self.settings_manager = SettingsManager(
            self.data_dir / "settings.json"
        )
        self.preset_manager = PresetManager(
            self.data_dir / "presets.json"
        )
        self.chat_manager = ChatManager(
            self.data_dir / "chats.json"
        )
        self.project_manager = ProjectManager(
            self.data_dir / "projects.json"
        )
        self.memo_manager = MemoManager(
            self.data_dir / "memos.json"
        )
        self.people_manager = PeopleManager(
            self.data_dir / "people.json"
        )
        self.backup_manager = BackupManager(self.data_dir)
        self.activity_history_manager = ActivityHistoryManager(
            self.data_dir / "activity_history.json"
        )
        self._download_event_ids = {}
        self.download_folder_map_path = (
            self.data_dir / "download_folders.json"
        )

        self.setWindowTitle(f"Chappy Hub v{installed_version(self.project_root.resolve())}")
        self.update_ui = UpdateUI(self, self.project_root)
        self.statusBar().showMessage("v0.12.4: GUI更新試験版", 8000)

        self.web_panel = WebPanel(
            self.data_dir / "browser_profile"
        )
        self.adapter = ChatGPTAdapter(
            self.web_panel.web_view
        )
        self.control_panel = ControlPanel(
            self.preset_manager,
            self.chat_manager,
            self.project_manager,
            self.memo_manager,
            self.people_manager,
        )
        self.control_panel.set_activity_history_manager(
            self.activity_history_manager
        )

        splitter = QSplitter(Qt.Horizontal)
        splitter.addWidget(self.web_panel)
        splitter.addWidget(self.control_panel)
        splitter.setChildrenCollapsible(False)
        self.setCentralWidget(splitter)
        self.splitter = splitter

        self.manual_queue = ManualQueue(self.data_dir / "manual_queue.json")

        self._wire_signals()
        self._setup_shortcuts()
        self._restore_settings()
        self._refresh_queue()
        self.web_panel.load_chatgpt()

    def _wire_signals(self):
        self.control_panel.start_requested.connect(
            self._start_automation
        )
        self.control_panel.stop_requested.connect(
            self._clear_queue
        )
        self.control_panel.pause_requested.connect(
            self._copy_next
        )
        self.control_panel.resume_requested.connect(
            self._mark_queue_done
        )
        self.control_panel.send_once_requested.connect(
            self._send_once
        )
        self.control_panel.diagnose_requested.connect(
            self._run_diagnostics
        )

        self.control_panel.reload_requested.connect(
            self.web_panel.reload
        )
        self.control_panel.back_requested.connect(
            self.web_panel.back
        )
        self.control_panel.forward_requested.connect(
            self.web_panel.forward
        )
        self.control_panel.home_requested.connect(
            self.web_panel.load_chatgpt
        )

        self.control_panel.open_url_requested.connect(
            self._open_url_in_hub
        )
        self.control_panel.open_external_url_requested.connect(
            self._open_external_url
        )
        self.control_panel.open_local_path_requested.connect(
            self._open_local_path
        )
        self.control_panel.load_prompt_requested.connect(
            self.control_panel.set_prompt
        )

        self.control_panel.capture_current_chat_requested.connect(
            self._capture_current_chat
        )
        self.control_panel.capture_current_project_requested.connect(
            self._capture_current_project
        )

        self.control_panel.export_backup_requested.connect(
            self._export_backup
        )
        self.control_panel.import_backup_requested.connect(
            self._import_backup
        )
        self.control_panel.open_backup_folder_requested.connect(
            lambda: self._open_local_path(str(self.backup_dir))
        )

        self.web_panel.page_loaded.connect(
            self._on_page_loaded
        )
        self.web_panel.web_view.urlChanged.connect(
            lambda url: self.control_panel.set_current_page_url(
                url.toString()
            )
        )
        self.web_panel.web_view.urlChanged.connect(self._refresh_queue)
        self.web_panel.web_view.titleChanged.connect(
            self.control_panel.set_current_page_title
        )
        self.web_panel.download_requested.connect(
            self._handle_download
        )

    def _setup_shortcuts(self):
        self.stop_shortcut = QShortcut(
            QKeySequence("F8"),
            self,
        )
        self.stop_shortcut.activated.connect(self._clear_queue)

        self.search_shortcut = QShortcut(
            QKeySequence("Ctrl+K"),
            self,
        )
        self.search_shortcut.activated.connect(
            self.control_panel.focus_global_search
        )

    def _restore_settings(self):
        settings = self.settings_manager.load()

        width = int(settings.get("window_width", 1400))
        height = int(settings.get("window_height", 900))
        self.resize(width, height)

        panel_width = int(settings.get("panel_width", 420))
        total = max(width, 900)
        self.splitter.setSizes([
            max(500, total - panel_width),
            panel_width,
        ])

        self.control_panel.set_prompt(
            settings.get("last_prompt", "続けてー！")
        )
        self.control_panel.set_repeat_count(
            int(settings.get("max_repeat", 3))
        )
        self.control_panel.set_stable_seconds(
            float(settings.get("stable_seconds", 3.0))
        )
        self.control_panel.set_cooldown_seconds(
            float(settings.get("cooldown_seconds", 2.0))
        )
        self.control_panel.set_timeout_minutes(
            int(settings.get("timeout_minutes", 30))
        )
        self.control_panel.set_auto_recover(
            bool(settings.get("auto_recover", True))
        )
        self.control_panel.set_max_retries(
            int(settings.get("max_retries", 3))
        )
        self.control_panel.set_retry_delay_seconds(
            float(settings.get("retry_delay_seconds", 8.0))
        )
        self.control_panel.set_no_activity_seconds(
            int(settings.get("no_activity_seconds", 180))
        )
        self.control_panel.set_sequence_text(
            settings.get("sequence_text", "")
        )

        # プロジェクトが選択されている場合は、
        # グローバル前回値よりプロジェクト固有設定を優先。
        self.control_panel._on_project_selection_changed()

    def _queue_url(self):
        return self.web_panel.web_view.url().toString()

    def _refresh_queue(self, *_):
        try:
            url = self._queue_url()
            key = chat_key(url)
            self.control_panel.queue_target_label.setText(f"対象会話：{key}" if key else "対象会話：既存の会話を開いてください")
            self.control_panel.start_btn.setEnabled(bool(key))
            row = self.manual_queue.get(url)
            current, total = (row['index'], len(row['prompts'])) if row else (0, 0)
            self.control_panel.set_progress(current, total)
            active = current < total
            self.control_panel.pause_btn.setEnabled(active)
            self.control_panel.resume_btn.setEnabled(active)
            self.control_panel.stop_btn.setEnabled(bool(row))
            self.control_panel.set_status('指示確認待ち' if active else ('完了' if row else 'キュー未登録'))
        except Exception as e:
            self.control_panel.set_status(f'キュー読込失敗: {e}')
            for button in (self.control_panel.pause_btn, self.control_panel.resume_btn, self.control_panel.stop_btn):
                button.setEnabled(False)

    def _start_automation(self, config):
        try:
            url = self._queue_url()
            replace = False
            if self.manual_queue.current(url) is not None:
                replace = QMessageBox.question(self, '指示キュー', '現在の会話の未完了キューを置き換えますか？') == QMessageBox.Yes
                if not replace:
                    return
            self.manual_queue.create(url, config.get('prompt', ''), config.get('sequence'), config.get('repeat_count', 3), replace)
            self._refresh_queue()
        except Exception as e:
            self._show_error(str(e))

    def _copy_next(self):
        try:
            prompt = self.manual_queue.current(self._queue_url())
            if prompt:
                self._send_once(prompt)
        except Exception as e:
            self._show_error(str(e))

    def _mark_queue_done(self):
        try:
            url = self._queue_url()
            if self.manual_queue.current(url) is None:
                return
            if QMessageBox.question(self, '指示キュー', '現在の指示を手動で処理済みにしますか？') == QMessageBox.Yes:
                self.manual_queue.advance(url)
                self._refresh_queue()
        except Exception as e:
            self._show_error(str(e))

    def _clear_queue(self):
        try:
            url = self._queue_url()
            if self.manual_queue.get(url) is not None and QMessageBox.question(self, '指示キュー', '現在の会話のキューを削除しますか？') == QMessageBox.Yes:
                self.manual_queue.clear(url)
                self._refresh_queue()
        except Exception as e:
            self._show_error(str(e))

    def _send_once(self, prompt):
        if not prompt.strip():
            self._show_error('指示を入力してください。')
            return
        QApplication.clipboard().setText(prompt)
        self.control_panel.set_status('コピー済み。会話を確認し、貼り付けて手動送信してください。')

    def _run_diagnostics(self):
        self.control_panel.set_status(
            "ChatGPT画面を診断中…"
        )
        self.adapter.diagnose(
            self._on_diagnostics
        )

    def _on_diagnostics(self, info: dict):
        self.control_panel.show_diagnostics(
            json.dumps(
                info,
                ensure_ascii=False,
                indent=2,
                default=str,
            )
        )
        self.control_panel.set_status(
            "診断完了"
        )

    def _capture_current_chat(self):
        """現在WebViewで開いているChatGPTチャットを登録画面へ渡す。"""
        url = self.web_panel.web_view.url().toString()
        title = self.web_panel.web_view.title() or "ChatGPTチャット"

        if not url or "chatgpt.com" not in url:
            QMessageBox.information(
                self,
                "固定チャット登録",
                "ChatGPTのチャットを開いてから押してください。",
            )
            return

        self.control_panel.add_chat_with_current_page(
            url=url,
            title=title,
        )

    def _capture_current_project(self):
        """現在のChatGPT URLを初期値にしてプロジェクト追加画面を開く。"""
        url = self.web_panel.web_view.url().toString()
        title = (
            self.web_panel.web_view.title()
            or "新しいプロジェクト"
        )

        self.control_panel.add_project_with_current_page(
            url=url,
            title=title,
        )

    def _open_url_in_hub(self, url: str):
        if url.strip():
            self.web_panel.web_view.load(
                QUrl(url.strip())
            )

    def _open_external_url(self, url: str):
        if not url.strip():
            return

        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(
            QUrl(url.strip())
        )

    def _open_local_path(self, path: str):
        path = path.strip()
        if not path:
            return

        p = Path(path).expanduser()
        if not p.exists():
            QMessageBox.warning(
                self,
                "Chappy Hub",
                f"パスが見つかりません。\n{p}",
            )
            return

        try:
            if sys.platform.startswith("win"):
                os.startfile(str(p))
            elif sys.platform == "darwin":
                subprocess.Popen([
                    "open",
                    str(p),
                ])
            else:
                subprocess.Popen([
                    "xdg-open",
                    str(p),
                ])
        except Exception as e:
            QMessageBox.warning(
                self,
                "Chappy Hub",
                f"開けませんでした。\n{e}",
            )

    @staticmethod
    def _normalize_chat_url(url):
        value = (url or "").strip().rstrip("/")
        value = value.split("?")[0].split("#")[0]
        return value

    def _load_download_folder_map(self):
        try:
            if self.download_folder_map_path.exists():
                data = json.loads(
                    self.download_folder_map_path.read_text(
                        encoding="utf-8"
                    )
                )
                if isinstance(data, dict):
                    return data
        except Exception:
            pass
        return {}

    def _save_download_folder_map(self, mapping):
        try:
            atomic_text(self.download_folder_map_path, 
                json.dumps(
                    mapping,
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
        except Exception as exc:
            self.logger.warning(
                "Could not save download folder map: %s",
                exc,
            )

    def _workspace_for_current_url(self):
        current_url = (
            self.web_panel.web_view.url().toString()
        )

        index, project = self.project_manager.find_by_chat_url(
            current_url
        )

        if project is not None:
            raw = (
                project.get("workspace_path")
                or project.get("local_path")
                or ""
            ).strip()

            if raw:
                path = Path(raw).expanduser()

                # 関連ファイルが指定されている場合は、その親を作業フォルダ扱い。
                if path.exists() and path.is_file():
                    path = path.parent
                elif path.suffix and not path.is_dir():
                    path = path.parent

                if path.exists() and path.is_dir():
                    return path, index, "project"

        mapping = self._load_download_folder_map()
        key = self._normalize_chat_url(current_url)
        remembered = mapping.get(key, "")

        if remembered:
            path = Path(remembered).expanduser()
            if path.exists() and path.is_dir():
                return path, index, "remembered"

        return None, index, None

    def _remember_download_folder(
        self,
        folder,
        project_index=-1,
    ):
        folder = Path(folder)

        current_url = (
            self.web_panel.web_view.url().toString()
        )
        key = self._normalize_chat_url(current_url)

        mapping = self._load_download_folder_map()
        if key:
            mapping[key] = str(folder)
            self._save_download_folder_map(mapping)

        if project_index >= 0:
            self.project_manager.set_workspace_path(
                project_index,
                str(folder),
            )
            self.control_panel.refresh_projects()
            self.control_panel.set_status(
                f"作業フォルダを記憶しました: {folder}"
            )

    def _current_project_history_context(
        self,
    ):
        current_url = (
            self.web_panel.web_view.url().toString()
        )

        index, project = (
            self.project_manager.find_by_chat_url(
                current_url
            )
        )

        if project is None:
            return {
                "project_index": -1,
                "project_name": "",
                "chat_url": current_url,
            }

        return {
            "project_index": index,
            "project_name": (
                project.get(
                    "name",
                    "",
                )
                or ""
            ),
            "chat_url": (
                current_url
                or project.get(
                    "chat_url",
                    "",
                )
                or ""
            ),
        }

    def _record_automation_history(
        self,
        event,
    ):
        event = (
            event
            if isinstance(
                event,
                dict,
            )
            else {}
        )

        context = (
            self._current_project_history_context()
        )

        kind = event.get(
            "kind",
            "",
        )

        event_type = (
            "recovery"
            if kind.startswith(
                "recovery"
            )
            else "automation"
        )

        self.activity_history_manager.append(
            event_type=event_type,
            title=event.get(
                "title",
                "自動継続",
            ),
            status=event.get(
                "status",
                "",
            ),
            detail=event.get(
                "detail",
                "",
            ),
            project_name=context[
                "project_name"
            ],
            chat_url=context[
                "chat_url"
            ],
            metadata={
                "kind": kind,
            },
        )

        self.control_panel.refresh_project_history()

    @staticmethod
    def _deduplicate_download_path(
        path,
    ):
        path = Path(path)

        if not path.exists():
            return path

        stem = path.stem
        suffix = path.suffix
        parent = path.parent

        for number in range(
            2,
            10000,
        ):
            candidate = parent / (
                f"{stem}_{number}{suffix}"
            )
            if not candidate.exists():
                return candidate

        return parent / (
            f"{stem}_{os.getpid()}{suffix}"
        )

    def _update_download_progress(
        self,
        request,
        target_path,
    ):
        try:
            received = int(
                request.receivedBytes()
            )
        except Exception:
            received = 0

        try:
            total = int(
                request.totalBytes()
            )
        except Exception:
            total = -1

        if total > 0:
            percent = int(
                received * 100 / total
            )
            self.control_panel.set_download_status(
                f"{target_path.name}  {percent}%",
                percent,
            )
        else:
            self.control_panel.set_download_status(
                f"{target_path.name}  {received / 1024 / 1024:.1f} MB",
                None,
            )

    def _download_state_changed(
        self,
        request,
        target_path,
    ):
        try:
            state = request.state()
            name = getattr(
                state,
                "name",
                str(state),
            )
        except Exception:
            name = ""

        lowered = name.lower()
        event_id = self._download_event_ids.get(
            id(request)
        )

        if "completed" in lowered:
            self.control_panel.set_download_status(
                f"完了: {target_path.name}",
                100,
            )
            self.control_panel.set_status(
                f"ダウンロード完了: {target_path}"
            )

            if event_id:
                self.activity_history_manager.update(
                    event_id,
                    status="完了",
                    detail="ダウンロード完了",
                    path=str(target_path),
                )

            self.control_panel.refresh_project_files()
            self.control_panel.refresh_project_history()
            self._download_event_ids.pop(
                id(request),
                None,
            )

        elif (
            "cancel" in lowered
            or "interrupt" in lowered
        ):
            self.control_panel.set_download_status(
                f"中断: {target_path.name}",
                0,
            )

            if event_id:
                self.activity_history_manager.update(
                    event_id,
                    status="中断",
                    detail=(
                        "ダウンロードが中断またはキャンセルされました"
                    ),
                    path=str(target_path),
                )

            self.control_panel.refresh_project_history()
            self._download_event_ids.pop(
                id(request),
                None,
            )

    def _handle_download(self, request):
        """
        現在のChatGPT URLに対応するプロジェクトの作業フォルダへ自動保存。
        作業フォルダ未設定時だけ保存ダイアログを表示し、
        選んだフォルダを次回用に記憶する。
        """
        try:
            suggested = (
                request.suggestedFileName()
                or request.downloadFileName()
                or "download"
            )

            workspace, project_index, source = (
                self._workspace_for_current_url()
            )

            if workspace is not None:
                target_path = self._deduplicate_download_path(
                    workspace / suggested
                )
            else:
                downloads_dir = QStandardPaths.writableLocation(
                    QStandardPaths.DownloadLocation
                )
                base_dir = Path(
                    downloads_dir
                    or (Path.home() / "Downloads")
                )
                base_dir.mkdir(
                    parents=True,
                    exist_ok=True,
                )

                target, _ = QFileDialog.getSaveFileName(
                    self,
                    "ダウンロード先を選択",
                    str(base_dir / suggested),
                    "すべてのファイル (*.*)",
                )

                if not target:
                    request.cancel()
                    self.control_panel.set_download_status(
                        "キャンセル",
                        0,
                    )
                    self.control_panel.set_status(
                        "ダウンロードをキャンセルしました"
                    )
                    return

                target_path = Path(target)
                workspace = target_path.parent

                # 初回にユーザーが選んだ場所を、
                # このURL / プロジェクトの作業フォルダとして記憶。
                self._remember_download_folder(
                    workspace,
                    project_index,
                )

            workspace.mkdir(
                parents=True,
                exist_ok=True,
            )

            request.setDownloadDirectory(
                str(target_path.parent)
            )
            request.setDownloadFileName(
                target_path.name
            )

            context = (
                self._current_project_history_context()
            )
            event_id = (
                self.activity_history_manager.append(
                    event_type="download",
                    title=target_path.name,
                    status="開始",
                    detail=(
                        "ChatGPTからダウンロード"
                    ),
                    project_name=context[
                        "project_name"
                    ],
                    chat_url=context[
                        "chat_url"
                    ],
                    path=str(target_path),
                )
            )
            self._download_event_ids[
                id(request)
            ] = event_id
            self.control_panel.refresh_project_history()

            # 進捗表示。
            try:
                request.receivedBytesChanged.connect(
                    lambda: self._update_download_progress(
                        request,
                        target_path,
                    )
                )
            except Exception:
                pass

            try:
                request.totalBytesChanged.connect(
                    lambda: self._update_download_progress(
                        request,
                        target_path,
                    )
                )
            except Exception:
                pass

            try:
                request.stateChanged.connect(
                    lambda *_: self._download_state_changed(
                        request,
                        target_path,
                    )
                )
            except Exception:
                pass

            request.accept()

            where = (
                "プロジェクト作業フォルダ"
                if source == "project"
                else "記憶済みフォルダ"
                if source == "remembered"
                else "選択したフォルダ"
            )

            self.control_panel.set_download_status(
                f"開始: {target_path.name}",
                0,
            )
            self.control_panel.set_status(
                f"ダウンロード開始 ({where}): {target_path}"
            )

        except Exception as exc:
            try:
                request.cancel()
            except Exception:
                pass

            self._show_error(
                "ダウンロードを開始できませんでした。\n"
                + str(exc)
            )

    def _export_backup(self):
        default_name = (
            "chappy_hub_backup.zip"
        )
        path, _ = QFileDialog.getSaveFileName(
            self,
            "バックアップを書き出す",
            str(Path.home() / default_name),
            "ZIP (*.zip)",
        )
        if not path:
            return

        try:
            self.backup_manager.export_zip(
                Path(path)
            )
            QMessageBox.information(
                self,
                "Chappy Hub",
                "バックアップを書き出しました。",
            )
        except Exception as e:
            QMessageBox.warning(
                self,
                "Chappy Hub",
                f"バックアップに失敗しました。\n{e}",
            )

    def _import_backup(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "バックアップを読み込む",
            str(Path.home()),
            "ZIP (*.zip)",
        )
        if not path:
            return

        answer = QMessageBox.question(
            self,
            "Chappy Hub",
            "現在の設定・固定チャット・Projects・Memo・Peopleを"
            "バックアップ内容で上書きします。\n\n続行しますか？",
        )
        if answer != QMessageBox.Yes:
            return

        try:
            before = self.backup_manager.create_automatic_backup(
                self.backup_dir
            )
            self.backup_manager.prune_backups(
                self.backup_dir,
                keep=10,
            )

            result = self.backup_manager.import_zip(
                Path(path)
            )

            QMessageBox.information(
                self,
                "Chappy Hub",
                "復元しました。\n"
                "安全のため復元前バックアップも作成済みです。\n\n"
                f"復元: {', '.join(result['restored'])}",
            )

            self._reload_managers()
            self.control_panel.refresh_all()
            self._refresh_queue()

        except Exception as e:
            QMessageBox.warning(
                self,
                "Chappy Hub",
                f"復元に失敗しました。\n{e}",
            )

    def _reload_managers(self):
        self.settings_manager = SettingsManager(
            self.data_dir / "settings.json"
        )
        self.preset_manager = PresetManager(
            self.data_dir / "presets.json"
        )
        self.chat_manager = ChatManager(
            self.data_dir / "chats.json"
        )
        self.project_manager = ProjectManager(
            self.data_dir / "projects.json"
        )
        self.memo_manager = MemoManager(
            self.data_dir / "memos.json"
        )
        self.people_manager = PeopleManager(
            self.data_dir / "people.json"
        )

        self.control_panel.preset_manager = (
            self.preset_manager
        )
        self.control_panel.chat_manager = (
            self.chat_manager
        )
        self.control_panel.project_manager = (
            self.project_manager
        )
        self.control_panel.memo_manager = (
            self.memo_manager
        )
        self.control_panel.people_manager = (
            self.people_manager
        )

    def _on_page_loaded(self, ok: bool):
        self.control_panel.set_current_page_title(
            self.web_panel.web_view.title()
            or ""
        )
        if ok:
            self._refresh_queue()
        else:
            self.control_panel.set_status("ページ読み込み失敗")

    def _show_error(self, message: str):
        self.logger.error(message)
        QMessageBox.warning(
            self,
            "Chappy Hub",
            message,
        )

    def closeEvent(self, event: QCloseEvent):
        sizes = self.splitter.sizes()
        panel_width = (
            sizes[1]
            if len(sizes) > 1
            else 420
        )

        self.settings_manager.save({
            "window_width": self.width(),
            "window_height": self.height(),
            "panel_width": panel_width,
            "max_repeat": self.control_panel.repeat_count(),
            "last_prompt": self.control_panel.prompt(),
            "stable_seconds": self.control_panel.stable_seconds(),
            "cooldown_seconds": self.control_panel.cooldown_seconds(),
            "timeout_minutes": self.control_panel.timeout_minutes(),
            "auto_recover": self.control_panel.auto_recover(),
            "max_retries": self.control_panel.max_retries(),
            "retry_delay_seconds": self.control_panel.retry_delay_seconds(),
            "no_activity_seconds": self.control_panel.no_activity_seconds(),
            "sequence_text": self.control_panel.sequence_text(),
        })

        try:
            self.backup_manager.create_automatic_backup(
                self.backup_dir
            )
            self.backup_manager.prune_backups(
                self.backup_dir,
                keep=10,
            )
        except Exception as e:
            self.logger.warning(
                "Auto backup failed: %s",
                e,
            )

        super().closeEvent(event)
        if event.isAccepted():
            self.update_ui.stop()
