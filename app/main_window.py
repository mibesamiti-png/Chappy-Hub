# CHAPPY_HUB_TARGET: app/main_window.py
# CHAPPY_HUB_RESTART: true
# CHAPPY_AUTO_RETRY_DIAG: edge-trigger Retry/error notification, pre-recovery auto diagnosis, and JSON log capture
# CHAPPY_GLOBAL_RECOVERY_STARTUP_GATE: block retry/continue recovery during navigation and 8s after successful load
# CHAPPY_DIAG_CONTINUE_PREFLIGHT: show exact pre-send readiness rule/result in Focused Diagnostics
# CHAPPY_DIAG_STARTUP_GATE: Focused Diagnostics show quiet/stability probe state
# CHAPPY_DIAG_DUPLICATE_DECISION: show exact response-signature duplicate decision in Focused Diagnostics
# CHAPPY_RESTART_PREHIDE: hide old Hub before spawning restart; delay initial page navigation
# CHAPPY_STARTUP_URL_AND_RESTART_FOCUS: restore selfdev/last URL and hide old Hub before restart handoff
# CHAPPY_DIAG_FAILURE_STATE: include last_error/activity/failure snapshot and handoff state in diagnostics
# CHAPPY_MAIN_V0122_REPAIR: restored handoff debug/project handoff config; retained global recovery + focused diagnostics
from pathlib import Path
from datetime import datetime
import ast
import json
import os
import shutil
import subprocess
import sys
import time

from PySide6.QtCore import Qt, QUrl, QStandardPaths, QTimer, QEvent
from PySide6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QSplitter,
    QMessageBox,
    QFileDialog,
)

from hub_update import current as installed_version
from app.update_ui import UpdateUI
from app.web_panel import WebPanel
from app.control_panel import ControlPanel
from app.browser.chatgpt_adapter import ChatGPTAdapter
from app.browser.composer_lab import ComposerLabHistory
from app.automation.controller import AutomationController
from app.presets.manager import PresetManager
from app.storage.settings import SettingsManager
from app.storage.atomic import guarded_text
from app.logging_setup import setup_logging
from app.library.chat_manager import ChatManager
from app.library.project_manager import ProjectManager
from app.library.memo_manager import MemoManager
from app.library.people_manager import PeopleManager
from app.library.backup_manager import BackupManager
from app.library.activity_history import ActivityHistoryManager
from app.self_development import SelfDevelopmentManager


class MainWindow(QMainWindow):
    def __init__(self, project_root: Path):
        super().__init__()
        self.project_root = project_root
        self._composer_lab_history = ComposerLabHistory()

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

        # 回答完了通知。
        # 新しいuser_message_countを唯一の開始条件にすることで、
        # チャット切替や入力欄編集だけでは鳴らさない。
        self._notify_checking = False
        self._notify_initialized = False
        self._notify_url = ""
        self._notify_last_user_count = 0
        self._notify_last_assistant_count = 0
        self._notify_last_assistant_fingerprint = "none"
        self._notify_last_assistant_length = 0
        self._notify_pending = False
        self._notify_response_started = False
        self._notify_response_baseline_count = 0
        self._notify_response_baseline_fingerprint = "none"
        self._notify_candidate_signature = None
        self._notify_candidate_since = None

        # Always-on ChatGPT recovery.
        self._global_recovery_checking = False
        self._global_recovery_action_busy = False
        self._global_interrupted_since = None
        self._global_interrupted_action_sent = False
        self._global_last_timeout_action = 0.0
        self._global_last_interrupted_attempt = 0.0
        self._global_recovery_page_seen = False
        self._global_recovery_quiet_until = 0.0

        # Retry / generation-error auto diagnostics.
        # One diagnostic is captured per visible Retry episode, never every
        # 1-second poll. This keeps long-running reasoning usable.
        self._auto_retry_diag_active = False
        self._auto_retry_diag_busy = False
        self._auto_retry_diag_last_at = 0.0
        self._auto_retry_diag_last_path = ""

        self._last_page_url = ""
        self._startup_last_page_url = ""

        self.setAcceptDrops(True)
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)

        self.setWindowTitle(f"Chappy Hub v{installed_version(self.project_root.resolve())}")
        self.update_ui = UpdateUI(self, self.project_root)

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

        self.controller = AutomationController(
            self.adapter,
            parent=self,
        )

        self.answer_notify_timer = QTimer(
            self
        )
        self.answer_notify_timer.setInterval(750)
        self.answer_notify_timer.timeout.connect(
            self._poll_answer_notification
        )
        self.answer_notify_timer.start()

        self._wire_signals()
        self._setup_shortcuts()
        self._restore_settings()

        self.self_dev_manager = SelfDevelopmentManager(
            main_window=self,
            data_dir=self.data_dir,
            project_root=self.project_root,
            adapter=self.adapter,
            web_panel=self.web_panel,
            control_panel=self.control_panel,
        )

        self.global_recovery_timer = QTimer(
            self
        )
        self.global_recovery_timer.setInterval(
            1000
        )
        self.global_recovery_timer.timeout.connect(
            self._poll_global_recovery
        )
        self.global_recovery_timer.start()

        QTimer.singleShot(
            700,
            self._load_startup_page,
        )

    def _valid_chatgpt_url(
        self,
        value,
    ):
        value = str(
            value
            or ""
        ).strip()

        return (
            value.startswith(
                "https://chatgpt.com/"
            )
            or value == "https://chatgpt.com"
        )

    def _load_startup_page(self):
        manager = getattr(
            self,
            "self_dev_manager",
            None,
        )

        state = (
            getattr(
                manager,
                "state",
                {},
            )
            if manager is not None
            else {}
        )

        if not isinstance(
            state,
            dict,
        ):
            state = {}

        target_url = str(
            state.get(
                "chat_url",
                "",
            )
            or ""
        ).strip()

        resume_selfdev = bool(
            state.get(
                "active",
                False,
            )
            or state.get(
                "needs_continue",
                False,
            )
            or state.get(
                "pending_update_id",
                "",
            )
        )

        if (
            resume_selfdev
            and self._valid_chatgpt_url(
                target_url
            )
        ):
            self.web_panel.web_view.load(
                QUrl(
                    target_url
                )
            )
            self.control_panel.set_status(
                "自己開発対象チャットを復元中…"
            )
            return

        if self._valid_chatgpt_url(
            self._startup_last_page_url
        ):
            self.web_panel.web_view.load(
                QUrl(
                    self._startup_last_page_url
                )
            )
            self.control_panel.set_status(
                "前回開いていたChatGPTページを復元中…"
            )
            return

        if self._valid_chatgpt_url(
            target_url
        ):
            self.web_panel.web_view.load(
                QUrl(
                    target_url
                )
            )
            self.control_panel.set_status(
                "自己開発対象チャットを表示中…"
            )
            return

        self.web_panel.load_chatgpt()

    def _persist_last_page_url(self):
        url = str(
            self._last_page_url
            or ""
        ).strip()

        if not self._valid_chatgpt_url(
            url
        ):
            return

        try:
            settings = self.settings_manager.load()
            settings[
                "last_page_url"
            ] = url
            self.settings_manager.save(
                settings
            )
        except Exception as exc:
            self.logger.warning(
                "Could not save last page URL: %s",
                exc,
            )

    def _wire_signals(self):
        self.control_panel.start_requested.connect(
            self._start_automation
        )
        self.control_panel.stop_requested.connect(
            self.controller.stop
        )
        self.control_panel.pause_requested.connect(
            self.controller.pause
        )
        self.control_panel.resume_requested.connect(
            self.controller.resume
        )
        self.control_panel.send_once_requested.connect(
            self._send_once
        )
        self.control_panel.diagnose_requested.connect(
            self._run_diagnostics
        )
        self.control_panel.handoff_debug_requested.connect(
            self._run_handoff_debug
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

        self.controller.status_changed.connect(
            self.control_panel.set_status
        )
        self.controller.progress_changed.connect(
            self.control_panel.set_progress
        )
        self.controller.running_changed.connect(
            self.control_panel.set_running
        )
        self.controller.paused_changed.connect(
            self.control_panel.set_paused
        )
        self.controller.error_occurred.connect(
            self._show_error
        )
        self.controller.history_event.connect(
            self._record_automation_history
        )

        self.web_panel.page_loaded.connect(
            self._on_page_loaded
        )
        self.web_panel.web_view.loadStarted.connect(
            self._on_global_recovery_load_started
        )
        self.web_panel.web_view.urlChanged.connect(
            self._on_web_url_changed
        )
        self.web_panel.web_view.titleChanged.connect(
            self.control_panel.set_current_page_title
        )
        self.web_panel.download_requested.connect(
            self._handle_download
        )

    def _poll_global_recovery(self):
        if (
            self._global_recovery_checking
            or self._global_recovery_action_busy
            or self._auto_retry_diag_busy
        ):
            return

        # The self-development Startup Stability gate protects its own actions,
        # but global recovery is independent. Give it a separate post-load
        # quiet period so it cannot click Retry or send 続けて into a half-
        # hydrated ChatGPT page.
        if (
            not self._global_recovery_page_seen
            or time.monotonic()
            < self._global_recovery_quiet_until
        ):
            return

        retry_timeout = bool(
            self.control_panel.recovery_auto_retry_timeout()
        )
        continue_interrupted = bool(
            self.control_panel.recovery_auto_continue_interrupted()
        )

        if not (
            retry_timeout
            or continue_interrupted
        ):
            self._global_interrupted_since = None
            self._global_interrupted_action_sent = False
            return

        current_url = (
            self.web_panel.web_view.url().toString()
            or ""
        )

        if "chatgpt.com" not in current_url:
            self._global_interrupted_since = None
            self._global_interrupted_action_sent = False
            return

        self._global_recovery_checking = True
        self.adapter.inspect_state(
            self._on_global_recovery_state
        )

    def _on_global_recovery_state(
        self,
        info,
    ):
        self._global_recovery_checking = False

        if not isinstance(
            info,
            dict,
        ):
            return

        now = time.monotonic()
        delivery_timeout = bool(
            info.get(
                "delivery_timeout",
                False,
            )
        )
        connection_interrupted = bool(
            info.get(
                "connection_interrupted",
                False,
            )
        )
        retry_available = bool(
            info.get(
                "retry_available",
                False,
            )
        )
        generation_error = bool(
            info.get(
                "generation_error",
                False,
            )
        )

        retry_episode = bool(
            retry_available
            or generation_error
        )

        if not retry_episode:
            self._auto_retry_diag_active = False

        if (
            retry_episode
            and not self._auto_retry_diag_active
            and not self._auto_retry_diag_busy
            and now - self._auto_retry_diag_last_at >= 8.0
        ):
            self._auto_retry_diag_active = True
            self._auto_retry_diag_busy = True
            self._auto_retry_diag_last_at = now

            self.control_panel.set_status(
                "ChatGPTの再試行/生成エラーを検出 → 自動診断中…"
            )
            self._notify_retry_detected(
                info
            )
            self.adapter.diagnose(
                lambda report: self._on_auto_retry_diagnostics(
                    report,
                    info,
                )
            )
            # Capture the failing DOM before global recovery clicks Retry.
            return

        if (
            delivery_timeout
            and self.control_panel.recovery_auto_retry_timeout()
            and now - self._global_last_timeout_action >= 8.0
        ):
            self._global_last_timeout_action = now
            self._global_recovery_action_busy = True
            self.control_panel.set_status(
                "常時復旧: 配信タイムアウトを検出 → 再試行"
            )
            self.adapter.recover_generation(
                self._on_global_timeout_recovered,
                allow_stop=False,
            )
            return

        if not connection_interrupted:
            self._global_interrupted_since = None
            self._global_interrupted_action_sent = False
            return

        if not self.control_panel.recovery_auto_continue_interrupted():
            self._global_interrupted_since = None
            self._global_interrupted_action_sent = False
            return

        if self._global_interrupted_since is None:
            self._global_interrupted_since = now
            return

        wait_seconds = max(
            3,
            int(
                self.control_panel.recovery_interrupted_delay_seconds()
            ),
        )

        if (
            self._global_interrupted_action_sent
            or now - self._global_interrupted_since < wait_seconds
            or now - self._global_last_interrupted_attempt < 5.0
        ):
            return

        self._global_last_interrupted_attempt = now
        self._global_recovery_action_busy = True
        self.control_panel.set_status(
            '常時復旧: 接続中断が継続 → 「続けて」を送信'
        )
        self.adapter.send_recovery_prompt(
            "続けて",
            self._on_global_interrupted_recovered,
        )

    def _on_global_timeout_recovered(
        self,
        result,
    ):
        self._global_recovery_action_busy = False

        if (
            isinstance(
                result,
                dict,
            )
            and result.get(
                "ok"
            )
        ):
            self.control_panel.set_status(
                "常時復旧: 再試行を実行しました"
            )
        else:
            self.logger.warning(
                "Global timeout recovery failed: %s",
                result,
            )

    def _on_global_interrupted_recovered(
        self,
        result,
    ):
        self._global_recovery_action_busy = False

        if (
            isinstance(
                result,
                dict,
            )
            and result.get(
                "ok"
            )
        ):
            self._global_interrupted_action_sent = True
            self.control_panel.set_status(
                '常時復旧: 「続けて」を送信しました'
            )
        else:
            self.logger.warning(
                "Global interrupted recovery failed: %s",
                result,
            )

    def _setup_shortcuts(self):
        self.stop_shortcut = QShortcut(
            QKeySequence("F8"),
            self,
        )
        self.stop_shortcut.activated.connect(
            self.controller.stop
        )

        self.search_shortcut = QShortcut(
            QKeySequence("Ctrl+K"),
            self,
        )
        self.search_shortcut.activated.connect(
            self.control_panel.focus_global_search
        )

    def _restore_settings(self):
        settings = self.settings_manager.load()

        self._startup_last_page_url = str(
            settings.get(
                "last_page_url",
                "",
            )
            or ""
        ).strip()
        self._last_page_url = self._startup_last_page_url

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
        self.control_panel.set_notify_answer_enabled(
            bool(
                settings.get(
                    "notify_answer_complete",
                    False,
                )
            )
        )

        if bool(settings.get("window_maximized", False)):
            QTimer.singleShot(0, self.showMaximized)

        # プロジェクトが選択されている場合は、
        # グローバル前回値よりプロジェクト固有設定を優先。
        self.control_panel._on_project_selection_changed()

    def _on_web_url_changed(self, url):
        url_text = url.toString()

        if self._valid_chatgpt_url(
            url_text
        ):
            self._last_page_url = url_text

        self.control_panel.set_current_page_url(url_text)
        self._reset_answer_notification_monitor(url_text)

    def _reset_answer_notification_monitor(self, url=""):
        self._notify_url = (
            url
            or self.web_panel.web_view.url().toString()
            or ""
        )
        self._notify_initialized = False
        self._notify_last_user_count = 0
        self._notify_last_assistant_count = 0
        self._notify_last_assistant_fingerprint = "none"
        self._notify_last_assistant_length = 0
        self._notify_pending = False
        self._notify_response_started = False
        self._notify_response_baseline_count = 0
        self._notify_response_baseline_fingerprint = "none"
        self._notify_candidate_signature = None
        self._notify_candidate_since = None

    def _poll_answer_notification(self):
        # 自己開発中はSelfDevelopmentManager側が回答完了を監視する。
        # 750ms通知監視と3.5秒自己開発監視の二重runJavaScriptを避ける。
        if (
            hasattr(
                self,
                "self_dev_manager",
            )
            and self.self_dev_manager.state.get(
                "active",
                False,
            )
        ):
            return

        if (
            not self.control_panel.notify_answer_enabled()
            or self._notify_checking
        ):
            return

        current_url = (
            self.web_panel.web_view.url().toString()
            or ""
        )

        if not current_url or "chatgpt.com" not in current_url:
            return

        if current_url != self._notify_url:
            self._reset_answer_notification_monitor(current_url)

        self._notify_checking = True
        self.adapter.inspect_state(
            self._on_answer_notification_state
        )

    def _on_answer_notification_state(self, info):
        self._notify_checking = False

        if not self.control_panel.notify_answer_enabled():
            return

        if not isinstance(info, dict) or not info.get("ok"):
            return

        user_count = int(
            info.get("user_message_count", 0) or 0
        )
        assistant_count = int(
            info.get("assistant_message_count", 0) or 0
        )
        assistant_fingerprint = str(
            info.get("assistant_fingerprint", "none")
            or "none"
        )
        assistant_length = int(
            info.get("assistant_length", 0) or 0
        )
        generating = bool(info.get("generating", False))
        editor_ready = bool(info.get("editor_ready", False))
        generation_error = bool(
            info.get("generation_error", False)
        )

        if not self._notify_initialized:
            self._notify_initialized = True
            self._notify_last_user_count = user_count
            self._notify_last_assistant_count = assistant_count
            self._notify_last_assistant_fingerprint = (
                assistant_fingerprint
            )
            self._notify_last_assistant_length = assistant_length
            return

        if (
            user_count < self._notify_last_user_count
            or assistant_count < self._notify_last_assistant_count
        ):
            self._notify_last_user_count = user_count
            self._notify_last_assistant_count = assistant_count
            self._notify_last_assistant_fingerprint = (
                assistant_fingerprint
            )
            self._notify_last_assistant_length = assistant_length
            self._notify_pending = False
            self._notify_response_started = False
            self._notify_candidate_signature = None
            self._notify_candidate_since = None
            return

        # 送信された時だけ通知監視を開始。手入力だけでは増えない。
        if user_count > self._notify_last_user_count:
            self._notify_pending = True
            self._notify_response_started = False
            self._notify_response_baseline_count = (
                self._notify_last_assistant_count
            )
            self._notify_response_baseline_fingerprint = (
                self._notify_last_assistant_fingerprint
            )
            self._notify_candidate_signature = None
            self._notify_candidate_since = None
            self._notify_last_user_count = user_count

        if self._notify_pending:
            assistant_changed = (
                assistant_count
                > self._notify_response_baseline_count
                or assistant_fingerprint
                != self._notify_response_baseline_fingerprint
                or assistant_length
                > self._notify_last_assistant_length
            )

            if generating or assistant_changed:
                self._notify_response_started = True

            if generating:
                self._notify_candidate_signature = None
                self._notify_candidate_since = None

            elif (
                self._notify_response_started
                and editor_ready
                and not generation_error
            ):
                signature = (
                    assistant_count,
                    assistant_fingerprint,
                    assistant_length,
                )
                now = time.monotonic()

                if signature != self._notify_candidate_signature:
                    self._notify_candidate_signature = signature
                    self._notify_candidate_since = now

                elif (
                    self._notify_candidate_since is not None
                    and now - self._notify_candidate_since >= 1.5
                ):
                    self._play_answer_complete_sound()
                    self._notify_pending = False
                    self._notify_response_started = False
                    self._notify_candidate_signature = None
                    self._notify_candidate_since = None

        self._notify_last_user_count = user_count
        self._notify_last_assistant_count = assistant_count
        self._notify_last_assistant_fingerprint = (
            assistant_fingerprint
        )
        self._notify_last_assistant_length = assistant_length

    def _play_answer_complete_sound(self):
        try:
            if sys.platform.startswith("win"):
                import winsound

                winsound.MessageBeep(
                    winsound.MB_ICONASTERISK
                )
            else:
                QApplication.beep()

            self.statusBar().showMessage(
                "チャッピーの回答が完了しました",
                3500,
            )
        except Exception as exc:
            self.logger.warning(
                "Answer notification sound failed: %s",
                exc,
            )
            try:
                QApplication.beep()
            except Exception:
                pass

    @staticmethod
    def _python_drop_paths_from_event(event):
        mime = getattr(event, "mimeData", lambda: None)()
        if mime is None or not mime.hasUrls():
            return []

        paths = []
        for url in mime.urls():
            if not url.isLocalFile():
                continue
            path = Path(url.toLocalFile())
            if path.suffix.lower() == ".py":
                paths.append(path)
        return paths

    def eventFilter(self, watched, event):
        event_type = event.type()

        if event_type in (
            QEvent.Type.DragEnter,
            QEvent.Type.DragMove,
        ):
            paths = self._python_drop_paths_from_event(event)
            if paths:
                event.acceptProposedAction()
                self.control_panel.set_patch_status(
                    "Python更新ファイルを検出"
                )
                return True

        elif event_type == QEvent.Type.Drop:
            paths = self._python_drop_paths_from_event(event)
            if paths:
                event.acceptProposedAction()
                self._apply_python_patches(paths)
                return True

        return super().eventFilter(watched, event)

    @staticmethod
    def _patch_metadata(source_text):
        target = ""
        restart = True

        for line in source_text.splitlines()[:40]:
            stripped = line.strip()

            if stripped.startswith("# CHAPPY_HUB_TARGET:"):
                target = stripped.split(":", 1)[1].strip()

            elif stripped.startswith("# CHAPPY_HUB_RESTART:"):
                value = stripped.split(":", 1)[1].strip().lower()
                restart = value not in {
                    "0", "false", "no", "off", "不要"
                }

        return target, restart

    def dragEnterEvent(self, event):
        paths = self._python_drop_paths_from_event(event)
        if paths:
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dropEvent(self, event):
        paths = self._python_drop_paths_from_event(event)
        if paths:
            event.acceptProposedAction()
            self._apply_python_patches(paths)
            return
        super().dropEvent(event)

    def _resolve_patch_target(
        self,
        source_path,
        source_text,
    ):
        declared_target, restart = self._patch_metadata(
            source_text
        )
        project_root = self.project_root.resolve()

        if declared_target:
            relative = Path(
                declared_target.replace("\\\\", "/")
            )
            if relative.is_absolute():
                raise ValueError(
                    "CHAPPY_HUB_TARGET に絶対パスは使えません。"
                )

            target = (project_root / relative).resolve()

            try:
                target.relative_to(project_root)
            except ValueError as exc:
                raise ValueError(
                    "CHAPPY_HUB_TARGET がChappy Hubフォルダ外を指しています。"
                ) from exc

            return target, restart

        candidates = []
        for candidate in project_root.rglob(source_path.name):
            if not candidate.is_file():
                continue
            if any(
                part in {".venv", "__pycache__"}
                for part in candidate.parts
            ):
                continue
            try:
                if candidate.resolve() == source_path.resolve():
                    continue
            except Exception:
                pass
            candidates.append(candidate.resolve())

        unique = []
        for candidate in candidates:
            if candidate not in unique:
                unique.append(candidate)

        if len(unique) == 1:
            return unique[0], restart

        if not unique:
            raise ValueError(
                f"{source_path.name} の適用先が見つかりません。"
                "新規ファイルなら先頭に "
                "# CHAPPY_HUB_TARGET: app/xxx.py "
                "を付けてください。"
            )

        raise ValueError(
            f"{source_path.name} の同名ファイルが複数あります。"
            "先頭に # CHAPPY_HUB_TARGET: ... を指定してください。"
        )

    def _apply_python_patches(self, source_paths, autonomous=False):
        self.control_panel.set_patch_status("検査中…")
        plan = []

        try:
            for source_path in source_paths:
                if not source_path.exists() or not source_path.is_file():
                    raise ValueError(
                        f"ファイルが見つかりません: {source_path}"
                    )

                raw = source_path.read_bytes()
                try:
                    source_text = raw.decode("utf-8-sig")
                except UnicodeDecodeError as exc:
                    raise ValueError(
                        f"{source_path.name}: UTF-8のPythonファイルではありません。"
                    ) from exc

                ast.parse(
                    source_text,
                    filename=str(source_path),
                )

                if autonomous:
                    declared_target, _ = self._patch_metadata(
                        source_text
                    )

                    if not declared_target:
                        raise ValueError(
                            "自己開発モードの更新ファイルには "
                            "# CHAPPY_HUB_TARGET: 対象パス "
                            "が必要です。"
                        )

                target, restart = self._resolve_patch_target(
                    source_path,
                    source_text,
                )

                if autonomous:
                    # 自己開発モードは必ず起動確認を通す。
                    restart = True

                    if source_path.suffix.lower() != ".py":
                        raise ValueError(
                            "自己開発モードではPythonファイルだけ適用できます。"
                        )

                    if target.suffix.lower() != ".py":
                        raise ValueError(
                            "自己開発モードでは.py以外を変更できません。"
                        )

                    if (
                        not target.exists()
                        and hasattr(
                            self,
                            "self_dev_manager",
                        )
                        and not self.self_dev_manager.allow_new_files()
                    ):
                        raise ValueError(
                            "新規.py追加が無効です。"
                            "必要なら自己開発モードの設定で許可してください。"
                        )

                plan.append({
                    "source": source_path,
                    "target": target,
                    "raw": raw,
                    "restart": restart,
                })

            targets = [item["target"] for item in plan]
            if len(set(targets)) != len(targets):
                raise ValueError(
                    "同じ適用先を指す更新ファイルが複数あります。"
                )

        except Exception as exc:
            self.control_panel.set_patch_status(
                "適用中止"
            )

            if (
                autonomous
                and hasattr(
                    self,
                    "self_dev_manager",
                )
            ):
                self.self_dev_manager.patch_failed(
                    "更新ファイルの検査に失敗しました: "
                    + str(exc)
                )
            else:
                QMessageBox.warning(
                    self,
                    "更新パッチ",
                    "更新ファイルの検査に失敗しました。\n\n"
                    + str(exc),
                )
            return

        timestamp = datetime.now().strftime(
            "%Y%m%d-%H%M%S"
        )
        backup_root = (
            self.data_dir
            / "patch_backups"
            / timestamp
        )
        created = []

        try:
            self.control_panel.set_patch_status(
                "バックアップ作成中…"
            )

            for item in plan:
                target = item["target"]
                target.parent.mkdir(
                    parents=True,
                    exist_ok=True,
                )

                if target.exists():
                    relative = target.resolve().relative_to(
                        self.project_root.resolve()
                    )
                    backup_path = backup_root / relative
                    backup_path.parent.mkdir(
                        parents=True,
                        exist_ok=True,
                    )
                    shutil.copy2(target, backup_path)
                    item["backup"] = backup_path
                else:
                    item["backup"] = None
                    created.append(target)

            self.control_panel.set_patch_status("適用中…")

            for item in plan:
                target = item["target"]
                temp_path = target.with_name(
                    target.name + ".chappy_patch_tmp"
                )
                temp_path.write_bytes(item["raw"])

                ast.parse(
                    temp_path.read_text(
                        encoding="utf-8-sig"
                    ),
                    filename=str(target),
                )

                os.replace(temp_path, target)

        except Exception as exc:
            for item in reversed(plan):
                target = item["target"]
                backup_path = item.get("backup")
                try:
                    if (
                        backup_path is not None
                        and backup_path.exists()
                    ):
                        target.parent.mkdir(
                            parents=True,
                            exist_ok=True,
                        )
                        shutil.copy2(backup_path, target)
                    elif target in created:
                        target.unlink(missing_ok=True)
                except Exception:
                    pass

            self.control_panel.set_patch_status(
                "失敗・ロールバック実行"
            )

            if (
                autonomous
                and hasattr(
                    self,
                    "self_dev_manager",
                )
            ):
                self.self_dev_manager.patch_failed(
                    "更新の適用に失敗したためロールバックしました: "
                    + str(exc)
                )
            else:
                QMessageBox.critical(
                    self,
                    "更新パッチ",
                    "更新の適用に失敗したため、元のファイルへ戻しました。\n\n"
                    + str(exc),
                )
            return

        restart_needed = any(
            item["restart"]
            for item in plan
        )
        names = ", ".join(
            item["source"].name
            for item in plan
        )

        if (
            autonomous
            and hasattr(
                self,
                "self_dev_manager",
            )
        ):
            self.self_dev_manager.patch_applied(
                plan,
                restart_needed,
                names,
            )
            return

        if restart_needed:
            self.control_panel.set_patch_status(
                f"適用完了: {names} / 再起動します"
            )
            QMessageBox.information(
                self,
                "更新パッチ",
                "更新を適用しました。\n\n"
                f"{names}\n\n"
                "Chappy Hubを自動で再起動します。",
            )
            self._restart_after_patch()
        else:
            self.control_panel.set_patch_status(
                f"適用完了: {names}"
            )
            self.control_panel.set_status(
                "更新パッチを適用しました"
            )

    def _restart_after_patch(
        self,
        watchdog_plan=None,
        autonomous=False,
    ):
        main_py = (
            self.project_root
            / "main.py"
        )

        if not main_py.exists():
            if (
                autonomous
                and hasattr(
                    self,
                    "self_dev_manager",
                )
            ):
                self.self_dev_manager.patch_failed(
                    "main.py が見つからないため自動再起動できません。"
                )
            else:
                QMessageBox.warning(
                    self,
                    "更新パッチ",
                    "main.py が見つからないため自動再起動できません。"
                    "一度Chappy Hubを閉じて起動し直してください。",
                )
            return

        kwargs = {}

        if sys.platform.startswith(
            "win"
        ):
            kwargs[
                "creationflags"
            ] = (
                getattr(
                    subprocess,
                    "CREATE_NEW_PROCESS_GROUP",
                    0,
                )
                | getattr(
                    subprocess,
                    "DETACHED_PROCESS",
                    0,
                )
            )
        else:
            kwargs[
                "start_new_session"
            ] = True

        self._persist_last_page_url()

        was_maximized = self.isMaximized()

        # Hide the old process BEFORE starting the worker/new process.
        # This prevents two visible Hub windows from fighting for foreground
        # focus while the new QtWebEngine instance is coming up.
        try:
            self.setEnabled(
                False
            )
            self.hide()

            app = QApplication.instance()
            if app is not None:
                app.processEvents()
        except Exception:
            pass

        try:
            if watchdog_plan is not None:
                watchdog_script = (
                    self.self_dev_manager.watchdog_path
                )

                subprocess.Popen(
                    [
                        sys.executable,
                        str(
                            watchdog_script
                        ),
                        str(
                            watchdog_plan
                        ),
                    ],
                    cwd=str(
                        self.project_root
                    ),
                    **kwargs,
                )

            else:
                helper_code = (
                    "import subprocess,sys,time;"
                    "time.sleep(1.5);"
                    "subprocess.Popen([sys.argv[1],sys.argv[2]],cwd=sys.argv[3])"
                )

                subprocess.Popen(
                    [
                        sys.executable,
                        "-c",
                        helper_code,
                        sys.executable,
                        str(
                            main_py
                        ),
                        str(
                            self.project_root
                        ),
                    ],
                    cwd=str(
                        self.project_root
                    ),
                    **kwargs,
                )

        except Exception as exc:
            try:
                self.setEnabled(
                    True
                )
                if was_maximized:
                    self.showMaximized()
                else:
                    self.show()
                self.raise_()
                self.activateWindow()
            except Exception:
                pass

            if (
                autonomous
                and hasattr(
                    self,
                    "self_dev_manager",
                )
            ):
                if watchdog_plan is not None:
                    self.self_dev_manager.rollback_watchdog_plan(
                        watchdog_plan
                    )

                self.self_dev_manager.patch_failed(
                    "自動再起動の開始に失敗したため、更新を元に戻しました: "
                    + str(exc)
                )
            else:
                QMessageBox.warning(
                    self,
                    "更新パッチ",
                    "更新は適用されましたが、自動再起動に失敗しました。\n"
                    "手動で起動し直してください。\n\n"
                    + str(exc),
                )
            return

        try:
            self.web_panel.shutdown()
        except Exception:
            pass

        # deleteLater()をQtイベントループに処理させてから終了する。
        QTimer.singleShot(
            450,
            QApplication.instance().quit,
        )

    def _start_automation(self, config: dict):
        if (
            not config.get("prompt", "").strip()
            and not config.get("sequence")
        ):
            QMessageBox.warning(
                self,
                "Chappy Hub",
                "送信する文章を入力してください。",
            )
            return

        self.controller.start(
            prompt=config.get("prompt", ""),
            max_count=config.get("repeat_count", 3),
            stable_seconds=config.get(
                "stable_seconds",
                3.0,
            ),
            cooldown_seconds=config.get(
                "cooldown_seconds",
                2.0,
            ),
            timeout_minutes=config.get(
                "timeout_minutes",
                30,
            ),
            sequence=config.get("sequence", []),
            automation_mode=config.get(
                "automation_mode",
                "repeat",
            ),
            handoff_bootstrap_prompt=config.get(
                "handoff_bootstrap_prompt",
                "",
            ),
            handoff_rule=config.get(
                "handoff_rule",
                "",
            ),
            auto_recover=config.get(
                "auto_recover",
                True,
            ),
            max_retries=config.get(
                "max_retries",
                3,
            ),
            retry_delay_seconds=config.get(
                "retry_delay_seconds",
                8.0,
            ),
            no_activity_seconds=config.get(
                "no_activity_seconds",
                180,
            ),
        )

    def _send_once(self, prompt: str):
        if not prompt.strip():
            QMessageBox.warning(
                self,
                "Chappy Hub",
                "送信する文章を入力してください。",
            )
            return

        self.control_panel.set_status(
            "手動送信中…"
        )
        self.adapter.send_prompt(
            prompt,
            self._on_manual_send_finished,
        )

    def _on_manual_send_finished(self, result: dict):
        if result.get("ok"):
            self.control_panel.set_status(
                "送信しました"
            )
        else:
            self.control_panel.set_status(
                "送信失敗"
            )
            self._show_error(
                result.get(
                    "error",
                    "不明なエラー",
                )
            )

    def _run_handoff_debug(self):
        self.control_panel.handoff_debug_label.setText(
            "引継ぎ抽出: 最新回答を確認中…"
        )

        self.adapter.extract_handoff_prompt(
            self.control_panel.set_handoff_debug_result
        )

    def _notify_retry_detected(
        self,
        info,
    ):
        kind = str(
            info.get(
                "generation_error_kind",
                "",
            )
            or ""
        )
        retry_available = bool(
            info.get(
                "retry_available",
                False,
            )
        )

        message = (
            "ChatGPTに「再試行」または生成エラーを検出しました。"
            "自動診断を保存します"
        )

        if kind:
            message += (
                " / kind="
                + kind
            )

        if retry_available:
            message += " / Retryあり"

        try:
            if sys.platform.startswith(
                "win"
            ):
                import winsound

                winsound.MessageBeep(
                    winsound.MB_ICONEXCLAMATION
                )
            else:
                QApplication.beep()
        except Exception as exc:
            self.logger.warning(
                "Retry diagnostic notification failed: %s",
                exc,
            )

        self.statusBar().showMessage(
            message,
            8000,
        )

    def _on_auto_retry_diagnostics(
        self,
        info,
        trigger_info,
    ):
        self._auto_retry_diag_busy = False

        report = dict(
            info
            if isinstance(
                info,
                dict,
            )
            else {
                "ok": False,
                "error": str(
                    info
                ),
            }
        )

        report[
            "auto_retry_trigger"
        ] = {
            "captured_at": datetime.now().isoformat(
                timespec="seconds"
            ),
            "retry_available": bool(
                trigger_info.get(
                    "retry_available",
                    False,
                )
            ),
            "generation_error": bool(
                trigger_info.get(
                    "generation_error",
                    False,
                )
            ),
            "generation_error_kind": str(
                trigger_info.get(
                    "generation_error_kind",
                    "",
                )
                or ""
            ),
            "delivery_timeout": bool(
                trigger_info.get(
                    "delivery_timeout",
                    False,
                )
            ),
            "connection_interrupted": bool(
                trigger_info.get(
                    "connection_interrupted",
                    False,
                )
            ),
            "generating": bool(
                trigger_info.get(
                    "generating",
                    False,
                )
            ),
            "assistant_count": int(
                trigger_info.get(
                    "assistant_message_count",
                    0,
                )
                or 0
            ),
            "assistant_fingerprint": str(
                trigger_info.get(
                    "assistant_fingerprint",
                    "none",
                )
                or "none"
            ),
        }

        report = self._add_diagnostic_summary(
            report
        )

        text = json.dumps(
            report,
            ensure_ascii=False,
            indent=2,
            default=str,
        )

        # Update the existing diagnostic field without stealing the user's
        # current tab while ChatGPT is in a long reasoning operation.
        try:
            self.control_panel.diagnostics_edit.setPlainText(
                text
            )
        except Exception as exc:
            self.logger.warning(
                "Could not update automatic diagnostics field: %s",
                exc,
            )

        filename = (
            "auto_retry_diagnostic_"
            + datetime.now().strftime(
                "%Y%m%d_%H%M%S"
            )
            + ".json"
        )
        path = (
            self.logs_dir
            / filename
        )

        try:
            path.write_text(
                text,
                encoding="utf-8",
            )
            self._auto_retry_diag_last_path = str(
                path
            )
            self.control_panel.set_status(
                "再試行/生成エラーを自動診断しました: "
                + filename
            )
            self.statusBar().showMessage(
                "自動診断を保存: "
                + filename,
                8000,
            )
        except Exception as exc:
            self.logger.warning(
                "Could not save automatic Retry diagnostics: %s",
                exc,
            )
            self.control_panel.set_status(
                "再試行/生成エラーを診断しました（保存失敗）"
            )

    def _add_diagnostic_summary(
        self,
        report,
    ):
        report = dict(
            report
            if isinstance(
                report,
                dict,
            )
            else {}
        )

        recovery = report.get(
            "recovery",
            {},
        )
        if not isinstance(
            recovery,
            dict,
        ):
            recovery = {}

        generation_error = recovery.get(
            "generation_error",
            {},
        )
        if not isinstance(
            generation_error,
            dict,
        ):
            generation_error = {}

        retry_button = recovery.get(
            "retry_button",
            {},
        )
        if not isinstance(
            retry_button,
            dict,
        ):
            retry_button = {}

        delivery_timeout = recovery.get(
            "delivery_timeout",
            {},
        )
        if not isinstance(
            delivery_timeout,
            dict,
        ):
            delivery_timeout = {}

        connection_interrupted = recovery.get(
            "connection_interrupted",
            {},
        )
        if not isinstance(
            connection_interrupted,
            dict,
        ):
            connection_interrupted = {}

        completion = report.get(
            "completion",
            {},
        )
        if not isinstance(
            completion,
            dict,
        ):
            completion = {}

        summary = {
            "retry_visible": bool(
                retry_button.get(
                    "found",
                    False,
                )
            ),
            "retry_text": str(
                retry_button.get(
                    "text",
                    "",
                )
                or retry_button.get(
                    "aria_label",
                    "",
                )
                or ""
            ),
            "generation_error": bool(
                generation_error.get(
                    "present",
                    False,
                )
            ),
            "generation_error_kind": generation_error.get(
                "kind"
            ),
            "delivery_timeout": bool(
                delivery_timeout.get(
                    "present",
                    False,
                )
            ),
            "connection_interrupted": bool(
                connection_interrupted.get(
                    "present",
                    False,
                )
            ),
            "rate_limited": bool(
                recovery.get(
                    "rate_limited",
                    False,
                )
            ),
            "generating": bool(
                completion.get(
                    "generating",
                    False,
                )
            ),
            "editor_ready": bool(
                completion.get(
                    "editor_ready",
                    False,
                )
            ),
            "assistant_count": int(
                completion.get(
                    "assistant_count",
                    0,
                )
                or 0
            ),
            "assistant_length": int(
                completion.get(
                    "assistant_length",
                    0,
                )
                or 0
            ),
        }

        return {
            "diagnostic_summary": summary,
            **report,
        }

    def _run_diagnostics(self):
        self.control_panel.set_status(
            "ChatGPT画面を診断中…"
        )
        label = self.control_panel.composer_capture_label.currentData()
        self.adapter.diagnose(
            lambda info: self._on_diagnostics(info, label)
        )

    def _on_diagnostics(self, info: dict, label="unspecified"):
        report = dict(
            info
            if isinstance(
                info,
                dict,
            )
            else {
                "ok": False,
                "error": str(
                    info
                ),
            }
        )

        report = self._add_diagnostic_summary(
            report
        )

        manager = getattr(
            self,
            "self_dev_manager",
            None,
        )

        if manager is not None:
            state = getattr(
                manager,
                "state",
                {},
            )

            if not isinstance(
                state,
                dict,
            ):
                state = {}

            candidate_since = state.get(
                "candidate_since"
            )
            fallback_since = state.get(
                "completion_fallback_since"
            )
            now = time.monotonic()

            report[
                "self_development_runtime"
            ] = {
                "active": bool(
                    state.get(
                        "active",
                        False,
                    )
                ),
                "phase": str(
                    state.get(
                        "phase",
                        "",
                    )
                    or ""
                ),
                "last_error": str(
                    state.get(
                        "last_error",
                        "",
                    )
                    or ""
                ),
                "last_activity": str(
                    state.get(
                        "last_activity",
                        "",
                    )
                    or ""
                ),
                "last_cycle_result": str(
                    state.get(
                        "last_cycle_result",
                        "",
                    )
                    or ""
                ),
                "last_cycle_prompt_source": str(
                    state.get(
                        "last_cycle_prompt_source",
                        "",
                    )
                    or ""
                ),
                "last_handoff_source": str(
                    state.get(
                        "last_handoff_source",
                        "",
                    )
                    or ""
                ),
                "last_duplicate_decision": (
                    dict(
                        state.get(
                            "last_duplicate_decision",
                            {},
                        )
                    )
                    if isinstance(
                        state.get(
                            "last_duplicate_decision",
                            {},
                        ),
                        dict,
                    )
                    else {}
                ),
                "startup_gate": (
                    manager.startup_gate_status()
                    if hasattr(
                        manager,
                        "startup_gate_status",
                    )
                    else {}
                ),
                "last_continue_preflight": (
                    dict(
                        state.get(
                            "last_continue_preflight",
                            {},
                        )
                    )
                    if isinstance(
                        state.get(
                            "last_continue_preflight",
                            {},
                        ),
                        dict,
                    )
                    else {}
                ),
                "next_handoff_prompt_length": len(
                    str(
                        state.get(
                            "next_handoff_prompt",
                            "",
                        )
                        or ""
                    )
                ),
                "last_failure_snapshot": (
                    dict(
                        state.get(
                            "last_failure_snapshot",
                            {},
                        )
                    )
                    if isinstance(
                        state.get(
                            "last_failure_snapshot",
                            {},
                        ),
                        dict,
                    )
                    else {}
                ),
                "cycle": int(
                    state.get(
                        "cycle",
                        0,
                    )
                    or 0
                ),
                "max_cycles": int(
                    state.get(
                        "max_cycles",
                        3,
                    )
                    or 3
                ),
                "baseline_initialized": bool(
                    state.get(
                        "baseline_initialized",
                        False,
                    )
                ),
                "awaiting_response": bool(
                    state.get(
                        "awaiting_response",
                        False,
                    )
                ),
                "response_started": bool(
                    state.get(
                        "response_started",
                        False,
                    )
                ),
                "candidate_signature": str(
                    state.get(
                        "candidate_signature",
                        "",
                    )
                    or ""
                ),
                "candidate_age_seconds": (
                    max(
                        0.0,
                        now - float(
                            candidate_since
                        ),
                    )
                    if candidate_since is not None
                    else None
                ),
                "fallback_signature": str(
                    state.get(
                        "completion_fallback_signature",
                        "",
                    )
                    or ""
                ),
                "fallback_age_seconds": (
                    max(
                        0.0,
                        now - float(
                            fallback_since
                        ),
                    )
                    if fallback_since is not None
                    else None
                ),
                "last_assistant_count": int(
                    state.get(
                        "last_assistant_count",
                        0,
                    )
                    or 0
                ),
                "last_assistant_length": int(
                    state.get(
                        "last_assistant_length",
                        0,
                    )
                    or 0
                ),
                "last_assistant_fingerprint": str(
                    state.get(
                        "last_assistant_fingerprint",
                        "none",
                    )
                    or "none"
                ),
                "busy": bool(
                    getattr(
                        manager,
                        "busy",
                        False,
                    )
                ),
                "expected_patch_names": list(
                    getattr(
                        manager,
                        "expected_patch_names",
                        [],
                    )
                    or []
                )[:6],
                "expected_patch_count": len(
                    getattr(
                        manager,
                        "expected_patch_names",
                        [],
                    )
                    or []
                ),
                "downloaded_files": [
                    Path(
                        path
                    ).name
                    for path in (
                        getattr(
                            manager,
                            "downloaded_paths",
                            [],
                        )
                        or []
                    )
                ][:6],
                "downloaded_file_count": len(
                    getattr(
                        manager,
                        "downloaded_paths",
                        [],
                    )
                    or []
                ),
                "max_files_per_cycle": int(
                    getattr(
                        manager,
                        "MAX_FILES_PER_CYCLE",
                        6,
                    )
                ),
            }

        report[
            "auto_retry_monitor"
        ] = {
            "episode_active": bool(
                self._auto_retry_diag_active
            ),
            "diagnostic_busy": bool(
                self._auto_retry_diag_busy
            ),
            "last_capture_monotonic": float(
                self._auto_retry_diag_last_at
            ),
            "last_saved_path": str(
                self._auto_retry_diag_last_path
                or ""
            ),
        }

        report["composer_lab_history"] = self._composer_lab_history.capture(report, label)

        self.control_panel.show_diagnostics(
            json.dumps(
                report,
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
            guarded_text(self.download_folder_map_path, 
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
            if hasattr(
                self,
                "self_dev_manager",
            ):
                self.self_dev_manager.on_download_state(
                    request,
                    target_path,
                    name,
                )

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
            if hasattr(
                self,
                "self_dev_manager",
            ):
                self.self_dev_manager.on_download_state(
                    request,
                    target_path,
                    name,
                )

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

            self_dev_target = None

            if hasattr(
                self,
                "self_dev_manager",
            ):
                self_dev_target = (
                    self.self_dev_manager.claim_download(
                        request,
                        suggested,
                    )
                )

            if self_dev_target is not None:
                target_path = Path(
                    self_dev_target
                )
                workspace = target_path.parent
                project_index = -1
                source = "selfdev"

            else:
                workspace, project_index, source = (
                    self._workspace_for_current_url()
                )

            if workspace is not None:
                if source == "selfdev":
                    target_path = Path(
                        target_path
                    )
                else:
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
                if source != "selfdev":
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
                "自己開発ステージング"
                if source == "selfdev"
                else "プロジェクト作業フォルダ"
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

    def _on_global_recovery_load_started(self):
        # Never let the 1-second recovery poll interact with a page that is
        # navigating / hydrating. The gate is reopened only after loadFinished
        # succeeds and an additional quiet period has elapsed.
        self._global_recovery_page_seen = False
        self._global_recovery_quiet_until = 0.0
        self._global_recovery_checking = False
        self._global_interrupted_since = None
        self._global_interrupted_action_sent = False

    def _on_page_loaded(self, ok: bool):
        if ok:
            self._global_recovery_page_seen = True
            self._global_recovery_quiet_until = (
                time.monotonic()
                + 8.0
            )
            self._global_interrupted_since = None
            self._global_interrupted_action_sent = False
            self._auto_retry_diag_active = False
            self._auto_retry_diag_busy = False
        else:
            self._global_recovery_page_seen = False
            self._global_recovery_quiet_until = 0.0

        self.control_panel.set_current_page_title(
            self.web_panel.web_view.title()
            or ""
        )
        self.control_panel.set_status(
            "ChatGPTを表示しました"
            if ok
            else "ページ読み込み失敗"
        )

    def _show_error(self, message: str):
        self.logger.error(message)
        QMessageBox.warning(
            self,
            "Chappy Hub",
            message,
        )

    def closeEvent(self, event: QCloseEvent):
        self.controller.stop()
        self.answer_notify_timer.stop()

        if hasattr(
            self,
            "global_recovery_timer",
        ):
            self.global_recovery_timer.stop()

        if hasattr(
            self,
            "self_dev_manager",
        ):
            self.self_dev_manager.shutdown()

        try:
            self.web_panel.shutdown()
        except Exception:
            pass

        sizes = self.splitter.sizes()
        panel_width = (
            sizes[1]
            if len(sizes) > 1
            else 420
        )

        try:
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
                "notify_answer_complete": self.control_panel.notify_answer_enabled(),
                "window_maximized": self.isMaximized(),
                "last_page_url": str(
                    self._last_page_url
                    or ""
                ),
            })
        except Exception as exc:
            self.logger.warning("Settings preserved; save failed: %s", exc)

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
