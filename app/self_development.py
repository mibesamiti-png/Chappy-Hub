# CHAPPY_HUB_TARGET: app/self_development.py
# CHAPPY_HUB_RESTART: true
# CHAPPY_SELFDEV_STOP_RACE_GUARD: delayed AutoDL callbacks and late Qt downloads become no-ops after stop
# CHAPPY_HANDOFF_NO_REWIND: persist newest known handoff per chat and prefer it over DOM history fallback
# CHAPPY_SELFDEV_LAUNCH_LOCK: prevent double launch and preview exact outgoing payload
# CHAPPY_SELFDEV_ONECLICK_LAUNCH: extract latest CHAPPY_NEXT and send it with full update/handoff template
# CHAPPY_STABLE_BASELINE_SYNC: startup 2/2 probe commits baseline before resume; continuation preflight is traceable
# CHAPPY_STARTUP_STABILITY_GATE: minimum 8s plus two identical ready DOM probes before automation resumes
# CHAPPY_DUPLICATE_DECISION_TRACE: persist exact signature-duplicate decision for diagnostics
# CHAPPY_SIGNATURE_DUPLICATE_FIX: response signature is duplicate key; startup visible answer becomes processed baseline
# CHAPPY_STARTUP_QUIET_GATE: 8s post-load quiet window; restored answer is baseline only
# CHAPPY_DUPLICATE_PATCH_GUARD: same user turn + already-applied filename is never downloaded again
# CHAPPY_NESTED_TURN_FILES_FIX: latest-turn AutoDL accepts nested virtualized wrappers within the same turn
# CHAPPY_GLOBAL_RECOVERY_OWNER: global timer owns timeout/interruption; selfdev avoids duplicate actions
# CHAPPY_LATEST_TURN_ONLY_DL: never scan/download file cards outside the latest assistant turn
# CHAPPY_PRE_SEND_READY_FIX: require editor-ready before paste, not send-enabled
# CHAPPY_CONTINUE_READY_GUARD: wait for editor and enabled send button before auto-continue
# CHAPPY_AUTO_TEMPLATE_BUNDLE: CHAPPY_NEXT + auto-update + handoff rule
# CHAPPY_FULL_LOOP: advanced self-development restored on virtualized ChatGPT DOM
from pathlib import Path
from datetime import datetime
import ast
import json
import os
import shutil
import subprocess
import sys
import time

from PySide6.QtCore import QObject, QTimer, QUrl
from app.storage.atomic import atomic_text


WATCHDOG_SOURCE = r"""from pathlib import Path
import json
import shutil
import subprocess
import sys
import time


def _write_json(path, data):
    path.write_text(
        json.dumps(
            data,
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


def main():
    if len(sys.argv) < 2:
        return

    plan_path = Path(sys.argv[1])

    try:
        plan = json.loads(
            plan_path.read_text(
                encoding="utf-8"
            )
        )
    except Exception:
        return

    python_exe = plan["python_exe"]
    main_py = plan["main_py"]
    project_root = plan["project_root"]
    marker = Path(plan["marker"])
    state_path = Path(plan["state_path"])

    # Give the previous process / WebEngine profile time to close.
    time.sleep(4.0)

    child = subprocess.Popen(
        [python_exe, main_py],
        cwd=project_root,
    )

    deadline = time.time() + 30.0

    while time.time() < deadline:
        if marker.exists():
            try:
                plan_path.unlink(
                    missing_ok=True
                )
            except Exception:
                pass
            return

        if child.poll() is not None:
            break

        time.sleep(0.5)

    # Health marker did not arrive.
    if child.poll() is None:
        try:
            child.terminate()
            child.wait(timeout=4)
        except Exception:
            try:
                child.kill()
            except Exception:
                pass

    # Roll back every modified file.
    for item in reversed(
        plan.get("items", [])
    ):
        target = Path(item["target"])
        backup = item.get("backup")

        try:
            if backup:
                backup_path = Path(backup)

                if backup_path.exists():
                    target.parent.mkdir(
                        parents=True,
                        exist_ok=True,
                    )
                    shutil.copy2(
                        backup_path,
                        target,
                    )

            elif item.get("created", False):
                target.unlink(
                    missing_ok=True
                )

        except Exception:
            pass

    # Stop the loop and report the rollback on the next launch.
    try:
        state = {}

        if state_path.exists():
            loaded = json.loads(
                state_path.read_text(
                    encoding="utf-8"
                )
            )
            if isinstance(loaded, dict):
                state = loaded

        state["active"] = False
        state["needs_continue"] = False
        state["pending_update_id"] = ""
        state["pending_marker"] = ""
        state["last_error"] = (
            "更新後の起動確認に失敗したため、"
            "自動で前の版へ戻しました"
        )

        _write_json(
            state_path,
            state,
        )

        rollback_log = (
            state_path.parent
            / "rollback_log.txt"
        )
        rollback_log.write_text(
            "Self-development health check failed. "
            "Previous files were restored.\n",
            encoding="utf-8",
        )

    except Exception:
        pass

    # Relaunch the restored version.
    subprocess.Popen(
        [python_exe, main_py],
        cwd=project_root,
    )


if __name__ == "__main__":
    main()
"""


class SelfDevelopmentManager(QObject):
    """Finite, rollback-capable Chappy Hub self-development loop."""

    MAX_FILES_PER_CYCLE = 6
    MAX_FILE_BYTES = 2 * 1024 * 1024
    STARTUP_QUIET_SECONDS = 8.0
    STARTUP_STABLE_REQUIRED = 2

    def __init__(
        self,
        main_window,
        data_dir,
        project_root,
        adapter,
        web_panel,
        control_panel,
    ):
        super().__init__(main_window)

        self.main_window = main_window
        self.data_dir = Path(data_dir)
        self.project_root = Path(project_root)
        self.adapter = adapter
        self.web_panel = web_panel
        self.control_panel = control_panel

        self.base_dir = (
            self.data_dir
            / "self_development_recovered"
        )
        self.state_path = (
            self.base_dir
            / "state.json"
        )
        self.staging_root = (
            self.base_dir
            / "staging"
        )
        self.watchdog_path = (
            self.base_dir
            / "watchdog.py"
        )

        self.base_dir.mkdir(
            parents=True,
            exist_ok=True,
        )
        self.staging_root.mkdir(
            parents=True,
            exist_ok=True,
        )

        self.state = self._load_state()

        self._syncing_ui = False
        self._inspect_busy = False
        self.busy = False

        # Startup safety gate.
        # A restored ChatGPT page can still be laying out/re-hydrating for a
        # few seconds after the window appears. During that period, old file
        # cards must not be downloaded and CHAPPY_NEXT must not be sent.
        self._startup_page_seen = False
        self._startup_quiet_until = (
            time.monotonic()
            + self.STARTUP_QUIET_SECONDS
        )
        self._startup_scan_retry_scheduled = False
        self._startup_baseline_should_be_processed = False
        self._startup_stability_check_busy = False
        self._startup_stable_signature = ""
        self._startup_stable_hits = 0
        self._startup_stable_ready = False
        self._startup_last_probe = {}

        self.link_queue = []
        self.downloaded_paths = []
        self.download_request_ids = {}
        self.download_request_meta = {}
        self.waiting_download_request = False
        self.current_expected_name = ""
        self.staging_session = None

        # Production self-development download tracking.
        # The successful step debugger uses real Windows mouse input; the
        # production loop now follows the same path.
        self.expected_patch_names = []
        self.production_download_item = {}
        self.production_hover_retries = 0
        self.production_settle_scans = 0
        self.download_retry_counts = {}
        self.pending_download_retry = False
        self.download_attempt_serial = 0
        self.waiting_download_attempt = 0

        # Step-by-step download debugger.
        self.debug_step = 0
        self.debug_target = {}
        self.debug_download_waiting = False
        self.debug_download_request_ids = {}
        self.debug_download_path = None
        self.link_scan_attempts = 0

        self.timeout_debug_step = 0
        self.timeout_debug_target = {}

        self.interrupted_debug_step = 0
        self.interrupted_debug_target = {}

        self.recovery_busy = False
        self.interrupted_seen_since = None
        self.last_auto_retry_at = 0.0
        self.last_auto_continue_at = 0.0

        self._install_ui_state()
        self._wire_ui()
        self._refresh_overview()

        self.web_panel.page_loaded.connect(
            self.page_loaded
        )

        self.timer = QTimer(self)
        # inspect_state() executes JavaScript inside QtWebEngine.
        # 1.5秒間隔は回答通知と重なるとrenderer負荷が大きいため、
        # 自己開発側は3.5秒間隔へ落とす。
        self.timer.setInterval(3500)
        self.timer.timeout.connect(
            self._tick
        )
        self.timer.start()

        pending_update_id = str(
            self.state.get(
                "pending_update_id",
                "",
            )
            or ""
        )

        if pending_update_id:
            self._set_phase(
                "再起動確認中",
                "更新後の正常起動を確認中",
            )
            self.control_panel.set_self_dev_status(
                "更新後の正常起動を確認中…"
            )
            # Surviving six seconds of the Qt event loop is the health marker.
            QTimer.singleShot(
                6000,
                self._mark_startup_healthy,
            )

        elif self.state.get(
            "active",
            False,
        ):
            self._status_running()

        else:
            last_error = str(
                self.state.get(
                    "last_error",
                    "",
                )
                or ""
            )
            self.control_panel.set_self_dev_status(
                last_error
                if last_error
                else "停止中"
            )

    # ------------------------------------------------------------------
    # State
    # ------------------------------------------------------------------
    def _default_state(self):
        return {
            "active": False,
            "cycle": 0,
            "max_cycles": 3,
            "allow_new_files": False,
            "auto_retry_timeout": False,
            "auto_continue_interrupted": False,
            "interrupted_delay_seconds": 8,
            "continue_prompt": (
                "続けてChappy Hubを改善して。"
                "1回につき改善点を1〜2個に絞って、"
                "変更したPythonファイルをダウンロード可能なファイルとして出力して。\n"
                "各ファイル先頭に "
                "# CHAPPY_HUB_TARGET: 対象パス と "
                "# CHAPPY_HUB_RESTART: true を付けて、"
                "既存機能を壊していないか確認してから出力して。"
            ),
            "chat_url": "",
            "chat_title": "",
            "baseline_initialized": False,
            "last_user_count": 0,
            "last_assistant_count": 0,
            "last_assistant_fingerprint": "none",
            "last_assistant_length": 0,
            "awaiting_response": False,
            "response_started": False,
            "response_baseline_count": 0,
            "response_baseline_fingerprint": "none",
            "candidate_signature": None,
            "candidate_since": None,
            "needs_continue": False,
            "pending_update_id": "",
            "pending_marker": "",
            "last_error": "",
            "phase": "停止中",
            "last_activity": "",
            "current_response_signature": "",
            "last_processed_response_signature": "",
            "last_duplicate_decision": {},
            "last_continue_preflight": {},
            # Compatibility/diagnostic metadata only.
            # Duplicate identity is last_processed_response_signature.
            "last_processed_user_count": 0,
            "last_processed_patch_names": [],
            "next_handoff_prompt": "",
            "last_valid_handoff_prompt": "",
            "last_valid_handoff_chat_url": "",
            "last_valid_handoff_source": "",
            "last_handoff_source": "",
            "last_cycle_files": [],
            "last_cycle_result": "",
            "last_cycle_prompt_source": "",
            "continue_prepare_attempts": 0,
            "activity_history": [],
            "last_failure_snapshot": {},
            "continue_send_retries": 0,
            "completion_fallback_since": None,
            "completion_fallback_signature": "",
        }

    def _load_state(self):
        state = self._default_state()

        try:
            if self.state_path.exists():
                loaded = json.loads(
                    self.state_path.read_text(
                        encoding="utf-8"
                    )
                )

                if isinstance(loaded, dict):
                    state.update(loaded)

        except Exception:
            pass

        def safe_int(value, default):
            try:
                return int(value)
            except (TypeError, ValueError, OverflowError):
                return default

        state["max_cycles"] = max(1, min(10, safe_int(state.get("max_cycles"), 3)))
        state["cycle"] = max(0, safe_int(state.get("cycle"), 0))

        history = state.get(
            "activity_history",
            [],
        )

        if not isinstance(
            history,
            list,
        ):
            history = []

        state[
            "activity_history"
        ] = [
            item
            for item in history
            if isinstance(
                item,
                dict,
            )
        ][-10:]

        if not isinstance(
            state.get(
                "last_failure_snapshot",
                {},
            ),
            dict,
        ):
            state[
                "last_failure_snapshot"
            ] = {}

        duplicate_decision = state.get(
            "last_duplicate_decision",
            {},
        )
        if not isinstance(
            duplicate_decision,
            dict,
        ):
            duplicate_decision = {}

        state[
            "last_duplicate_decision"
        ] = duplicate_decision

        continue_preflight = state.get(
            "last_continue_preflight",
            {},
        )
        if not isinstance(
            continue_preflight,
            dict,
        ):
            continue_preflight = {}

        state[
            "last_continue_preflight"
        ] = continue_preflight

        processed_names = state.get(
            "last_processed_patch_names",
            [],
        )
        if not isinstance(
            processed_names,
            list,
        ):
            processed_names = []

        state[
            "last_processed_patch_names"
        ] = [
            Path(
                str(
                    name
                    or ""
                )
            ).name
            for name in processed_names
            if str(
                name
                or ""
            ).lower().endswith(
                ".py"
            )
        ][-6:]

        state["last_processed_user_count"] = max(0, safe_int(state.get("last_processed_user_count"), 0))

        return state

    def _save_state(self):
        try:
            self.state_path.parent.mkdir(
                parents=True,
                exist_ok=True,
            )
            atomic_text(self.state_path, 
                json.dumps(
                    self.state,
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )

        except Exception as exc:
            self.main_window.logger.warning(
                "Could not save self-development state: %s",
                exc,
            )

    # ------------------------------------------------------------------
    # UI
    # ------------------------------------------------------------------
    def _install_ui_state(self):
        self._syncing_ui = True

        try:
            self.control_panel.set_self_dev_enabled(
                bool(
                    self.state.get(
                        "active",
                        False,
                    )
                )
            )
            self.control_panel.set_self_dev_max_cycles(
                self.state.get(
                    "max_cycles",
                    3,
                )
            )
            self.control_panel.set_self_dev_allow_new_files(
                bool(
                    self.state.get(
                        "allow_new_files",
                        False,
                    )
                )
            )
            self.control_panel.set_self_dev_continue_text(
                self.state.get(
                    "continue_prompt",
                    "",
                )
            )

            self.control_panel.set_recovery_auto_retry_timeout(
                bool(
                    self.state.get(
                        "auto_retry_timeout",
                        True,
                    )
                )
            )
            self.control_panel.set_recovery_auto_continue_interrupted(
                bool(
                    self.state.get(
                        "auto_continue_interrupted",
                        True,
                    )
                )
            )
            self.control_panel.set_recovery_interrupted_delay_seconds(
                int(
                    self.state.get(
                        "interrupted_delay_seconds",
                        8,
                    )
                    or 8
                )
            )

        finally:
            self._syncing_ui = False

    def _wire_ui(self):
        self.control_panel.self_dev_enabled_check.toggled.connect(
            self._on_enabled_changed
        )
        self.control_panel.self_dev_max_cycles_spin.valueChanged.connect(
            self._sync_config
        )
        self.control_panel.self_dev_allow_new_files_check.toggled.connect(
            self._sync_config
        )
        self.control_panel.self_dev_continue_prompt.textChanged.connect(
            self._sync_config
        )

        self.control_panel.self_dev_bind_current_btn.clicked.connect(
            self.bind_current_chat
        )

        if hasattr(
            self.control_panel,
            "self_dev_launch_btn",
        ):
            self.control_panel.self_dev_launch_btn.clicked.connect(
                self.launch_self_development
            )

        if hasattr(
            self.control_panel,
            "self_dev_debug_next_btn",
        ):
            self.control_panel.self_dev_debug_next_btn.clicked.connect(
                self.debug_next_step
            )
            self.control_panel.self_dev_debug_reset_btn.clicked.connect(
                self.debug_reset
            )

        self.control_panel.timeout_debug_next_btn.clicked.connect(
            self.timeout_debug_next_step
        )
        self.control_panel.timeout_debug_reset_btn.clicked.connect(
            self.timeout_debug_reset
        )

        self.control_panel.interrupted_debug_next_btn.clicked.connect(
            self.interrupted_debug_next_step
        )
        self.control_panel.interrupted_debug_reset_btn.clicked.connect(
            self.interrupted_debug_reset
        )

        self.control_panel.recovery_auto_retry_timeout_check.toggled.connect(
            self._sync_config
        )
        self.control_panel.recovery_auto_continue_interrupted_check.toggled.connect(
            self._sync_config
        )
        self.control_panel.recovery_interrupted_delay_spin.valueChanged.connect(
            self._sync_config
        )

        if hasattr(
            self.control_panel,
            "self_dev_history_clear_btn",
        ):
            self.control_panel.self_dev_history_clear_btn.clicked.connect(
                self._clear_activity_history
            )

    def _timestamp_text(self):
        return datetime.now().strftime(
            "%H:%M:%S"
        )

    def _append_activity_history(
        self,
        message,
        *,
        phase=None,
        kind="info",
    ):
        message = str(
            message
            or ""
        ).strip()

        if not message:
            return

        history = self.state.get(
            "activity_history",
            [],
        )

        if not isinstance(
            history,
            list,
        ):
            history = []

        entry = {
            "time": self._timestamp_text(),
            "phase": str(
                phase
                if phase is not None
                else self.state.get(
                    "phase",
                    "",
                )
                or ""
            ),
            "cycle": int(
                self.state.get(
                    "cycle",
                    0,
                )
                or 0
            ),
            "message": message,
            "kind": str(
                kind
                or "info"
            ),
        }

        if history:
            previous = history[-1]

            if (
                isinstance(
                    previous,
                    dict,
                )
                and previous.get(
                    "phase"
                ) == entry[
                    "phase"
                ]
                and previous.get(
                    "message"
                ) == entry[
                    "message"
                ]
                and previous.get(
                    "kind"
                ) == entry[
                    "kind"
                ]
            ):
                # Refresh the timestamp/cycle instead of filling the ring with
                # identical repeated transitions.
                history[-1] = entry
            else:
                history.append(
                    entry
                )
        else:
            history.append(
                entry
            )

        self.state[
            "activity_history"
        ] = history[-10:]

    def _refresh_debug_history(
        self,
    ):
        if hasattr(
            self.control_panel,
            "set_self_dev_runtime_history",
        ):
            self.control_panel.set_self_dev_runtime_history(
                self.state.get(
                    "activity_history",
                    [],
                ),
                self.state.get(
                    "last_failure_snapshot",
                    {},
                ),
            )

    def _clear_activity_history(
        self,
    ):
        self.state[
            "activity_history"
        ] = []
        self.state[
            "last_failure_snapshot"
        ] = {}
        self._save_state()
        self._refresh_debug_history()

        if (
            not self.state.get(
                "active",
                False,
            )
            and hasattr(
                self.control_panel,
                "set_self_dev_monitor_snapshot",
            )
        ):
            self.control_panel.set_self_dev_monitor_snapshot(
                {}
            )

    def _update_monitor_snapshot(
        self,
        *,
        generating=False,
        editor_ready=False,
        assistant_count=0,
        assistant_length=0,
    ):
        completion_mode = "待機"
        remaining_seconds = None
        now = time.monotonic()

        if generating:
            completion_mode = "生成中"

        elif self.state.get(
            "awaiting_response",
            False,
        ) and self.state.get(
            "response_started",
            False,
        ):
            if editor_ready:
                candidate_since = self.state.get(
                    "candidate_since"
                )

                if candidate_since is None:
                    completion_mode = "通常2秒判定の開始待ち"
                else:
                    elapsed = max(
                        0.0,
                        now - float(
                            candidate_since
                        ),
                    )
                    remaining_seconds = max(
                        0.0,
                        2.0 - elapsed,
                    )
                    completion_mode = "通常2秒判定"

            else:
                fallback_since = self.state.get(
                    "completion_fallback_since"
                )

                if fallback_since is None:
                    completion_mode = "救済8秒判定の開始待ち"
                else:
                    elapsed = max(
                        0.0,
                        now - float(
                            fallback_since
                        ),
                    )
                    remaining_seconds = max(
                        0.0,
                        8.0 - elapsed,
                    )
                    completion_mode = "救済8秒判定"

        snapshot = {
            "generating": bool(
                generating
            ),
            "editor_ready": bool(
                editor_ready
            ),
            "assistant_count": int(
                assistant_count
                or 0
            ),
            "assistant_length": int(
                assistant_length
                or 0
            ),
            "awaiting_response": bool(
                self.state.get(
                    "awaiting_response",
                    False,
                )
            ),
            "response_started": bool(
                self.state.get(
                    "response_started",
                    False,
                )
            ),
            "completion_mode": completion_mode,
            "remaining_seconds": remaining_seconds,
        }

        if hasattr(
            self.control_panel,
            "set_self_dev_monitor_snapshot",
        ):
            self.control_panel.set_self_dev_monitor_snapshot(
                snapshot
            )

    def _current_matches_target(self):
        target_url = str(
            self.state.get(
                "chat_url",
                "",
            )
            or ""
        ).strip()

        if not target_url:
            return None

        current_url = (
            self.web_panel.web_view.url().toString()
            or ""
        ).strip()

        if not current_url:
            return False

        return (
            self._normalize_url(
                current_url
            )
            == self._normalize_url(
                target_url
            )
        )

    def _refresh_overview(self):
        title = str(
            self.state.get(
                "chat_title",
                "",
            )
            or ""
        )
        url = str(
            self.state.get(
                "chat_url",
                "",
            )
            or ""
        )

        self.control_panel.set_self_dev_target(
            title,
            url,
        )

        phase = str(
            self.state.get(
                "phase",
                "",
            )
            or ""
        )

        if not phase:
            if self.state.get(
                "pending_update_id",
                "",
            ):
                phase = "再起動確認中"
            elif self.state.get(
                "active",
                False,
            ):
                phase = "待機中"
            elif self.state.get(
                "last_error",
                "",
            ):
                phase = "エラー"
            else:
                phase = "停止中"

        self.control_panel.set_self_dev_overview(
            phase,
            self.state.get(
                "cycle",
                0,
            ),
            self.state.get(
                "max_cycles",
                3,
            ),
            current_matches=self._current_matches_target(),
            last_activity=self.state.get(
                "last_activity",
                "",
            ),
            heartbeat=(
                self._timestamp_text()
                if self.state.get(
                    "active",
                    False,
                )
                else ""
            ),
        )

        self._sync_launch_button_state()
        self._refresh_debug_history()

    def _set_phase(
        self,
        phase,
        activity="",
    ):
        self.state[
            "phase"
        ] = str(
            phase
            or "停止中"
        )

        if activity:
            self.state[
                "last_activity"
            ] = (
                self._timestamp_text()
                + " "
                + str(
                    activity
                )
            )
            self._append_activity_history(
                activity,
                phase=self.state[
                    "phase"
                ],
            )

        self._save_state()
        self._refresh_overview()

    def bind_current_chat(
        self,
        _checked=False,
        *,
        reset_cycle=False,
        activity="自己開発対象を設定",
    ):
        current_url = (
            self.web_panel.web_view.url().toString()
            or ""
        ).strip()

        if (
            not current_url
            or "chatgpt.com" not in current_url
        ):
            self.control_panel.set_self_dev_status(
                "ChatGPTチャットを開いてから対象を設定してください"
            )
            self._set_phase(
                "エラー"
                if self.state.get(
                    "active",
                    False,
                )
                else "停止中",
                "対象設定に失敗",
            )
            return False

        current_title = (
            self.web_panel.web_view.title()
            or "ChatGPTチャット"
        ).strip()

        self.state[
            "chat_url"
        ] = current_url
        self.state[
            "chat_title"
        ] = current_title

        if reset_cycle:
            self.state[
                "cycle"
            ] = 0

        self.state[
            "baseline_initialized"
        ] = False
        self.state[
            "awaiting_response"
        ] = False
        self.state[
            "response_started"
        ] = False
        self.state[
            "candidate_signature"
        ] = None
        self.state[
            "candidate_since"
        ] = None

        self.state[
            "last_activity"
        ] = (
            self._timestamp_text()
            + " "
            + str(
                activity
            )
        )

        self._save_state()
        self._refresh_overview()

        self.control_panel.set_self_dev_status(
            "対象固定: "
            + current_title
        )

        return True

    def _sync_config(self, *_):
        if self._syncing_ui:
            return

        self.state[
            "max_cycles"
        ] = self.control_panel.self_dev_max_cycles()
        self.state[
            "allow_new_files"
        ] = self.control_panel.self_dev_allow_new_files()
        self.state[
            "continue_prompt"
        ] = self.control_panel.self_dev_continue_text()
        self.state[
            "auto_retry_timeout"
        ] = self.control_panel.recovery_auto_retry_timeout()
        self.state[
            "auto_continue_interrupted"
        ] = self.control_panel.recovery_auto_continue_interrupted()
        self.state[
            "interrupted_delay_seconds"
        ] = self.control_panel.recovery_interrupted_delay_seconds()

        self._save_state()
        self._refresh_overview()

    def _sync_launch_button_state(
        self,
    ):
        setter = getattr(
            self.control_panel,
            "set_self_dev_launch_enabled",
            None,
        )

        if setter is None:
            return

        active = bool(
            self.state.get(
                "active",
                False,
            )
        )

        locked = bool(
            active
            and (
                self.busy
                or self.state.get(
                    "awaiting_response",
                    False,
                )
                or self.state.get(
                    "needs_continue",
                    False,
                )
                or self.state.get(
                    "pending_update_id",
                    "",
                )
                or str(
                    self.state.get(
                        "phase",
                        "",
                    )
                    or ""
                )
                not in (
                    "停止中",
                    "完了",
                    "エラー",
                    "待機中",
                )
            )
        )

        setter(
            not locked,
            (
                "自己開発を実行中…"
                if locked
                else "▶ 自己開発を起動"
            ),
        )

    def _set_launch_preview(
        self,
        prompt,
        source,
    ):
        setter = getattr(
            self.control_panel,
            "set_self_dev_launch_preview",
            None,
        )

        if setter is None:
            return

        setter(
            str(
                prompt
                or ""
            ),
            source=str(
                source
                or ""
            ),
        )

    def launch_self_development(
        self,
        _checked=False,
    ):
        current_url = (
            self.web_panel.web_view.url().toString()
            or ""
        ).strip()

        if (
            not current_url
            or "chatgpt.com" not in current_url
        ):
            self.control_panel.set_self_dev_status(
                "自己開発を起動できません。"
                "ChatGPTチャットを開いてください"
            )
            return

        if (
            self.busy
            or self.state.get(
                "awaiting_response",
                False,
            )
        ):
            self.control_panel.set_self_dev_status(
                "現在の自己開発処理が進行中です。"
                "完了してから起動ボタンを押してください"
            )
            return

        self.control_panel.set_self_dev_launch_enabled(
            False,
            "自己開発を起動準備中…",
        )

        self._sync_config()

        # A manual launch is a fresh finite run on the currently visible chat.
        if not self.state.get(
            "active",
            False,
        ):
            self.control_panel.self_dev_enabled_check.setChecked(
                True
            )

            if not self.state.get(
                "active",
                False,
            ):
                self._sync_launch_button_state()
                return

        else:
            if not self.bind_current_chat(
                reset_cycle=True,
                activity="起動ボタンで自己開発対象を現在チャットへ設定",
            ):
                self._sync_launch_button_state()
                return

            self.state[
                "cycle"
            ] = 0
            self.state[
                "last_error"
            ] = ""

        self.state[
            "needs_continue"
        ] = False
        self.state[
            "continue_send_retries"
        ] = 0
        self.state[
            "continue_prepare_attempts"
        ] = 0

        self.control_panel.set_self_dev_status(
            "自己開発を起動中。"
            "最新CHAPPY_NEXTを確認しています…"
        )
        self._set_phase(
            "次の指示準備中",
            "起動ボタン: CHAPPY_NEXT確認開始",
        )
        self._save_state()

        self.adapter.extract_handoff_prompt(
            self._on_manual_launch_handoff_extracted
        )

    def _store_last_valid_handoff(
        self,
        prompt,
        source,
    ):
        prompt = str(
            prompt
            or ""
        ).strip()[:12000]

        if not prompt:
            return

        self.state[
            "last_valid_handoff_prompt"
        ] = prompt
        self.state[
            "last_valid_handoff_chat_url"
        ] = str(
            self.state.get(
                "chat_url",
                "",
            )
            or self.web_panel.web_view.url().toString()
            or ""
        ).strip()
        self.state[
            "last_valid_handoff_source"
        ] = str(
            source
            or "CHAPPY_NEXT"
        )

    def _saved_handoff_for_current_chat(
        self,
    ):
        prompt = str(
            self.state.get(
                "last_valid_handoff_prompt",
                "",
            )
            or ""
        ).strip()

        saved_url = str(
            self.state.get(
                "last_valid_handoff_chat_url",
                "",
            )
            or ""
        ).strip()

        current_url = str(
            self.state.get(
                "chat_url",
                "",
            )
            or self.web_panel.web_view.url().toString()
            or ""
        ).strip()

        if (
            not prompt
            or not saved_url
            or not current_url
            or self._normalize_url(
                saved_url
            )
            != self._normalize_url(
                current_url
            )
        ):
            return ""

        return prompt[:12000]

    def _on_manual_launch_handoff_extracted(
        self,
        result,
    ):
        if not self.state.get(
            "active",
            False,
        ):
            return

        extracted_prompt = ""
        source = ""
        source_offset = None

        if (
            isinstance(
                result,
                dict,
            )
            and result.get(
                "ok"
            )
            and result.get(
                "found"
            )
        ):
            extracted_prompt = str(
                result.get(
                    "prompt",
                    "",
                )
                or ""
            ).strip()[:12000]

            if extracted_prompt:
                source_offset = int(
                    result.get(
                        "source_offset",
                        0,
                    )
                    or 0
                )
                source = (
                    "CHAPPY_NEXT"
                    if source_offset <= 0
                    else f"CHAPPY_NEXT(過去{source_offset}件前)"
                )

        saved_latest = (
            self._saved_handoff_for_current_chat()
        )

        if (
            extracted_prompt
            and source_offset is not None
            and source_offset <= 0
        ):
            # A marker in the rendered latest assistant turn is authoritative.
            launch_prompt = extracted_prompt
            source = "CHAPPY_NEXT"
            self._store_last_valid_handoff(
                launch_prompt,
                source,
            )

        elif saved_latest:
            # If DOM extraction had to fall back into history, prefer the
            # newest handoff we already captured for THIS chat. This prevents
            # a manual launch from rewinding one or more development cycles.
            launch_prompt = saved_latest
            source = "保存済み最新CHAPPY_NEXT"

        elif extracted_prompt:
            # Historical DOM fallback is still allowed when no durable handoff
            # has ever been captured for this chat.
            launch_prompt = extracted_prompt
            self._store_last_valid_handoff(
                launch_prompt,
                source,
            )

        else:
            pending_handoff = str(
                self.state.get(
                    "next_handoff_prompt",
                    "",
                )
                or ""
            ).strip()

            if pending_handoff:
                launch_prompt = pending_handoff
                source = "保存済みCHAPPY_NEXT"
            else:
                launch_prompt = str(
                    self.state.get(
                        "continue_prompt",
                        "",
                    )
                    or self.control_panel.self_dev_continue_text()
                    or ""
                ).strip()
                source = "固定定型文"

        if not launch_prompt:
            self.stop(
                "自己開発の起動指示が空です",
                error=True,
            )
            return

        launch_payload = self._decorate_selfdev_continue_prompt(
            launch_prompt
        )
        self._set_launch_preview(
            launch_payload,
            source,
        )

        # _maybe_send_continue -> _send_continue_with_baseline will call
        # _decorate_selfdev_continue_prompt(), so the update contract and
        # CHAPPY_NEXT-generation rule are attached exactly once.
        self.state[
            "next_handoff_prompt"
        ] = (
            launch_prompt
            if source != "固定定型文"
            else ""
        )
        self.state[
            "last_handoff_source"
        ] = source
        self.state[
            "last_cycle_prompt_source"
        ] = source
        self.state[
            "needs_continue"
        ] = True
        self.state[
            "phase"
        ] = "次の指示準備中"
        self.state[
            "last_activity"
        ] = (
            self._timestamp_text()
            + " 起動ボタン: "
            + source
            + " + テンプレ一式を送信準備"
        )

        self._append_activity_history(
            "自己開発起動ボタン: "
            + source
            + " + テンプレ一式",
            phase="次の指示準備中",
        )

        self.control_panel.set_self_dev_status(
            "自己開発を起動します。"
            + source
            + " ＋ テンプレ一式を送信準備中…"
        )
        self._save_state()
        self._refresh_overview()

        self._maybe_send_continue()

    def _on_enabled_changed(
        self,
        enabled,
    ):
        if self._syncing_ui:
            return

        self._sync_config()

        if enabled:
            current_url = (
                self.web_panel.web_view.url().toString()
                or ""
            )

            if (
                not current_url
                or "chatgpt.com" not in current_url
            ):
                self._syncing_ui = True

                try:
                    self.control_panel.set_self_dev_enabled(
                        False
                    )
                finally:
                    self._syncing_ui = False

                self.state[
                    "active"
                ] = False
                self.state[
                    "phase"
                ] = "エラー"
                self.state[
                    "last_error"
                ] = "ChatGPTチャットが開かれていません"
                self.state[
                    "last_activity"
                ] = (
                    self._timestamp_text()
                    + " 起動失敗"
                )
                self._save_state()
                self._refresh_overview()

                self.control_panel.set_self_dev_status(
                    "ChatGPTチャットを開いてから有効にしてください"
                )
                return

            self.state.update({
                "active": True,
                "cycle": 0,
                "baseline_initialized": False,
                "awaiting_response": False,
                "response_started": False,
                "candidate_signature": None,
                "candidate_since": None,
                "needs_continue": False,
                "pending_update_id": "",
                "pending_marker": "",
                "last_error": "",
                "phase": "待機中",
                "last_cycle_files": [],
                "last_cycle_result": "",
                "last_cycle_prompt_source": "",
                "continue_prepare_attempts": 0,
                "last_failure_snapshot": {},
                "continue_send_retries": 0,
                "completion_fallback_since": None,
                "completion_fallback_signature": "",
            })

            self.busy = False
            self.link_queue = []
            self.downloaded_paths = []
            self.download_request_ids = {}
            self.waiting_download_request = False
            self.current_expected_name = ""
            self.staging_session = None
            self.expected_patch_names = []
            self.production_download_item = {}
            self.production_hover_retries = 0
            self.production_settle_scans = 0
            self.download_retry_counts = {}
            self.pending_download_retry = False
            self.download_attempt_serial = 0
            self.waiting_download_attempt = 0
            self.link_scan_attempts = 0

            if not self.bind_current_chat(
                reset_cycle=True,
                activity="自己開発モード開始・対象チャット固定",
            ):
                self.state[
                    "active"
                ] = False
                self._save_state()
                self._refresh_overview()
                return

            self.control_panel.set_self_dev_status(
                "自己開発モード稼働中。"
                "次の改善指示、または現在の回答を待っています"
            )
            self._set_phase(
                "待機中",
                "自己開発モードを開始",
            )

        else:
            self.state[
                "active"
            ] = False
            self.state[
                "needs_continue"
            ] = False
            self.state[
                "phase"
            ] = "停止中"
            self.state[
                "last_activity"
            ] = (
                self._timestamp_text()
                + " 自己開発モードを停止"
            )

            self.control_panel.set_self_dev_status(
                "停止中"
            )
            self._save_state()
            self._refresh_overview()
            self._sync_launch_button_state()

    def _status_running(self):
        if not self.state.get(
            "phase",
            "",
        ) or self.state.get(
            "phase"
        ) in (
            "停止中",
            "完了",
            "エラー",
        ):
            self.state[
                "phase"
            ] = "待機中"

        self.control_panel.set_self_dev_status(
            f"稼働中 {self.state.get('cycle', 0)}/"
            f"{self.state.get('max_cycles', 3)}"
        )
        self._save_state()
        self._refresh_overview()

    def stop(
        self,
        message,
        *,
        error=False,
    ):
        message = str(
            message
        )

        phase_before_stop = str(
            self.state.get(
                "phase",
                "",
            )
            or ""
        )

        if error:
            files = self.state.get(
                "last_cycle_files",
                [],
            )

            if not isinstance(
                files,
                list,
            ):
                files = []

            self.state[
                "last_failure_snapshot"
            ] = {
                "time": self._timestamp_text(),
                "phase": phase_before_stop,
                "cycle": int(
                    self.state.get(
                        "cycle",
                        0,
                    )
                    or 0
                ),
                "max_cycles": int(
                    self.state.get(
                        "max_cycles",
                        3,
                    )
                    or 3
                ),
                "last_activity": str(
                    self.state.get(
                        "last_activity",
                        "",
                    )
                    or ""
                ),
                "files": [
                    str(
                        name
                    )
                    for name in files
                ][-6:],
                "last_cycle_result": str(
                    self.state.get(
                        "last_cycle_result",
                        "",
                    )
                    or ""
                ),
                "prompt_source": str(
                    self.state.get(
                        "last_cycle_prompt_source",
                        "",
                    )
                    or self.state.get(
                        "last_handoff_source",
                        "",
                    )
                    or ""
                ),
                "message": message,
            }

            self._append_activity_history(
                "停止: " + message,
                phase=phase_before_stop,
                kind="error",
            )

        self.state["active"] = False
        self.state["needs_continue"] = False
        self.state["last_error"] = (
            message
            if error
            else ""
        )

        self.busy = False
        self.waiting_download_request = False
        self.link_queue = []
        self.production_download_item = {}
        self.production_hover_retries = 0
        self.production_settle_scans = 0
        self.pending_download_retry = False
        self.download_retry_counts = {}
        # Invalidate already-claimed Qt downloads too. Their finished signal
        # can arrive after Stop; on_download_state must no longer accept them.
        self.download_request_ids = {}
        self.download_request_meta = {}
        self.waiting_download_attempt = 0
        self.current_expected_name = ""
        self.expected_patch_names = []
        self._startup_scan_retry_scheduled = False

        self._syncing_ui = True

        try:
            self.control_panel.set_self_dev_enabled(
                False
            )
        finally:
            self._syncing_ui = False

        self.state[
            "phase"
        ] = (
            "エラー"
            if error
            else (
                "完了"
                if str(
                    message
                ).startswith(
                    "完了"
                )
                else "停止中"
            )
        )
        self.state[
            "last_activity"
        ] = (
            self._timestamp_text()
            + " "
            + message
        )

        self.control_panel.set_self_dev_status(
            message
        )
        self._save_state()
        self._refresh_overview()
        self._sync_launch_button_state()

    def allow_new_files(self):
        return bool(
            self.state.get(
                "allow_new_files",
                False,
            )
        )

    # ------------------------------------------------------------------
    # Step-by-step download debugger
    # ------------------------------------------------------------------
    def _debug_status(
        self,
        text,
    ):
        if hasattr(
            self.control_panel,
            "set_self_dev_debug_status",
        ):
            self.control_panel.set_self_dev_debug_status(
                text
            )

    def debug_reset(
        self,
    ):
        self.debug_step = 0
        self.debug_target = {}
        self.debug_download_waiting = False
        self.debug_download_request_ids = {}
        self.debug_download_path = None

        self._debug_status(
            "Step 0 / 待機中"
        )

    def debug_next_step(
        self,
    ):
        if self.debug_download_waiting:
            self._debug_status(
                "Step 4 / ダウンロードイベント待機中…"
            )
            return

        if self.debug_step == 0:
            self._debug_status(
                "Step 1 / .pyファイルカードを探索中…"
            )
            self._debug_find_file_card()
            return

        if self.debug_step == 1:
            self._debug_status(
                "Step 2 / 実マウスをカードへ移動 → DLボタン検出"
            )
            self._debug_hover_card_and_find_button()
            return

        if self.debug_step == 2:
            self._debug_move_to_download_button()
            return

        if self.debug_step == 3:
            self._debug_click_download_button()
            return

        if self.debug_step == 4:
            self._debug_verify_download()
            return

        self._debug_status(
            "完了済み。リセットで最初から試せます"
        )

    def _debug_find_file_card(
        self,
    ):
        js = r"""
JSON.stringify((() => {
    try {
        const oldAssistantMessages = Array.from(
            document.querySelectorAll(
                '[data-message-author-role="assistant"]'
            )
        );

        const textOf = element => String(
            element?.innerText
            || element?.textContent
            || ''
        );

        const assistantMarkers = [
            'ChatGPT の発言:',
            'ChatGPT said:',
            'Assistant:'
        ];

        const hasAssistantMarker = element => {
            const text = textOf(
                element
            );

            return assistantMarkers.some(
                marker => text.includes(
                    marker
                )
            );
        };

        const assistantMarkerCount = element => {
            const text = textOf(
                element
            );

            let count = 0;

            for (const marker of assistantMarkers) {
                let start = 0;

                while (true) {
                    const index = text.indexOf(
                        marker,
                        start
                    );

                    if (index < 0) {
                        break;
                    }

                    count++;
                    start = (
                        index
                        + marker.length
                    );
                }
            }

            return count;
        };

        // Prefer the real data attribute when ChatGPT exposes it.
        // The class fallback is retained for the current UI wrapper observed
        // in diagnostics. Critically, only ONE latest turn is selected.
        const directVirtualizedTurns = Array.from(
            document.querySelectorAll(
                '[data-virtualized-turn-content]'
            )
        ).filter(
            hasAssistantMarker
        );

        const classVirtualizedTurns = Array.from(
            document.querySelectorAll(
                '[class*="data-virtualized-turn-content"]'
            )
        ).filter(
            hasAssistantMarker
        );

        const rawTurnCandidates = (
            directVirtualizedTurns.length
                ? directVirtualizedTurns
                : classVirtualizedTurns
        );

        // If a broad wrapper contains several historical turns, prefer
        // candidates containing exactly one assistant marker.
        const singleTurnCandidates = rawTurnCandidates.filter(
            turn => (
                assistantMarkerCount(
                    turn
                ) === 1
            )
        );

        const virtualizedTurns = (
            singleTurnCandidates.length
                ? singleTurnCandidates
                : rawTurnCandidates
        );

        let assistant = null;
        let turn = null;
        let virtualizedMode = false;
        let scopeMode = 'legacy-assistant';

        if (
            virtualizedTurns.length
        ) {
            turn = virtualizedTurns[
                virtualizedTurns.length - 1
            ];
            assistant = turn;
            virtualizedMode = true;
            scopeMode = (
                directVirtualizedTurns.length
                    ? 'latest-data-virtualized-turn'
                    : 'latest-class-virtualized-turn'
            );
        } else if (
            oldAssistantMessages.length
        ) {
            assistant = oldAssistantMessages[
                oldAssistantMessages.length - 1
            ];

            turn = assistant.closest(
                '[data-testid^="conversation-turn"],'
                + '[data-testid*="conversation-turn"],'
                + 'article'
            );

            if (!turn) {
                turn = assistant;
            }
        }

        if (!assistant || !turn) {
            return {
                ok: false,
                error: 'assistant回答が見つかりません'
            };
        }

        const isInsideSelectedTurn = element => {
            // The selected root is already restricted to the latest assistant
            // turn. ChatGPT may nest another virtualized wrapper inside that
            // same turn around file cards / analysis UI. Treat nested wrappers
            // as part of the same turn instead of rejecting valid buttons.
            return !!(
                element
                && turn
                && turn.contains(
                    element
                )
            );
        };

        const roots = [
            turn
        ];

        // Legacy DOM fallback only. New virtualized DOM is deliberately
        // restricted to the exact latest turn and never widened to parent
        // or visible sibling turns.
        if (
            !virtualizedMode
            && assistant !== turn
        ) {
            roots.push(
                assistant
            );

            if (
                assistant.parentElement
                && assistant.parentElement !== turn
            ) {
                roots.push(
                    assistant.parentElement
                );
            }
        }

        const filenameRegex = (
            /([A-Za-z0-9_().\-\u3000-\u9fff]+\.py)\b/i
        );

        let best = null;

        for (const root of roots) {
            const elements = Array.from(
                root.querySelectorAll(
                    'a,button,div,span,[role="link"],[role="button"]'
                )
            );

            for (const element of elements) {
                if (
                    virtualizedMode
                    && !isInsideSelectedTurn(
                        element
                    )
                ) {
                    continue;
                }

                const text = String(
                    element.innerText
                    || element.textContent
                    || ''
                ).trim();

                const match = text.match(
                    filenameRegex
                );

                if (!match) {
                    continue;
                }

                const rect = element.getBoundingClientRect();

                if (
                    rect.width <= 2
                    || rect.height <= 2
                ) {
                    continue;
                }

                const score = (
                    Math.min(
                        text.length,
                        5000
                    )
                    + Math.abs(
                        rect.height - 70
                    )
                );

                if (
                    !best
                    || score < best.score
                ) {
                    best = {
                        element,
                        filename: match[1],
                        score
                    };
                }
            }
        }

        if (!best) {
            return {
                ok: false,
                error: '.pyファイルカード候補が見つかりません'
            };
        }

        let card = best.element;

        for (
            let depth = 0;
            card.parentElement
            && depth < 6;
            depth++
        ) {
            const parent = card.parentElement;

            if (
                virtualizedMode
                && (
                    parent === turn.parentElement
                    || !isInsideSelectedTurn(
                        parent
                    )
                )
            ) {
                break;
            }

            const rect = parent.getBoundingClientRect();
            const text = String(
                parent.innerText
                || parent.textContent
                || ''
            ).trim();

            if (
                rect.width >= 120
                && rect.height >= 30
                && rect.height <= 320
                && text.length <= 5000
            ) {
                card = parent;
            } else {
                break;
            }
        }

        const token = (
            'chappy-debug-card-'
            + Date.now().toString(36)
        );

        card.setAttribute(
            'data-chappy-debug-card',
            token
        );

        card.style.outline = (
            '3px solid #ff9500'
        );
        card.style.outlineOffset = (
            '2px'
        );

        const rect = card.getBoundingClientRect();

        return {
            ok: true,
            token,
            filename: best.filename,
            scope_mode: (
                scopeMode
                + '+nested-wrapper-safe'
            ),
            selected_turn_text_length: textOf(
                turn
            ).length,
            viewport_width: window.innerWidth,
            viewport_height: window.innerHeight,
            rect: {
                x: rect.x,
                y: rect.y,
                width: rect.width,
                height: rect.height
            }
        };

    } catch (error) {
        return {
            ok: false,
            error: String(error)
        };
    }
})())
"""

        self.web_panel.page().runJavaScript(
            js,
            self._on_debug_file_card,
        )

    def _on_debug_file_card(
        self,
        value,
    ):
        result = self._parse_js_dict(
            value
        )

        if not result.get(
            "ok"
        ):
            self._debug_status(
                "Step 1 失敗 / "
                + str(
                    result.get(
                        "error",
                        "不明",
                    )
                )
            )
            return

        self.debug_target = {
            "filename": str(
                result.get(
                    "filename",
                    "update.py",
                )
            ),
            "card_token": str(
                result.get(
                    "token",
                    "",
                )
            ),
            "card_rect": result.get(
                "rect",
                {},
            ),
            "viewport_width": float(
                result.get(
                    "viewport_width",
                    1,
                )
            ),
            "viewport_height": float(
                result.get(
                    "viewport_height",
                    1,
                )
            ),
        }

        self.debug_step = 1

        rect = self.debug_target[
            "card_rect"
        ]

        self._debug_status(
            "Step 1 成功 / "
            + self.debug_target[
                "filename"
            ]
            + " / card CSS=("
            + f"{rect.get('x', 0):.0f}, "
            + f"{rect.get('y', 0):.0f}, "
            + f"{rect.get('width', 0):.0f}x"
            + f"{rect.get('height', 0):.0f})"
            + " / 次へを押してください"
        )

    @staticmethod
    def _parse_js_dict(
        value,
    ):
        if isinstance(
            value,
            dict,
        ):
            return value

        if isinstance(
            value,
            str,
        ):
            try:
                parsed = json.loads(
                    value
                )

                if isinstance(
                    parsed,
                    dict,
                ):
                    return parsed
            except Exception:
                pass

        return {}

    def _debug_hover_card_and_find_button(
        self,
    ):
        rect = self.debug_target.get(
            "card_rect",
            {},
        )

        move_result = (
            self.adapter.native_move_to_css_rect(
                rect,
                self.debug_target.get(
                    "viewport_width",
                    1,
                ),
                self.debug_target.get(
                    "viewport_height",
                    1,
                ),
            )
        )

        if not move_result.get(
            "ok"
        ):
            self._debug_status(
                "Step 2 失敗 / 実マウス移動失敗: "
                + str(
                    move_result.get(
                        "error",
                        "",
                    )
                )
            )
            return

        self._debug_status(
            "Step 2 / カードへ実マウス移動済み "
            + f"screen=({move_result.get('screen_x')},"
            + f"{move_result.get('screen_y')})"
            + " / 700ms後にDLボタンを調査…"
        )

        QTimer.singleShot(
            700,
            self._debug_find_download_button,
        )

    def _debug_find_download_button(
        self,
    ):
        token = json.dumps(
            self.debug_target.get(
                "card_token",
                "",
            )
        )

        filename = json.dumps(
            self.debug_target.get(
                "filename",
                "",
            )
        )

        js = (
            "JSON.stringify((()=>{try{"
            f"const cardToken={token};"
            f"const filename={filename};"
            "const card=document.querySelector("
            "'[data-chappy-debug-card=\"'+cardToken+'\"]'"
            ");"
            "const labels=['ファイルをダウンロード','download file','download'];"
            "const roots=[];"
            "if(card){roots.push(card);"
            "if(card.parentElement)roots.push(card.parentElement);"
            "if(card.parentElement&&card.parentElement.parentElement)"
            "roots.push(card.parentElement.parentElement);}"
            "roots.push(document);"
            "let found=null;"
            "for(const root of roots){"
            "const buttons=Array.from(root.querySelectorAll("
            "'button,[role=\"button\"],[aria-label]'"
            "));"
            "for(const button of buttons){"
            "const aria=String(button.getAttribute('aria-label')||'').toLowerCase();"
            "const title=String(button.getAttribute('title')||'').toLowerCase();"
            "const text=String(button.innerText||button.textContent||'').toLowerCase();"
            "const combined=aria+' '+title+' '+text;"
            "if(!(combined.includes('ファイルをダウンロード')"
            "||combined.includes('download file')"
            "||combined.trim()==='download'))continue;"
            "let node=button;let depth=0;let related=false;"
            "while(node&&depth<10){"
            "const t=String(node.innerText||node.textContent||'');"
            "if(!filename||t.includes(filename)){related=true;break;}"
            "node=node.parentElement;depth++;}"
            "if(related||root===card){found=button;break;}"
            "}"
            "if(found)break;"
            "}"
            "if(!found)return {ok:false,error:'ダウンロードボタン未検出'};"
            "const rect=found.getBoundingClientRect();"
            "const debugToken='chappy-debug-download-'+Date.now().toString(36);"
            "found.setAttribute('data-chappy-debug-download',debugToken);"
            "found.style.outline='3px solid #00c853';"
            "found.style.outlineOffset='2px';"
            "return {ok:true,token:debugToken,"
            "aria:found.getAttribute('aria-label')||'',"
            "viewport_width:window.innerWidth,"
            "viewport_height:window.innerHeight,"
            "rect:{x:rect.x,y:rect.y,width:rect.width,height:rect.height}};"
            "}catch(error){return {ok:false,error:String(error)};}})())"
        )

        self.web_panel.page().runJavaScript(
            js,
            self._on_debug_download_button,
        )

    def _on_debug_download_button(
        self,
        value,
    ):
        result = self._parse_js_dict(
            value
        )

        if not result.get(
            "ok"
        ):
            self._debug_status(
                "Step 2 失敗 / "
                + str(
                    result.get(
                        "error",
                        "DLボタン未検出",
                    )
                )
                + " / マウスはカード上のままです。"
            )
            return

        self.debug_target[
            "download_token"
        ] = str(
            result.get(
                "token",
                "",
            )
        )
        self.debug_target[
            "download_rect"
        ] = result.get(
            "rect",
            {},
        )
        self.debug_target[
            "viewport_width"
        ] = float(
            result.get(
                "viewport_width",
                self.debug_target.get(
                    "viewport_width",
                    1,
                ),
            )
        )
        self.debug_target[
            "viewport_height"
        ] = float(
            result.get(
                "viewport_height",
                self.debug_target.get(
                    "viewport_height",
                    1,
                ),
            )
        )

        self.debug_step = 2

        rect = self.debug_target[
            "download_rect"
        ]

        self._debug_status(
            "Step 2 成功 / "
            + str(
                result.get(
                    "aria",
                    "",
                )
            )
            + " / button CSS=("
            + f"{rect.get('x', 0):.0f}, "
            + f"{rect.get('y', 0):.0f}, "
            + f"{rect.get('width', 0):.0f}x"
            + f"{rect.get('height', 0):.0f})"
            + " / 次へで実マウスをボタンへ移動"
        )

    def _debug_move_to_download_button(
        self,
    ):
        rect = self.debug_target.get(
            "download_rect",
            {},
        )

        result = (
            self.adapter.native_move_to_css_rect(
                rect,
                self.debug_target.get(
                    "viewport_width",
                    1,
                ),
                self.debug_target.get(
                    "viewport_height",
                    1,
                ),
            )
        )

        if not result.get(
            "ok"
        ):
            self._debug_status(
                "Step 3 失敗 / "
                + str(
                    result.get(
                        "error",
                        "実マウス移動失敗",
                    )
                )
            )
            return

        self.debug_step = 3

        self._debug_status(
            "Step 3 成功 / 実マウスをDLボタン中央へ移動 "
            + f"screen=({result.get('screen_x')},"
            + f"{result.get('screen_y')})"
            + " / 次へで実クリック"
        )

    def _debug_click_download_button(
        self,
    ):
        # Re-find the button after the user's cursor moved back to the
        # debug button. We use the stored DOM token first.
        token = json.dumps(
            self.debug_target.get(
                "download_token",
                "",
            )
        )

        js = (
            "JSON.stringify((()=>{try{"
            f"const token={token};"
            "const button=document.querySelector("
            "'[data-chappy-debug-download=\"'+token+'\"]'"
            ");"
            "if(!button)return {ok:false,error:'保存したDLボタンがDOMから消えました'};"
            "const rect=button.getBoundingClientRect();"
            "return {ok:true,viewport_width:window.innerWidth,"
            "viewport_height:window.innerHeight,"
            "rect:{x:rect.x,y:rect.y,width:rect.width,height:rect.height}};"
            "}catch(error){return {ok:false,error:String(error)};}})())"
        )

        self.web_panel.page().runJavaScript(
            js,
            self._on_debug_click_geometry,
        )

    def _on_debug_click_geometry(
        self,
        value,
    ):
        result = self._parse_js_dict(
            value
        )

        if not result.get(
            "ok"
        ):
            self._debug_status(
                "Step 4 失敗 / "
                + str(
                    result.get(
                        "error",
                        "",
                    )
                )
                + " / リセットして再試行してください"
            )
            return

        self.debug_target[
            "download_rect"
        ] = result.get(
            "rect",
            self.debug_target.get(
                "download_rect",
                {},
            ),
        )
        self.debug_target[
            "viewport_width"
        ] = float(
            result.get(
                "viewport_width",
                1,
            )
        )
        self.debug_target[
            "viewport_height"
        ] = float(
            result.get(
                "viewport_height",
                1,
            )
        )

        self.debug_download_waiting = True

        click_result = (
            self.adapter.native_click_css_rect(
                self.debug_target[
                    "download_rect"
                ],
                self.debug_target[
                    "viewport_width"
                ],
                self.debug_target[
                    "viewport_height"
                ],
            )
        )

        if not click_result.get(
            "ok"
        ):
            self.debug_download_waiting = False

            self._debug_status(
                "Step 4 失敗 / Windows実クリック失敗: "
                + str(
                    click_result.get(
                        "error",
                        "",
                    )
                )
            )
            return

        self._debug_status(
            "Step 4 / 実クリック済み "
            + f"screen=({click_result.get('screen_x')},"
            + f"{click_result.get('screen_y')})"
            + " / Qt downloadRequested待機中…"
        )

        QTimer.singleShot(
            10000,
            self._debug_download_timeout,
        )

    def _debug_download_timeout(
        self,
    ):
        if self.debug_download_waiting:
            self.debug_download_waiting = False

            self._debug_status(
                "Step 4 失敗 / 10秒以内にQt downloadRequestedが来ませんでした"
            )

    def _debug_claim_download(
        self,
        request,
        suggested_name,
    ):
        if not self.debug_download_waiting:
            return None

        debug_dir = (
            self.base_dir
            / "debug_downloads"
        )
        debug_dir.mkdir(
            parents=True,
            exist_ok=True,
        )

        name = Path(
            suggested_name
            or self.debug_target.get(
                "filename",
                "debug_download.py",
            )
            or "debug_download.py"
        ).name

        if not name.lower().endswith(
            ".py"
        ):
            expected = Path(
                self.debug_target.get(
                    "filename",
                    "debug_download.py",
                )
            ).name

            if expected.lower().endswith(
                ".py"
            ):
                name = expected

        target = (
            debug_dir
            / name
        )

        if target.exists():
            stem = target.stem
            suffix = target.suffix

            for number in range(
                2,
                1000,
            ):
                candidate = (
                    debug_dir
                    / f"{stem}_{number}{suffix}"
                )

                if not candidate.exists():
                    target = candidate
                    break

        self.debug_download_request_ids[
            id(
                request
            )
        ] = target
        self.debug_download_path = target

        self._debug_status(
            "Step 4 成功 / Qt downloadRequested受信 / 保存待ち: "
            + target.name
        )

        return target

    def _debug_on_download_state(
        self,
        request,
        target_path,
        state_name,
    ):
        request_id = id(
            request
        )

        if (
            request_id
            not in self.debug_download_request_ids
        ):
            return False

        lowered = str(
            state_name
            or ""
        ).lower()

        if "completed" in lowered:
            self.debug_download_request_ids.pop(
                request_id,
                None,
            )
            self.debug_download_waiting = False
            self.debug_download_path = Path(
                target_path
            )
            self.debug_step = 4

            self._debug_status(
                "Step 4 成功 / ダウンロード完了: "
                + Path(
                    target_path
                ).name
                + " / 次へでファイル確認"
            )
            return True

        if (
            "cancel" in lowered
            or "interrupt" in lowered
        ):
            self.debug_download_request_ids.pop(
                request_id,
                None,
            )
            self.debug_download_waiting = False

            self._debug_status(
                "Step 4 失敗 / ダウンロード中断: "
                + Path(
                    target_path
                ).name
            )
            return True

        return True

    def _debug_verify_download(
        self,
    ):
        path = self.debug_download_path

        if (
            path is None
            or not Path(
                path
            ).exists()
        ):
            self._debug_status(
                "Step 5 失敗 / 保存ファイルが見つかりません"
            )
            return

        path = Path(
            path
        )
        size = path.stat().st_size

        self.debug_step = 5

        self._debug_status(
            "Step 5 PASS / "
            + path.name
            + f" / {size} bytes / "
            + str(
                path.parent
            )
            + " / ※適用はしていません"
        )

    # ------------------------------------------------------------------
    # Recovery debug center
    # ------------------------------------------------------------------
    def timeout_debug_reset(self):
        self.timeout_debug_step = 0
        self.timeout_debug_target = {}

        self.control_panel.set_timeout_debug_status(
            "Step 0 / 待機中"
        )

    def timeout_debug_next_step(self):
        if self.timeout_debug_step == 0:
            self.control_panel.set_timeout_debug_status(
                "Step 1 / タイムアウト表示と再試行ボタンを検出中…"
            )

            self.adapter.inspect_recovery_debug(
                self._on_timeout_debug_detect
            )
            return

        if self.timeout_debug_step == 1:
            result = self.adapter.native_move_to_css_rect(
                self.timeout_debug_target.get(
                    "retry_rect",
                    {},
                ),
                self.timeout_debug_target.get(
                    "viewport_width",
                    1,
                ),
                self.timeout_debug_target.get(
                    "viewport_height",
                    1,
                ),
            )

            if result.get("ok"):
                self.timeout_debug_step = 2

                self.control_panel.set_timeout_debug_status(
                    "Step 2 成功 / 実マウスを再試行へ移動 "
                    + f"screen=({result.get('screen_x')},"
                    + f"{result.get('screen_y')})"
                    + " / 次へで実クリック"
                )
            else:
                self.control_panel.set_timeout_debug_status(
                    "Step 2 失敗 / "
                    + str(
                        result.get(
                            "error",
                            "",
                        )
                    )
                )
            return

        if self.timeout_debug_step == 2:
            result = self.adapter.native_click_css_rect(
                self.timeout_debug_target.get(
                    "retry_rect",
                    {},
                ),
                self.timeout_debug_target.get(
                    "viewport_width",
                    1,
                ),
                self.timeout_debug_target.get(
                    "viewport_height",
                    1,
                ),
            )

            if result.get("ok"):
                self.timeout_debug_step = 3

                self.control_panel.set_timeout_debug_status(
                    "Step 3 成功 / 再試行を実クリック済み / "
                    "次へで再生成開始を確認"
                )
            else:
                self.control_panel.set_timeout_debug_status(
                    "Step 3 失敗 / "
                    + str(
                        result.get(
                            "error",
                            "",
                        )
                    )
                )
            return

        if self.timeout_debug_step == 3:
            self.adapter.inspect_recovery_debug(
                self._on_timeout_debug_verify
            )
            return

        self.control_panel.set_timeout_debug_status(
            "完了済み / リセットで最初から"
        )

    def _on_timeout_debug_detect(self, info):
        if not info.get("ok"):
            self.control_panel.set_timeout_debug_status(
                "Step 1 失敗 / "
                + str(
                    info.get(
                        "error",
                        "",
                    )
                )
            )
            return

        if not info.get(
            "delivery_timeout",
            False,
        ):
            self.control_panel.set_timeout_debug_status(
                "Step 1 失敗 / 配信タイムアウト表示を検出できません"
            )
            return

        if not info.get(
            "retry_found",
            False,
        ):
            self.control_panel.set_timeout_debug_status(
                "Step 1 半成功 / タイムアウト表示は検出したが、"
                "再試行ボタンが見つかりません"
            )
            return

        self.timeout_debug_target = {
            "retry_rect": info.get(
                "retry_rect",
                {},
            ),
            "viewport_width": float(
                info.get(
                    "viewport_width",
                    1,
                )
            ),
            "viewport_height": float(
                info.get(
                    "viewport_height",
                    1,
                )
            ),
            "before_assistant_count": int(
                info.get(
                    "assistant_message_count",
                    0,
                )
                or 0
            ),
        }

        self.timeout_debug_step = 1

        rect = self.timeout_debug_target[
            "retry_rect"
        ]

        self.control_panel.set_timeout_debug_status(
            "Step 1 成功 / "
            + str(
                info.get(
                    "retry_text",
                    "再試行",
                )
            )
            + " / CSS=("
            + f"{rect.get('x', 0):.0f}, "
            + f"{rect.get('y', 0):.0f}, "
            + f"{rect.get('width', 0):.0f}x"
            + f"{rect.get('height', 0):.0f})"
            + " / 次へで実マウス移動"
        )

    def _on_timeout_debug_verify(self, info):
        if not info.get("ok"):
            self.control_panel.set_timeout_debug_status(
                "Step 4 失敗 / 状態を確認できません"
            )
            return

        cleared = not bool(
            info.get(
                "delivery_timeout",
                False,
            )
        )
        generating = bool(
            info.get(
                "generating",
                False,
            )
        )

        assistant_changed = (
            int(
                info.get(
                    "assistant_message_count",
                    0,
                )
                or 0
            )
            > int(
                self.timeout_debug_target.get(
                    "before_assistant_count",
                    0,
                )
            )
        )

        if (
            cleared
            or generating
            or assistant_changed
        ):
            self.timeout_debug_step = 4

            self.control_panel.set_timeout_debug_status(
                "Step 4 PASS / タイムアウト表示が消えた、"
                "または回答生成の再開を確認"
            )
        else:
            self.control_panel.set_timeout_debug_status(
                "Step 4 未確認 / 再試行後もタイムアウト表示が残っています"
            )

    def interrupted_debug_reset(self):
        self.interrupted_debug_step = 0
        self.interrupted_debug_target = {}

        self.control_panel.set_interrupted_debug_status(
            "Step 0 / 待機中"
        )

    def interrupted_debug_next_step(self):
        if self.interrupted_debug_step == 0:
            self.control_panel.set_interrupted_debug_status(
                "Step 1 / 接続中断表示と入力欄を検出中…"
            )

            self.adapter.inspect_recovery_debug(
                self._on_interrupted_debug_detect
            )
            return

        if self.interrupted_debug_step == 1:
            result = self.adapter.native_move_to_css_rect(
                self.interrupted_debug_target.get(
                    "editor_rect",
                    {},
                ),
                self.interrupted_debug_target.get(
                    "viewport_width",
                    1,
                ),
                self.interrupted_debug_target.get(
                    "viewport_height",
                    1,
                ),
            )

            if result.get("ok"):
                self.interrupted_debug_step = 2

                self.control_panel.set_interrupted_debug_status(
                    "Step 2 成功 / 実マウスを入力欄へ移動 "
                    + f"screen=({result.get('screen_x')},"
                    + f"{result.get('screen_y')})"
                    + " / 次へで「続けて」を実送信"
                )
            else:
                self.control_panel.set_interrupted_debug_status(
                    "Step 2 失敗 / "
                    + str(
                        result.get(
                            "error",
                            "",
                        )
                    )
                )
            return

        if self.interrupted_debug_step == 2:
            self.control_panel.set_interrupted_debug_status(
                "Step 3 / Windows入力で「続けて」を送信中…"
            )

            self.adapter.send_recovery_prompt(
                "続けて",
                self._on_interrupted_debug_sent,
            )
            return

        if self.interrupted_debug_step == 3:
            self.adapter.inspect_recovery_debug(
                self._on_interrupted_debug_verify
            )
            return

        self.control_panel.set_interrupted_debug_status(
            "完了済み / リセットで最初から"
        )

    def _on_interrupted_debug_detect(self, info):
        if not info.get("ok"):
            self.control_panel.set_interrupted_debug_status(
                "Step 1 失敗 / "
                + str(
                    info.get(
                        "error",
                        "",
                    )
                )
            )
            return

        if not info.get(
            "connection_interrupted",
            False,
        ):
            self.control_panel.set_interrupted_debug_status(
                "Step 1 失敗 / 接続中断表示を検出できません"
            )
            return

        if not info.get(
            "editor_found",
            False,
        ):
            self.control_panel.set_interrupted_debug_status(
                "Step 1 半成功 / 接続中断は検出したが入力欄が見つかりません"
            )
            return

        self.interrupted_debug_target = {
            "editor_rect": info.get(
                "editor_rect",
                {},
            ),
            "viewport_width": float(
                info.get(
                    "viewport_width",
                    1,
                )
            ),
            "viewport_height": float(
                info.get(
                    "viewport_height",
                    1,
                )
            ),
            "before_user_count": int(
                info.get(
                    "user_message_count",
                    0,
                )
                or 0
            ),
        }

        self.interrupted_debug_step = 1

        rect = self.interrupted_debug_target[
            "editor_rect"
        ]

        self.control_panel.set_interrupted_debug_status(
            "Step 1 成功 / 接続中断＋入力欄検出 / CSS=("
            + f"{rect.get('x', 0):.0f}, "
            + f"{rect.get('y', 0):.0f}, "
            + f"{rect.get('width', 0):.0f}x"
            + f"{rect.get('height', 0):.0f})"
            + " / 次へで実マウス移動"
        )

    def _on_interrupted_debug_sent(self, result):
        if result.get("ok"):
            self.interrupted_debug_step = 3

            self.control_panel.set_interrupted_debug_status(
                "Step 3 成功 / 「続けて」を送信確認 / "
                "次へで接続中断表示・生成状態を確認"
            )
        else:
            self.control_panel.set_interrupted_debug_status(
                "Step 3 失敗 / "
                + str(
                    result.get(
                        "error",
                        "送信失敗",
                    )
                )
            )

    def _on_interrupted_debug_verify(self, info):
        if not info.get("ok"):
            self.control_panel.set_interrupted_debug_status(
                "Step 4 失敗 / 状態を確認できません"
            )
            return

        current_user_count = int(
            info.get(
                "user_message_count",
                0,
            )
            or 0
        )
        before_user_count = int(
            self.interrupted_debug_target.get(
                "before_user_count",
                0,
            )
        )

        message_added = (
            current_user_count
            > before_user_count
        )
        interrupted_gone = not bool(
            info.get(
                "connection_interrupted",
                False,
            )
        )
        generating = bool(
            info.get(
                "generating",
                False,
            )
        )

        if (
            message_added
            or interrupted_gone
            or generating
        ):
            self.interrupted_debug_step = 4

            self.control_panel.set_interrupted_debug_status(
                "Step 4 PASS / 「続けて」送信または回答再開を確認"
            )
        else:
            self.control_panel.set_interrupted_debug_status(
                "Step 4 未確認 / まだ復旧を確認できません"
            )

    # ------------------------------------------------------------------
    # Automatic recovery while self-development is active
    # ------------------------------------------------------------------
    def _auto_retry_timeout(self):
        if self.recovery_busy:
            return

        now = time.monotonic()

        if (
            now
            - self.last_auto_retry_at
            < 12.0
        ):
            return

        self.recovery_busy = True

        self.control_panel.set_self_dev_status(
            "配信タイムアウトを検出。再試行ボタンを確認中…"
        )

        self.adapter.inspect_recovery_debug(
            self._on_auto_retry_timeout_geometry
        )

    def _on_auto_retry_timeout_geometry(self, info):
        if (
            not info.get("ok")
            or not info.get(
                "delivery_timeout",
                False,
            )
            or not info.get(
                "retry_found",
                False,
            )
        ):
            self.recovery_busy = False
            return

        result = self.adapter.native_click_css_rect(
            info.get(
                "retry_rect",
                {},
            ),
            float(
                info.get(
                    "viewport_width",
                    1,
                )
            ),
            float(
                info.get(
                    "viewport_height",
                    1,
                )
            ),
        )

        self.recovery_busy = False

        if result.get("ok"):
            self.last_auto_retry_at = time.monotonic()

            self.control_panel.set_self_dev_status(
                "配信タイムアウト → 「再試行」を自動クリックしました"
            )

            self.state["baseline_initialized"] = False
            self.state["awaiting_response"] = False
            self.state["response_started"] = False
            self._save_state()

    def _auto_continue_after_interruption(self):
        if self.recovery_busy:
            return

        now = time.monotonic()

        if (
            now
            - self.last_auto_continue_at
            < 15.0
        ):
            return

        self.recovery_busy = True

        self.control_panel.set_self_dev_status(
            "接続中断が継続。復旧用の「続けて」を自動送信中…"
        )

        self.adapter.send_recovery_prompt(
            "続けて",
            self._on_auto_continue_sent,
        )

    def _on_auto_continue_sent(self, result):
        self.recovery_busy = False

        if result.get("ok"):
            self.last_auto_continue_at = time.monotonic()
            self.interrupted_seen_since = None

            self.state["baseline_initialized"] = False
            self.state["awaiting_response"] = False
            self.state["response_started"] = False
            self.state["candidate_signature"] = None
            self.state["candidate_since"] = None

            self.control_panel.set_self_dev_status(
                "接続中断 → 「続けて」を自動送信しました"
            )

            self._save_state()

        else:
            self.control_panel.set_self_dev_status(
                "接続中断の自動復旧送信に失敗: "
                + str(
                    result.get(
                        "error",
                        "",
                    )
                )
            )

    # ------------------------------------------------------------------
    # Answer monitoring
    # ------------------------------------------------------------------
    def _normalize_url(
        self,
        url,
    ):
        return self.main_window._normalize_chat_url(
            url
        )

    def _tick(self):
        self._refresh_overview()

        if (
            self.state.get(
                "active",
                False,
            )
            and not self._startup_actions_ready()
        ):
            remaining = (
                self._startup_quiet_remaining()
            )

            if remaining > 0.0:
                self.control_panel.set_self_dev_status(
                    "起動直後の安定待ち中… "
                    f"残り約 {max(1, int(remaining + 0.999))} 秒"
                )
            else:
                self._request_startup_stability_check()

                self.control_panel.set_self_dev_status(
                    "起動後の画面安定を確認中… "
                    f"{self._startup_stable_hits}/"
                    f"{self.STARTUP_STABLE_REQUIRED}"
                )

            return

        if (
            self.state.get(
                "active",
                False,
            )
            and not str(
                self.state.get(
                    "chat_url",
                    "",
                )
                or ""
            ).strip()
        ):
            current_url = (
                self.web_panel.web_view.url().toString()
                or ""
            )

            if "chatgpt.com" in current_url:
                self.bind_current_chat(
                    activity="未設定だった自己開発対象を自動補完",
                )
            else:
                self.control_panel.set_self_dev_status(
                    "自己開発はONですが、対象チャットの読み込みを待っています"
                )
                return

        if (
            not self.state.get(
                "active",
                False,
            )
            or self.busy
            or self._inspect_busy
            or self.state.get(
                "pending_update_id",
                "",
            )
        ):
            return

        max_cycles = int(
            self.state.get(
                "max_cycles",
                3,
            )
        )
        cycle = int(
            self.state.get(
                "cycle",
                0,
            )
        )

        if cycle >= max_cycles:
            self.stop(
                f"最大改善回数 {max_cycles} 回に到達しました"
            )
            return

        expected_url = str(
            self.state.get(
                "chat_url",
                "",
            )
            or ""
        )
        current_url = (
            self.web_panel.web_view.url().toString()
            or ""
        )

        if (
            expected_url
            and self._normalize_url(
                current_url
            )
            != self._normalize_url(
                expected_url
            )
        ):
            if self.state.get(
                "needs_continue",
                False,
            ):
                self.web_panel.web_view.load(
                    QUrl(
                        expected_url
                    )
                )
            else:
                target_title = str(
                    self.state.get(
                        "chat_title",
                        "",
                    )
                    or "自己開発対象チャット"
                )

                self.control_panel.set_self_dev_status(
                    "対象外チャットを表示中。自己開発対象: "
                    + target_title
                )
                self._refresh_overview()

            return

        if self.state.get(
            "needs_continue",
            False,
        ):
            if self.state.get(
                "phase"
            ) != "次の指示準備中":
                self._set_phase(
                    "次の指示準備中",
                    "更新成功後の次指示を準備",
                )

            self._maybe_send_continue()
            return

        self._inspect_busy = True
        self.adapter.inspect_state(
            self._on_inspect
        )

    def _on_inspect(
        self,
        info,
    ):
        self._inspect_busy = False

        if (
            not self.state.get(
                "active",
                False,
            )
            or self.busy
        ):
            return

        if not isinstance(
            info,
            dict,
        ):
            if hasattr(
                self.control_panel,
                "set_self_dev_monitor_snapshot",
            ):
                self.control_panel.set_self_dev_monitor_snapshot(
                    {
                        "completion_mode": "監視データ取得失敗",
                    }
                )
            return

        # Recovery notices can exist even when ChatGPT temporarily exposes
        # no usable composer. Detect them before requiring info["ok"].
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

        if delivery_timeout:
            # MainWindow handles this globally, even outside self-development.
            self.interrupted_seen_since = None
            self._save_state()
            return

        if connection_interrupted:
            # MainWindow sends the global recovery prompt. Do not duplicate it.
            if self.interrupted_seen_since is None:
                self.interrupted_seen_since = time.monotonic()
            self._save_state()
            return

        self.interrupted_seen_since = None

        if not info.get(
            "ok"
        ):
            observable_keys = (
                "user_message_count",
                "assistant_message_count",
                "assistant_fingerprint",
                "assistant_length",
                "generating",
            )

            if not any(
                key in info
                for key in observable_keys
            ):
                if hasattr(
                    self.control_panel,
                    "set_self_dev_monitor_snapshot",
                ):
                    self.control_panel.set_self_dev_monitor_snapshot(
                        {
                            "completion_mode": "ChatGPT状態取得待ち",
                        }
                    )
                return


        user_count = int(
            info.get(
                "user_message_count",
                0,
            )
            or 0
        )
        assistant_count = int(
            info.get(
                "assistant_message_count",
                0,
            )
            or 0
        )
        assistant_fingerprint = str(
            info.get(
                "assistant_fingerprint",
                "none",
            )
            or "none"
        )
        assistant_length = int(
            info.get(
                "assistant_length",
                0,
            )
            or 0
        )
        generating = bool(
            info.get(
                "generating",
                False,
            )
        )
        generation_error = bool(
            info.get(
                "generation_error",
                False,
            )
        )
        editor_ready = bool(
            info.get(
                "editor_ready",
                False,
            )
        )

        self._update_monitor_snapshot(
            generating=generating,
            editor_ready=editor_ready,
            assistant_count=assistant_count,
            assistant_length=assistant_length,
        )

        if not self.state.get(
            "baseline_initialized",
            False,
        ):
            self.state["baseline_initialized"] = True
            self.state["last_user_count"] = user_count
            self.state["last_assistant_count"] = assistant_count
            self.state[
                "last_assistant_fingerprint"
            ] = assistant_fingerprint
            self.state[
                "last_assistant_length"
            ] = assistant_length

            # If enabled while a reply is already generating, capture it.
            if generating:
                self._startup_baseline_should_be_processed = False
                self.state["awaiting_response"] = True
                self.state["response_started"] = True
                self.state[
                    "response_baseline_count"
                ] = max(
                    0,
                    assistant_count - 1,
                )
                self.state[
                    "response_baseline_fingerprint"
                ] = "none"
                self.state["completion_fallback_since"] = None
                self.state["completion_fallback_signature"] = ""

                self.control_panel.set_self_dev_status(
                    "現在の回答完了を待機中…"
                )
                self._set_phase(
                    "回答監視中",
                    "回答生成を検出",
                )
            else:
                if (
                    self._startup_baseline_should_be_processed
                    and assistant_count > 0
                    and assistant_fingerprint
                    and assistant_fingerprint != "none"
                ):
                    baseline_signature = (
                        f"{assistant_count}|"
                        f"{assistant_fingerprint}|"
                        f"{assistant_length}"
                    )
                    self.state[
                        "last_processed_response_signature"
                    ] = baseline_signature
                    self.state[
                        "current_response_signature"
                    ] = ""

                    self._record_duplicate_decision(
                        "startup_baseline_mark",
                        current_signature=baseline_signature,
                        processed_signature=baseline_signature,
                        detail=(
                            "起動時に既に表示されていた回答を"
                            "既処理baselineとして登録"
                        ),
                    )
                    self.state[
                        "last_processed_user_count"
                    ] = user_count

                    self._append_activity_history(
                        "起動時に既に表示されていた回答を"
                        "既処理baselineとして記録",
                        phase="待機中",
                    )

                self._startup_baseline_should_be_processed = False

                self.control_panel.set_self_dev_status(
                    "起動後の基準状態を取得しました。"
                    "次の改善指示または新しい回答を待っています"
                )
                self._set_phase(
                    "待機中",
                    "自己開発対象チャットを監視開始",
                )

            self._save_state()
            return

        last_user_count = int(
            self.state.get(
                "last_user_count",
                0,
            )
            or 0
        )
        last_assistant_count = int(
            self.state.get(
                "last_assistant_count",
                0,
            )
            or 0
        )

        if (
            user_count < last_user_count
            or assistant_count < last_assistant_count
        ):
            self.state["baseline_initialized"] = False
            self.state["awaiting_response"] = False
            self.state["response_started"] = False
            self.state["candidate_signature"] = None
            self.state["candidate_since"] = None
            self.state["completion_fallback_since"] = None
            self.state["completion_fallback_signature"] = ""

            self._save_state()
            return

        if user_count > last_user_count:
            self.state["awaiting_response"] = True
            self.state["response_started"] = False
            self.state[
                "response_baseline_count"
            ] = last_assistant_count
            self.state[
                "response_baseline_fingerprint"
            ] = self.state.get(
                "last_assistant_fingerprint",
                "none",
            )
            self.state["candidate_signature"] = None
            self.state["candidate_since"] = None
            self.state["completion_fallback_since"] = None
            self.state["completion_fallback_signature"] = ""

            self.control_panel.set_self_dev_status(
                "改善回答を待っています…"
            )
            self._set_phase(
                "回答監視中",
                "新しい改善指示を検出",
            )

        if self.state.get(
            "awaiting_response",
            False,
        ):
            assistant_changed = (
                assistant_count
                > int(
                    self.state.get(
                        "response_baseline_count",
                        0,
                    )
                    or 0
                )
                or assistant_fingerprint
                != str(
                    self.state.get(
                        "response_baseline_fingerprint",
                        "none",
                    )
                )
                or assistant_length
                > int(
                    self.state.get(
                        "last_assistant_length",
                        0,
                    )
                    or 0
                )
            )

            if (
                generating
                or assistant_changed
            ):
                self.state["response_started"] = True

            if generating:
                self.state["candidate_signature"] = None
                self.state["candidate_since"] = None
                self.state["completion_fallback_since"] = None
                self.state["completion_fallback_signature"] = ""

            elif (
                self.state.get(
                    "response_started",
                    False,
                )
                and not generation_error
            ):
                signature = (
                    f"{assistant_count}|"
                    f"{assistant_fingerprint}|"
                    f"{assistant_length}"
                )
                now = time.monotonic()

                # Normal completion path: the ChatGPT composer is ready.
                # Keep the proven 2-second stability threshold.
                if editor_ready:
                    self.state["completion_fallback_since"] = None
                    self.state["completion_fallback_signature"] = ""

                    if signature != self.state.get(
                        "candidate_signature"
                    ):
                        self.state[
                            "candidate_signature"
                        ] = signature
                        self.state[
                            "candidate_since"
                        ] = now

                    elif (
                        self.state.get(
                            "candidate_since"
                        ) is not None
                        and now
                        - float(
                            self.state.get(
                                "candidate_since"
                            )
                        )
                        >= 2.0
                    ):
                        self.state["awaiting_response"] = False
                        self.state["candidate_signature"] = None
                        self.state["candidate_since"] = None
                        self.state["completion_fallback_since"] = None
                        self.state["completion_fallback_signature"] = ""

                        completed_signature = str(
                            signature
                        )

                        # Commit the observation that produced this completion
                        # before entering the download/apply pipeline.
                        self.state["last_user_count"] = user_count
                        self.state["last_assistant_count"] = assistant_count
                        self.state[
                            "last_assistant_fingerprint"
                        ] = assistant_fingerprint
                        self.state[
                            "last_assistant_length"
                        ] = assistant_length

                        self._complete_selfdev_response(
                            completed_signature,
                            completion_mode="通常判定",
                        )
                        self._save_state()
                        return

                # Rescue path: sometimes ChatGPT has finished generating but
                # the composer stays temporarily undetectable. Do not wait
                # forever on editor_ready. Require an actually changed answer
                # and a much longer 8-second stable window.
                elif assistant_changed:
                    self.state["candidate_signature"] = None
                    self.state["candidate_since"] = None

                    fallback_signature = str(
                        self.state.get(
                            "completion_fallback_signature",
                            "",
                        )
                        or ""
                    )

                    if signature != fallback_signature:
                        self.state[
                            "completion_fallback_signature"
                        ] = signature
                        self.state[
                            "completion_fallback_since"
                        ] = now

                        self.control_panel.set_self_dev_status(
                            "回答生成は停止しています。"
                            "入力欄の復帰待ち兼・完了救済判定中…"
                        )

                    elif (
                        self.state.get(
                            "completion_fallback_since"
                        ) is not None
                        and now
                        - float(
                            self.state.get(
                                "completion_fallback_since"
                            )
                        )
                        >= 8.0
                    ):
                        self.state["awaiting_response"] = False
                        self.state["candidate_signature"] = None
                        self.state["candidate_since"] = None
                        self.state["completion_fallback_since"] = None
                        self.state["completion_fallback_signature"] = ""

                        completed_signature = str(
                            signature
                        )

                        # Same ordering as normal completion: state must
                        # describe the exact response entering AutoDL.
                        self.state["last_user_count"] = user_count
                        self.state["last_assistant_count"] = assistant_count
                        self.state[
                            "last_assistant_fingerprint"
                        ] = assistant_fingerprint
                        self.state[
                            "last_assistant_length"
                        ] = assistant_length

                        self._append_activity_history(
                            "入力欄未検出のため8秒安定判定で回答完了を救済",
                            phase="回答監視中",
                        )
                        self._complete_selfdev_response(
                            completed_signature,
                            completion_mode="救済判定",
                        )
                        self._save_state()
                        return

                    else:
                        self.control_panel.set_self_dev_status(
                            "回答生成は停止しています。"
                            "入力欄の復帰または8秒安定を待っています…"
                        )

        self._update_monitor_snapshot(
            generating=generating,
            editor_ready=editor_ready,
            assistant_count=assistant_count,
            assistant_length=assistant_length,
        )

        self.state["last_user_count"] = user_count
        self.state["last_assistant_count"] = assistant_count
        self.state[
            "last_assistant_fingerprint"
        ] = assistant_fingerprint
        self.state[
            "last_assistant_length"
        ] = assistant_length

        self._save_state()

    def _complete_selfdev_response(
        self,
        completed_signature,
        *,
        completion_mode="通常判定",
    ):
        completed_signature = str(
            completed_signature
            or ""
        )

        processed_signature = str(
            self.state.get(
                "last_processed_response_signature",
                "",
            )
            or ""
        )

        if (
            completed_signature
            and completed_signature
            == processed_signature
        ):
            self._record_duplicate_decision(
                "same_signature_skip",
                current_signature=completed_signature,
                processed_signature=processed_signature,
                detail="同じ回答signatureのため再AutoDLを抑止",
            )

            self.state[
                "current_response_signature"
            ] = ""

            self.control_panel.set_self_dev_status(
                "この回答は既に適用済みです。"
                "二重処理せず次の操作を待ちます"
            )
            self._set_phase(
                "待機中",
                "適用済み回答の再検出をスキップ",
            )
            return

        self._record_duplicate_decision(
            "new_signature_accept",
            current_signature=completed_signature,
            processed_signature=processed_signature,
            detail="新しい回答signatureとしてAutoDLを許可",
        )

        self.state[
            "current_response_signature"
        ] = completed_signature

        self.busy = True

        self.control_panel.set_self_dev_status(
            "回答完了。Python更新ファイルを検索中…"
            + (
                ""
                if completion_mode == "通常判定"
                else f" ({completion_mode})"
            )
        )
        self._set_phase(
            "回答解析中",
            "回答完了を検出・更新ファイル検索開始"
            + (
                ""
                if completion_mode == "通常判定"
                else f" / {completion_mode}"
            ),
        )

        if self.control_panel.notify_answer_enabled():
            self.main_window._play_answer_complete_sound()

        self.link_scan_attempts = 0
        self.link_queue = []
        self.downloaded_paths = []
        self.download_request_ids = {}
        self.download_request_meta = {}
        self.waiting_download_request = False
        self.current_expected_name = ""
        self.staging_session = None
        self.expected_patch_names = []
        self.production_download_item = {}
        self.production_hover_retries = 0
        self.production_settle_scans = 0
        self.download_retry_counts = {}
        self.pending_download_retry = False
        self.download_attempt_serial = 0
        self.waiting_download_attempt = 0

        self._save_state()

        self.control_panel.set_self_dev_status(
            "回答完了。次のチャッピー向け引継ぎ指示を確認中…"
        )

        self.adapter.extract_handoff_prompt(
            self._on_selfdev_handoff_extracted
        )

    # ------------------------------------------------------------------
    # Self-development handoff
    # ------------------------------------------------------------------
    def _on_selfdev_handoff_extracted(
        self,
        result,
    ):
        if (
            not self.state.get(
                "active",
                False,
            )
            or not self.busy
        ):
            return

        prompt = ""

        if (
            isinstance(
                result,
                dict,
            )
            and result.get(
                "ok"
            )
            and result.get(
                "found"
            )
        ):
            prompt = str(
                result.get(
                    "prompt",
                    "",
                )
                or ""
            ).strip()

        if prompt:
            # Keep persisted handoff bounded. The adapter already caps the
            # extraction, but the manager also applies a defensive limit.
            prompt = prompt[
                :12000
            ]

            source_offset = int(
                result.get(
                    "source_offset",
                    0,
                )
                or 0
            )
            handoff_source = (
                "CHAPPY_NEXT"
                if source_offset <= 0
                else f"CHAPPY_NEXT(過去{source_offset}件前)"
            )

            self.state[
                "next_handoff_prompt"
            ] = prompt
            self._store_last_valid_handoff(
                prompt,
                handoff_source,
            )
            self.state[
                "last_handoff_source"
            ] = handoff_source

            self.control_panel.set_self_dev_status(
                "引継ぎ指示を取得しました"
                + (
                    "。"
                    if source_offset <= 0
                    else f"（過去{source_offset}件前から復元）。"
                )
                + "Python更新ファイルを検索中…"
            )
            self.state[
                "last_activity"
            ] = (
                self._timestamp_text()
                + " CHAPPY_NEXTを取得"
            )
            self._append_activity_history(
                "CHAPPY_NEXTを取得",
                phase="回答解析中",
            )

        else:
            # No marker / extraction error is not fatal. The first manually
            # sent self-development prompt may not yet contain the handoff
            # rule. Continue with the fixed prompt as a safe fallback.
            self.state[
                "next_handoff_prompt"
            ] = ""
            self.state[
                "last_handoff_source"
            ] = "固定定型文"

            self.control_panel.set_self_dev_status(
                "引継ぎブロックなし。"
                "固定の継続文を予備として使用します。"
                "Python更新ファイルを検索中…"
            )

        self._save_state()
        self._scan_latest_patch_links()

    def _auto_update_rule_text(
        self,
    ):
        return (
            "続けてChappy Hubを改善して。"
            "1回につき改善点を1〜2個に絞って、"
            "変更したPythonファイルをダウンロード可能なファイルとして出力して。\n"
            "各ファイル先頭に "
            "# CHAPPY_HUB_TARGET: 対象パス と "
            "# CHAPPY_HUB_RESTART: true を付けて、"
            "既存機能を壊していないか確認してから出力して。"
        )

    def _handoff_rule_text(
        self,
    ):
        return (
            "この作業を終えたら、回答の最後に必ず、"
            "次にChappy Hubの改善を担当するChatGPTへ"
            "そのまま渡せる具体的な作業指示を次の形式で1つ書いてください。\n"
            "<<<CHAPPY_NEXT>>>\n"
            "次に行うべき改善内容・未完了点・注意点を具体的に書く\n"
            "<<<END_CHAPPY_NEXT>>>\n"
            "この囲みの中には次回の作業指示だけを書いてください。"
        )

    def _decorate_selfdev_continue_prompt(
        self,
        prompt,
    ):
        prompt = str(
            prompt
            or ""
        ).strip()

        if not prompt:
            return ""

        auto_update_rule = (
            self._auto_update_rule_text()
        )
        handoff_rule = (
            self._handoff_rule_text()
        )

        parts = [
            prompt,
        ]

        # CHAPPY_NEXT normally contains only the next concrete task.
        # Always attach the autonomous-update contract as well, otherwise
        # the next ChatGPT may answer with prose but no downloadable .py file.
        has_auto_update_rule = (
            "# CHAPPY_HUB_TARGET:" in prompt
            and "# CHAPPY_HUB_RESTART:" in prompt
            and "変更したPythonファイル" in prompt
        )

        if not has_auto_update_rule:
            parts.append(
                auto_update_rule
            )

        # The extracted handoff body does not include its markers, so re-add
        # the rule that tells the next ChatGPT to create another CHAPPY_NEXT.
        has_handoff_rule = (
            "<<<CHAPPY_NEXT>>>" in prompt
            and "<<<END_CHAPPY_NEXT>>>" in prompt
        )

        if not has_handoff_rule:
            parts.append(
                handoff_rule
            )

        return (
            "\n\n---\n".join(
                part
                for part in parts
                if str(
                    part
                    or ""
                ).strip()
            )
        )

    # ------------------------------------------------------------------
    # Attachment discovery / automatic downloads
    # ------------------------------------------------------------------
    def _resume_scan_after_startup_quiet(self):
        self._startup_scan_retry_scheduled = False

        if not self._startup_actions_ready():
            self._request_startup_stability_check()

        if (
            self.state.get(
                "active",
                False,
            )
            and self.busy
        ):
            self._scan_latest_patch_links()

    def _production_pipeline_active(
        self,
    ):
        return bool(
            self.state.get(
                "active",
                False,
            )
            and self.busy
        )

    def _scan_latest_patch_links(self):
        # QTimer.singleShot callbacks cannot be cancelled. A delayed scan from
        # a previous cycle must become a harmless no-op after Stop/Error.
        if not self._production_pipeline_active():
            self._startup_scan_retry_scheduled = False
            return

        if not self._startup_actions_ready():
            if not self._startup_scan_retry_scheduled:
                self._startup_scan_retry_scheduled = True

                quiet_remaining = (
                    self._startup_quiet_remaining()
                )

                delay_ms = (
                    max(
                        750,
                        int(
                            (
                                quiet_remaining
                                + 0.75
                            )
                            * 1000
                        ),
                    )
                    if quiet_remaining > 0.0
                    else 1200
                )

                QTimer.singleShot(
                    delay_ms,
                    self._resume_scan_after_startup_quiet,
                )

            self.control_panel.set_self_dev_status(
                "起動直後の安定待ち中。"
                "Python更新ファイルの検索を保留しています"
            )
            return

        self._startup_scan_retry_scheduled = False

        js = r"""
JSON.stringify((() => {
    try {
        const oldAssistantMessages = Array.from(
            document.querySelectorAll(
                '[data-message-author-role="assistant"]'
            )
        );

        const textOf = element => String(
            element?.innerText
            || element?.textContent
            || ''
        );

        const assistantMarkers = [
            'ChatGPT の発言:',
            'ChatGPT said:',
            'Assistant:'
        ];

        const hasAssistantMarker = element => {
            const text = textOf(
                element
            );

            return assistantMarkers.some(
                marker => text.includes(
                    marker
                )
            );
        };

        const assistantMarkerCount = element => {
            const text = textOf(
                element
            );

            let count = 0;

            for (const marker of assistantMarkers) {
                let start = 0;

                while (true) {
                    const index = text.indexOf(
                        marker,
                        start
                    );

                    if (index < 0) {
                        break;
                    }

                    count++;
                    start = (
                        index
                        + marker.length
                    );
                }
            }

            return count;
        };

        // Prefer the real data attribute when ChatGPT exposes it.
        // The class fallback is retained for the current UI wrapper observed
        // in diagnostics. Critically, only ONE latest turn is selected.
        const directVirtualizedTurns = Array.from(
            document.querySelectorAll(
                '[data-virtualized-turn-content]'
            )
        ).filter(
            hasAssistantMarker
        );

        const classVirtualizedTurns = Array.from(
            document.querySelectorAll(
                '[class*="data-virtualized-turn-content"]'
            )
        ).filter(
            hasAssistantMarker
        );

        const rawTurnCandidates = (
            directVirtualizedTurns.length
                ? directVirtualizedTurns
                : classVirtualizedTurns
        );

        // If a broad wrapper contains several historical turns, prefer
        // candidates containing exactly one assistant marker.
        const singleTurnCandidates = rawTurnCandidates.filter(
            turn => (
                assistantMarkerCount(
                    turn
                ) === 1
            )
        );

        const virtualizedTurns = (
            singleTurnCandidates.length
                ? singleTurnCandidates
                : rawTurnCandidates
        );

        let assistant = null;
        let turn = null;
        let virtualizedMode = false;
        let scopeMode = 'legacy-assistant';

        if (
            virtualizedTurns.length
        ) {
            turn = virtualizedTurns[
                virtualizedTurns.length - 1
            ];
            assistant = turn;
            virtualizedMode = true;
            scopeMode = (
                directVirtualizedTurns.length
                    ? 'latest-data-virtualized-turn'
                    : 'latest-class-virtualized-turn'
            );
        } else if (
            oldAssistantMessages.length
        ) {
            assistant = oldAssistantMessages[
                oldAssistantMessages.length - 1
            ];

            turn = assistant.closest(
                '[data-testid^="conversation-turn"],'
                + '[data-testid*="conversation-turn"],'
                + 'article'
            );

            if (!turn) {
                turn = assistant;
            }
        }

        if (!assistant || !turn) {
            return {
                ok: true,
                links: [],
                cards: [],
                scope_mode: 'assistant-not-found'
            };
        }

        const isInsideSelectedTurn = element => {
            // The selected root is already restricted to the latest assistant
            // turn. ChatGPT may nest another virtualized wrapper inside that
            // same turn around file cards / analysis UI. Treat nested wrappers
            // as part of the same turn instead of rejecting valid buttons.
            return !!(
                element
                && turn
                && turn.contains(
                    element
                )
            );
        };

        const roots = [
            turn
        ];

        // Legacy DOM fallback only. New virtualized DOM is deliberately
        // restricted to the exact latest turn and never widened to parent
        // or visible sibling turns.
        if (
            !virtualizedMode
            && assistant !== turn
        ) {
            roots.push(
                assistant
            );

            if (
                assistant.parentElement
                && assistant.parentElement !== turn
            ) {
                roots.push(
                    assistant.parentElement
                );
            }
        }

        const filenameRegex = (
            /([A-Za-z0-9_().\-\u3000-\u9fff]+\.py)\b/i
        );
        const filenameRegexGlobal = (
            /([A-Za-z0-9_().\-\u3000-\u9fff]+\.py)\b/gi
        );

        const elementText = element => {
            if (!element) {
                return '';
            }

            return [
                element.innerText,
                element.textContent,
                element.getAttribute
                    ? element.getAttribute('aria-label')
                    : '',
                element.getAttribute
                    ? element.getAttribute('title')
                    : '',
                element.getAttribute
                    ? element.getAttribute('download')
                    : ''
            ].filter(Boolean).join(' ').trim();
        };

        const fileNamesIn = text => {
            const names = [];
            const seen = new Set();

            for (
                const match
                of String(text || '').matchAll(
                    filenameRegexGlobal
                )
            ) {
                const name = String(
                    match[1]
                    || ''
                ).trim();

                const key = name.toLowerCase();

                if (
                    name
                    && !seen.has(key)
                ) {
                    seen.add(key);
                    names.push(name);
                }
            }

            return names;
        };

        const filenameFromElement = element => {
            let current = element;
            let depth = 0;

            while (
                current
                && depth < 9
            ) {
                if (
                    virtualizedMode
                    && !isInsideSelectedTurn(
                        current
                    )
                ) {
                    break;
                }

                const names = fileNamesIn(
                    elementText(
                        current
                    )
                );

                if (names.length === 1) {
                    return names[0];
                }

                if (names.length > 1) {
                    return '';
                }

                current = current.parentElement;
                depth++;
            }

            return '';
        };

        const isDownloadButton = element => {
            if (!element) {
                return false;
            }

            const aria = String(
                element.getAttribute('aria-label')
                || ''
            ).trim().toLowerCase();

            const title = String(
                element.getAttribute('title')
                || ''
            ).trim().toLowerCase();

            const text = String(
                element.innerText
                || element.textContent
                || ''
            ).trim().toLowerCase();

            const combined = (
                aria
                + ' '
                + title
                + ' '
                + text
            );

            return (
                combined.includes('ファイルをダウンロード')
                || combined.includes('download file')
                || combined.trim() === 'download'
            );
        };

        // --------------------------------------------------------
        // Actual download buttons.
        // --------------------------------------------------------
        const links = [];
        const seenButtons = new Set();

        for (const root of roots) {
            const buttons = root.querySelectorAll(
                'button,'
                + '[role="button"],'
                + '[aria-label],'
                + '[title]'
            );

            for (const button of buttons) {
                if (
                    virtualizedMode
                    && !isInsideSelectedTurn(
                        button
                    )
                ) {
                    continue;
                }

                if (
                    seenButtons.has(button)
                    || !isDownloadButton(button)
                ) {
                    continue;
                }

                seenButtons.add(button);

                const filename = filenameFromElement(
                    button
                );

                if (
                    !filename
                    || !filename.toLowerCase().endsWith('.py')
                ) {
                    continue;
                }

                const rect = button.getBoundingClientRect();

                if (
                    rect.width <= 1
                    || rect.height <= 1
                ) {
                    continue;
                }

                const token = (
                    'chappy-selfdev-download-'
                    + Date.now().toString(36)
                    + '-'
                    + links.length.toString(36)
                    + '-'
                    + Math.random().toString(36).slice(2, 8)
                );

                button.setAttribute(
                    'data-chappy-selfdev-download-token',
                    token
                );

                links.push({
                    token,
                    name: filename,
                    kind: 'download_button',
                    viewport_width: window.innerWidth,
                    viewport_height: window.innerHeight,
                    rect: {
                        x: rect.x,
                        y: rect.y,
                        width: rect.width,
                        height: rect.height
                    }
                });
            }
        }

        // --------------------------------------------------------
        // File-card candidates.
        // Keep the smallest/reasonable card for each .py filename.
        // This is used to REAL-hover the card when its button is hidden.
        // --------------------------------------------------------
        const bestByName = new Map();

        for (const root of roots) {
            const elements = root.querySelectorAll(
                'a,button,div,span,[role="link"],[role="button"]'
            );

            for (const element of elements) {
                if (
                    element.closest
                    && element.closest(
                        'pre,code'
                    )
                ) {
                    continue;
                }

                const ownText = elementText(
                    element
                );

                const compactText = String(
                    ownText
                    || ''
                ).replace(
                    /\s+/g,
                    ' '
                ).trim();

                // File labels/cards are compact. Long answer prose or
                // updater metadata must never become hover targets.
                if (
                    compactText.length > 220
                    || compactText.includes(
                        '# CHAPPY_HUB_TARGET'
                    )
                    || compactText.includes(
                        '# CHAPPY_HUB_RESTART'
                    )
                ) {
                    continue;
                }

                const match = compactText.match(
                    filenameRegex
                );

                if (!match) {
                    continue;
                }

                const filename = String(
                    match[1]
                    || ''
                ).trim();

                if (
                    !filename
                    || !filename.toLowerCase().endsWith('.py')
                ) {
                    continue;
                }

                const rect = element.getBoundingClientRect();

                if (
                    rect.width < 40
                    || rect.height < 18
                    || rect.height > 360
                ) {
                    continue;
                }

                const uniqueNames = fileNamesIn(
                    compactText
                );

                if (uniqueNames.length !== 1) {
                    continue;
                }

                const score = (
                    Math.min(
                        compactText.length,
                        5000
                    )
                    + Math.abs(
                        rect.height - 70
                    ) * 4
                    + Math.abs(
                        rect.width - 320
                    ) * 0.1
                );

                const key = filename.toLowerCase();
                const previous = bestByName.get(
                    key
                );

                if (
                    !previous
                    || score < previous.score
                ) {
                    bestByName.set(
                        key,
                        {
                            element,
                            filename,
                            score
                        }
                    );
                }
            }
        }

        const cards = [];

        for (const entry of bestByName.values()) {
            let card = entry.element;

            // Grow only while the parent still describes exactly ONE .py
            // file. This avoids selecting a wrapper containing every file.
            for (
                let depth = 0;
                card.parentElement
                && depth < 5;
                depth++
            ) {
                const parent = card.parentElement;

                if (
                    virtualizedMode
                    && (
                        parent === turn.parentElement
                        || !isInsideSelectedTurn(
                            parent
                        )
                    )
                ) {
                    break;
                }

                const parentText = elementText(
                    parent
                );
                const names = fileNamesIn(
                    parentText
                );
                const rect = parent.getBoundingClientRect();

                if (
                    names.length === 1
                    && names[0].toLowerCase()
                        === entry.filename.toLowerCase()
                    && rect.width >= 100
                    && rect.height >= 26
                    && rect.height <= 360
                    && parentText.length <= 5000
                ) {
                    card = parent;
                } else {
                    break;
                }
            }

            const token = (
                'chappy-selfdev-card-'
                + Date.now().toString(36)
                + '-'
                + cards.length.toString(36)
                + '-'
                + Math.random().toString(36).slice(2, 8)
            );

            card.setAttribute(
                'data-chappy-selfdev-card-token',
                token
            );

            const rect = card.getBoundingClientRect();

            cards.push({
                token,
                name: entry.filename,
                kind: 'file_card',
                viewport_width: window.innerWidth,
                viewport_height: window.innerHeight,
                rect: {
                    x: rect.x,
                    y: rect.y,
                    width: rect.width,
                    height: rect.height
                }
            });
        }

        return {
            ok: true,
            links,
            cards,
            scope_mode: scopeMode,
            selected_turn_text_length: textOf(
                turn
            ).length,
            selected_turn_assistant_markers: assistantMarkerCount(
                turn
            )
        };

    } catch (error) {
        return {
            ok: false,
            error: String(error),
            links: [],
            cards: []
        };
    }
})())
"""

        self.web_panel.page().runJavaScript(
            js,
            self._on_patch_links,
        )

    def _on_patch_links(
        self,
        value,
    ):
        result = self._parse_js_dict(
            value
        )

        if not result.get(
            "ok",
            False,
        ):
            self.stop(
                "更新ファイルの検索に失敗しました",
                error=True,
            )
            return

        links = result.get(
            "links",
            [],
        )
        cards = result.get(
            "cards",
            [],
        )

        if not isinstance(
            links,
            list,
        ):
            links = []

        if not isinstance(
            cards,
            list,
        ):
            cards = []

        detected_names = []
        raw_detected_names = []

        # Only a REAL download button proves that a .py attachment exists.
        # File-card candidates are hover helpers only. Answer prose such as
        # "app/self_development.py" must not become a phantom attachment.
        for item in links:
            if not isinstance(
                item,
                dict,
            ):
                continue

            name = Path(
                str(
                    item.get(
                        "name",
                        "",
                    )
                    or ""
                )
            ).name

            if (
                name.lower().endswith(
                    ".py"
                )
                and name.lower()
                not in {
                    existing.lower()
                    for existing in raw_detected_names
                }
            ):
                raw_detected_names.append(
                    name
                )

        # Filename reuse is valid across different assistant responses.
        # Duplicate suppression is handled by current/processed response
        # signatures before AutoDL begins. This avoids rejecting a legitimate
        # new revision that happens to use the same target filename.
        detected_names = list(
            raw_detected_names
        )

        # Actual download-button discoveries become the expected set.
        known_lower = {
            name.lower()
            for name in self.expected_patch_names
        }

        for name in detected_names:
            if name.lower() not in known_lower:
                self.expected_patch_names.append(
                    name
                )
                known_lower.add(
                    name.lower()
                )

        if (
            len(
                self.expected_patch_names
            )
            > self.MAX_FILES_PER_CYCLE
        ):
            self.stop(
                "1回の更新ファイルが6個を超えたため停止しました",
                error=True,
            )
            return

        downloaded_lower = {
            path.name.lower()
            for path in self.downloaded_paths
        }

        # If every expected file has arrived, the whole set is ready.
        if (
            self.expected_patch_names
            and all(
                name.lower()
                in downloaded_lower
                for name in self.expected_patch_names
            )
        ):
            self._finish_patch_download_cycle()
            return

        # Work on exactly one concrete missing filename per pass.
        # During a retry keep targeting current_expected_name; otherwise use
        # the first missing name from the discovered attachment order.
        preferred_name = ""

        current_expected = Path(
            self.current_expected_name
            or ""
        ).name

        if (
            current_expected.lower().endswith(
                ".py"
            )
            and current_expected.lower()
            not in downloaded_lower
        ):
            preferred_name = current_expected

        if not preferred_name:
            for expected_name in self.expected_patch_names:
                if expected_name.lower() not in downloaded_lower:
                    preferred_name = expected_name
                    break

        clean_links = []

        for item in links:
            if not isinstance(
                item,
                dict,
            ):
                continue

            token = str(
                item.get(
                    "token",
                    "",
                )
                or ""
            )
            name = Path(
                str(
                    item.get(
                        "name",
                        "",
                    )
                    or ""
                )
            ).name

            if (
                token
                and name.lower().endswith(
                    ".py"
                )
                and name.lower()
                not in downloaded_lower
                and (
                    not preferred_name
                    or name.lower()
                    == preferred_name.lower()
                )
            ):
                clean_links.append(
                    item
                )

        remaining_cards = []

        for item in cards:
            if not isinstance(
                item,
                dict,
            ):
                continue

            token = str(
                item.get(
                    "token",
                    "",
                )
                or ""
            )
            name = Path(
                str(
                    item.get(
                        "name",
                        "",
                    )
                    or ""
                )
            ).name

            if (
                token
                and name.lower().endswith(
                    ".py"
                )
                and name.lower()
                not in downloaded_lower
                and (
                    not preferred_name
                    or name.lower()
                    == preferred_name.lower()
                )
            ):
                remaining_cards.append(
                    item
                )

        if self.staging_session is None:
            session_name = (
                datetime.now().strftime(
                    "%Y%m%d-%H%M%S"
                )
                + f"-{os.getpid()}"
            )

            self.staging_session = (
                self.staging_root
                / session_name
            )

            if self.staging_session.exists():
                shutil.rmtree(
                    self.staging_session,
                    ignore_errors=True,
                )

            self.staging_session.mkdir(
                parents=True,
                exist_ok=True,
            )

        if clean_links:
            self.production_settle_scans = 0

            # One at a time. Native mouse hover/click may cause the DOM to
            # move, so re-scan after every completed download.
            self.link_queue = [
                clean_links[0]
            ]
            self.production_hover_retries = 0

            total = max(
                len(
                    self.expected_patch_names
                ),
                len(
                    self.downloaded_paths
                )
                + 1,
            )
            done = len(
                self.downloaded_paths
            )

            selected_name = Path(
                str(
                    clean_links[0].get(
                        "name",
                        "",
                    )
                    or preferred_name
                    or "update.py"
                )
            ).name

            self.control_panel.set_self_dev_status(
                f"Python更新ファイルを実マウスで取得中 "
                f"{done}/{total} / 対象: {selected_name}"
            )
            self._set_phase(
                "ダウンロード中",
                "ダウンロードボタンを検出・実マウス操作開始: "
                + selected_name,
            )

            self._click_next_patch_link()
            return

        # No download button is visible yet. Real-hover a file card exactly
        # like the step debugger that already succeeded on Windows.
        if remaining_cards:
            self.production_settle_scans = 0
            self.link_queue = []
            self.production_hover_retries += 1

            if self.production_hover_retries > 4:
                self.stop(
                    "ファイルカードを実マウスでhoverしても"
                    "ダウンロードボタンが表示されませんでした",
                    error=True,
                )
                return

            card = remaining_cards[0]

            hover_name = Path(
                str(
                    card.get(
                        "name",
                        "",
                    )
                    or preferred_name
                    or "update.py"
                )
            ).name

            self.control_panel.set_self_dev_status(
                "ファイルカードへ実マウスを移動して"
                "ダウンロードボタンを表示中… "
                + hover_name
            )
            self._set_phase(
                "ダウンロード中",
                "実マウスhoverでダウンロードボタンを表示: "
                + hover_name,
            )

            self._hover_production_file_card(
                card
            )
            return

        if self.downloaded_paths:
            missing = [
                name
                for name in self.expected_patch_names
                if name.lower()
                not in downloaded_lower
            ]

            if missing:
                self.link_scan_attempts += 1

                if self.link_scan_attempts < 4:
                    self.control_panel.set_self_dev_status(
                        "残りの実ファイルを再検索中… "
                        f"{self.link_scan_attempts}/3"
                    )
                    QTimer.singleShot(
                        900,
                        self._scan_latest_patch_links,
                    )
                    return

                self.stop(
                    "一部の実更新ファイルを取得できませんでした: "
                    + ", ".join(
                        missing
                    ),
                    error=True,
                )
                return

            # A real file was downloaded and no known real attachment remains.
            # Wait for two short DOM-settle scans in case another hover-only
            # button appears, then continue to preflight/apply.
            self.production_settle_scans += 1

            if self.production_settle_scans < 2:
                self.control_panel.set_self_dev_status(
                    "ダウンロード成功。"
                    "ほかの実ファイルがないか最終確認中…"
                )
                QTimer.singleShot(
                    650,
                    self._scan_latest_patch_links,
                )
                return

            self._finish_patch_download_cycle()
            return

        self.link_scan_attempts += 1

        if self.link_scan_attempts < 4:
            self.control_panel.set_self_dev_status(
                "Python更新ファイルの表示待ち… "
                f"{self.link_scan_attempts}/3"
            )
            QTimer.singleShot(
                1500,
                self._scan_latest_patch_links,
            )
            return

        self.busy = False

        self.control_panel.set_self_dev_status(
            "回答は完了しましたが、最新回答に .py 添付が見つかりません"
        )
        self._set_phase(
            "待機中",
            ".py添付なし。次の操作待ち",
        )

    def _hover_production_file_card(
        self,
        item,
    ):
        if not self._production_pipeline_active():
            return

        self.production_download_item = dict(
            item
        )

        token_json = json.dumps(
            str(
                item.get(
                    "token",
                    "",
                )
                or ""
            )
        )

        js = (
            "JSON.stringify((()=>{try{"
            f"const token={token_json};"
            "const card=document.querySelector("
            "'[data-chappy-selfdev-card-token=\"'+token+'\"]'"
            ");"
            "if(!card)return {ok:false,error:'ファイルカードがDOMから消えました'};"
            "try{card.scrollIntoView({block:'center',inline:'nearest'});}catch(_){}"
            "const rect=card.getBoundingClientRect();"
            "card.style.outline='3px solid #ff9500';"
            "card.style.outlineOffset='2px';"
            "return {ok:true,"
            "viewport_width:window.innerWidth,"
            "viewport_height:window.innerHeight,"
            "rect:{x:rect.x,y:rect.y,width:rect.width,height:rect.height}};"
            "}catch(error){return {ok:false,error:String(error)};}})())"
        )

        self.web_panel.page().runJavaScript(
            js,
            self._on_production_card_geometry,
        )

    def _on_production_card_geometry(
        self,
        value,
    ):
        if not self._production_pipeline_active():
            return

        result = self._parse_js_dict(
            value
        )

        if not result.get(
            "ok"
        ):
            QTimer.singleShot(
                500,
                self._scan_latest_patch_links,
            )
            return

        move_result = self.adapter.native_move_to_css_rect(
            result.get(
                "rect",
                {},
            ),
            float(
                result.get(
                    "viewport_width",
                    1,
                )
            ),
            float(
                result.get(
                    "viewport_height",
                    1,
                )
            ),
        )

        if not move_result.get(
            "ok"
        ):
            self.stop(
                "ファイルカードへの実マウス移動に失敗しました: "
                + str(
                    move_result.get(
                        "error",
                        "",
                    )
                ),
                error=True,
            )
            return

        self.state[
            "last_activity"
        ] = (
            self._timestamp_text()
            + " ファイルカードへ実マウスhover "
            + str(
                self.production_download_item.get(
                    "name",
                    "",
                )
            )
        )
        self._save_state()
        self._refresh_overview()

        # This delay is intentionally the same style as the successful
        # step-debug path: give ChatGPT time to reveal the hover-only button.
        QTimer.singleShot(
            700,
            self._scan_latest_patch_links,
        )

    def _click_next_patch_link(self):
        if not self._production_pipeline_active():
            return

        if not self.link_queue:
            downloaded_lower = {
                path.name.lower()
                for path in self.downloaded_paths
            }

            if (
                self.expected_patch_names
                and all(
                    name.lower()
                    in downloaded_lower
                    for name in self.expected_patch_names
                )
            ):
                self._finish_patch_download_cycle()
                return

            self._scan_latest_patch_links()
            return

        item = self.link_queue[0]

        token = str(
            item.get(
                "token",
                "",
            )
            or ""
        )

        name = Path(
            str(
                item.get(
                    "name",
                    "",
                )
                or "update.py"
            )
        ).name

        if not name.lower().endswith(
            ".py"
        ):
            self.stop(
                "ダウンロード対象がPythonファイルではありません",
                error=True,
            )
            return

        self.current_expected_name = name
        self.production_download_item = dict(
            item
        )
        self.waiting_download_request = False

        token_json = json.dumps(
            token
        )

        # Re-read geometry immediately before moving the REAL cursor.
        js = (
            "JSON.stringify((()=>{try{"
            f"const token={token_json};"
            "const button=document.querySelector("
            "'[data-chappy-selfdev-download-token=\"'+token+'\"]'"
            ");"
            "if(!button)return {ok:false,error:'ダウンロードボタンがDOMから消えました'};"
            "try{button.scrollIntoView({block:'center',inline:'nearest'});}catch(_){}"
            "const rect=button.getBoundingClientRect();"
            "button.style.outline='3px solid #00c853';"
            "button.style.outlineOffset='2px';"
            "return {ok:true,"
            "viewport_width:window.innerWidth,"
            "viewport_height:window.innerHeight,"
            "rect:{x:rect.x,y:rect.y,width:rect.width,height:rect.height}};"
            "}catch(error){return {ok:false,error:String(error)};}})())"
        )

        self.web_panel.page().runJavaScript(
            js,
            self._on_production_download_geometry,
        )

    def _on_production_download_geometry(
        self,
        value,
    ):
        if not self._production_pipeline_active():
            return

        result = self._parse_js_dict(
            value
        )

        if not result.get(
            "ok"
        ):
            self.link_queue = []
            QTimer.singleShot(
                500,
                self._scan_latest_patch_links,
            )
            return

        self.production_download_item[
            "viewport_width"
        ] = float(
            result.get(
                "viewport_width",
                1,
            )
        )
        self.production_download_item[
            "viewport_height"
        ] = float(
            result.get(
                "viewport_height",
                1,
            )
        )
        self.production_download_item[
            "download_rect"
        ] = result.get(
            "rect",
            {},
        )

        move_result = self.adapter.native_move_to_css_rect(
            self.production_download_item[
                "download_rect"
            ],
            self.production_download_item[
                "viewport_width"
            ],
            self.production_download_item[
                "viewport_height"
            ],
        )

        if not move_result.get(
            "ok"
        ):
            self.stop(
                "ダウンロードボタンへの実マウス移動に失敗しました: "
                + str(
                    move_result.get(
                        "error",
                        "",
                    )
                ),
                error=True,
            )
            return

        self.control_panel.set_self_dev_status(
            "実マウスをダウンロードボタンへ移動済み。"
            "クリック準備中…"
        )

        QTimer.singleShot(
            650,
            self._verify_production_target_before_click,
        )

    def _verify_production_target_before_click(
        self,
    ):
        if not self._production_pipeline_active():
            return

        token = str(
            self.production_download_item.get(
                "token",
                "",
            )
            or ""
        )
        expected = Path(
            self.current_expected_name
            or self.production_download_item.get(
                "name",
                "",
            )
            or "update.py"
        ).name

        token_json = json.dumps(
            token
        )
        expected_json = json.dumps(
            expected
        )

        js = (
            "JSON.stringify((()=>{try{"
            f"const token={token_json};"
            f"const expected={expected_json};"
            "const button=document.querySelector("
            "'[data-chappy-selfdev-download-token=\"'+token+'\"]'"
            ");"
            "if(!button)return {ok:false,error:'クリック直前にDLボタンが消えました'};"
            "const rx=/([A-Za-z0-9_().\\-\\u3000-\\u9fff]+\\.py)\\b/gi;"
            "let current=button;let depth=0;let actual='';"
            "while(current&&depth<9){"
            "const txt=[current.innerText,current.textContent,"
            "current.getAttribute?current.getAttribute('aria-label'):'',"
            "current.getAttribute?current.getAttribute('title'):'',"
            "current.getAttribute?current.getAttribute('download'):'']"
            ".filter(Boolean).join(' ');"
            "const seen=new Set();const names=[];"
            "for(const m of String(txt).matchAll(rx)){"
            "const n=String(m[1]||'').trim();const k=n.toLowerCase();"
            "if(n&&!seen.has(k)){seen.add(k);names.push(n);}"
            "}"
            "if(names.length===1){actual=names[0];break;}"
            "if(names.length>1){break;}"
            "current=current.parentElement;depth++;"
            "}"
            "if(actual&&expected&&actual.toLowerCase()!==expected.toLowerCase()){"
            "return {ok:false,identity_mismatch:true,"
            "expected:expected,actual:actual,"
            "error:'クリック直前のDL対象が期待ファイルと一致しません'};"
            "}"
            "return {ok:true,expected:expected,actual:actual};"
            "}catch(error){return {ok:false,error:String(error)};}})())"
        )

        self.web_panel.page().runJavaScript(
            js,
            self._on_production_target_verified,
        )

    def _on_production_target_verified(
        self,
        value,
    ):
        if not self._production_pipeline_active():
            return

        result = self._parse_js_dict(
            value
        )

        if not result.get(
            "ok"
        ):
            self.link_queue = []

            if result.get(
                "identity_mismatch",
                False,
            ):
                expected = str(
                    result.get(
                        "expected",
                        self.current_expected_name,
                    )
                    or self.current_expected_name
                    or ""
                )
                actual = str(
                    result.get(
                        "actual",
                        "",
                    )
                    or ""
                )

                self._append_activity_history(
                    "クリック直前のDL対象不一致 → 再検索: "
                    f"期待={expected} / 実際={actual}",
                    phase="ダウンロード中",
                )
                self.control_panel.set_self_dev_status(
                    "クリック直前に別ファイルを検出したため"
                    "クリックせず再検索します: "
                    + expected
                )
            else:
                self.control_panel.set_self_dev_status(
                    "クリック直前のDL対象確認に失敗。再検索します…"
                )

            QTimer.singleShot(
                700,
                self._scan_latest_patch_links,
            )
            return

        verified_name = str(
            result.get(
                "actual",
                "",
            )
            or result.get(
                "expected",
                "",
            )
            or self.current_expected_name
            or ""
        )

        self._append_activity_history(
            "クリック直前DL対象確認: "
            + verified_name,
            phase="ダウンロード中",
        )

        self._production_click_download_after_hover()

    def _production_click_download_after_hover(
        self,
    ):
        if not self._production_pipeline_active():
            return

        token_json = json.dumps(
            str(
                self.production_download_item.get(
                    "token",
                    "",
                )
                or ""
            )
        )

        # Re-read once more after real hover. This matters when the button
        # animates into place.
        js = (
            "JSON.stringify((()=>{try{"
            f"const token={token_json};"
            "const button=document.querySelector("
            "'[data-chappy-selfdev-download-token=\"'+token+'\"]'"
            ");"
            "if(!button)return {ok:false,error:'hover後にDLボタンが消えました'};"
            "const rect=button.getBoundingClientRect();"
            "return {ok:true,"
            "viewport_width:window.innerWidth,"
            "viewport_height:window.innerHeight,"
            "rect:{x:rect.x,y:rect.y,width:rect.width,height:rect.height}};"
            "}catch(error){return {ok:false,error:String(error)};}})())"
        )

        self.web_panel.page().runJavaScript(
            js,
            self._on_production_click_geometry,
        )

    def _on_production_click_geometry(
        self,
        value,
    ):
        if not self._production_pipeline_active():
            return

        result = self._parse_js_dict(
            value
        )

        if not result.get(
            "ok"
        ):
            self.link_queue = []
            QTimer.singleShot(
                500,
                self._scan_latest_patch_links,
            )
            return

        # Set this BEFORE the native click because Qt downloadRequested can
        # fire immediately. Each click gets its own attempt id so an old
        # 10-second timer cannot accidentally fail a newer retry.
        self.download_attempt_serial += 1
        attempt_id = self.download_attempt_serial

        self.waiting_download_attempt = attempt_id
        self.waiting_download_request = True

        click_result = self.adapter.native_click_css_rect(
            result.get(
                "rect",
                {},
            ),
            float(
                result.get(
                    "viewport_width",
                    1,
                )
            ),
            float(
                result.get(
                    "viewport_height",
                    1,
                )
            ),
        )

        if not click_result.get(
            "ok"
        ):
            self.waiting_download_request = False
            self.waiting_download_attempt = 0

            self.stop(
                "Windows実クリックでダウンロード開始に失敗しました: "
                + str(
                    click_result.get(
                        "error",
                        "",
                    )
                ),
                error=True,
            )
            return

        self.state[
            "last_activity"
        ] = (
            self._timestamp_text()
            + " DLボタンをWindows実クリック: "
            + self.current_expected_name
        )
        self._save_state()
        self._refresh_overview()

        self.control_panel.set_self_dev_status(
            "DLボタンを実クリック済み。"
            "Qt downloadRequested待機中…"
        )

        QTimer.singleShot(
            10000,
            lambda captured_attempt=attempt_id: (
                self._download_request_timeout(
                    captured_attempt
                )
            ),
        )

    def _preflight_downloaded_patches(
        self,
    ):
        """
        Run a lightweight validation pass before MainWindow performs the
        authoritative backup/apply validation.
        """
        if not self.downloaded_paths:
            return (
                False,
                "更新ファイルがありません",
            )

        declared_targets = {}

        for path in self.downloaded_paths:
            path = Path(
                path
            )

            try:
                source_text = path.read_text(
                    encoding="utf-8-sig"
                )
            except Exception as exc:
                return (
                    False,
                    f"{path.name}: UTF-8で読み込めません: {exc}",
                )

            try:
                ast.parse(
                    source_text,
                    filename=str(
                        path
                    ),
                )
            except SyntaxError as exc:
                return (
                    False,
                    f"{path.name}: Python構文エラー "
                    f"{exc.lineno}行目: {exc.msg}",
                )

            target = ""
            restart_value = None

            for line in source_text.splitlines()[:40]:
                stripped = line.strip()

                if stripped.startswith(
                    "# CHAPPY_HUB_TARGET:"
                ):
                    target = stripped.split(
                        ":",
                        1,
                    )[1].strip()

                elif stripped.startswith(
                    "# CHAPPY_HUB_RESTART:"
                ):
                    restart_value = stripped.split(
                        ":",
                        1,
                    )[1].strip().lower()

            if not target:
                return (
                    False,
                    f"{path.name}: "
                    "# CHAPPY_HUB_TARGET がありません",
                )

            normalized_target = target.replace(
                "\\",
                "/",
            ).strip()

            target_path = Path(
                normalized_target
            )

            if (
                target_path.is_absolute()
                or ".." in target_path.parts
            ):
                return (
                    False,
                    f"{path.name}: 適用先が安全な相対パスではありません: "
                    f"{target}",
                )

            if (
                target_path.suffix.lower()
                != ".py"
            ):
                return (
                    False,
                    f"{path.name}: 適用先が.pyではありません: "
                    f"{target}",
                )

            if restart_value is None:
                return (
                    False,
                    f"{path.name}: "
                    "# CHAPPY_HUB_RESTART がありません",
                )

            if restart_value not in {
                "1",
                "true",
                "yes",
                "on",
            }:
                return (
                    False,
                    f"{path.name}: 自己開発更新では "
                    "# CHAPPY_HUB_RESTART: true が必要です",
                )

            target_key = normalized_target.lower()

            if target_key in declared_targets:
                return (
                    False,
                    "同じ適用先を指す更新ファイルが複数あります: "
                    + normalized_target
                    + " / "
                    + declared_targets[
                        target_key
                    ]
                    + " / "
                    + path.name,
                )

            declared_targets[
                target_key
            ] = path.name

        return (
            True,
            ", ".join(
                declared_targets.values()
            ),
        )

    def _record_duplicate_decision(
        self,
        decision,
        *,
        current_signature="",
        processed_signature="",
        detail="",
    ):
        record = {
            "time": self._timestamp_text(),
            "decision": str(
                decision
                or ""
            ),
            "current_signature": str(
                current_signature
                or ""
            )[:180],
            "processed_signature": str(
                processed_signature
                or ""
            )[:180],
            "detail": str(
                detail
                or ""
            )[:300],
        }

        self.state[
            "last_duplicate_decision"
        ] = record

        self._append_activity_history(
            "重複判定: "
            + record["decision"]
            + (
                " / "
                + record["detail"]
                if record["detail"]
                else ""
            ),
            phase=str(
                self.state.get(
                    "phase",
                    "待機中",
                )
                or "待機中"
            ),
        )

    def _mark_current_response_processed(
        self,
    ):
        signature = str(
            self.state.get(
                "current_response_signature",
                "",
            )
            or ""
        )

        if signature:
            self.state[
                "last_processed_response_signature"
            ] = signature

        self.state[
            "last_processed_user_count"
        ] = int(
            self.state.get(
                "last_user_count",
                0,
            )
            or 0
        )

        files = self.state.get(
            "last_cycle_files",
            [],
        )
        if not isinstance(
            files,
            list,
        ):
            files = []

        self.state[
            "last_processed_patch_names"
        ] = [
            Path(
                str(
                    name
                    or ""
                )
            ).name
            for name in files
            if str(
                name
                or ""
            ).lower().endswith(
                ".py"
            )
        ][-self.MAX_FILES_PER_CYCLE:]

        self.state[
            "current_response_signature"
        ] = ""

        self._save_state()

    def _finish_patch_download_cycle(
        self,
    ):
        if not self._production_pipeline_active():
            return

        if not self.downloaded_paths:
            self.stop(
                "更新ファイルを取得できませんでした",
                error=True,
            )
            return

        downloaded_lower = {
            path.name.lower()
            for path in self.downloaded_paths
        }

        missing = [
            name
            for name in self.expected_patch_names
            if name.lower()
            not in downloaded_lower
        ]

        if missing:
            self.stop(
                "全更新ファイルが揃っていません: "
                + ", ".join(
                    missing
                ),
                error=True,
            )
            return

        self.link_queue = []
        self.waiting_download_request = False
        self.download_request_meta = {}

        preflight_ok, preflight_detail = (
            self._preflight_downloaded_patches()
        )

        if not preflight_ok:
            self.stop(
                "自己開発パッチの適用前検査に失敗しました: "
                + str(
                    preflight_detail
                ),
                error=True,
            )
            return

        self.state[
            "last_cycle_result"
        ] = (
            "プリフライトPASS: "
            + ", ".join(
                self.state.get(
                    "last_cycle_files",
                    [],
                )
            )
        )
        self._save_state()

        self.control_panel.set_self_dev_status(
            "全Python更新ファイル取得完了。"
            "自己開発プリフライトPASS → 本検査・適用中…"
        )
        self._set_phase(
            "適用中",
            f"{len(self.downloaded_paths)} ファイルの"
            "自己開発プリフライトPASS",
        )

        self.main_window._apply_python_patches(
            list(
                self.downloaded_paths
            ),
            autonomous=True,
        )

    def _is_attachment_content_url(
        self,
        url,
    ):
        value = str(
            url
            or ""
        ).lower()

        return (
            "chatgpt.com/backend-api/estuary/content" in value
            or "/backend-api/estuary/content" in value
        )

    def _retry_download_request(
        self,
        reason,
    ):
        if (
            not self.state.get(
                "active",
                False,
            )
            or not self.busy
        ):
            return

        self.waiting_download_request = False
        self.waiting_download_attempt = 0

        name = Path(
            self.current_expected_name
            or "update.py"
        ).name

        key = name.lower()

        retry_count = int(
            self.download_retry_counts.get(
                key,
                0,
            )
            or 0
        ) + 1

        self.download_retry_counts[
            key
        ] = retry_count

        if retry_count > 3:
            self.pending_download_retry = False

            self.stop(
                "更新ファイルのダウンロードを3回再試行しても"
                "開始できませんでした: "
                + name
                + " / "
                + str(
                    reason
                ),
                error=True,
            )
            return

        self.link_queue = []
        self.production_download_item = {}
        self.production_hover_retries = 0
        self.production_settle_scans = 0
        self.link_scan_attempts = 0

        self.control_panel.set_self_dev_status(
            "ダウンロード開始を確認できなかったため自動再試行します "
            f"{retry_count}/3: {name}"
        )
        self._append_activity_history(
            "DL再試行 "
            f"{retry_count}/3: {name} / "
            + str(
                reason
            ),
            phase="ダウンロード中",
        )
        self._set_phase(
            "ダウンロード中",
            f"DL再試行 {retry_count}/3: {name}",
        )

        current_url = (
            self.web_panel.web_view.url().toString()
            or ""
        )
        target_url = str(
            self.state.get(
                "chat_url",
                "",
            )
            or ""
        )

        current_matches = (
            target_url
            and self._normalize_url(
                current_url
            )
            == self._normalize_url(
                target_url
            )
        )

        if (
            target_url
            and not current_matches
        ):
            self.pending_download_retry = True

            self.control_panel.set_self_dev_status(
                "添付ファイルURLへ移動したため、"
                "自己開発対象チャットへ戻してから"
                f"DLを再試行します {retry_count}/3"
            )
            self.state[
                "last_activity"
            ] = (
                self._timestamp_text()
                + " 添付URLから対象チャットへ復帰中"
            )
            self._save_state()
            self._refresh_overview()

            self.web_panel.web_view.load(
                QUrl(
                    target_url
                )
            )
            return

        self.pending_download_retry = False

        wait_ms = (
            900
            + retry_count * 600
        )

        QTimer.singleShot(
            wait_ms,
            self._scan_latest_patch_links,
        )

    def _download_request_timeout(
        self,
        attempt_id,
    ):
        # A QTimer.singleShot cannot be cancelled easily. If retry #2 has
        # already started when retry #1's timer fires, ignore the stale timer.
        if (
            int(
                attempt_id
                or 0
            )
            != int(
                self.waiting_download_attempt
                or 0
            )
        ):
            return

        if (
            self.state.get(
                "active",
                False,
            )
            and self.busy
            and self.waiting_download_request
        ):
            self._retry_download_request(
                "10秒以内にQt downloadRequestedを確認できませんでした"
            )

    def claim_download(
        self,
        request,
        suggested_name,
    ):
        debug_target = self._debug_claim_download(
            request,
            suggested_name,
        )

        if debug_target is not None:
            return debug_target

        if (
            not self.state.get(
                "active",
                False,
            )
            or not self.busy
            or not self.waiting_download_request
            or self.staging_session is None
        ):
            return None

        expected = Path(
            self.current_expected_name
            or "update.py"
        ).name

        suggested = Path(
            suggested_name
            or ""
        ).name

        if not expected.lower().endswith(
            ".py"
        ):
            expected = "update.py"

        suggested_is_py = suggested.lower().endswith(
            ".py"
        )

        # suggestedFileName() identifies the attachment that actually started.
        # Never silently rename a different attachment to the name we expected.
        mismatch = bool(
            suggested_is_py
            and suggested.lower()
            != expected.lower()
        )

        save_name = (
            suggested
            if suggested_is_py
            else expected
        )

        target = (
            self.staging_session
            / save_name
        )

        if target.exists():
            stem = target.stem
            suffix = target.suffix

            for number in range(
                2,
                1000,
            ):
                candidate = (
                    target.parent
                    / f"{stem}_{number}{suffix}"
                )

                if not candidate.exists():
                    target = candidate
                    break

        request_id = id(
            request
        )

        self.download_request_ids[
            request_id
        ] = target
        self.download_request_meta[
            request_id
        ] = {
            "expected": expected,
            "suggested": suggested,
            "mismatch": mismatch,
        }

        self.waiting_download_request = False
        self.waiting_download_attempt = 0

        if mismatch:
            self._append_activity_history(
                "DL対象不一致を検出: "
                f"期待={expected} / 実際={suggested}",
                phase="ダウンロード中",
            )
            self.state[
                "last_activity"
            ] = (
                self._timestamp_text()
                + " DL対象不一致: "
                + expected
                + " / "
                + suggested
            )
            self._save_state()
            self._refresh_overview()

        return target

    def on_download_state(
        self,
        request,
        target_path,
        state_name,
    ):
        if self._debug_on_download_state(
            request,
            target_path,
            state_name,
        ):
            return

        request_id = id(
            request
        )

        if (
            request_id
            not in self.download_request_ids
        ):
            return

        if not self._production_pipeline_active():
            self.download_request_ids.pop(
                request_id,
                None,
            )
            self.download_request_meta.pop(
                request_id,
                None,
            )
            return

        lowered = str(
            state_name
            or ""
        ).lower()

        if "completed" in lowered:
            self.download_request_ids.pop(
                request_id,
                None,
            )

            meta = self.download_request_meta.pop(
                request_id,
                {},
            )

            if (
                isinstance(
                    meta,
                    dict,
                )
                and meta.get(
                    "mismatch",
                    False,
                )
            ):
                expected = Path(
                    str(
                        meta.get(
                            "expected",
                            "",
                        )
                        or self.current_expected_name
                        or "update.py"
                    )
                ).name
                suggested = Path(
                    str(
                        meta.get(
                            "suggested",
                            "",
                        )
                        or Path(
                            target_path
                        ).name
                    )
                ).name

                try:
                    Path(
                        target_path
                    ).unlink(
                        missing_ok=True
                    )
                except Exception:
                    pass

                self.current_expected_name = expected

                self._append_activity_history(
                    "誤DLを破棄して再試行: "
                    f"期待={expected} / 実際={suggested}",
                    phase="ダウンロード中",
                )

                self._retry_download_request(
                    "別の添付ファイルがDLされました: "
                    f"期待={expected} / 実際={suggested}"
                )
                return

            self._download_completed(
                Path(
                    target_path
                )
            )

        elif (
            "cancel" in lowered
            or "interrupt" in lowered
        ):
            self.download_request_ids.pop(
                request_id,
                None,
            )

            meta = self.download_request_meta.pop(
                request_id,
                {},
            )

            failed_name = Path(
                target_path
            ).name

            expected_name = Path(
                str(
                    meta.get(
                        "expected",
                        "",
                    )
                    if isinstance(
                        meta,
                        dict,
                    )
                    else ""
                )
                or self.current_expected_name
                or failed_name
            ).name

            if expected_name.lower().endswith(
                ".py"
            ):
                self.current_expected_name = expected_name

            self._retry_download_request(
                "Qtダウンロードが中断されました: "
                + failed_name
                + " / state="
                + str(
                    state_name
                )
            )

    def _download_completed(
        self,
        target_path,
    ):
        if not self._production_pipeline_active():
            return

        if not target_path.exists():
            self.stop(
                "ダウンロード済みファイルが見つかりません: "
                + target_path.name,
                error=True,
            )
            return

        if (
            target_path.suffix.lower()
            != ".py"
        ):
            self.stop(
                "Python以外のファイルがダウンロードされたため停止しました",
                error=True,
            )
            return

        if (
            target_path.stat().st_size
            > self.MAX_FILE_BYTES
        ):
            self.stop(
                f"{target_path.name} が2MBを超えたため停止しました",
                error=True,
            )
            return

        self.downloaded_paths.append(
            target_path
        )

        self.download_retry_counts.pop(
            target_path.name.lower(),
            None,
        )
        self.pending_download_retry = False
        self.waiting_download_request = False
        self.waiting_download_attempt = 0

        self.state[
            "last_cycle_files"
        ] = [
            path.name
            for path in self.downloaded_paths
        ]
        self.state[
            "last_cycle_result"
        ] = (
            "ダウンロード中: "
            + ", ".join(
                self.state[
                    "last_cycle_files"
                ]
            )
        )

        self.link_queue = []
        self.production_download_item = {}
        self.production_hover_retries = 0
        self.link_scan_attempts = 0

        done = len(
            self.downloaded_paths
        )
        total = max(
            len(
                self.expected_patch_names
            ),
            done,
        )

        self.control_panel.set_self_dev_status(
            f"Python更新ファイルを自動取得中 "
            f"{done}/{total}"
        )
        self.state[
            "last_activity"
        ] = (
            self._timestamp_text()
            + f" ダウンロード完了 {done}/{total}: "
            + target_path.name
        )
        self._append_activity_history(
            f"ダウンロード完了 {done}/{total}: "
            + target_path.name,
            phase="ダウンロード中",
        )
        self._save_state()
        self._refresh_overview()

        downloaded_lower = {
            path.name.lower()
            for path in self.downloaded_paths
        }

        # Always re-scan after a successful download. This keeps real
        # multi-file answers working while preventing prose-derived phantom
        # filenames from overwriting a real success with a false failure.
        self.production_settle_scans = 0

        QTimer.singleShot(
            450,
            self._scan_latest_patch_links,
        )

    # ------------------------------------------------------------------
    # Patch lifecycle / watchdog
    # ------------------------------------------------------------------
    def rollback_watchdog_plan(
        self,
        plan_path,
    ):
        try:
            plan = json.loads(
                Path(
                    plan_path
                ).read_text(
                    encoding="utf-8"
                )
            )
        except Exception:
            return False

        restored = True

        for item in reversed(
            plan.get(
                "items",
                [],
            )
        ):
            target = Path(
                item[
                    "target"
                ]
            )
            backup = item.get(
                "backup"
            )

            try:
                if backup:
                    backup_path = Path(
                        backup
                    )

                    if backup_path.exists():
                        target.parent.mkdir(
                            parents=True,
                            exist_ok=True,
                        )
                        shutil.copy2(
                            backup_path,
                            target,
                        )

                elif item.get(
                    "created",
                    False,
                ):
                    target.unlink(
                        missing_ok=True
                    )

            except Exception:
                restored = False

        self.state[
            "pending_update_id"
        ] = ""
        self.state[
            "pending_marker"
        ] = ""
        self._save_state()

        return restored

    def patch_failed(
        self,
        message,
    ):
        self.state[
            "current_response_signature"
        ] = ""
        self._save_state()

        self.stop(
            str(message),
            error=True,
        )

    def patch_applied(
        self,
        plan,
        restart_needed,
        names,
    ):
        if not self.state.get(
            "active",
            False,
        ):
            self.busy = False
            return

        self._mark_current_response_processed()

        self.state[
            "last_cycle_result"
        ] = (
            "適用成功: "
            + str(
                names
            )
        )
        self.state[
            "last_cycle_prompt_source"
        ] = str(
            self.state.get(
                "last_handoff_source",
                "",
            )
            or (
                "CHAPPY_NEXT"
                if self.state.get(
                    "next_handoff_prompt",
                    "",
                )
                else "固定定型文"
            )
        )
        self._save_state()

        if restart_needed:
            update_id = (
                datetime.now().strftime(
                    "%Y%m%d-%H%M%S"
                )
                + f"-{os.getpid()}"
            )

            watchdog_plan = self._prepare_watchdog(
                plan,
                update_id,
            )

            source = str(
                self.state.get(
                    "last_cycle_prompt_source",
                    "",
                )
                or "固定定型文"
            )

            self.control_panel.set_self_dev_status(
                f"適用完了: {names} / "
                "起動監視付きで再起動 / "
                f"次回指示: {source}"
            )
            self._set_phase(
                "再起動確認中",
                "更新適用完了・起動監視付き再起動",
            )

            self.main_window._restart_after_patch(
                watchdog_plan=watchdog_plan,
                autonomous=True,
            )
            return

        self.busy = False
        self.state["cycle"] = int(
            self.state.get(
                "cycle",
                0,
            )
            or 0
        ) + 1

        self.state[
            "baseline_initialized"
        ] = False

        if (
            self.state["cycle"]
            >= int(
                self.state.get(
                    "max_cycles",
                    3,
                )
            )
        ):
            self.stop(
                f"完了: {self.state['cycle']}/"
                f"{self.state.get('max_cycles', 3)} 回"
            )
            return

        self.state["needs_continue"] = True
        self._set_phase(
            "次の指示準備中",
            "更新成功・次の改善へ",
        )
        self._save_state()

        QTimer.singleShot(
            1000,
            self._maybe_send_continue,
        )

    def _prepare_watchdog(
        self,
        plan,
        update_id,
    ):
        marker = (
            self.base_dir
            / f"healthy_{update_id}.ok"
        )

        marker.unlink(
            missing_ok=True
        )

        self.watchdog_path.write_text(
            WATCHDOG_SOURCE,
            encoding="utf-8",
        )

        plan_path = (
            self.base_dir
            / f"watchdog_{update_id}.json"
        )

        items = []

        for item in plan:
            items.append({
                "target": str(
                    item["target"]
                ),
                "backup": (
                    str(
                        item["backup"]
                    )
                    if item.get(
                        "backup"
                    )
                    else ""
                ),
                "created": (
                    item.get(
                        "backup"
                    )
                    is None
                ),
            })

        watchdog_plan = {
            "python_exe": sys.executable,
            "main_py": str(
                self.project_root
                / "main.py"
            ),
            "project_root": str(
                self.project_root
            ),
            "marker": str(
                marker
            ),
            "state_path": str(
                self.state_path
            ),
            "items": items,
        }

        plan_path.write_text(
            json.dumps(
                watchdog_plan,
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        self.state["pending_update_id"] = update_id
        self.state["pending_marker"] = str(
            marker
        )
        self.state["needs_continue"] = True

        self._save_state()

        return plan_path

    def _mark_startup_healthy(self):
        update_id = str(
            self.state.get(
                "pending_update_id",
                "",
            )
            or ""
        )

        if not update_id:
            return

        marker_raw = str(
            self.state.get(
                "pending_marker",
                "",
            )
            or ""
        )

        if not marker_raw:
            return

        marker = Path(
            marker_raw
        )

        try:
            marker.parent.mkdir(
                parents=True,
                exist_ok=True,
            )
            marker.write_text(
                "healthy\n",
                encoding="utf-8",
            )

        except Exception as exc:
            self.main_window.logger.warning(
                "Could not write self-development health marker: %s",
                exc,
            )
            return

        self.state["pending_update_id"] = ""
        self.state["pending_marker"] = ""
        self.state["cycle"] = int(
            self.state.get(
                "cycle",
                0,
            )
            or 0
        ) + 1

        self.state["baseline_initialized"] = False
        self.state["awaiting_response"] = False
        self.state["response_started"] = False
        self.state["candidate_signature"] = None
        self.state["candidate_since"] = None

        self.busy = False

        max_cycles = int(
            self.state.get(
                "max_cycles",
                3,
            )
        )
        cycle = int(
            self.state.get(
                "cycle",
                0,
            )
        )

        if cycle >= max_cycles:
            self.state["active"] = False
            self.state["needs_continue"] = False

            self._syncing_ui = True

            try:
                self.control_panel.set_self_dev_enabled(
                    False
                )
            finally:
                self._syncing_ui = False

            self.control_panel.set_self_dev_status(
                f"完了: {cycle}/{max_cycles} 回"
            )
            self.state[
                "phase"
            ] = "完了"
            self.state[
                "last_activity"
            ] = (
                self._timestamp_text()
                + f" 自己開発完了 {cycle}/{max_cycles}"
            )

        else:
            self.state["needs_continue"] = True
            self.state[
                "phase"
            ] = "次の指示準備中"
            self.state[
                "last_activity"
            ] = (
                self._timestamp_text()
                + f" 更新成功 {cycle}/{max_cycles}"
            )

            files = self.state.get(
                "last_cycle_files",
                [],
            )
            file_text = (
                ", ".join(
                    files
                )
                if isinstance(
                    files,
                    list,
                )
                and files
                else "更新ファイル記録なし"
            )
            source = str(
                self.state.get(
                    "last_cycle_prompt_source",
                    "",
                )
                or (
                    "CHAPPY_NEXT"
                    if self.state.get(
                        "next_handoff_prompt",
                        "",
                    )
                    else "固定定型文"
                )
            )

            self.control_panel.set_self_dev_status(
                f"更新成功 {cycle}/{max_cycles}。"
                f"適用: {file_text} / "
                f"次回指示: {source} / "
                "続行準備中…"
            )
            self._append_activity_history(
                f"更新成功 {cycle}/{max_cycles} / "
                f"適用: {file_text} / 次回: {source}",
                phase="次の指示準備中",
            )

        self._save_state()
        self._refresh_overview()

        if self.state.get(
            "active",
            False,
        ):
            QTimer.singleShot(
                1200,
                self._maybe_send_continue,
            )

    # ------------------------------------------------------------------
    # Continuation prompt after a successful update
    # ------------------------------------------------------------------
    def _startup_quiet_remaining(self):
        if not self._startup_page_seen:
            return self.STARTUP_QUIET_SECONDS

        return max(
            0.0,
            float(
                self._startup_quiet_until
            )
            - time.monotonic(),
        )

    def _startup_actions_ready(self):
        return bool(
            self._startup_page_seen
            and self._startup_quiet_remaining()
            <= 0.0
            and self._startup_stable_ready
        )

    def _startup_gate_status(self):
        return {
            "page_seen": bool(
                self._startup_page_seen
            ),
            "quiet_remaining_seconds": round(
                self._startup_quiet_remaining(),
                2,
            ),
            "stability_check_busy": bool(
                self._startup_stability_check_busy
            ),
            "stable_hits": int(
                self._startup_stable_hits
            ),
            "stable_required": int(
                self.STARTUP_STABLE_REQUIRED
            ),
            "stable_ready": bool(
                self._startup_stable_ready
            ),
            "stable_signature": str(
                self._startup_stable_signature
                or ""
            ),
            "last_probe": dict(
                self._startup_last_probe
                if isinstance(
                    self._startup_last_probe,
                    dict,
                )
                else {}
            ),
        }

    def startup_gate_status(self):
        return self._startup_gate_status()

    def _arm_startup_quiet_window(self):
        if self._startup_page_seen:
            return

        self._startup_page_seen = True
        self._startup_quiet_until = (
            time.monotonic()
            + self.STARTUP_QUIET_SECONDS
        )
        self._startup_baseline_should_be_processed = True
        self._startup_stability_check_busy = False
        self._startup_stable_signature = ""
        self._startup_stable_hits = 0
        self._startup_stable_ready = False
        self._startup_last_probe = {}

        # Whatever answer is already visible after process start is baseline,
        # never a "new" answer. This prevents the previous cycle's Python
        # attachments from being downloaded again immediately after restart.
        self.state[
            "baseline_initialized"
        ] = False
        self.state[
            "awaiting_response"
        ] = False
        self.state[
            "response_started"
        ] = False
        self.state[
            "candidate_signature"
        ] = None
        self.state[
            "candidate_since"
        ] = None
        self.state[
            "completion_fallback_since"
        ] = None
        self.state[
            "completion_fallback_signature"
        ] = ""

        self.state[
            "last_activity"
        ] = (
            self._timestamp_text()
            + " 起動直後の安定待ち開始"
        )

        self._save_state()
        self._refresh_overview()

    def _request_startup_stability_check(self):
        if (
            self._startup_stable_ready
            or self._startup_stability_check_busy
            or not self._startup_page_seen
            or self._startup_quiet_remaining() > 0.0
        ):
            return

        self._startup_stability_check_busy = True

        self.adapter.inspect_state(
            self._on_startup_stability_state
        )

    def _on_startup_stability_state(
        self,
        info,
    ):
        self._startup_stability_check_busy = False

        if not isinstance(
            info,
            dict,
        ):
            info = {}

        editor_ready = bool(
            info.get(
                "editor_ready",
                False,
            )
        )
        generating = bool(
            info.get(
                "generating",
                False,
            )
        )
        user_count = int(
            info.get(
                "user_message_count",
                0,
            )
            or 0
        )
        assistant_count = int(
            info.get(
                "assistant_message_count",
                0,
            )
            or 0
        )
        assistant_fingerprint = str(
            info.get(
                "assistant_fingerprint",
                "none",
            )
            or "none"
        )
        assistant_length = int(
            info.get(
                "assistant_length",
                0,
            )
            or 0
        )

        signature = (
            f"{user_count}|"
            f"{assistant_count}|"
            f"{assistant_fingerprint}|"
            f"{assistant_length}"
        )

        candidate_ready = bool(
            info.get(
                "ok",
                False,
            )
            and editor_ready
            and not generating
        )

        if (
            candidate_ready
            and signature
            == self._startup_stable_signature
        ):
            self._startup_stable_hits += 1

        elif candidate_ready:
            self._startup_stable_signature = signature
            self._startup_stable_hits = 1

        else:
            self._startup_stable_signature = ""
            self._startup_stable_hits = 0

        self._startup_last_probe = {
            "ok": bool(
                info.get(
                    "ok",
                    False,
                )
            ),
            "editor_ready": editor_ready,
            "generating": generating,
            "user_count": user_count,
            "assistant_count": assistant_count,
            "assistant_fingerprint": assistant_fingerprint,
            "assistant_length": assistant_length,
        }

        if (
            self._startup_stable_hits
            >= self.STARTUP_STABLE_REQUIRED
        ):
            self._startup_stable_ready = True

            # The probe that passed 2/2 is the safest possible startup
            # baseline. Commit it BEFORE AutoDL / CHAPPY_NEXT can resume.
            self.state[
                "baseline_initialized"
            ] = True
            self.state[
                "last_user_count"
            ] = user_count
            self.state[
                "last_assistant_count"
            ] = assistant_count
            self.state[
                "last_assistant_fingerprint"
            ] = assistant_fingerprint
            self.state[
                "last_assistant_length"
            ] = assistant_length
            self.state[
                "awaiting_response"
            ] = False
            self.state[
                "response_started"
            ] = False
            self.state[
                "candidate_signature"
            ] = None
            self.state[
                "candidate_since"
            ] = None
            self.state[
                "completion_fallback_since"
            ] = None
            self.state[
                "completion_fallback_signature"
            ] = ""

            if (
                self._startup_baseline_should_be_processed
                and assistant_count > 0
                and assistant_fingerprint
                and assistant_fingerprint != "none"
            ):
                baseline_signature = (
                    f"{assistant_count}|"
                    f"{assistant_fingerprint}|"
                    f"{assistant_length}"
                )

                self.state[
                    "last_processed_response_signature"
                ] = baseline_signature
                self.state[
                    "current_response_signature"
                ] = ""
                self.state[
                    "last_processed_user_count"
                ] = user_count

                self._record_duplicate_decision(
                    "startup_baseline_mark",
                    current_signature=baseline_signature,
                    processed_signature=baseline_signature,
                    detail=(
                        "安定2/2を通過した起動時表示回答を"
                        "既処理baselineとして確定"
                    ),
                )

            self._startup_baseline_should_be_processed = False

            self.control_panel.set_self_dev_status(
                "起動画面の安定を確認しました。"
                "baseline同期完了・自己開発を再開します"
            )
            self.state[
                "last_activity"
            ] = (
                self._timestamp_text()
                + " 起動画面の安定確認2/2・baseline同期完了"
            )
            self._save_state()
            self._refresh_overview()
            return

        self.control_panel.set_self_dev_status(
            "起動後の画面安定を確認中… "
            f"{self._startup_stable_hits}/"
            f"{self.STARTUP_STABLE_REQUIRED} "
            f"(editor={editor_ready}, generating={generating})"
        )
        self._refresh_overview()

    def page_loaded(
        self,
        ok,
    ):
        if ok:
            self._arm_startup_quiet_window()

        current_url = (
            self.web_panel.web_view.url().toString()
            or ""
        )

        if (
            self.state.get(
                "active",
                False,
            )
            and self.busy
            and self.waiting_download_request
            and self._is_attachment_content_url(
                current_url
            )
        ):
            self._retry_download_request(
                "ブラウザが添付ファイル配信URLへ遷移しました"
            )
            return

        if (
            ok
            and self.pending_download_retry
        ):
            target_url = str(
                self.state.get(
                    "chat_url",
                    "",
                )
                or ""
            )

            if (
                target_url
                and self._normalize_url(
                    current_url
                )
                == self._normalize_url(
                    target_url
                )
            ):
                self.pending_download_retry = False

                self.control_panel.set_self_dev_status(
                    "自己開発対象チャットへ復帰しました。"
                    "ダウンロードを再検索します…"
                )
                self._append_activity_history(
                    "対象チャット復帰 → DL再検索",
                    phase="ダウンロード中",
                )
                self._save_state()
                self._refresh_overview()

                QTimer.singleShot(
                    1200,
                    self._scan_latest_patch_links,
                )

        if ok:
            if (
                self.state.get(
                    "active",
                    False,
                )
                and not str(
                    self.state.get(
                        "chat_url",
                        "",
                    )
                    or ""
                ).strip()
            ):
                current_url = (
                    self.web_panel.web_view.url().toString()
                    or ""
                )

                if "chatgpt.com" in current_url:
                    self.bind_current_chat(
                        activity="ページ読込後に対象チャットを自動補完",
                    )

            self._refresh_overview()

        if (
            ok
            and self.state.get(
                "active",
                False,
            )
            and self.state.get(
                "needs_continue",
                False,
            )
        ):
            remaining = (
                self._startup_quiet_remaining()
            )

            self.control_panel.set_self_dev_status(
                "起動直後の安定待ち中。"
                f"約 {max(1, int(remaining + 0.999))} 秒後に"
                "次の改善指示を準備します"
            )

    def _continue_ui_ready(
        self,
        info,
    ):
        if not isinstance(
            info,
            dict,
        ):
            return False

        # Before text is inserted, ChatGPT may legitimately keep its send
        # control hidden or disabled. Waiting for send_enabled here can
        # deadlock forever. At this stage we only need a usable composer and
        # confirmation that ChatGPT is not actively generating.
        return (
            bool(
                info.get(
                    "editor_ready",
                    False,
                )
            )
            and not bool(
                info.get(
                    "generating",
                    False,
                )
            )
        )

    def _maybe_send_continue(self):
        if not self._startup_actions_ready():
            remaining = (
                self._startup_quiet_remaining()
            )

            if remaining > 0.0:
                self.control_panel.set_self_dev_status(
                    "起動直後の安定待ち中。"
                    f"自動送信は約 {max(1, int(remaining + 0.999))} 秒後"
                )
            else:
                self._request_startup_stability_check()
                self.control_panel.set_self_dev_status(
                    "起動画面が安定するまで自動送信を保留中… "
                    f"{self._startup_stable_hits}/"
                    f"{self.STARTUP_STABLE_REQUIRED}"
                )

            return

        if (
            not self.state.get(
                "active",
                False,
            )
            or not self.state.get(
                "needs_continue",
                False,
            )
            or self.state.get(
                "pending_update_id",
                "",
            )
            or self.busy
            or self._inspect_busy
        ):
            return

        expected_url = str(
            self.state.get(
                "chat_url",
                "",
            )
            or ""
        )

        current_url = (
            self.web_panel.web_view.url().toString()
            or ""
        )

        if (
            expected_url
            and self._normalize_url(
                current_url
            )
            != self._normalize_url(
                expected_url
            )
        ):
            self.state[
                "continue_prepare_attempts"
            ] = int(
                self.state.get(
                    "continue_prepare_attempts",
                    0,
                )
                or 0
            ) + 1

            self.control_panel.set_self_dev_status(
                "次の改善指示を送るため、"
                "自己開発対象チャットへ戻しています… "
                f"試行 {self.state['continue_prepare_attempts']}"
            )
            self.state[
                "last_activity"
            ] = (
                self._timestamp_text()
                + " 対象チャットへ復帰待ち"
            )
            self._save_state()
            self._refresh_overview()

            self.web_panel.web_view.load(
                QUrl(
                    expected_url
                )
            )
            return

        # Capture counts before sending, so even a very fast answer is tracked.
        self._inspect_busy = True
        self.adapter.inspect_state(
            self._send_continue_with_baseline
        )

    def _send_continue_with_baseline(
        self,
        info,
    ):
        self._inspect_busy = False

        preflight_info = (
            info
            if isinstance(
                info,
                dict,
            )
            else {}
        )

        preflight_editor_ready = bool(
            preflight_info.get(
                "editor_ready",
                False,
            )
        )
        preflight_generating = bool(
            preflight_info.get(
                "generating",
                False,
            )
        )
        preflight_ok = bool(
            preflight_info.get(
                "ok",
                False,
            )
        )
        preflight_pass = bool(
            preflight_ok
            and preflight_editor_ready
            and not preflight_generating
        )

        self.state[
            "last_continue_preflight"
        ] = {
            "time": self._timestamp_text(),
            "pass": preflight_pass,
            "ok": preflight_ok,
            "editor_ready": preflight_editor_ready,
            "generating": preflight_generating,
            "send_visible": bool(
                preflight_info.get(
                    "send_visible",
                    False,
                )
            ),
            "send_enabled": bool(
                preflight_info.get(
                    "send_enabled",
                    False,
                )
            ),
            "rule": (
                "editor_ready && !generating"
            ),
            "note": (
                "送信前は空欄のためsend_visible/send_enabledを要求しない"
            ),
        }

        if (
            not isinstance(
                info,
                dict,
            )
            or not info.get(
                "ok"
            )
            or not self._continue_ui_ready(
                info
            )
        ):
            self.state[
                "continue_prepare_attempts"
            ] = int(
                self.state.get(
                    "continue_prepare_attempts",
                    0,
                )
                or 0
            ) + 1

            editor_ready = bool(
                info.get(
                    "editor_ready",
                    False,
                )
            ) if isinstance(
                info,
                dict,
            ) else False

            send_visible = bool(
                info.get(
                    "send_visible",
                    False,
                )
            ) if isinstance(
                info,
                dict,
            ) else False

            send_enabled = bool(
                info.get(
                    "send_enabled",
                    False,
                )
            ) if isinstance(
                info,
                dict,
            ) else False

            generating = bool(
                info.get(
                    "generating",
                    False,
                )
            ) if isinstance(
                info,
                dict,
            ) else False

            self.control_panel.set_self_dev_status(
                "次の改善指示を準備中。"
                "入力欄が使える状態になるのを待っています… "
                f"試行 {self.state['continue_prepare_attempts']} "
                f"(editor={editor_ready}, "
                f"generating={generating}, "
                f"send_visible={send_visible}, "
                f"send_enabled={send_enabled})"
            )
            self.state[
                "last_activity"
            ] = (
                self._timestamp_text()
                + " 続行送信UIの準備待ち"
            )
            self._save_state()
            self._refresh_overview()
            return

        self.state[
            "continue_prepare_attempts"
        ] = 0

        handoff_prompt = str(
            self.state.get(
                "next_handoff_prompt",
                "",
            )
            or ""
        ).strip()

        fixed_prompt = str(
            self.state.get(
                "continue_prompt",
                "",
            )
            or ""
        ).strip()

        if handoff_prompt:
            prompt = handoff_prompt
            source = "CHAPPY_NEXT"
        else:
            prompt = fixed_prompt
            source = "固定定型文"

        prompt = self._decorate_selfdev_continue_prompt(
            prompt
        )

        self._set_launch_preview(
            prompt,
            str(
                self.state.get(
                    "last_handoff_source",
                    source,
                )
                or source
            ),
        )

        if not prompt:
            self.stop(
                "続行指示が空のため停止しました",
                error=True,
            )
            return

        self.state[
            "last_handoff_source"
        ] = source
        self.state[
            "last_cycle_prompt_source"
        ] = source
        self.state[
            "continue_prepare_attempts"
        ] = 0

        self.state["baseline_initialized"] = True
        self.state["last_user_count"] = int(
            info.get(
                "user_message_count",
                0,
            )
            or 0
        )
        self.state["last_assistant_count"] = int(
            info.get(
                "assistant_message_count",
                0,
            )
            or 0
        )
        self.state[
            "last_assistant_fingerprint"
        ] = str(
            info.get(
                "assistant_fingerprint",
                "none",
            )
            or "none"
        )
        self.state["last_assistant_length"] = int(
            info.get(
                "assistant_length",
                0,
            )
            or 0
        )

        self.state["awaiting_response"] = False
        self.state["response_started"] = False
        self.state["candidate_signature"] = None
        self.state["candidate_since"] = None

        self.busy = True

        self.control_panel.set_self_dev_status(
            "次の改善指示を自動送信中… "
            + (
                "CHAPPY_NEXTを使用"
                if str(
                    self.state.get(
                        "last_handoff_source",
                        "",
                    )
                    or ""
                ).startswith(
                    "CHAPPY_NEXT"
                )
                else "固定定型文を使用"
            )
        )
        self._set_phase(
            "次の指示準備中",
            "次の改善指示を自動送信: "
            + str(
                self.state.get(
                    "last_handoff_source",
                    "固定定型文",
                )
            ),
        )

        self.adapter.send_prompt(
            prompt,
            self._on_continue_sent,
        )

    def _on_continue_sent(
        self,
        result,
    ):
        if not result.get(
            "ok"
        ):
            self.busy = False

            error_text = str(
                result.get(
                    "error",
                    "不明なエラー",
                )
                or "不明なエラー"
            )

            # Retry only failures known to happen before a verified send.
            # This avoids duplicate instructions while handling restart timing.
            retryable_fragments = (
                "Windowsネイティブ入力で文字を入れられませんでした",
                "入力欄へフォーカスを確定できませんでした",
                "入力欄クリックに失敗しました",
                "入力欄再クリックに失敗しました",
                "ChatGPTの入力欄を特定できません",
                "送信ボタンがまだ無効です",
            )

            retryable = any(
                fragment in error_text
                for fragment in retryable_fragments
            )

            retry_count = int(
                self.state.get(
                    "continue_send_retries",
                    0,
                )
                or 0
            )

            if (
                retryable
                and retry_count < 3
            ):
                retry_count += 1

                self.state[
                    "continue_send_retries"
                ] = retry_count
                self.state[
                    "needs_continue"
                ] = True

                send_button_wait = (
                    "送信ボタンがまだ無効です"
                    in error_text
                )

                if send_button_wait:
                    # After restart the text can already be present while
                    # ChatGPT is still enabling its send control. Give this
                    # UI-readiness case a longer backoff.
                    wait_ms = (
                        1800
                        + retry_count * 1200
                    )
                    retry_label = (
                        "送信ボタン有効化待ち"
                    )
                else:
                    wait_ms = (
                        900
                        + retry_count * 700
                    )
                    retry_label = (
                        "ネイティブ入力"
                    )

                self.control_panel.set_self_dev_status(
                    "次の改善指示はまだ送信されていません。"
                    + retry_label
                    + "として安全に自動再試行します "
                    f"{retry_count}/3"
                )
                self._append_activity_history(
                    retry_label
                    + " → "
                    f"自動再試行 {retry_count}/3: "
                    + error_text,
                    phase="次の指示準備中",
                )
                self._set_phase(
                    "次の指示準備中",
                    retry_label
                    + f"を再試行 {retry_count}/3",
                )

                QTimer.singleShot(
                    wait_ms,
                    self._maybe_send_continue,
                )
                return

            self.state[
                "continue_send_retries"
            ] = 0
            self._save_state()

            self.stop(
                "次の改善指示の自動送信に失敗しました: "
                + error_text,
                error=True,
            )
            return

        self.state["needs_continue"] = False
        self.state[
            "continue_send_retries"
        ] = 0
        self.state[
            "continue_prepare_attempts"
        ] = 0

        if str(
            self.state.get(
                "last_handoff_source",
                "",
            )
            or ""
        ).startswith(
            "CHAPPY_NEXT"
        ):
            self.state[
                "next_handoff_prompt"
            ] = ""

        self.busy = False

        self.control_panel.set_self_dev_status(
            f"改善指示を送信しました。回答待ち "
            f"{self.state.get('cycle', 0)}/"
            f"{self.state.get('max_cycles', 3)}"
            + " / 指示元: "
            + str(
                self.state.get(
                    "last_cycle_prompt_source",
                    "固定定型文",
                )
            )
        )
        self._set_phase(
            "回答監視中",
            "改善指示の送信完了・回答待ち / "
            + str(
                self.state.get(
                    "last_handoff_source",
                    "固定定型文",
                )
            ),
        )

        self._save_state()

    def shutdown(self):
        try:
            self.timer.stop()
        except Exception:
            pass
