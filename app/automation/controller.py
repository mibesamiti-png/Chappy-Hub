# CHAPPY_HUB_TARGET: app/automation/controller.py
# CHAPPY_HUB_RESTART: true
import logging
from datetime import datetime, timedelta

from PySide6.QtCore import QObject, QTimer, Signal
from app.automation.state import AutomationState


class AutomationController(QObject):
    status_changed = Signal(str)
    progress_changed = Signal(int, int)
    running_changed = Signal(bool)
    paused_changed = Signal(bool)
    error_occurred = Signal(str)
    history_event = Signal(dict)

    POLL_MS = 1000

    def __init__(self, adapter, parent=None):
        super().__init__(parent)

        self.adapter = adapter
        self.logger = logging.getLogger("chappy_hub")

        self.timer = QTimer(self)
        self.timer.setInterval(self.POLL_MS)
        self.timer.timeout.connect(self._tick)

        self.state = AutomationState.IDLE
        self.running = False
        self.paused = False

        self.prompt = ""
        self.sequence = []

        self.automation_mode = "repeat"
        self.handoff_bootstrap_prompt = ""
        self.handoff_rule = ""
        self._handoff_pending_baseline_count = 0
        self._handoff_pending_baseline_fingerprint = "none"

        self.current_count = 0
        self.max_count = 0

        self.stable_seconds = 3.0
        self.cooldown_seconds = 2.0
        self.timeout_minutes = 30

        self.auto_recover = True
        self.max_retries = 3
        self.retry_delay_seconds = 8.0
        self.no_activity_seconds = 180

        self._stable_since = None
        self._cooldown_until = None
        self._waiting_started = None
        self._checking = False

        self._last_assistant_count = None
        self._last_assistant_fingerprint = None
        self._last_assistant_length = None
        self._last_activity_at = None

        self._waiting_for_own_response = False
        self._response_started = False
        self._baseline_assistant_count = 0
        self._baseline_assistant_fingerprint = "none"

        self._latest_page_info = {}

        # 復旧関連。retry_countは「現在の1回分」に対する再試行回数。
        self._retry_count = 0
        self._recovery_due = None
        self._recovery_reason = ""
        self._recovery_allow_stop = False

        # 最後の指示も回答完了まで監視してから終了する。
        self._finish_after_current_response = False

    def start(
        self,
        prompt,
        max_count,
        stable_seconds=3.0,
        cooldown_seconds=2.0,
        timeout_minutes=30,
        sequence=None,
        automation_mode="repeat",
        handoff_bootstrap_prompt="",
        handoff_rule="",
        auto_recover=True,
        max_retries=3,
        retry_delay_seconds=8.0,
        no_activity_seconds=180,
    ):
        if self.running:
            return

        self.prompt = prompt
        self.sequence = list(sequence or [])

        self.automation_mode = str(
            automation_mode
            or "repeat"
        )
        self.handoff_bootstrap_prompt = str(
            handoff_bootstrap_prompt
            or ""
        ).strip()
        self.handoff_rule = str(
            handoff_rule
            or ""
        ).strip()

        self._handoff_pending_baseline_count = 0
        self._handoff_pending_baseline_fingerprint = "none"

        self.max_count = (
            len(self.sequence)
            if self.sequence
            else max(1, min(50, int(max_count)))
        )

        self.stable_seconds = max(
            0.5,
            float(stable_seconds),
        )
        self.cooldown_seconds = max(
            0.5,
            float(cooldown_seconds),
        )
        self.timeout_minutes = max(
            1,
            int(timeout_minutes),
        )

        self.auto_recover = bool(auto_recover)
        self.max_retries = max(
            0,
            min(
                10,
                int(max_retries),
            ),
        )
        self.retry_delay_seconds = max(
            1.0,
            min(
                120.0,
                float(retry_delay_seconds),
            ),
        )
        self.no_activity_seconds = max(
            30,
            min(
                1800,
                int(no_activity_seconds),
            ),
        )

        self.current_count = 0
        self.running = True
        self.paused = False
        self.state = AutomationState.WAITING_RESPONSE

        now = datetime.now()
        self._waiting_started = now
        self._stable_since = None
        self._cooldown_until = None
        self._checking = False
        self._last_activity_at = now

        self._last_assistant_count = None
        self._last_assistant_fingerprint = None
        self._last_assistant_length = None

        self._waiting_for_own_response = False
        self._response_started = False
        self._latest_page_info = {}

        self._retry_count = 0
        self._recovery_due = None
        self._recovery_reason = ""
        self._recovery_allow_stop = False
        self._finish_after_current_response = False

        self.progress_changed.emit(
            0,
            self.max_count,
        )
        self.running_changed.emit(True)
        self.paused_changed.emit(False)
        self.status_changed.emit(
            "回答の終了を監視しています"
        )
        self.history_event.emit({
            "kind": "start",
            "title": "自動継続開始",
            "status": "開始",
            "detail": (
                f"予定 {self.max_count}回 / "
                f"安定待ち {self.stable_seconds:g}秒"
            ),
        })

        self.timer.start()
        self._tick()

    def pause(self):
        if self.running and not self.paused:
            self.paused = True
            self.state = AutomationState.PAUSED
            self.paused_changed.emit(True)
            self.status_changed.emit(
                "一時停止中"
            )

    def resume(self):
        if self.running and self.paused:
            self.paused = False
            self.state = AutomationState.WAITING_RESPONSE
            self._stable_since = None
            self._waiting_started = datetime.now()
            self._last_activity_at = datetime.now()
            self.paused_changed.emit(False)
            self.status_changed.emit(
                "再開しました"
            )

    def stop(self):
        if not self.running:
            self.state = AutomationState.STOPPED
            self.status_changed.emit("停止")
            return

        self.running = False
        self.paused = False
        self.timer.stop()
        self.state = AutomationState.STOPPED
        self._checking = False
        self._recovery_due = None

        self.running_changed.emit(False)
        self.paused_changed.emit(False)
        self.status_changed.emit(
            "停止しました"
        )

    def _finish(self):
        self.running = False
        self.paused = False
        self.timer.stop()
        self.state = AutomationState.FINISHED
        self._recovery_due = None

        self.running_changed.emit(False)
        self.paused_changed.emit(False)
        self.status_changed.emit(
            "指定回数と最終回答を完了しました"
        )
        self.history_event.emit({
            "kind": "finish",
            "title": "自動継続完了",
            "status": "完了",
            "detail": (
                f"{self.current_count}/{self.max_count}回完了"
            ),
        })

    def _error(self, message):
        self.running = False
        self.paused = False
        self.timer.stop()
        self.state = AutomationState.ERROR
        self._checking = False
        self._recovery_due = None

        self.running_changed.emit(False)
        self.paused_changed.emit(False)
        self.status_changed.emit(
            "エラー停止"
        )
        self.error_occurred.emit(
            message
        )
        self.history_event.emit({
            "kind": "error",
            "title": "自動継続停止",
            "status": "エラー",
            "detail": message,
        })

    def _schedule_recovery(
        self,
        reason,
        allow_stop=False,
    ):
        if not self.auto_recover:
            self._error(
                "ChatGPTの回答生成に失敗しました。\n"
                + reason
            )
            return

        if self.max_retries <= 0:
            self._error(
                "ChatGPTの回答生成に失敗しました。\n"
                "自動再試行回数が0回に設定されています。\n"
                + reason
            )
            return

        if self._retry_count >= self.max_retries:
            self._error(
                "ChatGPTの回答生成を"
                f"{self._retry_count}回再試行しましたが復旧できませんでした。\n"
                + reason
            )
            return

        self._retry_count += 1
        self._recovery_reason = reason
        self._recovery_allow_stop = bool(
            allow_stop
        )
        self._recovery_due = (
            datetime.now()
            + timedelta(
                seconds=self.retry_delay_seconds
            )
        )

        self._stable_since = None
        self.status_changed.emit(
            "ChatGPT側のエラーを検出。"
            f"{self.retry_delay_seconds:g}秒後に再試行 "
            f"({self._retry_count}/{self.max_retries})"
        )
        self.history_event.emit({
            "kind": "recovery_wait",
            "title": "ChatGPT生成エラー",
            "status": "再試行待ち",
            "detail": (
                f"{reason} / "
                f"{self._retry_count}/{self.max_retries}回目"
            ),
        })

    def _tick(self):
        if (
            not self.running
            or self.paused
            or self._checking
        ):
            return

        now = datetime.now()

        if self._recovery_due is not None:
            if now < self._recovery_due:
                return

            self._recovery_due = None
            self._checking = True
            self.status_changed.emit(
                "ChatGPTの再試行を実行中… "
                f"({self._retry_count}/{self.max_retries})"
            )
            self.adapter.recover_generation(
                self._on_recovery_finished,
                allow_stop=self._recovery_allow_stop,
            )
            return

        if self.state == AutomationState.COOLDOWN:
            if (
                self._cooldown_until
                and now >= self._cooldown_until
            ):
                self.state = AutomationState.WAITING_RESPONSE
                self._waiting_started = now
                self._stable_since = None
                self._last_activity_at = now
                self.status_changed.emit(
                    "次の回答開始を待っています"
                )
            return

        if self.state not in (
            AutomationState.WAITING_RESPONSE,
            AutomationState.WAITING_STABLE,
        ):
            return

        if (
            self._waiting_started
            and now - self._waiting_started
            > timedelta(
                minutes=self.timeout_minutes
            )
        ):
            self._error(
                f"{self.timeout_minutes}分以上、"
                "回答終了を確認できなかったため停止しました。"
            )
            return

        self._checking = True
        self.adapter.inspect_state(
            self._on_page_state
        )

    def _on_recovery_finished(
        self,
        result,
    ):
        self._checking = False

        if (
            not self.running
            or self.paused
        ):
            return

        if not result.get("ok"):
            self._schedule_recovery(
                "再試行操作を実行できませんでした。"
                + result.get(
                    "error",
                    "",
                ),
                allow_stop=self._recovery_allow_stop,
            )
            return

        now = datetime.now()
        self.state = AutomationState.WAITING_RESPONSE
        self._waiting_started = now
        self._last_activity_at = now
        self._stable_since = None

        # 再生成は同じ1回分の続きなのでcurrent_countは増やさない。
        self.status_changed.emit(
            "再試行しました。回答を監視中 "
            f"({self._retry_count}/{self.max_retries})"
        )
        self.history_event.emit({
            "kind": "recovery",
            "title": "ChatGPT再試行",
            "status": "再開",
            "detail": (
                f"{self._retry_count}/{self.max_retries}回目"
            ),
        })

    def _on_page_state(self, info):
        self._checking = False

        if (
            not self.running
            or self.paused
        ):
            return

        if not info.get("ok"):
            self._stable_since = None
            self.state = AutomationState.WAITING_RESPONSE
            self.status_changed.emit(
                "ChatGPT入力欄を待っています"
            )
            return

        if info.get("rate_limited"):
            self._error(
                "利用制限らしき表示を検出したため、"
                "自動継続を停止しました。"
            )
            return

        if info.get("generation_error"):
            kind = (
                info.get(
                    "generation_error_kind"
                )
                or "generation"
            )
            self._schedule_recovery(
                f"生成エラーを検出しました ({kind})。",
                allow_stop=False,
            )
            return

        self._latest_page_info = dict(info)

        now = datetime.now()

        assistant_count = int(
            info.get(
                "assistant_message_count",
                0,
            )
        )
        assistant_fp = str(
            info.get(
                "assistant_fingerprint",
                "none",
            )
        )
        assistant_length = int(
            info.get(
                "assistant_length",
                0,
            )
        )
        generating = bool(
            info.get("generating")
        )
        editor_ready = bool(
            info.get("editor_ready")
        )

        changed = (
            self._last_assistant_count
            is None
            or assistant_count
            != self._last_assistant_count
            or assistant_fp
            != self._last_assistant_fingerprint
            or assistant_length
            != self._last_assistant_length
        )

        if changed:
            self._last_assistant_count = (
                assistant_count
            )
            self._last_assistant_fingerprint = (
                assistant_fp
            )
            self._last_assistant_length = (
                assistant_length
            )
            self._last_activity_at = now
            self._stable_since = None

        if self._waiting_for_own_response:
            if (
                generating
                or assistant_count
                > self._baseline_assistant_count
                or assistant_fp
                != self._baseline_assistant_fingerprint
            ):
                if not self._response_started:
                    self._last_activity_at = now
                self._response_started = True

            if not self._response_started:
                self.state = AutomationState.WAITING_RESPONSE
                self._stable_since = None
                self.status_changed.emit(
                    "ChatGPTの回答開始を待っています"
                )
                return

        # 「生成中なのに回答DOMが長時間変わらない」を無反応として扱う。
        # 長い推論を途中で切りにくいよう初期値は180秒。
        if (
            generating
            and self._waiting_for_own_response
            and self._response_started
            and self._last_activity_at is not None
            and (
                now - self._last_activity_at
            ).total_seconds()
            >= self.no_activity_seconds
        ):
            self._schedule_recovery(
                f"{self.no_activity_seconds}秒以上、"
                "回答内容に変化がありませんでした。",
                allow_stop=True,
            )
            return

        if generating:
            self.state = AutomationState.WAITING_RESPONSE
            self._stable_since = None
            self.status_changed.emit(
                "ChatGPTが回答中です"
            )
            return

        if not editor_ready:
            self.state = AutomationState.WAITING_RESPONSE
            self._stable_since = None
            self.status_changed.emit(
                "入力欄が利用可能になるのを待っています"
            )
            return

        if self._stable_since is None:
            self._stable_since = now
            self.state = AutomationState.WAITING_STABLE
            self.status_changed.emit(
                "回答が止まったか確認中…"
            )
            return

        elapsed = (
            now - self._stable_since
        ).total_seconds()

        if elapsed < self.stable_seconds:
            self.status_changed.emit(
                f"回答終了候補を確認中… "
                f"{elapsed:.1f}/{self.stable_seconds:.1f}秒"
            )
            return

        # 現在の1回分が正常完了したので、その回の再試行数をリセット。
        self._retry_count = 0

        # 最後の指示は「送信しただけ」では終了にしない。
        # 最終回答がここまで安定した時点で完了。
        if self._finish_after_current_response:
            self._finish()
            return

        self.state = AutomationState.SENDING

        self._baseline_assistant_count = (
            assistant_count
        )
        self._baseline_assistant_fingerprint = (
            assistant_fp
        )

        if self.automation_mode == "handoff":
            self._handoff_pending_baseline_count = (
                assistant_count
            )
            self._handoff_pending_baseline_fingerprint = (
                assistant_fp
            )

            self.status_changed.emit(
                "回答末尾の引継ぎ指示を読み取り中…"
            )

            self.adapter.extract_handoff_prompt(
                self._on_handoff_extracted
            )
            return

        next_prompt = (
            self.sequence[
                self.current_count
            ]
            if self.sequence
            else self.prompt
        )

        self._send_next_prompt(
            next_prompt,
            source=(
                "順番送信"
                if self.sequence
                else "繰り返し送信"
            ),
        )

    def _handoff_instruction_text(self):
        if self.handoff_rule:
            return self.handoff_rule

        return (
            "この作業を進めたあと、回答の最後に必ず、"
            "次にこの作業を担当するChatGPTへそのまま渡せる"
            "具体的な指示文を次の形式で1つだけ書いてください。\n"
            "<<<CHAPPY_NEXT>>>\n"
            "ここに次のChatGPTへの具体的な指示\n"
            "<<<END_CHAPPY_NEXT>>>\n"
            "指示には、現在どこまで進んだか・未完了点・"
            "次に何をするかが分かる情報を含めてください。"
            "この囲みの外には次回用の指示を書かないでください。"
        )

    def _decorate_handoff_prompt(
        self,
        prompt,
    ):
        prompt = str(
            prompt
            or ""
        ).strip()

        rule = self._handoff_instruction_text().strip()

        if not prompt:
            prompt = (
                "ここまでの作業状況を踏まえて、"
                "次に最も必要な作業を1段階進めてください。"
            )

        return (
            prompt
            + "\n\n---\n"
            + rule
        )

    def _on_handoff_extracted(
        self,
        result,
    ):
        if (
            not self.running
            or self.paused
        ):
            return

        found = bool(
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
            and str(
                result.get(
                    "prompt",
                    "",
                )
            ).strip()
        )

        if found:
            raw_prompt = str(
                result.get(
                    "prompt",
                    "",
                )
            ).strip()
            source = "回答の引継ぎ指示"
        else:
            raw_prompt = (
                self.handoff_bootstrap_prompt
                or self.prompt
                or (
                    "ここまでの作業状況を踏まえて、"
                    "次に最も必要な作業を1段階進めてください。"
                )
            )
            source = "引継ぎ開始指示"

            self.status_changed.emit(
                "引継ぎブロックが無かったため、"
                "開始指示で次の回答を誘導します"
            )

        self._baseline_assistant_count = (
            self._handoff_pending_baseline_count
        )
        self._baseline_assistant_fingerprint = (
            self._handoff_pending_baseline_fingerprint
        )

        self._send_next_prompt(
            self._decorate_handoff_prompt(
                raw_prompt
            ),
            source=source,
        )

    def _send_next_prompt(
        self,
        prompt,
        source,
    ):
        self._waiting_for_own_response = True
        self._response_started = False

        self.status_changed.emit(
            f"次の指示を送信中… "
            f"{self.current_count + 1}/"
            f"{self.max_count}"
        )

        self._pending_send_source = str(
            source
            or ""
        )

        self.adapter.send_prompt(
            prompt,
            self._on_send_finished,
        )

    def _on_send_finished(self, result):
        if (
            not self.running
            or self.paused
        ):
            return

        if not result.get("ok"):
            self._error(
                "指示を送信できませんでした。\n"
                + result.get(
                    "error",
                    "原因不明",
                )
            )
            return

        self._baseline_assistant_count = int(
            result.get(
                "before_assistant_count",
                self._baseline_assistant_count,
            )
        )
        self._baseline_assistant_fingerprint = str(
            result.get(
                "before_assistant_fingerprint",
                self._baseline_assistant_fingerprint,
            )
        )

        self.current_count += 1
        self.progress_changed.emit(
            self.current_count,
            self.max_count,
        )
        self.history_event.emit({
            "kind": "send",
            "title": (
                f"指示送信 {self.current_count}/{self.max_count}"
            ),
            "status": "送信",
            "detail": (
                getattr(
                    self,
                    "_pending_send_source",
                    "",
                )
                or (
                    "順番送信"
                    if self.sequence
                    else "繰り返し送信"
                )
            ),
        })

        self._finish_after_current_response = (
            self.current_count
            >= self.max_count
        )

        self.state = AutomationState.COOLDOWN
        self._cooldown_until = (
            datetime.now()
            + timedelta(
                seconds=self.cooldown_seconds
            )
        )

        self._stable_since = None
        self._waiting_started = datetime.now()
        self._last_activity_at = datetime.now()

        self._last_assistant_count = (
            self._baseline_assistant_count
        )
        self._last_assistant_fingerprint = (
            self._baseline_assistant_fingerprint
        )
        self._last_assistant_length = None

        if self._finish_after_current_response:
            self.status_changed.emit(
                "最終指示を送信しました。"
                "最後の回答完了まで監視します"
            )
        else:
            self.status_changed.emit(
                "送信完了。回答開始を待っています"
            )
