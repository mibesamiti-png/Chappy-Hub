# CHAPPY_HUB_TARGET: app/control_panel.py
# CHAPPY_HUB_RESTART: true
# CHAPPY_SEARCH_FILTER_COUNT: search type filter, clear button, and live result count
# CHAPPY_SEARCH_KEYBOARD_NAV: Up/Down navigation and auto-hide after opening a result
# CHAPPY_SEARCH_KEYBOARD_REUSE: Enter opens selected/first result; Esc/close hides reusable search window
# CHAPPY_SEARCH_WINDOW_TAB_ORDER: search opens as separate window; Home first; Debug last; name-based tab navigation
# CHAPPY_SELFDEV_LAUNCH_PREVIEW: show exact one-click payload and expose launch-button lock API
# CHAPPY_SELFDEV_TAB: dedicated self-development tab with one-click launch UI
# CHAPPY_DIAGNOSTICS_DEBUG_TAB: focused report stays in Debug tab
# CHAPPY_GLOBAL_RECOVERY_UI: remove DL debug; global recovery; project details in Settings
# CHAPPY_QT_OWNERSHIP_FIX: create recovery settings widgets once; never move them from Debug
# CHAPPY_UI_SETTINGS_CLEANUP: diagnostics->Debug; notification/patch/recovery/target->Settings
from datetime import date, datetime
from pathlib import Path

from PySide6.QtCore import Signal, Qt, QEvent
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QPlainTextEdit,
    QSpinBox,
    QDoubleSpinBox,
    QComboBox,
    QFormLayout,
    QInputDialog,
    QMessageBox,
    QTabWidget,
    QCheckBox,
    QApplication,
    QListWidget,
    QListWidgetItem,
    QLineEdit,
    QDialog,
    QDialogButtonBox,
    QProgressBar,
    QStackedWidget,
    QGroupBox,
    QTreeWidget,
    QTreeWidgetItem,
    QMenu,
    QFileDialog,
    QAbstractItemView,
)

from app.library.memo_manager import DEFAULT_CATEGORIES
from app.library.project_manager import VALID_STATUSES, STATUS_LABELS
from app.library.search_index import build_search_results



class ChatTreeWidget(QTreeWidget):
    chat_moved = Signal(int, str)

    def dropEvent(self, event):
        item = self.currentItem()
        chat_index = None

        if item is not None:
            value = item.data(0, Qt.UserRole)
            if isinstance(value, int):
                chat_index = value

        super().dropEvent(event)

        if chat_index is None:
            return

        # Find the moved item again and derive its parent folder.
        moved = None
        iterator = self.invisibleRootItem()
        for i in range(iterator.childCount()):
            folder = iterator.child(i)
            for j in range(folder.childCount()):
                child = folder.child(j)
                if child.data(0, Qt.UserRole) == chat_index:
                    moved = child
                    break
            if moved is not None:
                break

        if moved is None:
            return

        parent = moved.parent()
        if parent is None:
            return

        folder = parent.text(0).replace("★ ", "").strip()
        self.chat_moved.emit(chat_index, folder)


class ChatDialog(QDialog):
    def __init__(self, parent=None, item=None):
        super().__init__(parent)
        self.setWindowTitle("固定チャット")
        item = item or {}

        layout = QFormLayout(self)
        self.name_edit = QLineEdit(
            item.get("name", "")
        )
        self.url_edit = QLineEdit(
            item.get(
                "url",
                "https://chatgpt.com/",
            )
        )
        self.category_edit = QLineEdit(
            item.get("category", "固定")
        )
        self.category_edit.setPlaceholderText(
            "例: Chappy Hub / Blender / 雑談"
        )
        self.favorite_check = QCheckBox(
            "お気に入り"
        )
        self.favorite_check.setChecked(
            bool(item.get("favorite", False))
        )

        layout.addRow("名前", self.name_edit)
        layout.addRow("URL", self.url_edit)
        layout.addRow("フォルダ", self.category_edit)
        layout.addRow("", self.favorite_check)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok
            | QDialogButtonBox.Cancel
        )
        buttons.accepted.connect(
            self.accept
        )
        buttons.rejected.connect(
            self.reject
        )
        layout.addRow(buttons)

    def value(self):
        return {
            "name": self.name_edit.text().strip(),
            "url": self.url_edit.text().strip(),
            "category": (
                self.category_edit.text().strip()
                or "固定"
            ),
            "favorite": self.favorite_check.isChecked(),
        }



class ProjectDialog(QDialog):
    def __init__(
        self,
        parent=None,
        item=None,
        current_url="",
    ):
        super().__init__(parent)
        self.setWindowTitle("プロジェクト")
        self.resize(620, 720)
        item = item or {}
        self.current_url = current_url or ""

        raw_urls = list(
            item.get(
                "chat_urls",
                [],
            )
            or []
        )
        primary_url = (
            item.get(
                "chat_url",
                "",
            )
            or ""
        ).strip()

        self.initial_chat_titles = dict(
            item.get(
                "chat_titles",
                {},
            )
            if isinstance(
                item.get(
                    "chat_titles",
                    {},
                ),
                dict,
            )
            else {}
        )

        self.initial_chat_urls = []
        if primary_url:
            self.initial_chat_urls.append(
                primary_url
            )

        for value in raw_urls:
            if isinstance(value, dict):
                value = value.get(
                    "url",
                    "",
                )
            value = (
                str(value)
                if value is not None
                else ""
            ).strip()
            if (
                value
                and value not in self.initial_chat_urls
            ):
                self.initial_chat_urls.append(
                    value
                )

        layout = QVBoxLayout(self)
        form = QFormLayout()
        layout.addLayout(form)

        self.name_edit = QLineEdit(
            item.get("name", "")
        )

        self.status_combo = QComboBox()
        for status_key in VALID_STATUSES:
            self.status_combo.addItem(
                STATUS_LABELS.get(
                    status_key,
                    status_key,
                ),
                status_key,
            )
        status = item.get(
            "status",
            "Active",
        )
        idx = self.status_combo.findData(
            status
        )
        if idx >= 0:
            self.status_combo.setCurrentIndex(
                idx
            )

        self.next_action_edit = QLineEdit(
            item.get("next_action", "")
        )

        self.progress_spin = QSpinBox()
        self.progress_spin.setRange(0, 100)
        self.progress_spin.setSuffix(" %")
        self.progress_spin.setValue(
            int(item.get("progress", 0))
        )

        self.chat_url_edit = QLineEdit(
            item.get("chat_url", "")
        )
        self.chat_url_edit.setPlaceholderText(
            "現在のChatGPTチャットURL"
        )
        self.chat_url_edit.setToolTip(
            "プロジェクト一覧をダブルクリックすると、このURLをChappy Hub内で開きます。"
        )

        self.local_path_edit = QLineEdit(
            item.get("local_path", "")
        )
        self.local_path_edit.setPlaceholderText(
            "例: C:\\Projects\\my_addon"
        )

        self.tags_edit = QLineEdit(
            ", ".join(
                item.get("tags", [])
            )
        )

        self.favorite_check = QCheckBox(
            "お気に入り"
        )
        self.favorite_check.setChecked(
            bool(
                item.get(
                    "favorite",
                    False,
                )
            )
        )

        form.addRow(
            "名前",
            self.name_edit,
        )
        form.addRow(
            "状態",
            self.status_combo,
        )
        form.addRow(
            "次にやること",
            self.next_action_edit,
        )
        form.addRow(
            "進捗",
            self.progress_spin,
        )
        chat_url_box = QWidget()
        chat_url_box_layout = QVBoxLayout(
            chat_url_box
        )
        chat_url_box_layout.setContentsMargins(
            0, 0, 0, 0
        )

        chat_url_row = QHBoxLayout()
        chat_url_row.addWidget(
            self.chat_url_edit,
            1,
        )
        self.use_current_url_btn = QPushButton(
            "現在URLを主にする"
        )
        chat_url_row.addWidget(
            self.use_current_url_btn
        )
        chat_url_box_layout.addLayout(
            chat_url_row
        )

        self.related_chat_list = QListWidget()
        self.related_chat_list.setMaximumHeight(
            100
        )
        chat_url_box_layout.addWidget(
            self.related_chat_list
        )

        for url in self.initial_chat_urls:
            if url != self.chat_url_edit.text().strip():
                self.related_chat_list.addItem(
                    url
                )

        related_actions = QHBoxLayout()
        self.add_current_chat_btn = QPushButton(
            "現在URLを追加"
        )
        self.add_chat_url_btn = QPushButton(
            "URL追加"
        )
        self.remove_chat_url_btn = QPushButton(
            "選択削除"
        )

        for button in (
            self.add_current_chat_btn,
            self.add_chat_url_btn,
            self.remove_chat_url_btn,
        ):
            related_actions.addWidget(
                button
            )

        chat_url_box_layout.addLayout(
            related_actions
        )

        def set_primary_current():
            if self.current_url:
                old_primary = self.chat_url_edit.text().strip()
                self.chat_url_edit.setText(
                    self.current_url
                )
                if (
                    old_primary
                    and old_primary != self.current_url
                    and not self._related_chat_contains(
                        old_primary
                    )
                ):
                    self.related_chat_list.addItem(
                        old_primary
                    )
                self._remove_related_chat_value(
                    self.current_url
                )

        def add_current_related():
            if (
                self.current_url
                and self.current_url
                != self.chat_url_edit.text().strip()
                and not self._related_chat_contains(
                    self.current_url
                )
            ):
                self.related_chat_list.addItem(
                    self.current_url
                )

        def add_related_manual():
            value, ok = QInputDialog.getText(
                self,
                "関連チャットURLを追加",
                "ChatGPT URL",
            )
            value = value.strip()
            if (
                ok
                and value
                and value != self.chat_url_edit.text().strip()
                and not self._related_chat_contains(
                    value
                )
            ):
                self.related_chat_list.addItem(
                    value
                )

        def remove_related():
            row = self.related_chat_list.currentRow()
            if row >= 0:
                self.related_chat_list.takeItem(
                    row
                )

        self.use_current_url_btn.clicked.connect(
            set_primary_current
        )
        self.add_current_chat_btn.clicked.connect(
            add_current_related
        )
        self.add_chat_url_btn.clicked.connect(
            add_related_manual
        )
        self.remove_chat_url_btn.clicked.connect(
            remove_related
        )

        path_row = QWidget()
        path_layout = QHBoxLayout(path_row)
        path_layout.setContentsMargins(0, 0, 0, 0)
        path_layout.addWidget(self.local_path_edit, 1)
        self.choose_folder_btn = QPushButton("フォルダ")
        self.choose_file_btn = QPushButton("ファイル")
        path_layout.addWidget(self.choose_folder_btn)
        path_layout.addWidget(self.choose_file_btn)

        def choose_folder():
            start = self.local_path_edit.text().strip()
            if start and not __import__("os").path.isdir(start):
                start = __import__("os").path.dirname(start)
            folder = QFileDialog.getExistingDirectory(
                self,
                "作業フォルダを選択",
                start,
            )
            if folder:
                self.local_path_edit.setText(folder)

        def choose_file():
            start = self.local_path_edit.text().strip()
            path, _ = QFileDialog.getOpenFileName(
                self,
                "関連ファイルを選択",
                start,
                "すべてのファイル (*.*)",
            )
            if path:
                self.local_path_edit.setText(path)

        self.choose_folder_btn.clicked.connect(choose_folder)
        self.choose_file_btn.clicked.connect(choose_file)

        form.addRow(
            "関連チャット",
            chat_url_box,
        )
        form.addRow(
            "作業フォルダ / 関連ファイル",
            path_row,
        )
        form.addRow(
            "タグ",
            self.tags_edit,
        )
        form.addRow(
            "",
            self.favorite_check,
        )

        automation_group = QGroupBox(
            "自動継続"
        )
        automation_layout = QVBoxLayout(
            automation_group
        )

        mode_row = QHBoxLayout()
        mode_row.addWidget(
            QLabel("送信方法")
        )

        self.automation_mode_combo = QComboBox()
        self.automation_mode_combo.addItem(
            "同じ指示を繰り返す",
            "repeat",
        )
        self.automation_mode_combo.addItem(
            "指示を順番に送る",
            "sequence",
        )
        self.automation_mode_combo.addItem(
            "チャッピー引継ぎ",
            "handoff",
        )
        mode_row.addWidget(
            self.automation_mode_combo,
            1,
        )
        automation_layout.addLayout(
            mode_row
        )

        self.automation_stack = QStackedWidget()

        repeat_page = QWidget()
        repeat_layout = QVBoxLayout(
            repeat_page
        )
        repeat_layout.setContentsMargins(
            0, 0, 0, 0
        )
        repeat_layout.addWidget(
            QLabel("繰り返す指示")
        )
        self.prompt_edit = QPlainTextEdit(
            item.get(
                "default_prompt",
                "",
            )
        )
        self.prompt_edit.setPlaceholderText(
            "例: そのまま続けてー！"
        )
        self.prompt_edit.setMaximumHeight(
            100
        )
        repeat_layout.addWidget(
            self.prompt_edit
        )
        self.automation_stack.addWidget(
            repeat_page
        )

        sequence_page = QWidget()
        sequence_layout = QVBoxLayout(
            sequence_page
        )
        sequence_layout.setContentsMargins(
            0, 0, 0, 0
        )
        sequence_layout.addWidget(
            QLabel(
                "順番に送る指示（1行 = 1回）"
            )
        )
        self.sequence_edit = QPlainTextEdit(
            "\n".join(
                item.get(
                    "prompt_sequence",
                    [],
                )
            )
        )
        self.sequence_edit.setPlaceholderText(
            "問題点を整理して\n"
            "修正して\n"
            "テストして"
        )
        self.sequence_edit.setMaximumHeight(
            120
        )
        sequence_layout.addWidget(
            self.sequence_edit
        )
        self.automation_stack.addWidget(
            sequence_page
        )

        handoff_page = QWidget()
        handoff_layout = QVBoxLayout(
            handoff_page
        )
        handoff_layout.setContentsMargins(
            0, 0, 0, 0
        )

        handoff_layout.addWidget(
            QLabel(
                "回答末尾の <<<CHAPPY_NEXT>>> を次の指示として使います。"
            )
        )

        self.handoff_bootstrap_edit = QPlainTextEdit(
            item.get(
                "handoff_bootstrap_prompt",
                'ここまでの作業状況を踏まえて、次に最も必要な作業を1段階進めてください。',
            )
        )
        self.handoff_bootstrap_edit.setMaximumHeight(
            80
        )
        handoff_layout.addWidget(
            self.handoff_bootstrap_edit
        )

        self.handoff_rule_edit = QPlainTextEdit(
            item.get(
                "handoff_rule",
                'この作業を進めたあと、回答の最後に必ず、次にこの作業を担当するChatGPTへそのまま渡せる具体的な指示文を次の形式で1つだけ書いてください。\n<<<CHAPPY_NEXT>>>\nここに次のChatGPTへの具体的な指示\n<<<END_CHAPPY_NEXT>>>\n指示には、現在どこまで進んだか・未完了点・次に何をするかが分かる情報を含めてください。',
            )
        )
        self.handoff_rule_edit.setMaximumHeight(
            125
        )
        handoff_layout.addWidget(
            self.handoff_rule_edit
        )

        self.automation_stack.addWidget(
            handoff_page
        )

        automation_layout.addWidget(
            self.automation_stack
        )

        self.project_details_btn = QPushButton(
            "詳細設定 ▶"
        )
        self.project_details_btn.setCheckable(
            True
        )
        automation_layout.addWidget(
            self.project_details_btn
        )

        self.automation_details = QWidget()
        details_form = QFormLayout(
            self.automation_details
        )
        details_form.setContentsMargins(
            0, 0, 0, 0
        )

        self.repeat_spin = QSpinBox()
        self.repeat_spin.setRange(
            1,
            50,
        )
        self.repeat_spin.setValue(
            int(
                item.get(
                    "repeat_count",
                    3,
                )
            )
        )

        self.stable_spin = QDoubleSpinBox()
        self.stable_spin.setRange(
            0.5,
            30.0,
        )
        self.stable_spin.setSingleStep(
            0.5
        )
        self.stable_spin.setSuffix(
            " 秒"
        )
        self.stable_spin.setValue(
            float(
                item.get(
                    "stable_seconds",
                    3.0,
                )
            )
        )

        self.cooldown_spin = QDoubleSpinBox()
        self.cooldown_spin.setRange(
            0.5,
            30.0,
        )
        self.cooldown_spin.setSingleStep(
            0.5
        )
        self.cooldown_spin.setSuffix(
            " 秒"
        )
        self.cooldown_spin.setValue(
            float(
                item.get(
                    "cooldown_seconds",
                    2.0,
                )
            )
        )

        self.timeout_spin = QSpinBox()
        self.timeout_spin.setRange(
            1,
            180,
        )
        self.timeout_spin.setSuffix(
            " 分"
        )
        self.timeout_spin.setValue(
            int(
                item.get(
                    "timeout_minutes",
                    30,
                )
            )
        )

        details_form.addRow(
            "最大回数",
            self.repeat_spin,
        )
        details_form.addRow(
            "終了安定待ち",
            self.stable_spin,
        )
        details_form.addRow(
            "送信後待機",
            self.cooldown_spin,
        )
        details_form.addRow(
            "タイムアウト",
            self.timeout_spin,
        )

        self.auto_recover_check = QCheckBox(
            "ChatGPT側の生成エラーを自動復旧"
        )
        self.auto_recover_check.setChecked(
            bool(
                item.get(
                    "auto_recover",
                    True,
                )
            )
        )

        self.max_retries_spin = QSpinBox()
        self.max_retries_spin.setRange(
            0,
            10,
        )
        self.max_retries_spin.setSuffix(
            " 回"
        )
        self.max_retries_spin.setValue(
            int(
                item.get(
                    "max_retries",
                    3,
                )
            )
        )

        self.retry_delay_spin = QDoubleSpinBox()
        self.retry_delay_spin.setRange(
            1.0,
            120.0,
        )
        self.retry_delay_spin.setSingleStep(
            1.0
        )
        self.retry_delay_spin.setSuffix(
            " 秒"
        )
        self.retry_delay_spin.setValue(
            float(
                item.get(
                    "retry_delay_seconds",
                    8.0,
                )
            )
        )

        self.no_activity_spin = QSpinBox()
        self.no_activity_spin.setRange(
            30,
            1800,
        )
        self.no_activity_spin.setSuffix(
            " 秒"
        )
        self.no_activity_spin.setValue(
            int(
                item.get(
                    "no_activity_seconds",
                    180,
                )
            )
        )
        self.no_activity_spin.setToolTip(
            "回答中なのに内容がこの秒数まったく変化しない場合、"
            "無反応と判断して復旧を試みます。"
        )

        details_form.addRow(
            "エラー復旧",
            self.auto_recover_check,
        )
        details_form.addRow(
            "再試行上限",
            self.max_retries_spin,
        )
        details_form.addRow(
            "再試行まで",
            self.retry_delay_spin,
        )
        details_form.addRow(
            "無反応判定",
            self.no_activity_spin,
        )

        self.automation_details.setVisible(
            False
        )
        automation_layout.addWidget(
            self.automation_details
        )

        def _toggle_project_details(checked):
            self.automation_details.setVisible(
                checked
            )
            self.project_details_btn.setText(
                "詳細設定 ▼"
                if checked
                else "詳細設定 ▶"
            )

        self.project_details_btn.toggled.connect(
            _toggle_project_details
        )

        mode = item.get(
            "automation_mode",
            "sequence"
            if item.get("prompt_sequence")
            else "repeat",
        )
        mode_idx = (
            self.automation_mode_combo.findData(
                mode
            )
        )
        if mode_idx < 0:
            mode_idx = 0
        self.automation_mode_combo.setCurrentIndex(
            mode_idx
        )
        self.automation_stack.setCurrentIndex(
            mode_idx
        )
        self.automation_mode_combo.currentIndexChanged.connect(
            self.automation_stack.setCurrentIndex
        )

        layout.addWidget(
            automation_group
        )

        layout.addWidget(
            QLabel("メモ")
        )
        self.notes_edit = QPlainTextEdit(
            item.get(
                "notes",
                "",
            )
        )
        self.notes_edit.setMinimumHeight(
            120
        )
        layout.addWidget(
            self.notes_edit,
            1,
        )

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok
            | QDialogButtonBox.Cancel
        )
        buttons.accepted.connect(
            self.accept
        )
        buttons.rejected.connect(
            self.reject
        )
        layout.addWidget(
            buttons
        )

    def _related_chat_contains(
        self,
        value,
    ):
        value = (value or "").strip()

        for row in range(
            self.related_chat_list.count()
        ):
            if (
                self.related_chat_list.item(
                    row
                ).text().strip()
                == value
            ):
                return True

        return False

    def _remove_related_chat_value(
        self,
        value,
    ):
        value = (value or "").strip()

        for row in reversed(
            range(
                self.related_chat_list.count()
            )
        ):
            if (
                self.related_chat_list.item(
                    row
                ).text().strip()
                == value
            ):
                self.related_chat_list.takeItem(
                    row
                )

    def value(self):
        tags = [
            x.strip()
            for x in self.tags_edit.text().split(",")
            if x.strip()
        ]

        sequence = [
            line.strip()
            for line in self.sequence_edit.toPlainText().splitlines()
            if line.strip()
        ]

        primary_chat_url = (
            self.chat_url_edit.text().strip()
        )

        chat_urls = []
        if primary_chat_url:
            chat_urls.append(
                primary_chat_url
            )

        for row in range(
            self.related_chat_list.count()
        ):
            value = (
                self.related_chat_list.item(
                    row
                ).text().strip()
            )
            if (
                value
                and value not in chat_urls
            ):
                chat_urls.append(
                    value
                )

        # v0.10.0系の回帰バグ修正:
        # 関連チャット表示名を保持する辞書を作ってから返す。
        # ここが抜けていたため、プロジェクトの追加・編集・
        # 固定チャットからのプロジェクト化が保存時に
        # NameErrorで停止していた。
        chat_titles = {
            url: str(title).strip()
            for url, title in self.initial_chat_titles.items()
            if (
                url in chat_urls
                and str(title).strip()
            )
        }

        return {
            "name": self.name_edit.text().strip(),
            "status": self.status_combo.currentData(),
            "next_action": self.next_action_edit.text().strip(),
            "progress": self.progress_spin.value(),
            "chat_url": (
                chat_urls[0]
                if chat_urls
                else ""
            ),
            "chat_urls": chat_urls,
            "chat_titles": chat_titles,
            "local_path": self.local_path_edit.text().strip(),
            "workspace_path": self.local_path_edit.text().strip(),
            "tags": tags,
            "favorite": self.favorite_check.isChecked(),
            "automation_mode": self.automation_mode_combo.currentData(),
            "default_prompt": self.prompt_edit.toPlainText().strip(),
            "prompt_sequence": sequence,
            "handoff_bootstrap_prompt": (
                self.handoff_bootstrap_edit.toPlainText().strip()
            ),
            "handoff_rule": (
                self.handoff_rule_edit.toPlainText().strip()
            ),
            "repeat_count": self.repeat_spin.value(),
            "stable_seconds": self.stable_spin.value(),
            "cooldown_seconds": self.cooldown_spin.value(),
            "timeout_minutes": self.timeout_spin.value(),
            "auto_recover": self.auto_recover_check.isChecked(),
            "max_retries": self.max_retries_spin.value(),
            "retry_delay_seconds": self.retry_delay_spin.value(),
            "no_activity_seconds": self.no_activity_spin.value(),
            "notes": self.notes_edit.toPlainText().strip(),
        }


class PersonDialog(QDialog):
    def __init__(
        self,
        parent=None,
        item=None,
    ):
        super().__init__(parent)
        self.setWindowTitle(
            "人物プロフィール"
        )
        self.resize(560, 620)
        item = item or {}

        layout = QFormLayout(self)

        self.name_edit = QLineEdit(
            item.get("name", "")
        )
        self.relation_edit = QLineEdit(
            item.get(
                "relation",
                "",
            )
        )
        self.likes_edit = QLineEdit(
            item.get(
                "likes",
                "",
            )
        )
        self.dislikes_edit = QLineEdit(
            item.get(
                "dislikes",
                "",
            )
        )
        self.tags_edit = QLineEdit(
            ", ".join(
                item.get("tags", [])
            )
        )
        self.favorite_check = QCheckBox(
            "お気に入り"
        )
        self.favorite_check.setChecked(
            bool(
                item.get(
                    "favorite",
                    False,
                )
            )
        )

        self.impression_edit = QPlainTextEdit(
            item.get(
                "impression",
                "",
            )
        )
        self.facts_edit = QPlainTextEdit(
            item.get(
                "facts",
                "",
            )
        )
        self.notes_edit = QPlainTextEdit(
            item.get(
                "notes",
                "",
            )
        )

        for widget in (
            self.impression_edit,
            self.facts_edit,
            self.notes_edit,
        ):
            widget.setMaximumHeight(120)

        layout.addRow(
            "名前",
            self.name_edit,
        )
        layout.addRow(
            "関係",
            self.relation_edit,
        )
        layout.addRow(
            "好き",
            self.likes_edit,
        )
        layout.addRow(
            "苦手",
            self.dislikes_edit,
        )
        layout.addRow(
            "タグ",
            self.tags_edit,
        )
        layout.addRow(
            "",
            self.favorite_check,
        )
        layout.addRow(
            "自分から見た印象",
            self.impression_edit,
        )
        layout.addRow(
            "事実メモ",
            self.facts_edit,
        )
        layout.addRow(
            "その他メモ",
            self.notes_edit,
        )

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok
            | QDialogButtonBox.Cancel
        )
        buttons.accepted.connect(
            self.accept
        )
        buttons.rejected.connect(
            self.reject
        )
        layout.addRow(buttons)

    def value(self):
        tags = [
            x.strip()
            for x in self.tags_edit.text().split(",")
            if x.strip()
        ]

        return {
            "name": self.name_edit.text().strip(),
            "relation": self.relation_edit.text().strip(),
            "likes": self.likes_edit.text().strip(),
            "dislikes": self.dislikes_edit.text().strip(),
            "tags": tags,
            "favorite": self.favorite_check.isChecked(),
            "impression": self.impression_edit.toPlainText().strip(),
            "facts": self.facts_edit.toPlainText().strip(),
            "notes": self.notes_edit.toPlainText().strip(),
        }


class PersonEventDialog(QDialog):
    def __init__(
        self,
        parent=None,
        event=None,
    ):
        super().__init__(parent)
        self.setWindowTitle(
            "人物の出来事"
        )
        self.resize(520, 460)
        event = event or {}

        layout = QFormLayout(self)

        self.date_edit = QLineEdit(
            event.get(
                "date",
                date.today().isoformat(),
            )
        )
        self.title_edit = QLineEdit(
            event.get(
                "title",
                "",
            )
        )
        self.details_edit = QPlainTextEdit(
            event.get(
                "details",
                "",
            )
        )
        self.impression_change_edit = QPlainTextEdit(
            event.get(
                "impression_change",
                "",
            )
        )

        self.details_edit.setMinimumHeight(
            120
        )
        self.impression_change_edit.setMaximumHeight(
            100
        )

        layout.addRow(
            "日付",
            self.date_edit,
        )
        layout.addRow(
            "出来事",
            self.title_edit,
        )
        layout.addRow(
            "詳細",
            self.details_edit,
        )
        layout.addRow(
            "印象の変化",
            self.impression_change_edit,
        )

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok
            | QDialogButtonBox.Cancel
        )
        buttons.accepted.connect(
            self.accept
        )
        buttons.rejected.connect(
            self.reject
        )
        layout.addRow(buttons)

    def value(self):
        return {
            "date": self.date_edit.text().strip(),
            "title": self.title_edit.text().strip(),
            "details": self.details_edit.toPlainText().strip(),
            "impression_change": (
                self.impression_change_edit.toPlainText().strip()
            ),
        }


class ControlPanel(QWidget):
    start_requested = Signal(dict)
    stop_requested = Signal()
    pause_requested = Signal()
    resume_requested = Signal()
    send_once_requested = Signal(str)
    diagnose_requested = Signal()
    handoff_debug_requested = Signal()

    reload_requested = Signal()
    back_requested = Signal()
    forward_requested = Signal()
    home_requested = Signal()

    open_url_requested = Signal(str)
    open_external_url_requested = Signal(str)
    open_local_path_requested = Signal(str)
    load_prompt_requested = Signal(str)
    load_sequence_requested = Signal(list)
    capture_current_chat_requested = Signal()
    capture_current_project_requested = Signal()

    export_backup_requested = Signal()
    import_backup_requested = Signal()
    open_backup_folder_requested = Signal()

    def __init__(
        self,
        preset_manager,
        chat_manager,
        project_manager,
        memo_manager,
        people_manager,
        parent=None,
    ):
        super().__init__(parent)

        self.preset_manager = preset_manager
        self.chat_manager = chat_manager
        self.project_manager = project_manager
        self.memo_manager = memo_manager
        self.people_manager = people_manager

        self.search_results = []
        self._refreshing_projects = False
        self._refreshing_chats = False
        self.current_page_url = ""
        self.current_page_title = ""
        self.activity_history_manager = None
        self._project_file_cache = []
        self._project_history_cache = []

        self.setMinimumWidth(380)
        self.setMaximumWidth(720)

        main = QVBoxLayout(self)

        control_header = QHBoxLayout()
        control_title = QLabel(
            "<b>チャッピーコントロール</b>　"
            "<small>F8: 停止 / Ctrl+K: 横断検索</small>"
        )
        control_header.addWidget(control_title, 1)

        self.notify_answer_check = QCheckBox(
            "回答完了で通知音",
            self,
        )
        self.notify_answer_check.setToolTip(
            "現在のチャットで、新しいメッセージを送った後の回答が完了した時だけ通知音を鳴らします。"
        )

        # Settings-owned persistent widgets.
        # Create these exactly once with ControlPanel ownership.
        # Do not create them inside a temporary/hidden Debug group and
        # then move them between layouts; PySide6 can otherwise leave a
        # wrapper whose underlying C++ widget was already deleted.
        self.recovery_auto_retry_timeout_check = QCheckBox(
            "配信タイムアウトを常に自動復旧",
            self,
        )
        self.recovery_auto_retry_timeout_check.setChecked(
            True
        )

        self.recovery_auto_continue_interrupted_check = QCheckBox(
            "接続中断が続いたら常に「続けて」を自動送信",
            self,
        )
        self.recovery_auto_continue_interrupted_check.setChecked(
            True
        )

        self.recovery_interrupted_delay_spin = QSpinBox(
            self
        )
        self.recovery_interrupted_delay_spin.setRange(
            3,
            60,
        )
        self.recovery_interrupted_delay_spin.setValue(
            8
        )
        self.recovery_interrupted_delay_spin.setSuffix(
            " 秒"
        )

        # Notification setting is shown in the Settings tab.
        main.addLayout(control_header)

        nav = QHBoxLayout()
        self.back_btn = QPushButton("←")
        self.forward_btn = QPushButton("→")
        self.reload_btn = QPushButton("再読み込み")
        self.home_btn = QPushButton("ChatGPTホーム")

        for button in (
            self.back_btn,
            self.forward_btn,
            self.reload_btn,
            self.home_btn,
        ):
            nav.addWidget(button)

        main.addLayout(nav)

        self.tabs = QTabWidget()
        main.addWidget(
            self.tabs,
            1,
        )

        self._build_search_tab()
        self._build_auto_tab()
        self._build_chats_tab()
        self._build_projects_tab()
        self._build_people_tab()
        self._build_memo_tab()
        self._build_preset_tab()
        self._build_backup_tab()
        self._build_diagnostics_tab()
        self._build_help_tab()
        self._build_debug_tab()
        self._build_dashboard_tab()
        self._build_self_development_tab()
        self._build_settings_tab()

        # Visible tabs are ordered by name, not by construction index.
        # Home is always first and Debug is always the last visible tab.
        self._configure_main_tabs()

        self._wire()
        self.refresh_all()

        if hasattr(
            self,
            "home_tab",
        ):
            self.tabs.setCurrentWidget(
                self.home_tab
            )

    # ------------------------------------------------------------
    # Search
    # ------------------------------------------------------------
    def _build_search_tab(self):
        # Search used to occupy a main tab. Keep one persistent non-modal
        # window instead, so Home can open search without stealing tab space.
        self.search_window = QDialog(
            self
        )
        self.search_window.setWindowTitle(
            "Chappy Hub 横断検索"
        )
        self.search_window.setModal(
            False
        )
        self.search_window.setAttribute(
            Qt.WA_DeleteOnClose,
            False,
        )
        self.search_window.resize(
            720,
            560,
        )

        window_layout = QVBoxLayout(
            self.search_window
        )

        title = QLabel(
            "<b>固定チャット・プロジェクト横断検索</b>"
        )
        window_layout.addWidget(
            title
        )

        search_top = QHBoxLayout()

        self.global_search = QLineEdit()
        self.global_search.setPlaceholderText(
            "固定チャット・プロジェクトをまとめて検索..."
        )
        search_top.addWidget(
            self.global_search,
            1,
        )

        self.search_type_combo = QComboBox()
        self.search_type_combo.addItem(
            "すべて",
            "all",
        )
        self.search_type_combo.addItem(
            "固定チャット",
            "chat",
        )
        self.search_type_combo.addItem(
            "プロジェクト",
            "project",
        )
        search_top.addWidget(
            self.search_type_combo
        )

        self.search_clear_btn = QPushButton(
            "クリア"
        )
        self.search_clear_btn.setToolTip(
            "検索文字を消して全件表示へ戻します。"
        )
        search_top.addWidget(
            self.search_clear_btn
        )

        window_layout.addLayout(
            search_top
        )

        search_hint = QLabel(
            "種類で絞り込み可能 / "
            "Enter: 選択中または先頭の結果を開く / "
            "Esc: 検索ウィンドウを閉じる"
        )
        search_hint.setWordWrap(
            True
        )
        window_layout.addWidget(
            search_hint
        )

        self.search_result_count_label = QLabel(
            "検索結果: 0件"
        )
        window_layout.addWidget(
            self.search_result_count_label
        )

        self.search_result_list = QListWidget()
        self.search_result_list.setAlternatingRowColors(
            True
        )

        self.global_search.installEventFilter(
            self
        )
        self.search_result_list.installEventFilter(
            self
        )

        window_layout.addWidget(
            self.search_result_list,
            1,
        )

        row = QHBoxLayout()
        self.search_open_btn = QPushButton(
            "開く"
        )
        self.search_copy_btn = QPushButton(
            "検索内容をコピー"
        )
        row.addWidget(
            self.search_open_btn
        )
        row.addWidget(
            self.search_copy_btn
        )
        window_layout.addLayout(
            row
        )

    def eventFilter(
        self,
        watched,
        event,
    ):
        if (
            event.type()
            == QEvent.KeyPress
            and watched
            in (
                getattr(
                    self,
                    "global_search",
                    None,
                ),
                getattr(
                    self,
                    "search_result_list",
                    None,
                ),
            )
        ):
            key = event.key()

            if key == Qt.Key_Escape:
                if hasattr(
                    self,
                    "search_window",
                ):
                    self.search_window.hide()
                return True

            if watched is getattr(
                self,
                "global_search",
                None,
            ):
                if (
                    key == Qt.Key_Down
                    and self.search_result_list.count() > 0
                ):
                    row = max(
                        0,
                        self.search_result_list.currentRow(),
                    )
                    self.search_result_list.setCurrentRow(
                        row
                    )
                    self.search_result_list.setFocus()
                    return True

                if (
                    key == Qt.Key_Up
                    and self.search_result_list.count() > 0
                ):
                    row = self.search_result_list.currentRow()

                    if row < 0:
                        row = (
                            self.search_result_list.count()
                            - 1
                        )

                    self.search_result_list.setCurrentRow(
                        row
                    )
                    self.search_result_list.setFocus()
                    return True

            elif watched is getattr(
                self,
                "search_result_list",
                None,
            ):
                if (
                    key == Qt.Key_Up
                    and self.search_result_list.currentRow() <= 0
                ):
                    self.global_search.setFocus()
                    self.global_search.selectAll()
                    return True

        return super().eventFilter(
            watched,
            event,
        )

    def open_search_window(
        self,
    ):
        self.refresh_global_search()

        if not self.search_window.isVisible():
            self.search_window.show()

        self.search_window.raise_()
        self.search_window.activateWindow()

        self.global_search.setFocus()
        self.global_search.selectAll()

    def _show_tab_by_name(
        self,
        label,
    ):
        for index in range(
            self.tabs.count()
        ):
            if (
                self.tabs.tabText(
                    index
                )
                == label
            ):
                self.tabs.setCurrentIndex(
                    index
                )
                return True

        return False

    def _configure_main_tabs(
        self,
    ):
        # Avoid numeric-index coupling. New tabs can be added later without
        # making an unrelated feature disappear or open the wrong page.
        visible_order = [
            "ホーム",
            "固定チャット",
            "プロジェクト",
            "自己開発",
            "設定",
            "デバッグ",
        ]

        bar = self.tabs.tabBar()

        for target_index, label in enumerate(
            visible_order
        ):
            current_index = -1

            for index in range(
                self.tabs.count()
            ):
                if (
                    self.tabs.tabText(
                        index
                    )
                    == label
                ):
                    current_index = index
                    break

            if current_index >= 0:
                bar.moveTab(
                    current_index,
                    target_index,
                )

        visible_labels = set(
            visible_order
        )

        for index in range(
            self.tabs.count()
        ):
            self.tabs.setTabVisible(
                index,
                self.tabs.tabText(
                    index
                )
                in visible_labels,
            )

    # ------------------------------------------------------------
    # Auto (legacy placeholder)
    # ------------------------------------------------------------
    def _build_auto_tab(self):
        # v0.07.0:
        # 自動継続UIは「プロジェクト」タブへ統合。
        # タブ位置互換のため内部タブだけ残し、UIでは非表示にする。
        tab = QWidget()
        layout = QVBoxLayout(tab)
        label = QLabel(
            "自動継続は「プロジェクト」へ統合されました。"
        )
        label.setWordWrap(True)
        layout.addWidget(label)
        layout.addStretch(1)
        self.tabs.addTab(
            tab,
            "自動継続",
        )

    # ------------------------------------------------------------
    # Chats
    # ------------------------------------------------------------
    def _build_chats_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)

        hint = QLabel(
            "フォルダごとに固定チャットを整理できます。"
            " ★は左のチェックで切替、右クリックでプロジェクト化できます。"
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.chat_list = ChatTreeWidget()
        self.chat_list.setHeaderLabels(
            ["固定チャット"]
        )
        self.chat_list.setRootIsDecorated(
            True
        )
        self.chat_list.setAlternatingRowColors(
            True
        )
        self.chat_list.setContextMenuPolicy(
            Qt.CustomContextMenu
        )
        self.chat_list.setDragEnabled(True)
        self.chat_list.setAcceptDrops(True)
        self.chat_list.setDropIndicatorShown(True)
        self.chat_list.setDragDropMode(
            QAbstractItemView.InternalMove
        )
        layout.addWidget(
            self.chat_list,
            1,
        )

        row1 = QHBoxLayout()

        self.chat_open_btn = QPushButton(
            "この画面で開く"
        )
        self.chat_external_btn = QPushButton(
            "通常ブラウザで開く"
        )

        row1.addWidget(
            self.chat_open_btn
        )
        row1.addWidget(
            self.chat_external_btn
        )
        layout.addLayout(
            row1
        )

        row2 = QHBoxLayout()

        self.chat_current_add_btn = QPushButton(
            "今開いているチャットを登録"
        )
        self.chat_current_add_btn.setToolTip(
            "現在開いているChatGPTチャットのURLを自動入力して登録します。"
        )
        self.chat_add_btn = QPushButton(
            "URLを手入力"
        )
        self.chat_edit_btn = QPushButton(
            "編集"
        )
        self.chat_delete_btn = QPushButton(
            "削除"
        )
        self.chat_add_folder_btn = QPushButton(
            "フォルダ追加"
        )

        for button in (
            self.chat_current_add_btn,
            self.chat_add_btn,
            self.chat_edit_btn,
            self.chat_delete_btn,
            self.chat_add_folder_btn,
        ):
            row2.addWidget(
                button
            )

        layout.addLayout(
            row2
        )

        self.tabs.addTab(
            tab,
            "固定チャット",
        )

    # ------------------------------------------------------------
    # Projects
    # ------------------------------------------------------------
    def _build_projects_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)

        top = QHBoxLayout()

        self.project_status_filter = QComboBox()
        self.project_status_filter.addItem(
            "すべて",
            None,
        )
        for status_key in VALID_STATUSES:
            self.project_status_filter.addItem(
                STATUS_LABELS.get(
                    status_key,
                    status_key,
                ),
                status_key,
            )

        self.project_favorites_only = QCheckBox(
            "★のみ"
        )

        top.addWidget(
            self.project_status_filter
        )
        top.addWidget(
            self.project_favorites_only
        )
        layout.addLayout(
            top
        )

        self.current_project_label = QLabel(
            "現在のプロジェクト：未登録"
        )
        self.current_project_label.setWordWrap(
            True
        )
        self.current_project_label.setStyleSheet(
            "font-weight: 600;"
        )
        layout.addWidget(
            self.current_project_label
        )

        self.current_workspace_label = QLabel(
            "作業フォルダ：—"
        )
        self.current_workspace_label.setWordWrap(
            True
        )
        self.current_workspace_label.setTextInteractionFlags(
            Qt.TextSelectableByMouse
        )
        layout.addWidget(
            self.current_workspace_label
        )

        current_actions = QHBoxLayout()
        self.current_project_open_chat_btn = QPushButton(
            "主チャット"
        )
        self.current_project_open_workspace_btn = QPushButton(
            "作業フォルダ"
        )
        self.current_project_copy_workspace_btn = QPushButton(
            "パスをコピー"
        )

        for button in (
            self.current_project_open_chat_btn,
            self.current_project_open_workspace_btn,
            self.current_project_copy_workspace_btn,
        ):
            current_actions.addWidget(
                button
            )

        layout.addLayout(
            current_actions
        )

        self.project_list = QListWidget()
        self.project_list.setAlternatingRowColors(
            True
        )
        self.project_list.setContextMenuPolicy(
            Qt.CustomContextMenu
        )
        layout.addWidget(
            self.project_list,
            1,
        )

        project_actions = QHBoxLayout()

        self.project_open_path_btn = QPushButton(
            "ファイル/フォルダ"
        )
        self.project_add_btn = QPushButton(
            "追加"
        )
        self.project_edit_btn = QPushButton(
            "編集"
        )
        self.project_delete_btn = QPushButton(
            "削除"
        )

        self.project_add_btn.setToolTip(
            "現在開いているChatGPTチャットのURLを自動で入れてプロジェクトを追加します。"
        )

        for button in (
            self.project_open_path_btn,
            self.project_add_btn,
            self.project_edit_btn,
            self.project_delete_btn,
        ):
            project_actions.addWidget(
                button
            )

        layout.addLayout(
            project_actions
        )

        self.project_detail_tabs = QTabWidget()
        self.project_detail_tabs.setMaximumHeight(
            245
        )

        # 概要
        overview_tab = QWidget()
        overview_layout = QVBoxLayout(
            overview_tab
        )
        overview_layout.setContentsMargins(
            4, 4, 4, 4
        )
        self.project_notes = QPlainTextEdit()
        self.project_notes.setReadOnly(
            True
        )
        overview_layout.addWidget(
            self.project_notes
        )
        self.project_detail_tabs.addTab(
            overview_tab,
            "概要",
        )

        # ファイル
        files_tab = QWidget()
        files_layout = QVBoxLayout(
            files_tab
        )
        files_layout.setContentsMargins(
            4, 4, 4, 4
        )

        files_actions = QHBoxLayout()
        self.project_files_refresh_btn = QPushButton(
            "更新"
        )
        self.project_files_open_folder_btn = QPushButton(
            "作業フォルダを開く"
        )
        files_actions.addWidget(
            self.project_files_refresh_btn
        )
        files_actions.addWidget(
            self.project_files_open_folder_btn
        )
        files_actions.addStretch(1)
        files_layout.addLayout(
            files_actions
        )

        file_filter_row = QHBoxLayout()

        self.project_file_search_edit = QLineEdit()
        self.project_file_search_edit.setPlaceholderText(
            "ファイル名 / パスで絞り込み"
        )

        self.project_file_type_combo = QComboBox()
        self.project_file_type_combo.addItem(
            "すべて",
            "all",
        )
        self.project_file_type_combo.addItem(
            "Blender",
            "blend",
        )
        self.project_file_type_combo.addItem(
            "Python",
            "python",
        )
        self.project_file_type_combo.addItem(
            "3Dデータ",
            "3d",
        )
        self.project_file_type_combo.addItem(
            "圧縮ファイル",
            "archive",
        )
        self.project_file_type_combo.addItem(
            "文書 / テキスト",
            "text",
        )
        self.project_file_type_combo.addItem(
            "画像",
            "image",
        )

        file_filter_row.addWidget(
            self.project_file_search_edit,
            1,
        )
        file_filter_row.addWidget(
            self.project_file_type_combo
        )
        files_layout.addLayout(
            file_filter_row
        )

        self.project_file_summary_label = QLabel(
            "0件"
        )
        files_layout.addWidget(
            self.project_file_summary_label
        )

        self.project_file_tree = QTreeWidget()
        self.project_file_tree.setHeaderLabels([
            "ファイル",
            "更新",
            "サイズ",
        ])
        self.project_file_tree.setAlternatingRowColors(
            True
        )
        self.project_file_tree.setRootIsDecorated(
            False
        )
        self.project_file_tree.setContextMenuPolicy(
            Qt.CustomContextMenu
        )
        files_layout.addWidget(
            self.project_file_tree,
            1,
        )
        self.project_detail_tabs.addTab(
            files_tab,
            "ファイル",
        )

        # 関連チャット
        chats_tab = QWidget()
        chats_layout = QVBoxLayout(
            chats_tab
        )
        chats_layout.setContentsMargins(
            4, 4, 4, 4
        )
        self.project_chat_summary_label = QLabel(
            "0件"
        )
        chats_layout.addWidget(
            self.project_chat_summary_label
        )

        self.project_chat_list = QListWidget()
        self.project_chat_list.setAlternatingRowColors(
            True
        )
        self.project_chat_list.setContextMenuPolicy(
            Qt.CustomContextMenu
        )
        chats_layout.addWidget(
            self.project_chat_list,
            1,
        )

        chat_actions = QHBoxLayout()
        self.project_open_selected_chat_btn = QPushButton(
            "選択チャットを開く"
        )
        self.project_add_current_chat_btn = QPushButton(
            "現在URLを追加"
        )
        self.project_remove_related_chat_btn = QPushButton(
            "選択を削除"
        )
        for button in (
            self.project_open_selected_chat_btn,
            self.project_add_current_chat_btn,
            self.project_remove_related_chat_btn,
        ):
            chat_actions.addWidget(
                button
            )
        chats_layout.addLayout(
            chat_actions
        )

        self.project_detail_tabs.addTab(
            chats_tab,
            "関連チャット",
        )

        # 履歴
        history_tab = QWidget()
        history_layout = QVBoxLayout(
            history_tab
        )
        history_layout.setContentsMargins(
            4, 4, 4, 4
        )
        history_actions = QHBoxLayout()
        self.project_history_refresh_btn = QPushButton(
            "更新"
        )
        history_actions.addWidget(
            self.project_history_refresh_btn
        )
        history_actions.addStretch(1)
        history_layout.addLayout(
            history_actions
        )

        history_filter_row = QHBoxLayout()

        self.project_history_search_edit = QLineEdit()
        self.project_history_search_edit.setPlaceholderText(
            "履歴を検索"
        )

        self.project_history_type_combo = QComboBox()
        self.project_history_type_combo.addItem(
            "すべて",
            "all",
        )
        self.project_history_type_combo.addItem(
            "ダウンロード",
            "download",
        )
        self.project_history_type_combo.addItem(
            "自動継続",
            "automation",
        )
        self.project_history_type_combo.addItem(
            "復旧",
            "recovery",
        )

        history_filter_row.addWidget(
            self.project_history_search_edit,
            1,
        )
        history_filter_row.addWidget(
            self.project_history_type_combo
        )
        history_layout.addLayout(
            history_filter_row
        )

        self.project_history_summary_label = QLabel(
            "0件"
        )
        history_layout.addWidget(
            self.project_history_summary_label
        )

        self.project_history_list = QListWidget()
        self.project_history_list.setAlternatingRowColors(
            True
        )
        history_layout.addWidget(
            self.project_history_list,
            1,
        )

        self.project_detail_tabs.addTab(
            history_tab,
            "履歴",
        )

        layout.addWidget(
            self.project_detail_tabs
        )

        download_row = QHBoxLayout()
        self.download_status_label = QLabel("ダウンロード: 待機中")
        self.download_progress = QProgressBar()
        self.download_progress.setRange(0, 100)
        self.download_progress.setValue(0)
        self.download_progress.setMaximumWidth(180)
        download_row.addWidget(self.download_status_label, 1)
        download_row.addWidget(self.download_progress)
        layout.addLayout(download_row)

        auto_group = QGroupBox(
            "選択中プロジェクトの自動継続"
        )
        auto_layout = QVBoxLayout(
            auto_group
        )

        mode_row = QHBoxLayout()
        mode_row.addWidget(
            QLabel("送信方法")
        )

        self.auto_mode_combo = QComboBox()
        self.auto_mode_combo.addItem(
            "同じ指示を繰り返す",
            "repeat",
        )
        self.auto_mode_combo.addItem(
            "指示を順番に送る",
            "sequence",
        )
        self.auto_mode_combo.addItem(
            "チャッピー引継ぎ",
            "handoff",
        )
        mode_row.addWidget(
            self.auto_mode_combo,
            1,
        )
        auto_layout.addLayout(
            mode_row
        )

        self.auto_input_stack = QStackedWidget()

        repeat_page = QWidget()
        repeat_layout = QVBoxLayout(
            repeat_page
        )
        repeat_layout.setContentsMargins(
            0, 0, 0, 0
        )
        self.prompt_edit = QPlainTextEdit()
        self.prompt_edit.setMaximumHeight(
            86
        )
        self.prompt_edit.setPlaceholderText(
            "例：続けてー！"
        )
        repeat_layout.addWidget(
            self.prompt_edit
        )
        self.auto_input_stack.addWidget(
            repeat_page
        )

        sequence_page = QWidget()
        sequence_layout = QVBoxLayout(
            sequence_page
        )
        sequence_layout.setContentsMargins(
            0, 0, 0, 0
        )
        self.sequence_edit = QPlainTextEdit()
        self.sequence_edit.setMaximumHeight(
            105
        )
        self.sequence_edit.setPlaceholderText(
            "1行 = 1回分\n"
            "問題点を整理して\n"
            "修正を実装して\n"
            "テストして"
        )
        sequence_layout.addWidget(
            self.sequence_edit
        )
        self.auto_input_stack.addWidget(
            sequence_page
        )

        handoff_page = QWidget()
        handoff_layout = QVBoxLayout(
            handoff_page
        )
        handoff_layout.setContentsMargins(
            0, 0, 0, 0
        )

        handoff_hint = QLabel(
            "回答末尾の <<<CHAPPY_NEXT>>> ～ "
            "<<<END_CHAPPY_NEXT>>> を次の指示として使います。"
        )
        handoff_hint.setWordWrap(
            True
        )
        handoff_layout.addWidget(
            handoff_hint
        )

        handoff_layout.addWidget(
            QLabel("引継ぎ開始指示")
        )
        self.handoff_bootstrap_edit = QPlainTextEdit()
        self.handoff_bootstrap_edit.setMaximumHeight(
            82
        )
        self.handoff_bootstrap_edit.setPlainText(
            'ここまでの作業状況を踏まえて、次に最も必要な作業を1段階進めてください。'
        )
        handoff_layout.addWidget(
            self.handoff_bootstrap_edit
        )

        handoff_layout.addWidget(
            QLabel("毎回自動で付ける引継ぎルール")
        )
        self.handoff_rule_edit = QPlainTextEdit()
        self.handoff_rule_edit.setMaximumHeight(
            135
        )
        self.handoff_rule_edit.setPlainText(
            'この作業を進めたあと、回答の最後に必ず、次にこの作業を担当するChatGPTへそのまま渡せる具体的な指示文を次の形式で1つだけ書いてください。\n<<<CHAPPY_NEXT>>>\nここに次のChatGPTへの具体的な指示\n<<<END_CHAPPY_NEXT>>>\n指示には、現在どこまで進んだか・未完了点・次に何をするかが分かる情報を含めてください。'
        )
        handoff_layout.addWidget(
            self.handoff_rule_edit
        )

        self.auto_input_stack.addWidget(
            handoff_page
        )

        auto_layout.addWidget(
            self.auto_input_stack
        )

        detail_row = QHBoxLayout()
        self.project_save_auto_btn = QPushButton(
            "この設定を保存"
        )
        detail_row.addStretch(1)
        detail_row.addWidget(
            self.project_save_auto_btn
        )
        auto_layout.addLayout(
            detail_row
        )

        self.auto_details_widget = QWidget()
        details_form = QFormLayout(
            self.auto_details_widget
        )
        details_form.setContentsMargins(
            0, 0, 0, 0
        )

        self.repeat_spin = QSpinBox()
        self.repeat_spin.setRange(
            1,
            50,
        )
        self.repeat_spin.setValue(
            3
        )

        self.stable_spin = QDoubleSpinBox()
        self.stable_spin.setRange(
            0.5,
            30.0,
        )
        self.stable_spin.setSingleStep(
            0.5
        )
        self.stable_spin.setValue(
            3.0
        )
        self.stable_spin.setSuffix(
            " 秒"
        )

        self.cooldown_spin = QDoubleSpinBox()
        self.cooldown_spin.setRange(
            0.5,
            30.0,
        )
        self.cooldown_spin.setSingleStep(
            0.5
        )
        self.cooldown_spin.setValue(
            2.0
        )
        self.cooldown_spin.setSuffix(
            " 秒"
        )

        self.timeout_spin = QSpinBox()
        self.timeout_spin.setRange(
            1,
            180,
        )
        self.timeout_spin.setValue(
            30
        )
        self.timeout_spin.setSuffix(
            " 分"
        )

        details_form.addRow(
            "最大回数",
            self.repeat_spin,
        )
        details_form.addRow(
            "終了安定待ち",
            self.stable_spin,
        )
        details_form.addRow(
            "送信後待機",
            self.cooldown_spin,
        )
        details_form.addRow(
            "タイムアウト",
            self.timeout_spin,
        )

        self.auto_recover_check = QCheckBox(
            "ChatGPT側の生成エラーを自動復旧"
        )
        self.auto_recover_check.setChecked(
            True
        )

        self.max_retries_spin = QSpinBox()
        self.max_retries_spin.setRange(
            0,
            10,
        )
        self.max_retries_spin.setValue(
            3
        )
        self.max_retries_spin.setSuffix(
            " 回"
        )

        self.retry_delay_spin = QDoubleSpinBox()
        self.retry_delay_spin.setRange(
            1.0,
            120.0,
        )
        self.retry_delay_spin.setSingleStep(
            1.0
        )
        self.retry_delay_spin.setValue(
            8.0
        )
        self.retry_delay_spin.setSuffix(
            " 秒"
        )

        self.no_activity_spin = QSpinBox()
        self.no_activity_spin.setRange(
            30,
            1800,
        )
        self.no_activity_spin.setValue(
            180
        )
        self.no_activity_spin.setSuffix(
            " 秒"
        )
        self.no_activity_spin.setToolTip(
            "生成中の回答内容がこの秒数変化しなければ、"
            "停止→再試行を試みます。長考を使う場合は長めがおすすめです。"
        )

        details_form.addRow(
            "エラー復旧",
            self.auto_recover_check,
        )
        details_form.addRow(
            "再試行上限",
            self.max_retries_spin,
        )
        details_form.addRow(
            "再試行まで",
            self.retry_delay_spin,
        )
        details_form.addRow(
            "無反応判定",
            self.no_activity_spin,
        )

        self.auto_details_widget.setVisible(
            True
        )
        # Detailed automation controls are displayed in Settings.

        status_row = QHBoxLayout()
        self.progress_label = QLabel(
            "現在：0 / 0"
        )
        self.status_label = QLabel(
            "状態：待機"
        )
        self.status_label.setWordWrap(
            True
        )
        status_row.addWidget(
            self.progress_label
        )
        status_row.addWidget(
            self.status_label,
            1,
        )
        auto_layout.addLayout(
            status_row
        )

        run_row = QHBoxLayout()

        self.start_btn = QPushButton(
            "▶ 開始"
        )
        self.pause_btn = QPushButton(
            "Ⅱ 一時停止"
        )
        self.resume_btn = QPushButton(
            "▷ 再開"
        )
        self.stop_btn = QPushButton(
            "■ 停止"
        )

        self.pause_btn.setEnabled(
            False
        )
        self.resume_btn.setEnabled(
            False
        )
        self.stop_btn.setEnabled(
            False
        )

        for button in (
            self.start_btn,
            self.pause_btn,
            self.resume_btn,
            self.stop_btn,
        ):
            run_row.addWidget(
                button
            )

        auto_layout.addLayout(
            run_row
        )

        self.send_once_btn = QPushButton(
            "今の指示を1回だけ送信"
        )
        auto_layout.addWidget(
            self.send_once_btn
        )

        layout.addWidget(
            auto_group
        )

        self.tabs.addTab(
            tab,
            "プロジェクト",
        )

    # ------------------------------------------------------------
    # People
    # ------------------------------------------------------------
    def _build_people_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)

        top = QHBoxLayout()

        self.people_filter = QLineEdit()
        self.people_filter.setPlaceholderText(
            "人物名・印象・好み・出来事で絞り込み"
        )

        self.people_favorites_only = QCheckBox(
            "★のみ"
        )

        top.addWidget(
            self.people_filter,
            1,
        )
        top.addWidget(
            self.people_favorites_only
        )
        layout.addLayout(
            top
        )

        self.people_list = QListWidget()
        self.people_list.setAlternatingRowColors(
            True
        )
        layout.addWidget(
            self.people_list,
            1,
        )

        row1 = QHBoxLayout()

        self.people_add_btn = QPushButton(
            "追加"
        )
        self.people_edit_btn = QPushButton(
            "編集"
        )
        self.people_favorite_btn = QPushButton(
            "★切替"
        )
        self.people_delete_btn = QPushButton(
            "削除"
        )

        for button in (
            self.people_add_btn,
            self.people_edit_btn,
            self.people_favorite_btn,
            self.people_delete_btn,
        ):
            row1.addWidget(
                button
            )

        layout.addLayout(
            row1
        )

        self.people_detail = QPlainTextEdit()
        self.people_detail.setReadOnly(
            True
        )
        self.people_detail.setMaximumHeight(
            150
        )
        layout.addWidget(
            self.people_detail
        )

        layout.addWidget(
            QLabel(
                "出来事履歴"
            )
        )

        self.people_event_list = QListWidget()
        self.people_event_list.setAlternatingRowColors(
            True
        )
        layout.addWidget(
            self.people_event_list,
            1,
        )

        row2 = QHBoxLayout()

        self.person_event_add_btn = QPushButton(
            "出来事追加"
        )
        self.person_event_edit_btn = QPushButton(
            "編集"
        )
        self.person_event_delete_btn = QPushButton(
            "削除"
        )

        for button in (
            self.person_event_add_btn,
            self.person_event_edit_btn,
            self.person_event_delete_btn,
        ):
            row2.addWidget(
                button
            )

        layout.addLayout(
            row2
        )

        self.people_copy_btn = QPushButton(
            "人物プロフィール＋出来事をコピー"
        )
        layout.addWidget(
            self.people_copy_btn
        )

        self.tabs.addTab(
            tab,
            "人物",
        )

    # ------------------------------------------------------------
    # Memo
    # ------------------------------------------------------------
    def _build_memo_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)

        top = QHBoxLayout()

        self.memo_category = QComboBox()
        self.memo_category.addItems(
            DEFAULT_CATEGORIES
        )
        self.memo_add_btn = QPushButton(
            "追加"
        )

        top.addWidget(
            self.memo_category
        )
        top.addWidget(
            self.memo_add_btn
        )
        layout.addLayout(
            top
        )

        self.memo_text = QPlainTextEdit()
        self.memo_text.setPlaceholderText(
            "とりあえずここへ。整理は後でOK。"
        )
        self.memo_text.setMaximumHeight(
            100
        )
        layout.addWidget(
            self.memo_text
        )

        self.memo_filter = QComboBox()
        self.memo_filter.addItem(
            "すべて"
        )
        self.memo_filter.addItems(
            DEFAULT_CATEGORIES
        )
        layout.addWidget(
            self.memo_filter
        )

        self.memo_list = QListWidget()
        self.memo_list.setAlternatingRowColors(
            True
        )
        layout.addWidget(
            self.memo_list,
            1,
        )

        actions = QHBoxLayout()

        self.memo_copy_btn = QPushButton(
            "コピー"
        )
        self.memo_edit_btn = QPushButton(
            "編集"
        )
        self.memo_delete_btn = QPushButton(
            "削除"
        )

        for button in (
            self.memo_copy_btn,
            self.memo_edit_btn,
            self.memo_delete_btn,
        ):
            actions.addWidget(
                button
            )

        layout.addLayout(
            actions
        )

        self.tabs.addTab(
            tab,
            "メモ",
        )



    # ------------------------------------------------------------
    # 使い方
    # ------------------------------------------------------------

    # ------------------------------------------------------------
    # Dashboard
    # ------------------------------------------------------------



    # ------------------------------------------------------------
    # Preset
    # ------------------------------------------------------------
    def _build_preset_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)

        self.preset_combo = QComboBox()
        layout.addWidget(
            self.preset_combo
        )

        row = QHBoxLayout()

        self.load_preset_btn = QPushButton(
            "読込"
        )
        self.add_preset_btn = QPushButton(
            "追加/更新"
        )
        self.delete_preset_btn = QPushButton(
            "削除"
        )

        for button in (
            self.load_preset_btn,
            self.add_preset_btn,
            self.delete_preset_btn,
        ):
            row.addWidget(
                button
            )

        layout.addLayout(
            row
        )
        layout.addStretch(
            1
        )

        self.tabs.addTab(
            tab,
            "定型文",
        )



    # ------------------------------------------------------------
    # 使い方
    # ------------------------------------------------------------

    # ------------------------------------------------------------
    # Debug Center
    # ------------------------------------------------------------
    def _build_debug_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)

        title = QLabel("<b>ChatGPT操作デバッグ</b>")
        layout.addWidget(title)

        note = QLabel(
            "「次のステップ」を押すたびに1段階だけ実行します。"
            " 検出・実マウス・Qtイベントを別々に確認できます。"
        )
        note.setWordWrap(True)
        layout.addWidget(note)

        timeout_group = QGroupBox("1. 配信タイムアウト → 再試行")
        timeout_layout = QVBoxLayout(timeout_group)

        self.timeout_debug_label = QLabel(
            "タイムアウト: Step 0 / 待機中"
        )
        self.timeout_debug_label.setWordWrap(True)
        timeout_layout.addWidget(self.timeout_debug_label)

        timeout_row = QHBoxLayout()
        self.timeout_debug_next_btn = QPushButton("次のステップ")
        self.timeout_debug_reset_btn = QPushButton("リセット")
        timeout_row.addWidget(self.timeout_debug_next_btn)
        timeout_row.addWidget(self.timeout_debug_reset_btn)
        timeout_layout.addLayout(timeout_row)
        layout.addWidget(timeout_group)

        interrupted_group = QGroupBox("2. 接続中断 → 「続けて」")
        interrupted_layout = QVBoxLayout(interrupted_group)

        self.interrupted_debug_label = QLabel(
            "接続中断: Step 0 / 待機中"
        )
        self.interrupted_debug_label.setWordWrap(True)
        interrupted_layout.addWidget(
            self.interrupted_debug_label
        )

        interrupted_row = QHBoxLayout()
        self.interrupted_debug_next_btn = QPushButton("次のステップ")
        self.interrupted_debug_reset_btn = QPushButton("リセット")
        interrupted_row.addWidget(
            self.interrupted_debug_next_btn
        )
        interrupted_row.addWidget(
            self.interrupted_debug_reset_btn
        )
        interrupted_layout.addLayout(interrupted_row)
        layout.addWidget(interrupted_group)

        handoff_group = QGroupBox(
            "3. チャッピー引継ぎ抽出"
        )
        handoff_layout = QVBoxLayout(
            handoff_group
        )

        self.handoff_debug_label = QLabel(
            "引継ぎ抽出: 待機中"
        )
        self.handoff_debug_label.setWordWrap(
            True
        )
        handoff_layout.addWidget(
            self.handoff_debug_label
        )

        self.handoff_debug_preview = QPlainTextEdit()
        self.handoff_debug_preview.setReadOnly(
            True
        )
        self.handoff_debug_preview.setMaximumHeight(
            120
        )
        self.handoff_debug_preview.setPlaceholderText(
            "<<<CHAPPY_NEXT>>> の中身がここへ表示されます"
        )
        handoff_layout.addWidget(
            self.handoff_debug_preview
        )

        handoff_row = QHBoxLayout()
        self.handoff_debug_test_btn = QPushButton(
            "抽出テスト"
        )
        self.handoff_debug_copy_btn = QPushButton(
            "抽出結果をコピー"
        )
        handoff_row.addWidget(
            self.handoff_debug_test_btn
        )
        handoff_row.addWidget(
            self.handoff_debug_copy_btn
        )
        handoff_layout.addLayout(
            handoff_row
        )

        layout.addWidget(
            handoff_group
        )

        diagnostics_group = QGroupBox(
            "4. ChatGPT画面診断"
        )
        diagnostics_layout = QVBoxLayout(
            diagnostics_group
        )

        diagnostics_note = QLabel(
            "回答完了判定・最新回答ターン・Python添付認識を中心に診断します。"
            "巨大なページDOM全文ではなく、必要な範囲だけ表示します。"
        )
        diagnostics_note.setWordWrap(
            True
        )
        diagnostics_layout.addWidget(
            diagnostics_note
        )

        self.diagnostics_edit.setMaximumHeight(
            320
        )
        diagnostics_layout.addWidget(
            self.composer_capture_label
        )
        diagnostics_layout.addWidget(
            self.diagnose_btn
        )
        diagnostics_layout.addWidget(
            self.diagnostics_edit
        )
        diagnostics_layout.addWidget(
            self.copy_diagnostics_btn
        )
        offline_test_btn = QPushButton("オフライン操作テストを開く")
        offline_test_btn.clicked.connect(self._open_offline_interaction_lab)
        diagnostics_layout.addWidget(offline_test_btn)
        codex_probe_btn = QPushButton("公式Codex接続テストを開く")
        codex_probe_btn.clicked.connect(self._open_codex_probe)
        diagnostics_layout.addWidget(codex_probe_btn)
        layout.addWidget(
            diagnostics_group
        )
        self.debug_diagnostics_group = (
            diagnostics_group
        )

        layout.addStretch(1)

        self.tabs.addTab(tab, "デバッグ")

    def _open_codex_probe(self):
        from app.codex_probe_dialog import CodexProbeDialog
        dialog = CodexProbeDialog(self)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    def _open_offline_interaction_lab(self):
        from app.browser.offline_interaction import OfflineInteractionDialog
        dialog = OfflineInteractionDialog(self)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    def set_timeout_debug_status(self, text):
        self.timeout_debug_label.setText(
            "タイムアウト: " + str(text)
        )

    def set_interrupted_debug_status(self, text):
        self.interrupted_debug_label.setText(
            "接続中断: " + str(text)
        )

    def set_handoff_debug_result(
        self,
        result,
    ):
        result = (
            result
            if isinstance(
                result,
                dict,
            )
            else {}
        )

        if not result.get(
            "ok"
        ):
            self.handoff_debug_label.setText(
                "引継ぎ抽出: エラー / "
                + str(
                    result.get(
                        "error",
                        "不明",
                    )
                )
            )
            self.handoff_debug_preview.clear()
            return

        if not result.get(
            "found"
        ):
            self.handoff_debug_label.setText(
                "引継ぎ抽出: マーカー未検出 / "
                + str(
                    result.get(
                        "reason",
                        "",
                    )
                )
            )
            self.handoff_debug_preview.clear()
            return

        prompt = str(
            result.get(
                "prompt",
                "",
            )
        )

        self.handoff_debug_label.setText(
            "引継ぎ抽出: PASS / "
            + str(
                len(
                    prompt
                )
            )
            + " 文字"
        )
        self.handoff_debug_preview.setPlainText(
            prompt
        )

    def recovery_auto_retry_timeout(self):
        return self.recovery_auto_retry_timeout_check.isChecked()

    def recovery_auto_continue_interrupted(self):
        return self.recovery_auto_continue_interrupted_check.isChecked()

    def recovery_interrupted_delay_seconds(self):
        return int(
            self.recovery_interrupted_delay_spin.value()
        )

    def set_recovery_auto_retry_timeout(self, enabled):
        self.recovery_auto_retry_timeout_check.setChecked(
            bool(enabled)
        )

    def set_recovery_auto_continue_interrupted(self, enabled):
        self.recovery_auto_continue_interrupted_check.setChecked(
            bool(enabled)
        )

    def set_recovery_interrupted_delay_seconds(self, value):
        self.recovery_interrupted_delay_spin.setValue(
            max(
                3,
                min(
                    60,
                    int(value),
                ),
            )
        )

    def _make_home_group(self, title, expanded=False):
        group = QGroupBox(title)
        group.setCheckable(True)
        group.setChecked(bool(expanded))

        outer = QVBoxLayout(group)
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(4, 4, 4, 4)
        outer.addWidget(content)

        content.setVisible(bool(expanded))
        group.toggled.connect(content.setVisible)
        return group, content_layout

    # ------------------------------------------------------------
    # Dashboard
    # ------------------------------------------------------------
    def _build_dashboard_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)

        header = QHBoxLayout()
        title = QLabel("<b>チャッピーHub ホーム</b>")
        self.dashboard_refresh_btn = QPushButton("更新")
        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(self.dashboard_refresh_btn)
        layout.addLayout(header)

        layout.addWidget(QLabel("作業中のプロジェクト"))
        self.dashboard_projects = QListWidget()
        self.dashboard_projects.setMaximumHeight(150)
        layout.addWidget(self.dashboard_projects)

        layout.addWidget(QLabel("次にやること"))
        self.dashboard_next_actions = QListWidget()
        self.dashboard_next_actions.setMaximumHeight(105)
        layout.addWidget(self.dashboard_next_actions)

        quick = QHBoxLayout()
        self.dashboard_search_btn = QPushButton("検索")
        self.dashboard_auto_btn = QPushButton("自動継続")
        self.dashboard_projects_btn = QPushButton("プロジェクト")
        for button in (
            self.dashboard_search_btn,
            self.dashboard_auto_btn,
            self.dashboard_projects_btn,
        ):
            quick.addWidget(button)
        layout.addLayout(quick)

        selfdev_group, selfdev_layout = self._make_home_group(
            "自己開発モード（実験）",
            expanded=True,
        )
        self.home_selfdev_group = selfdev_group

        self.self_dev_enabled_check = QCheckBox(
            "自己開発モードを有効にする"
        )
        self.self_dev_enabled_check.setToolTip(
            "現在のチャットで生成されたPython更新ファイルを自動取得・検査・適用し、"
            "正常起動を確認できた場合だけ次の改善指示を送ります。"
        )
        selfdev_layout.addWidget(
            self.self_dev_enabled_check
        )

        limits_row = QHBoxLayout()
        limits_row.addWidget(
            QLabel("最大改善回数")
        )
        self.self_dev_max_cycles_spin = QSpinBox()
        self.self_dev_max_cycles_spin.setRange(
            1,
            10,
        )
        self.self_dev_max_cycles_spin.setValue(
            3
        )
        limits_row.addWidget(
            self.self_dev_max_cycles_spin
        )

        self.self_dev_allow_new_files_check = QCheckBox(
            "新規.py追加を許可"
        )
        self.self_dev_allow_new_files_check.setChecked(
            False
        )
        limits_row.addWidget(
            self.self_dev_allow_new_files_check
        )
        limits_row.addStretch(
            1
        )
        selfdev_layout.addLayout(
            limits_row
        )

        self.self_dev_continue_prompt = QPlainTextEdit()
        self.self_dev_continue_prompt.setMaximumHeight(
            92
        )
        self.self_dev_continue_prompt.setPlaceholderText(
            "更新成功後に自動送信する指示"
        )
        self.self_dev_continue_prompt.setPlainText(
            "続けてChappy Hubを改善して。"
            "1回につき改善点を1〜2個に絞って、"
            "変更したPythonファイルをダウンロード可能なファイルとして出力して。"
            "各ファイル先頭に "
            "# CHAPPY_HUB_TARGET: 対象パス と "
            "# CHAPPY_HUB_RESTART: true を付けて、"
            "既存機能を壊していないか確認してから出力して。"
        )
        selfdev_layout.addWidget(
            self.self_dev_continue_prompt
        )

        overview_box = QGroupBox(
            "自己開発の現在状態"
        )
        overview_layout = QVBoxLayout(
            overview_box
        )

        self.self_dev_phase_label = QLabel(
            "● 停止中"
        )
        self.self_dev_phase_label.setWordWrap(
            True
        )
        self.self_dev_phase_label.setStyleSheet(
            "font-size: 15px; font-weight: 700; "
            "padding: 7px; border: 1px solid #777; "
            "border-radius: 6px;"
        )
        overview_layout.addWidget(
            self.self_dev_phase_label
        )

        self.self_dev_progress_label = QLabel(
            "改善回数: 0 / 3"
        )
        self.self_dev_progress_label.setWordWrap(
            True
        )
        overview_layout.addWidget(
            self.self_dev_progress_label
        )

        self.self_dev_target_label = QLabel(
            "自己開発対象: 未設定"
        )
        self.self_dev_target_label.setWordWrap(
            True
        )
        self.self_dev_target_label.setTextInteractionFlags(
            Qt.TextSelectableByMouse
        )
        overview_layout.addWidget(
            self.self_dev_target_label
        )

        self.self_dev_page_match_label = QLabel(
            "現在ページ: 対象未設定"
        )
        self.self_dev_page_match_label.setWordWrap(
            True
        )
        overview_layout.addWidget(
            self.self_dev_page_match_label
        )

        self.self_dev_heartbeat_label = QLabel(
            "監視ハートビート: 停止中"
        )
        self.self_dev_heartbeat_label.setWordWrap(
            True
        )
        overview_layout.addWidget(
            self.self_dev_heartbeat_label
        )

        self.self_dev_bind_current_btn = QPushButton(
            "このチャットを自己開発対象にする"
        )
        self.self_dev_bind_current_btn.setToolTip(
            "現在開いているChatGPTチャットのURLとタイトルを、"
            "自己開発対象として保存します。"
        )
        # Target binding action is intentionally kept out of Home.
        # It is placed in the dedicated Self Development tab.

        self.self_dev_last_activity_label = QLabel(
            "最終動作: まだありません"
        )
        self.self_dev_last_activity_label.setWordWrap(
            True
        )
        overview_layout.addWidget(
            self.self_dev_last_activity_label
        )

        self.self_dev_status_label = QLabel(
            "詳細: 停止中"
        )
        self.self_dev_status_label.setWordWrap(
            True
        )
        overview_layout.addWidget(
            self.self_dev_status_label
        )

        selfdev_layout.addWidget(
            overview_box
        )

        safety_note = QLabel(
            "安全策: Python限定 / 最大6ファイル・各2MB / 適用前バックアップ / "
            "起動確認失敗時は自動ロールバック。requirements変更やファイル削除は行いません。"
        )
        safety_note.setWordWrap(
            True
        )
        selfdev_layout.addWidget(
            safety_note
        )

        layout.addWidget(
            selfdev_group
        )

        backup_group, backup_layout = self._make_home_group(
            "バックアップ",
            expanded=False,
        )
        backup_note = QLabel(
            "設定・固定チャット・プロジェクト等をZIPへ保存・復元します。"
        )
        backup_note.setWordWrap(True)
        backup_layout.addWidget(backup_note)
        backup_layout.addWidget(self.export_backup_btn)
        backup_layout.addWidget(self.import_backup_btn)
        backup_layout.addWidget(self.open_backup_folder_btn)
        layout.addWidget(backup_group)

        help_group, help_layout = self._make_home_group(
            "使い方",
            expanded=False,
        )
        self.help_text.setMaximumHeight(220)
        help_layout.addWidget(self.help_text)
        layout.addWidget(help_group)

        layout.addStretch(1)
        self.home_tab = tab
        self.tabs.addTab(tab, "ホーム")

    # ------------------------------------------------------------
    # Self Development
    # ------------------------------------------------------------
    def _build_self_development_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)

        title = QLabel(
            "<b>自己開発モード</b>"
        )
        layout.addWidget(
            title
        )

        note = QLabel(
            "現在のChatGPTチャットを自己開発対象にして、"
            "最新のCHAPPY_NEXTとChappy Hub更新テンプレート一式を"
            "まとめて送信できます。"
        )
        note.setWordWrap(
            True
        )
        layout.addWidget(
            note
        )

        launch_box = QGroupBox(
            "自己開発を開始"
        )
        launch_layout = QVBoxLayout(
            launch_box
        )

        self.self_dev_launch_btn = QPushButton(
            "▶ 自己開発を起動"
        )
        self.self_dev_launch_btn.setToolTip(
            "最新CHAPPY_NEXTを確認し、"
            "更新ルールと次回CHAPPY_NEXT生成ルールを付けて"
            "現在のチャットへ自動送信します。"
        )
        self.self_dev_launch_btn.setMinimumHeight(
            42
        )
        launch_layout.addWidget(
            self.self_dev_launch_btn
        )

        launch_hint = QLabel(
            "送信内容: 最新CHAPPY_NEXT"
            " → 無ければ保存済みCHAPPY_NEXT"
            " → 無ければ固定の改善指示"
            " ＋ 更新ファイル出力ルール"
            " ＋ 次回CHAPPY_NEXT生成ルール"
        )
        launch_hint.setWordWrap(
            True
        )
        launch_layout.addWidget(
            launch_hint
        )

        preview_label = QLabel(
            "<b>今回送信する内容プレビュー</b>"
        )
        launch_layout.addWidget(
            preview_label
        )

        self.self_dev_launch_source_label = QLabel(
            "指示元: まだ選択されていません"
        )
        self.self_dev_launch_source_label.setWordWrap(
            True
        )
        launch_layout.addWidget(
            self.self_dev_launch_source_label
        )

        self.self_dev_launch_preview = QPlainTextEdit()
        self.self_dev_launch_preview.setReadOnly(
            True
        )
        self.self_dev_launch_preview.setPlaceholderText(
            "「自己開発を起動」を押すと、"
            "実際に送るCHAPPY_NEXT＋テンプレ一式を表示します。"
        )
        self.self_dev_launch_preview.setMaximumHeight(
            190
        )
        launch_layout.addWidget(
            self.self_dev_launch_preview
        )

        launch_actions = QHBoxLayout()
        launch_actions.addWidget(
            self.self_dev_bind_current_btn
        )
        launch_actions.addStretch(
            1
        )
        launch_layout.addLayout(
            launch_actions
        )

        layout.addWidget(
            launch_box
        )

        # These controls are created only once by _build_dashboard_tab().
        # Adding the existing group to this layout moves it out of Home
        # without recreating Qt widgets or changing their signal ownership.
        layout.addWidget(
            self.home_selfdev_group
        )

        layout.addStretch(
            1
        )

        self.self_development_tab = tab
        self.tabs.addTab(
            tab,
            "自己開発"
        )

    def set_self_dev_launch_enabled(
        self,
        enabled,
        text=None,
    ):
        button = getattr(
            self,
            "self_dev_launch_btn",
            None,
        )
        if button is None:
            return

        button.setEnabled(
            bool(
                enabled
            )
        )

        button.setText(
            str(
                text
            )
            if text
            else (
                "▶ 自己開発を起動"
                if enabled
                else "自己開発を実行中…"
            )
        )

    def set_self_dev_launch_preview(
        self,
        text,
        *,
        source="",
    ):
        preview = getattr(
            self,
            "self_dev_launch_preview",
            None,
        )
        source_label = getattr(
            self,
            "self_dev_launch_source_label",
            None,
        )

        if source_label is not None:
            source_label.setText(
                "指示元: "
                + (
                    str(
                        source
                    )
                    if source
                    else "未確定"
                )
            )

        if preview is not None:
            preview.setPlainText(
                str(
                    text
                    or ""
                )
            )

    # ------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------
    def _build_settings_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)

        title = QLabel(
            "<b>Chappy Hub 設定</b>"
        )
        layout.addWidget(
            title
        )

        general_group = QGroupBox(
            "通知"
        )
        general_layout = QVBoxLayout(
            general_group
        )
        general_layout.addWidget(
            self.notify_answer_check
        )
        layout.addWidget(
            general_group
        )

        patch_group = QGroupBox(
            "更新パッチ"
        )
        patch_layout = QVBoxLayout(
            patch_group
        )
        self.patch_drop_hint = QLabel(
            "修正版 .py をChappy Hubへドラッグ＆ドロップすると、"
            "構文検査 → バックアップ → 自動適用します。"
            "必要な更新では再起動します。"
        )
        self.patch_drop_hint.setWordWrap(
            True
        )
        self.patch_status_label = QLabel(
            "更新パッチ: 待機中"
        )
        self.patch_status_label.setWordWrap(
            True
        )
        patch_layout.addWidget(
            self.patch_drop_hint
        )
        patch_layout.addWidget(
            self.patch_status_label
        )
        layout.addWidget(
            patch_group
        )

        project_auto_group = QGroupBox(
            "プロジェクト自動継続・詳細設定"
        )
        project_auto_layout = QVBoxLayout(
            project_auto_group
        )
        project_auto_note = QLabel(
            "回数・安定待ち・送信後待機・タイムアウト・"
            "生成エラー復旧などの詳細設定です。"
        )
        project_auto_note.setWordWrap(
            True
        )
        project_auto_layout.addWidget(
            project_auto_note
        )
        project_auto_layout.addWidget(
            self.auto_details_widget
        )
        layout.addWidget(
            project_auto_group
        )

        recovery_group = QGroupBox(
            "ChatGPT 常時復旧"
        )
        recovery_layout = QFormLayout(
            recovery_group
        )

        # These widgets are persistent ControlPanel children created in
        # __init__. Settings is their only layout owner.
        recovery_layout.addRow(
            self.recovery_auto_retry_timeout_check
        )
        recovery_layout.addRow(
            self.recovery_auto_continue_interrupted_check
        )
        recovery_layout.addRow(
            "接続中断の待機時間",
            self.recovery_interrupted_delay_spin,
        )
        layout.addWidget(
            recovery_group
        )

        note = QLabel(
            "診断・配信タイムアウト・接続中断・引継ぎ抽出テストは"
            "「デバッグ」タブにまとめています。"
        )
        note.setWordWrap(
            True
        )
        layout.addWidget(
            note
        )

        layout.addStretch(
            1
        )
        self.settings_tab = tab
        self.tabs.addTab(
            tab,
            "設定"
        )

    # ------------------------------------------------------------
    # Backup
    # ------------------------------------------------------------
    def _build_backup_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)

        label = QLabel(
            "設定・固定チャット・プロジェクト等を"
            "ZIPへまとめてバックアップします。\n\n"
            "終了時にも自動バックアップを作成し、最新10件を保持します。"
        )
        label.setWordWrap(
            True
        )
        layout.addWidget(
            label
        )

        self.export_backup_btn = QPushButton(
            "バックアップを書き出す"
        )
        self.import_backup_btn = QPushButton(
            "バックアップから復元"
        )
        self.open_backup_folder_btn = QPushButton(
            "自動バックアップフォルダを開く"
        )

        layout.addWidget(
            self.export_backup_btn
        )
        layout.addWidget(
            self.import_backup_btn
        )
        layout.addWidget(
            self.open_backup_folder_btn
        )
        layout.addStretch(
            1
        )

        self.tabs.addTab(
            tab,
            "バックアップ",
        )

    # ------------------------------------------------------------
    # Diagnostics
    # ------------------------------------------------------------
    def _build_diagnostics_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)

        label = QLabel(
            "自動継続が壊れたときにChatGPT画面を診断します。"
            "回答本文は取得しません。"
        )
        label.setWordWrap(
            True
        )
        layout.addWidget(
            label
        )

        from app.browser.composer_lab import CAPTURE_LABELS
        self.composer_capture_label = QComboBox()
        for key, label in CAPTURE_LABELS:
            self.composer_capture_label.addItem(label, key)
        self.composer_capture_label.setToolTip(
            "Composer Labの手動テスト条件。画面から自動推定しません。"
        )
        layout.addWidget(self.composer_capture_label)

        self.diagnose_btn = QPushButton(
            "ChatGPT画面を診断"
        )
        layout.addWidget(
            self.diagnose_btn
        )

        self.diagnostics_edit = QPlainTextEdit()
        self.diagnostics_edit.setReadOnly(
            True
        )
        layout.addWidget(
            self.diagnostics_edit,
            1,
        )

        self.copy_diagnostics_btn = QPushButton(
            "診断結果をコピー"
        )
        layout.addWidget(
            self.copy_diagnostics_btn
        )

        self.tabs.addTab(
            tab,
            "診断",
        )

    # ------------------------------------------------------------
    # Wire
    # ------------------------------------------------------------
    def _wire(self):
        self.start_btn.clicked.connect(
            self._emit_start
        )
        self.stop_btn.clicked.connect(
            self.stop_requested.emit
        )
        self.pause_btn.clicked.connect(
            self.pause_requested.emit
        )
        self.resume_btn.clicked.connect(
            self.resume_requested.emit
        )
        self.send_once_btn.clicked.connect(
            lambda: self.send_once_requested.emit(
                self.current_send_once_text()
            )
        )

        self.back_btn.clicked.connect(
            self.back_requested.emit
        )
        self.forward_btn.clicked.connect(
            self.forward_requested.emit
        )
        self.reload_btn.clicked.connect(
            self.reload_requested.emit
        )
        self.home_btn.clicked.connect(
            self.home_requested.emit
        )

        self.load_preset_btn.clicked.connect(
            self.load_selected_preset
        )
        self.add_preset_btn.clicked.connect(
            self.add_current_as_preset
        )
        self.delete_preset_btn.clicked.connect(
            self.delete_selected_preset
        )

        self.diagnose_btn.clicked.connect(
            self.diagnose_requested.emit
        )
        self.copy_diagnostics_btn.clicked.connect(
            lambda: QApplication.clipboard().setText(
                self.diagnostics_edit.toPlainText()
            )
        )

        self.handoff_debug_test_btn.clicked.connect(
            self.handoff_debug_requested.emit
        )
        self.handoff_debug_copy_btn.clicked.connect(
            lambda: QApplication.clipboard().setText(
                self.handoff_debug_preview.toPlainText()
            )
        )

        self.auto_mode_combo.currentIndexChanged.connect(
            self._on_auto_mode_changed
        )
        self.project_save_auto_btn.clicked.connect(
            self.save_current_project_automation
        )
        self._on_auto_mode_changed(
            self.auto_mode_combo.currentIndex()
        )

        self.global_search.textChanged.connect(
            self.refresh_global_search
        )
        self.search_type_combo.currentIndexChanged.connect(
            self.refresh_global_search
        )
        self.search_clear_btn.clicked.connect(
            self.clear_global_search
        )
        self.global_search.returnPressed.connect(
            self.open_search_result_from_keyboard
        )
        self.search_result_list.itemActivated.connect(
            lambda _item: self.open_search_result()
        )
        self.search_open_btn.clicked.connect(
            self.open_search_result
        )
        self.search_copy_btn.clicked.connect(
            self.copy_search_result
        )
        self.search_result_list.itemDoubleClicked.connect(
            lambda _: self.open_search_result()
        )

        self.chat_current_add_btn.clicked.connect(
            self.capture_current_chat_requested.emit
        )
        self.chat_add_btn.clicked.connect(
            self.add_chat
        )
        self.chat_edit_btn.clicked.connect(
            self.edit_chat
        )
        self.chat_delete_btn.clicked.connect(
            self.delete_chat
        )
        self.chat_add_folder_btn.clicked.connect(
            self.add_chat_folder
        )
        self.chat_list.chat_moved.connect(
            self._move_chat_to_folder
        )
        self.chat_open_btn.clicked.connect(
            self.open_selected_chat
        )
        self.chat_external_btn.clicked.connect(
            self.open_selected_chat_external
        )
        self.chat_list.itemDoubleClicked.connect(
            lambda _item, _column: self.open_selected_chat()
        )
        self.chat_list.customContextMenuRequested.connect(
            self._show_chat_context_menu
        )
        self.chat_list.itemChanged.connect(
            self._chat_item_changed
        )

        self.project_add_btn.clicked.connect(
            self.capture_current_project_requested.emit
        )
        self.project_edit_btn.clicked.connect(
            self.edit_project
        )
        self.project_delete_btn.clicked.connect(
            self.delete_project
        )
        self.project_list.customContextMenuRequested.connect(
            self._project_context_menu
        )
        self.project_open_path_btn.clicked.connect(
            self.open_project_path
        )
        self.project_list.currentRowChanged.connect(
            self._on_project_selection_changed
        )
        self.project_list.itemDoubleClicked.connect(
            lambda _: self.open_project_chat()
        )
        self.project_list.itemChanged.connect(
            self._project_item_changed
        )
        self.project_favorites_only.toggled.connect(
            self.refresh_projects
        )
        self.project_status_filter.currentTextChanged.connect(
            self.refresh_projects
        )

        self.current_project_open_chat_btn.clicked.connect(
            self.open_current_project_chat
        )
        self.current_project_open_workspace_btn.clicked.connect(
            self.open_current_project_workspace
        )
        self.current_project_copy_workspace_btn.clicked.connect(
            self.copy_current_project_workspace
        )

        self.project_files_refresh_btn.clicked.connect(
            self.refresh_project_files
        )
        self.project_files_open_folder_btn.clicked.connect(
            self.open_project_path
        )
        self.project_file_tree.itemDoubleClicked.connect(
            self._open_selected_project_file
        )
        self.project_file_tree.customContextMenuRequested.connect(
            self._project_file_context_menu
        )
        self.project_file_search_edit.textChanged.connect(
            self._render_project_files
        )
        self.project_file_type_combo.currentIndexChanged.connect(
            self._render_project_files
        )

        self.project_open_selected_chat_btn.clicked.connect(
            self.open_selected_project_related_chat
        )
        self.project_chat_list.itemDoubleClicked.connect(
            lambda _: self.open_selected_project_related_chat()
        )
        self.project_add_current_chat_btn.clicked.connect(
            self.add_current_url_to_selected_project
        )
        self.project_remove_related_chat_btn.clicked.connect(
            self.remove_selected_project_related_chat
        )
        self.project_chat_list.customContextMenuRequested.connect(
            self._project_chat_context_menu
        )

        self.project_history_refresh_btn.clicked.connect(
            self.refresh_project_history
        )
        self.project_history_list.itemDoubleClicked.connect(
            self._open_project_history_item
        )
        self.project_history_search_edit.textChanged.connect(
            self._render_project_history
        )
        self.project_history_type_combo.currentIndexChanged.connect(
            self._render_project_history
        )

        self.people_add_btn.clicked.connect(
            self.add_person
        )
        self.people_edit_btn.clicked.connect(
            self.edit_person
        )
        self.people_delete_btn.clicked.connect(
            self.delete_person
        )
        self.people_favorite_btn.clicked.connect(
            self.toggle_person_favorite
        )
        self.people_copy_btn.clicked.connect(
            self.copy_person_profile
        )
        self.people_list.currentRowChanged.connect(
            self.show_person_detail
        )
        self.people_filter.textChanged.connect(
            self.refresh_people
        )
        self.people_favorites_only.toggled.connect(
            self.refresh_people
        )
        self.people_list.itemDoubleClicked.connect(
            lambda _: self.edit_person()
        )

        self.person_event_add_btn.clicked.connect(
            self.add_person_event
        )
        self.person_event_edit_btn.clicked.connect(
            self.edit_person_event
        )
        self.person_event_delete_btn.clicked.connect(
            self.delete_person_event
        )
        self.people_event_list.itemDoubleClicked.connect(
            lambda _: self.edit_person_event()
        )

        self.memo_add_btn.clicked.connect(
            self.add_memo
        )
        self.memo_delete_btn.clicked.connect(
            self.delete_memo
        )
        self.memo_copy_btn.clicked.connect(
            self.copy_memo
        )
        self.memo_edit_btn.clicked.connect(
            self.edit_memo
        )
        self.memo_filter.currentTextChanged.connect(
            self.refresh_memos
        )

        self.export_backup_btn.clicked.connect(
            self.export_backup_requested.emit
        )
        self.import_backup_btn.clicked.connect(
            self.import_backup_requested.emit
        )
        self.open_backup_folder_btn.clicked.connect(
            self.open_backup_folder_requested.emit
        )

        self.dashboard_refresh_btn.clicked.connect(
            self.refresh_dashboard
        )
        self.dashboard_search_btn.clicked.connect(
            self.open_search_window
        )
        self.dashboard_auto_btn.clicked.connect(
            lambda: self._show_tab_by_name(
                "プロジェクト"
            )
        )
        self.dashboard_projects_btn.clicked.connect(
            lambda: self._show_tab_by_name(
                "プロジェクト"
            )
        )
        self.dashboard_projects.itemDoubleClicked.connect(
            self._open_dashboard_project
        )
        self.dashboard_next_actions.itemDoubleClicked.connect(
            self._open_dashboard_project
        )

    # ------------------------------------------------------------
    # Refresh
    # ------------------------------------------------------------
    def refresh_all(self):
        self.refresh_presets()
        self.refresh_chats()
        self.refresh_projects()
        self.refresh_people()
        self.refresh_memos()
        self.refresh_global_search()
        self.refresh_dashboard()

    # ------------------------------------------------------------
    # Search
    # ------------------------------------------------------------
    def focus_global_search(self):
        self.open_search_window()

    def open_search_result_from_keyboard(
        self,
    ):
        if (
            self.search_result_list.currentItem()
            is None
            and self.search_result_list.count() > 0
        ):
            self.search_result_list.setCurrentRow(
                0
            )

        self.open_search_result()

    def clear_global_search(
        self,
    ):
        self.global_search.clear()
        self.search_type_combo.setCurrentIndex(
            0
        )
        self.refresh_global_search()
        self.global_search.setFocus()

    def refresh_global_search(self, *_):
        query = self.global_search.text().strip()

        results = build_search_results(
            query,
            self.chat_manager.all(),
            self.project_manager.all(),
            [],
            [],
        )

        search_type = str(
            self.search_type_combo.currentData()
            or "all"
        )

        if search_type != "all":
            results = [
                result
                for result in results
                if result.get(
                    "type"
                )
                == search_type
            ]

        self.search_results = results

        self.search_result_count_label.setText(
            "検索結果: "
            + str(
                len(
                    self.search_results
                )
            )
            + "件"
        )

        self.search_result_list.clear()

        for idx, result in enumerate(
            self.search_results
        ):
            icon = {
                "chat": "💬",
                "project": "📁",
                "memo": "📝",
                "person": "👤",
            }.get(
                result["type"],
                "•",
            )

            text = (
                f"{icon} {result['title']}"
            )

            if result.get(
                "subtitle"
            ):
                text += (
                    f" — {result['subtitle']}"
                )

            item = QListWidgetItem(
                text
            )
            item.setData(
                Qt.UserRole,
                idx,
            )
            self.search_result_list.addItem(
                item
            )

        if (
            self.search_result_list.count() > 0
            and self.search_result_list.currentRow() < 0
        ):
            self.search_result_list.setCurrentRow(
                0
            )

    def _selected_search_result(self):
        item = self.search_result_list.currentItem()

        if not item:
            return None

        idx = item.data(
            Qt.UserRole
        )

        if 0 <= idx < len(
            self.search_results
        ):
            return self.search_results[
                idx
            ]

        return None

    def _hide_search_window_after_open(
        self,
    ):
        window = getattr(
            self,
            "search_window",
            None,
        )

        if window is not None:
            window.hide()

    def open_search_result(self):
        result = self._selected_search_result()

        if not result:
            return

        opened = False

        if result["type"] == "chat":
            items = self.chat_manager.all()
            idx = result["payload"]

            if 0 <= idx < len(items):
                self.open_url_requested.emit(
                    items[idx].get(
                        "url",
                        "",
                    )
                )
                opened = True

        elif result["type"] == "project":
            self.project_favorites_only.setChecked(
                False
            )
            self.project_status_filter.setCurrentIndex(0)
            self.refresh_projects()

            self._show_tab_by_name(
                "プロジェクト"
            )
            target = result["payload"]

            for row in range(
                self.project_list.count()
            ):
                item = self.project_list.item(
                    row
                )

                if item.data(
                    Qt.UserRole
                ) == target:
                    self.project_list.setCurrentRow(
                        row
                    )
                    opened = True
                    break

        elif result["type"] == "memo":
            self.memo_filter.setCurrentText(
                "すべて"
            )
            self.refresh_memos()

            self._show_tab_by_name(
                "メモ"
            )

            memo_id = result["payload"]

            for row in range(
                self.memo_list.count()
            ):
                item = self.memo_list.item(
                    row
                )

                if item.data(
                    Qt.UserRole
                ) == memo_id:
                    self.memo_list.setCurrentRow(
                        row
                    )
                    opened = True
                    break

        elif result["type"] == "person":
            self.people_filter.clear()
            self.people_favorites_only.setChecked(
                False
            )
            self.refresh_people()

            self._show_tab_by_name(
                "人物"
            )

            person_id = result["payload"]

            for row in range(
                self.people_list.count()
            ):
                item = self.people_list.item(
                    row
                )

                if item.data(
                    Qt.UserRole
                ) == person_id:
                    self.people_list.setCurrentRow(
                        row
                    )
                    opened = True
                    break

        if opened:
            self._hide_search_window_after_open()

    def copy_search_result(self):
        result = self._selected_search_result()

        if result:
            QApplication.clipboard().setText(
                result.get(
                    "search_blob",
                    "",
                )
            )

    # ------------------------------------------------------------
    # Auto / Project-integrated automation
    # ------------------------------------------------------------
    def _emit_start(self):
        self.save_current_project_automation(
            silent=True
        )

        sequence = []
        prompt = ""

        mode = self.automation_mode()

        if mode == "sequence":
            sequence = self.sequence()
        elif mode == "handoff":
            prompt = self.handoff_bootstrap_prompt()
        else:
            prompt = self.prompt()

        self.start_requested.emit({
            "prompt": prompt,
            "repeat_count": self.repeat_count(),
            "stable_seconds": self.stable_seconds(),
            "cooldown_seconds": self.cooldown_seconds(),
            "timeout_minutes": self.timeout_minutes(),
            "auto_recover": self.auto_recover(),
            "max_retries": self.max_retries(),
            "retry_delay_seconds": self.retry_delay_seconds(),
            "no_activity_seconds": self.no_activity_seconds(),
            "sequence": sequence,
            "automation_mode": mode,
            "handoff_bootstrap_prompt": self.handoff_bootstrap_prompt(),
            "handoff_rule": self.handoff_rule(),
        })

    def _on_auto_mode_changed(self, index):
        self.auto_input_stack.setCurrentIndex(
            max(
                0,
                min(
                    2,
                    int(index),
                ),
            )
        )

        mode = self.automation_mode()

        self.repeat_spin.setEnabled(
            mode in (
                "repeat",
                "handoff",
            )
        )

        if mode == "sequence":
            send_once_text = "手順セットの先頭を1回送信"
        elif mode == "handoff":
            send_once_text = "引継ぎ開始指示を1回送信"
        else:
            send_once_text = "今の指示を1回だけ送信"

        self.send_once_btn.setText(
            send_once_text
        )

    def _toggle_auto_details(self, checked):
        # Compatibility shim. Project automation details now live in Settings.
        self.auto_details_widget.setVisible(
            True
        )

    def automation_mode(self):
        return (
            self.auto_mode_combo.currentData()
            or "repeat"
        )

    def set_automation_mode(self, mode):
        idx = self.auto_mode_combo.findData(
            mode
        )
        if idx < 0:
            idx = 0
        self.auto_mode_combo.setCurrentIndex(
            idx
        )
        self._on_auto_mode_changed(
            idx
        )

    def prompt(self):
        return self.prompt_edit.toPlainText()

    def set_prompt(self, value):
        self.prompt_edit.setPlainText(
            value
        )

    def sequence(self):
        return [
            x.strip()
            for x in self.sequence_edit.toPlainText().splitlines()
            if x.strip()
        ]

    def handoff_bootstrap_prompt(self):
        return self.handoff_bootstrap_edit.toPlainText().strip()

    def set_handoff_bootstrap_prompt(
        self,
        value,
    ):
        self.handoff_bootstrap_edit.setPlainText(
            str(
                value
                or ""
            )
        )

    def handoff_rule(self):
        return self.handoff_rule_edit.toPlainText().strip()

    def set_handoff_rule(
        self,
        value,
    ):
        self.handoff_rule_edit.setPlainText(
            str(
                value
                or ""
            )
        )

    def current_send_once_text(self):
        mode = self.automation_mode()

        if mode == "sequence":
            sequence = self.sequence()
            return (
                sequence[0]
                if sequence
                else ""
            )

        if mode == "handoff":
            prompt = self.handoff_bootstrap_prompt()
            rule = self.handoff_rule()

            if rule:
                return (
                    prompt
                    + "\n\n---\n"
                    + rule
                )

            return prompt

        return self.prompt()

    def repeat_count(self):
        return self.repeat_spin.value()

    def set_repeat_count(self, value):
        self.repeat_spin.setValue(
            max(
                1,
                min(
                    50,
                    int(value),
                ),
            )
        )

    def stable_seconds(self):
        return self.stable_spin.value()

    def set_stable_seconds(self, value):
        self.stable_spin.setValue(
            float(value)
        )

    def cooldown_seconds(self):
        return self.cooldown_spin.value()

    def set_cooldown_seconds(self, value):
        self.cooldown_spin.setValue(
            float(value)
        )

    def timeout_minutes(self):
        return self.timeout_spin.value()

    def set_timeout_minutes(self, value):
        self.timeout_spin.setValue(
            int(value)
        )

    def auto_recover(self):
        return self.auto_recover_check.isChecked()

    def set_auto_recover(self, value):
        self.auto_recover_check.setChecked(
            bool(value)
        )

    def max_retries(self):
        return self.max_retries_spin.value()

    def set_max_retries(self, value):
        self.max_retries_spin.setValue(
            max(
                0,
                min(
                    10,
                    int(value),
                ),
            )
        )

    def retry_delay_seconds(self):
        return self.retry_delay_spin.value()

    def set_retry_delay_seconds(self, value):
        self.retry_delay_spin.setValue(
            float(value)
        )

    def no_activity_seconds(self):
        return self.no_activity_spin.value()

    def set_no_activity_seconds(self, value):
        self.no_activity_spin.setValue(
            int(value)
        )

    def sequence_text(self):
        return self.sequence_edit.toPlainText()

    def set_sequence_text(self, value):
        self.sequence_edit.setPlainText(
            value
        )

    def load_project_automation(
        self,
        item,
    ):
        mode = item.get(
            "automation_mode",
            "sequence"
            if item.get("prompt_sequence")
            else "repeat",
        )
        self.set_automation_mode(
            mode
        )
        self.set_prompt(
            item.get(
                "default_prompt",
                "",
            )
        )
        self.set_sequence_text(
            "\n".join(
                item.get(
                    "prompt_sequence",
                    [],
                )
            )
        )
        self.set_handoff_bootstrap_prompt(
            item.get(
                "handoff_bootstrap_prompt",
                'ここまでの作業状況を踏まえて、次に最も必要な作業を1段階進めてください。',
            )
        )
        self.set_handoff_rule(
            item.get(
                "handoff_rule",
                'この作業を進めたあと、回答の最後に必ず、次にこの作業を担当するChatGPTへそのまま渡せる具体的な指示文を次の形式で1つだけ書いてください。\n<<<CHAPPY_NEXT>>>\nここに次のChatGPTへの具体的な指示\n<<<END_CHAPPY_NEXT>>>\n指示には、現在どこまで進んだか・未完了点・次に何をするかが分かる情報を含めてください。',
            )
        )
        self.set_repeat_count(
            item.get(
                "repeat_count",
                3,
            )
        )
        self.set_stable_seconds(
            item.get(
                "stable_seconds",
                3.0,
            )
        )
        self.set_cooldown_seconds(
            item.get(
                "cooldown_seconds",
                2.0,
            )
        )
        self.set_timeout_minutes(
            item.get(
                "timeout_minutes",
                30,
            )
        )
        self.set_auto_recover(
            item.get(
                "auto_recover",
                True,
            )
        )
        self.set_max_retries(
            item.get(
                "max_retries",
                3,
            )
        )
        self.set_retry_delay_seconds(
            item.get(
                "retry_delay_seconds",
                8.0,
            )
        )
        self.set_no_activity_seconds(
            item.get(
                "no_activity_seconds",
                180,
            )
        )

    def save_current_project_automation(
        self,
        silent=False,
    ):
        idx = self._selected_project_index()
        items = self.project_manager.all()

        if not (
            0 <= idx < len(items)
        ):
            if not silent:
                QMessageBox.information(
                    self,
                    "自動継続",
                    "保存するプロジェクトを選択してください。",
                )
            return False

        self.project_manager.update(
            idx,
            {
                "automation_mode": self.automation_mode(),
                "default_prompt": self.prompt().strip(),
                "prompt_sequence": self.sequence(),
                "handoff_bootstrap_prompt": self.handoff_bootstrap_prompt(),
                "handoff_rule": self.handoff_rule(),
                "repeat_count": self.repeat_count(),
                "stable_seconds": self.stable_seconds(),
                "cooldown_seconds": self.cooldown_seconds(),
                "timeout_minutes": self.timeout_minutes(),
                "auto_recover": self.auto_recover(),
                "max_retries": self.max_retries(),
                "retry_delay_seconds": self.retry_delay_seconds(),
                "no_activity_seconds": self.no_activity_seconds(),
            },
        )

        self.refresh_current_project_context()

        if not silent:
            self.set_status(
                "プロジェクトへ自動継続設定を保存しました"
            )

        return True

    def set_status(self, message):
        self.status_label.setText(
            f"状態：{message}"
        )

    def set_progress(
        self,
        current,
        maximum,
    ):
        self.progress_label.setText(
            f"現在：{current} / {maximum}"
        )

    def set_running(
        self,
        running,
    ):
        self.start_btn.setEnabled(
            not running
        )
        self.stop_btn.setEnabled(
            running
        )
        self.pause_btn.setEnabled(
            running
        )

        if not running:
            self.resume_btn.setEnabled(
                False
            )

    def set_paused(
        self,
        paused,
    ):
        self.pause_btn.setEnabled(
            not paused
            and self.stop_btn.isEnabled()
        )
        self.resume_btn.setEnabled(
            paused
        )

    def show_diagnostics(self, text):
        self.diagnostics_edit.setPlainText(
            text
        )

        for index in range(
            self.tabs.count()
        ):
            if (
                self.tabs.tabText(
                    index
                )
                == "デバッグ"
            ):
                self.tabs.setCurrentIndex(
                    index
                )
                break

        if hasattr(
            self,
            "debug_diagnostics_group",
        ):
            self.debug_diagnostics_group.setVisible(
                True
            )

    # ------------------------------------------------------------
    # Chats
    # ------------------------------------------------------------
    def refresh_chats(self):
        selected_idx = self._selected_chat_index()

        self._refreshing_chats = True
        self.chat_list.clear()

        items = self.chat_manager.all()
        grouped = {
            folder: []
            for folder in self.chat_manager.folders()
        }

        for i, item in enumerate(items):
            folder = (
                item.get("category", "固定")
                or "固定"
            )
            grouped.setdefault(
                folder,
                [],
            ).append(
                (i, item)
            )

        selected_tree_item = None

        for folder in sorted(
            grouped,
            key=lambda x: x.lower(),
        ):
            root = QTreeWidgetItem(
                [folder]
            )
            root.setData(
                0,
                Qt.UserRole,
                None,
            )
            root.setFlags(
                (root.flags() | Qt.ItemIsDropEnabled)
                & ~Qt.ItemIsUserCheckable
                & ~Qt.ItemIsDragEnabled
            )
            self.chat_list.addTopLevelItem(
                root
            )

            entries = sorted(
                grouped[folder],
                key=lambda pair: (
                    not bool(
                        pair[1].get(
                            "favorite",
                            False,
                        )
                    ),
                    pair[1].get(
                        "name",
                        "",
                    ).lower(),
                ),
            )

            for i, item in entries:
                child = QTreeWidgetItem(
                    [item.get("name", "")]
                )
                child.setData(
                    0,
                    Qt.UserRole,
                    i,
                )
                child.setFlags(
                    (child.flags() | Qt.ItemIsDragEnabled)
                    & ~Qt.ItemIsDropEnabled
                )
                child.setFlags(
                    child.flags()
                    | Qt.ItemIsUserCheckable
                )
                child.setCheckState(
                    0,
                    Qt.Checked
                    if item.get(
                        "favorite",
                        False,
                    )
                    else Qt.Unchecked,
                )
                child.setToolTip(
                    0,
                    item.get(
                        "url",
                        "",
                    ),
                )
                root.addChild(
                    child
                )

                if i == selected_idx:
                    selected_tree_item = child

            root.setExpanded(
                True
            )

        if selected_tree_item is not None:
            self.chat_list.setCurrentItem(
                selected_tree_item
            )

        self._refreshing_chats = False

    def _selected_chat_index(self):
        item = self.chat_list.currentItem()

        if not item:
            return -1

        idx = item.data(
            0,
            Qt.UserRole,
        )

        return (
            idx
            if isinstance(idx, int)
            else -1
        )

    def _chat_item_changed(
        self,
        item,
        column,
    ):
        if self._refreshing_chats:
            return

        idx = item.data(
            0,
            Qt.UserRole,
        )

        if not isinstance(idx, int):
            return

        items = self.chat_manager.all()
        if not (
            0 <= idx < len(items)
        ):
            return

        favorite = (
            item.checkState(0)
            == Qt.Checked
        )

        if bool(
            items[idx].get(
                "favorite",
                False,
            )
        ) == favorite:
            return

        updated = dict(
            items[idx]
        )
        updated["favorite"] = favorite
        self.chat_manager.update(
            idx,
            updated,
        )
        self.refresh_chats()
        self.refresh_global_search()

    def _show_chat_context_menu(
        self,
        pos,
    ):
        item = self.chat_list.itemAt(
            pos
        )

        if item is None:
            return

        idx = item.data(
            0,
            Qt.UserRole,
        )

        if not isinstance(idx, int):
            return

        self.chat_list.setCurrentItem(
            item
        )

        menu = QMenu(
            self
        )
        open_action = menu.addAction(
            "この画面で開く"
        )
        project_action = menu.addAction(
            "プロジェクト化"
        )
        menu.addSeparator()
        edit_action = menu.addAction(
            "編集"
        )
        delete_action = menu.addAction(
            "削除"
        )

        chosen = menu.exec(
            self.chat_list.viewport().mapToGlobal(
                pos
            )
        )

        if chosen == open_action:
            self.open_selected_chat()
        elif chosen == project_action:
            self.project_from_selected_chat()
        elif chosen == edit_action:
            self.edit_chat()
        elif chosen == delete_action:
            self.delete_chat()

    def add_chat_folder(self):
        name, ok = QInputDialog.getText(
            self,
            "フォルダ追加",
            "フォルダ名",
        )
        if ok and name.strip():
            self.chat_manager.add_folder(name.strip())
            self.refresh_chats()

    def _move_chat_to_folder(self, index, folder):
        self.chat_manager.move_to_folder(
            index,
            folder,
        )
        self.refresh_chats()

    def _project_context_menu(self, pos):
        item = self.project_list.itemAt(pos)
        if item is None:
            return

        self.project_list.setCurrentItem(item)

        menu = QMenu(self)
        open_action = menu.addAction("関連チャットを開く")
        path_action = menu.addAction("作業フォルダ / ファイルを開く")
        menu.addSeparator()
        edit_action = menu.addAction("編集")
        delete_action = menu.addAction("削除")

        chosen = menu.exec(
            self.project_list.viewport().mapToGlobal(pos)
        )

        if chosen == open_action:
            self.open_project_chat()
        elif chosen == path_action:
            self.open_project_path()
        elif chosen == edit_action:
            self.edit_project()
        elif chosen == delete_action:
            self.delete_project()

    def set_current_page_url(self, url):
        self.current_page_url = url or ""
        self.refresh_current_project_context()

    def set_current_page_title(self, title):
        self.current_page_title = (
            title
            or ""
        ).strip()

    def refresh_current_project_context(self):
        index, project = self.project_manager.find_by_chat_url(
            self.current_page_url
        )

        if project is None:
            if hasattr(self, "current_project_label"):
                self.current_project_label.setText(
                    "現在のプロジェクト：未登録"
                )
                self.current_workspace_label.setText(
                    "作業フォルダ：—"
                )

            for button_name in (
                "current_project_open_chat_btn",
                "current_project_open_workspace_btn",
                "current_project_copy_workspace_btn",
            ):
                button = getattr(
                    self,
                    button_name,
                    None,
                )
                if button is not None:
                    button.setEnabled(
                        False
                    )
            return

        name = (
            project.get(
                "name",
                "",
            )
            or "(名前なし)"
        )

        workspace = (
            project.get("workspace_path")
            or project.get("local_path")
            or ""
        )

        if hasattr(self, "current_project_label"):
            self.current_project_label.setText(
                f"現在のプロジェクト：{name}"
            )
            self.current_workspace_label.setText(
                "作業フォルダ："
                + (
                    workspace
                    if workspace
                    else "未設定"
                )
            )

        chat_button = getattr(
            self,
            "current_project_open_chat_btn",
            None,
        )
        workspace_button = getattr(
            self,
            "current_project_open_workspace_btn",
            None,
        )
        copy_button = getattr(
            self,
            "current_project_copy_workspace_btn",
            None,
        )

        if chat_button is not None:
            chat_button.setEnabled(
                bool(
                    project.get(
                        "chat_url",
                        "",
                    )
                )
            )

        if workspace_button is not None:
            workspace_button.setEnabled(
                bool(workspace)
            )

        if copy_button is not None:
            copy_button.setEnabled(
                bool(workspace)
            )

        # フィルタの範囲内に表示されている場合は自動選択する。
        self._select_project_by_index(
            index
        )

    def notify_answer_enabled(self):
        return self.notify_answer_check.isChecked()

    def set_notify_answer_enabled(self, enabled):
        self.notify_answer_check.setChecked(bool(enabled))

    def set_patch_status(self, text):
        if hasattr(self, "patch_status_label"):
            self.patch_status_label.setText(
                "更新パッチ: " + str(text)
            )

    def self_dev_enabled(self):
        return self.self_dev_enabled_check.isChecked()

    def set_self_dev_enabled(
        self,
        enabled,
    ):
        self.self_dev_enabled_check.setChecked(
            bool(enabled)
        )

    def self_dev_max_cycles(self):
        return int(
            self.self_dev_max_cycles_spin.value()
        )

    def set_self_dev_max_cycles(
        self,
        value,
    ):
        self.self_dev_max_cycles_spin.setValue(
            max(
                1,
                min(
                    10,
                    int(value),
                ),
            )
        )

    def self_dev_allow_new_files(self):
        return self.self_dev_allow_new_files_check.isChecked()

    def set_self_dev_allow_new_files(
        self,
        enabled,
    ):
        self.self_dev_allow_new_files_check.setChecked(
            bool(enabled)
        )

    def self_dev_continue_text(self):
        return self.self_dev_continue_prompt.toPlainText().strip()

    def set_self_dev_continue_text(
        self,
        text,
    ):
        self.self_dev_continue_prompt.setPlainText(
            str(text or "")
        )

    def set_self_dev_target(
        self,
        title,
        url="",
    ):
        title = str(
            title
            or ""
        ).strip()
        url = str(
            url
            or ""
        ).strip()

        if not title and not url:
            text = "自己開発対象: 未設定"
        elif title and url:
            text = (
                "自己開発対象: "
                + title
                + "\n"
                + url
            )
        else:
            text = (
                "自己開発対象: "
                + (
                    title
                    or url
                )
            )

        self.self_dev_target_label.setText(
            text
        )

    def set_self_dev_overview(
        self,
        phase,
        cycle,
        max_cycles,
        *,
        current_matches=None,
        last_activity="",
        heartbeat="",
    ):
        phase = str(
            phase
            or "停止中"
        )

        phase_styles = {
            "停止中": (
                "● 停止中",
                "#777",
            ),
            "待機中": (
                "● 待機中",
                "#3b82f6",
            ),
            "回答監視中": (
                "● 回答監視中",
                "#2563eb",
            ),
            "回答解析中": (
                "● 回答解析中",
                "#7c3aed",
            ),
            "ダウンロード中": (
                "● ダウンロード中",
                "#7c3aed",
            ),
            "適用中": (
                "● 更新を適用中",
                "#d97706",
            ),
            "再起動確認中": (
                "● 再起動・正常起動確認中",
                "#d97706",
            ),
            "次の指示準備中": (
                "● 次の改善指示を準備中",
                "#0891b2",
            ),
            "完了": (
                "● 自己開発完了",
                "#15803d",
            ),
            "エラー": (
                "● エラー停止",
                "#b91c1c",
            ),
        }

        label_text, border = phase_styles.get(
            phase,
            (
                "● " + phase,
                "#777",
            ),
        )

        self.self_dev_phase_label.setText(
            label_text
        )
        self.self_dev_phase_label.setStyleSheet(
            "font-size: 15px; font-weight: 700; "
            "padding: 7px; "
            f"border: 2px solid {border}; "
            "border-radius: 6px;"
        )

        self.self_dev_progress_label.setText(
            "改善回数: "
            + str(
                int(
                    cycle
                    or 0
                )
            )
            + " / "
            + str(
                int(
                    max_cycles
                    or 0
                )
            )
        )

        if current_matches is True:
            match_text = "現在ページ: ✓ 自己開発対象チャット"
        elif current_matches is False:
            match_text = "現在ページ: ✕ 対象とは別のチャット"
        else:
            match_text = "現在ページ: 対象未設定"

        self.self_dev_page_match_label.setText(
            match_text
        )

        self.self_dev_heartbeat_label.setText(
            (
                "監視ハートビート: "
                + str(
                    heartbeat
                )
            )
            if heartbeat
            else "監視ハートビート: 停止中"
        )

        if last_activity:
            self.self_dev_last_activity_label.setText(
                "最終動作: "
                + str(
                    last_activity
                )
            )

    def set_self_dev_debug_status(
        self,
        text,
    ):
        label = getattr(
            self,
            "self_dev_debug_label",
            None,
        )
        if label is not None:
            label.setText(
                "DLデバッグ: "
                + str(
                    text
                )
            )

    def set_self_dev_status(
        self,
        text,
    ):
        if hasattr(
            self,
            "self_dev_status_label",
        ):
            self.self_dev_status_label.setText(
                "詳細: "
                + str(text)
            )

    def set_download_status(self, text, percent=None):
        if hasattr(self, "download_status_label"):
            self.download_status_label.setText(
                "ダウンロード: " + text
            )

        if hasattr(self, "download_progress"):
            if percent is None:
                self.download_progress.setRange(0, 0)
            else:
                self.download_progress.setRange(0, 100)
                self.download_progress.setValue(
                    max(0, min(100, int(percent)))
                )

    def add_chat_with_current_page(
        self,
        url: str,
        title: str,
    ):
        clean_title = (
            title
            or "ChatGPTチャット"
        ).strip()

        item = {
            "name": clean_title,
            "url": url,
            "category": "固定",
            "favorite": False,
        }
        dlg = ChatDialog(
            self,
            item,
        )

        if dlg.exec() == QDialog.Accepted:
            value = dlg.value()

            if (
                value["name"]
                and value["url"]
            ):
                self.chat_manager.add(
                    value["name"],
                    value["url"],
                    value["category"],
                    value["favorite"],
                )
                self.refresh_all()

    def add_chat(self):
        dlg = ChatDialog(
            self
        )

        if dlg.exec() == QDialog.Accepted:
            item = dlg.value()

            if (
                item["name"]
                and item["url"]
            ):
                self.chat_manager.add(
                    item["name"],
                    item["url"],
                    item["category"],
                    item["favorite"],
                )
                self.refresh_all()

    def edit_chat(self):
        idx = self._selected_chat_index()
        items = self.chat_manager.all()

        if not (
            0 <= idx < len(items)
        ):
            return

        dlg = ChatDialog(
            self,
            items[idx],
        )

        if dlg.exec() == QDialog.Accepted:
            item = dlg.value()

            if (
                item["name"]
                and item["url"]
            ):
                self.chat_manager.update(
                    idx,
                    item,
                )
                self.refresh_all()
                self.set_status(
                    "固定チャットを更新しました"
                )

    def delete_chat(self):
        idx = self._selected_chat_index()

        if idx >= 0:
            self.chat_manager.delete(
                idx
            )
            self.refresh_all()

    def open_selected_chat(self):
        idx = self._selected_chat_index()
        items = self.chat_manager.all()

        if 0 <= idx < len(items):
            self.open_url_requested.emit(
                items[idx].get(
                    "url",
                    "",
                )
            )

    def open_selected_chat_external(self):
        idx = self._selected_chat_index()
        items = self.chat_manager.all()

        if 0 <= idx < len(items):
            self.open_external_url_requested.emit(
                items[idx].get(
                    "url",
                    "",
                )
            )

    def project_from_selected_chat(self):
        idx = self._selected_chat_index()
        chats = self.chat_manager.all()

        if not (
            0 <= idx < len(chats)
        ):
            return

        chat = chats[idx]

        seed = {
            "name": chat.get(
                "name",
                "新しいプロジェクト",
            ),
            "chat_url": chat.get(
                "url",
                "",
            ),
            "chat_urls": (
                [chat.get("url", "")]
                if chat.get("url")
                else []
            ),
            "chat_titles": (
                {
                    chat.get("url", ""):
                    chat.get("name", "ChatGPT")
                }
                if chat.get("url")
                else {}
            ),
            "favorite": bool(
                chat.get(
                    "favorite",
                    False,
                )
            ),
            "status": "Active",
            "local_path": "",
            "workspace_path": "",
            "automation_mode": "repeat",
            "default_prompt": "",
            "prompt_sequence": [],
            "repeat_count": 3,
            "stable_seconds": 3.0,
            "cooldown_seconds": 2.0,
            "timeout_minutes": 30,
        }

        dlg = ProjectDialog(
            self,
            seed,
            current_url=self.current_page_url,
        )

        if dlg.exec() == QDialog.Accepted:
            item = dlg.value()

            if item["name"]:
                self.project_manager.add(
                    item
                )
                target = len(
                    self.project_manager.all()
                ) - 1
                self.refresh_all()
                self._show_tab_by_name(
                    "プロジェクト"
                )
                self._select_project_by_index(
                    target
                )
                self.set_status(
                    "固定チャットからプロジェクトを作成しました"
                )

    # ------------------------------------------------------------
    # Projects
    # ------------------------------------------------------------
    def refresh_projects(self, *_):
        selected_payload = self._selected_project_index()

        self._refreshing_projects = True
        self.project_list.clear()
        items = self.project_manager.all()

        indexed = list(
            enumerate(items)
        )
        indexed.sort(
            key=lambda x: (
                not bool(
                    x[1].get(
                        "favorite",
                        False,
                    )
                ),
                x[1].get(
                    "name",
                    "",
                ).lower(),
            )
        )

        status_filter = (
            self.project_status_filter.currentData()
        )
        selected_item = None

        for i, item in indexed:
            if (
                self.project_favorites_only.isChecked()
                and not item.get(
                    "favorite"
                )
            ):
                continue

            if (
                status_filter is not None
                and item.get(
                    "status",
                    "Active",
                ) != status_filter
            ):
                continue

            status = item.get(
                "status",
                "Active",
            )
            status_label = STATUS_LABELS.get(
                status,
                status,
            )

            progress = item.get(
                "progress",
                0,
            )
            row_text = (
                f"[{status_label}] "
                f"{item.get('name', '')} "
                f"({progress}%)"
            )

            if item.get(
                "next_action"
            ):
                row_text += (
                    " → "
                    + item.get(
                        "next_action",
                        "",
                    )[:45]
                )

            li = QListWidgetItem(
                row_text
            )
            li.setData(
                Qt.UserRole,
                i,
            )
            li.setFlags(
                li.flags()
                | Qt.ItemIsUserCheckable
            )
            li.setCheckState(
                Qt.Checked
                if item.get(
                    "favorite",
                    False,
                )
                else Qt.Unchecked
            )

            tags = item.get(
                "tags",
                [],
            )

            tooltip = []
            if item.get("chat_url"):
                tooltip.append(
                    item.get(
                        "chat_url",
                        "",
                    )
                )

            related_count = len(
                item.get(
                    "chat_urls",
                    [],
                )
                or []
            )
            if related_count > 1:
                tooltip.append(
                    f"関連チャット: {related_count}件"
                )
            if tags:
                tooltip.append(
                    "Tags: "
                    + ", ".join(tags)
                )
            if tooltip:
                li.setToolTip(
                    "\n".join(
                        tooltip
                    )
                )

            self.project_list.addItem(
                li
            )

            if i == selected_payload:
                selected_item = li

        if selected_item is not None:
            self.project_list.setCurrentItem(
                selected_item
            )
        elif self.project_list.count() > 0:
            self.project_list.setCurrentRow(
                0
            )

        self._refreshing_projects = False

        self._on_project_selection_changed(
            self.project_list.currentRow()
        )

    def _selected_project_index(self):
        item = self.project_list.currentItem()

        return (
            item.data(
                Qt.UserRole
            )
            if item
            else -1
        )

    def _select_project_by_index(
        self,
        target,
    ):
        for row in range(
            self.project_list.count()
        ):
            item = self.project_list.item(
                row
            )
            if item.data(
                Qt.UserRole
            ) == target:
                self.project_list.setCurrentRow(
                    row
                )
                return True
        return False

    def _project_item_changed(
        self,
        item,
    ):
        if self._refreshing_projects:
            return

        idx = item.data(
            Qt.UserRole
        )
        items = self.project_manager.all()

        if not (
            isinstance(idx, int)
            and 0 <= idx < len(items)
        ):
            return

        favorite = (
            item.checkState()
            == Qt.Checked
        )
        old_favorite = bool(
            items[idx].get(
                "favorite",
                False,
            )
        )

        if favorite == old_favorite:
            return

        self.project_manager.update(
            idx,
            {
                "favorite": favorite,
            },
        )
        self.refresh_projects()
        self.refresh_dashboard()
        self.refresh_global_search()

    def _on_project_selection_changed(
        self,
        *_,
    ):
        self.show_project_notes()

        idx = self._selected_project_index()
        items = self.project_manager.all()

        if 0 <= idx < len(items):
            self.load_project_automation(
                items[idx]
            )

        self.refresh_project_resources()

    def set_activity_history_manager(
        self,
        manager,
    ):
        self.activity_history_manager = manager
        self.refresh_project_history()

    def _selected_project(self):
        idx = self._selected_project_index()
        items = self.project_manager.all()

        if 0 <= idx < len(items):
            return idx, items[idx]

        return -1, None

    @staticmethod
    def _project_workspace_folder(
        project,
    ):
        if not project:
            return None

        raw = (
            project.get("workspace_path")
            or project.get("local_path")
            or ""
        ).strip()

        if not raw:
            return None

        path = Path(raw).expanduser()

        if path.exists() and path.is_file():
            path = path.parent
        elif path.suffix and not path.is_dir():
            path = path.parent

        return (
            path
            if path.exists() and path.is_dir()
            else None
        )

    @staticmethod
    def _format_file_size(size):
        try:
            size = float(size)
        except Exception:
            return ""

        units = [
            "B",
            "KB",
            "MB",
            "GB",
        ]

        unit = units[0]
        for candidate in units:
            unit = candidate
            if (
                size < 1024
                or candidate == units[-1]
            ):
                break
            size /= 1024

        if unit == "B":
            return f"{int(size)} {unit}"

        return f"{size:.1f} {unit}"

    @staticmethod
    def _file_type_group(path):
        suffix = path.suffix.lower()

        if suffix == ".blend":
            return "blend"

        if suffix in {
            ".py",
            ".pyw",
            ".pyi",
        }:
            return "python"

        if suffix in {
            ".stl",
            ".3mf",
            ".obj",
            ".fbx",
            ".gltf",
            ".glb",
            ".ply",
            ".step",
            ".stp",
        }:
            return "3d"

        if suffix in {
            ".zip",
            ".7z",
            ".rar",
            ".tar",
            ".gz",
        }:
            return "archive"

        if suffix in {
            ".md",
            ".txt",
            ".json",
            ".csv",
            ".yaml",
            ".yml",
            ".ini",
            ".toml",
            ".log",
        }:
            return "text"

        if suffix in {
            ".png",
            ".jpg",
            ".jpeg",
            ".webp",
            ".gif",
            ".bmp",
            ".svg",
        }:
            return "image"

        return "other"

    def refresh_project_resources(self):
        self.refresh_project_files()
        self.refresh_project_related_chats()
        self.refresh_project_history()

    def _current_url_project(
        self,
    ):
        return self.project_manager.find_by_chat_url(
            self.current_page_url
        )

    def open_current_project_chat(
        self,
    ):
        _idx, project = self._current_url_project()

        if project is None:
            self.set_status(
                "現在URLに対応するプロジェクトがありません"
            )
            return

        url = (
            project.get(
                "chat_url",
                "",
            )
            or ""
        ).strip()

        if url:
            self.open_url_requested.emit(
                url
            )

    def open_current_project_workspace(
        self,
    ):
        _idx, project = self._current_url_project()

        if project is None:
            return

        raw = (
            project.get("workspace_path")
            or project.get("local_path")
            or ""
        ).strip()

        if raw:
            self.open_local_path_requested.emit(
                raw
            )

    def copy_current_project_workspace(
        self,
    ):
        _idx, project = self._current_url_project()

        if project is None:
            self.set_status(
                "現在URLに対応するプロジェクトがありません"
            )
            return

        raw = (
            project.get("workspace_path")
            or project.get("local_path")
            or ""
        ).strip()

        if not raw:
            self.set_status(
                "作業フォルダが未設定です"
            )
            return

        QApplication.clipboard().setText(
            raw
        )
        self.set_status(
            "作業フォルダのパスをコピーしました"
        )

    def refresh_project_files(self, *_):
        self._project_file_cache = []

        _idx, project = self._selected_project()
        workspace = self._project_workspace_folder(
            project
        )

        if workspace is None:
            self._render_project_files()
            return

        ignored_parts = {
            ".git",
            ".venv",
            "__pycache__",
            "node_modules",
        }

        files = []

        try:
            for path in workspace.rglob("*"):
                if not path.is_file():
                    continue

                try:
                    relative_path = path.relative_to(
                        workspace
                    )
                except Exception:
                    relative_path = Path(
                        path.name
                    )

                if any(
                    part in ignored_parts
                    for part in relative_path.parts
                ):
                    continue

                try:
                    stat = path.stat()
                except OSError:
                    continue

                files.append({
                    "modified": stat.st_mtime,
                    "path": path,
                    "relative": str(
                        relative_path
                    ),
                    "size": stat.st_size,
                    "type": self._file_type_group(
                        path
                    ),
                })

                if len(files) >= 1600:
                    break

        except OSError:
            files = []

        files.sort(
            key=lambda value: value[
                "modified"
            ],
            reverse=True,
        )

        self._project_file_cache = files[:500]
        self._render_project_files()

    def _render_project_files(
        self,
        *_,
    ):
        self.project_file_tree.clear()

        query = (
            self.project_file_search_edit.text()
            .strip()
            .lower()
            if hasattr(
                self,
                "project_file_search_edit",
            )
            else ""
        )

        type_filter = (
            self.project_file_type_combo.currentData()
            if hasattr(
                self,
                "project_file_type_combo",
            )
            else "all"
        )

        visible = []

        for entry in self._project_file_cache:
            relative = entry[
                "relative"
            ]

            if (
                query
                and query
                not in relative.lower()
            ):
                continue

            if (
                type_filter != "all"
                and entry["type"]
                != type_filter
            ):
                continue

            visible.append(
                entry
            )

        # 描画負荷を抑えるため、表示は直近200件まで。
        for entry in visible[:200]:
            modified_text = datetime.fromtimestamp(
                entry["modified"]
            ).strftime(
                "%m/%d %H:%M"
            )

            item = QTreeWidgetItem([
                entry["relative"],
                modified_text,
                self._format_file_size(
                    entry["size"]
                ),
            ])
            item.setData(
                0,
                Qt.UserRole,
                str(
                    entry["path"]
                ),
            )
            item.setToolTip(
                0,
                str(
                    entry["path"]
                ),
            )
            self.project_file_tree.addTopLevelItem(
                item
            )

        if not self._project_file_cache:
            _idx, project = self._selected_project()
            workspace = self._project_workspace_folder(
                project
            )

            message = (
                "作業フォルダが未設定、または見つかりません"
                if workspace is None
                else "ファイルはまだありません"
            )

            item = QTreeWidgetItem([
                message,
                "",
                "",
            ])
            item.setFlags(
                item.flags()
                & ~Qt.ItemIsSelectable
            )
            self.project_file_tree.addTopLevelItem(
                item
            )
        elif not visible:
            item = QTreeWidgetItem([
                "条件に一致するファイルはありません",
                "",
                "",
            ])
            item.setFlags(
                item.flags()
                & ~Qt.ItemIsSelectable
            )
            self.project_file_tree.addTopLevelItem(
                item
            )

        total = len(
            self._project_file_cache
        )
        shown = min(
            len(visible),
            200,
        )

        if hasattr(
            self,
            "project_file_summary_label",
        ):
            self.project_file_summary_label.setText(
                f"{shown}件表示 / {total}件取得"
            )

        for column in range(3):
            self.project_file_tree.resizeColumnToContents(
                column
            )

    def _open_selected_project_file(
        self,
        item=None,
        _column=0,
    ):
        item = (
            item
            or self.project_file_tree.currentItem()
        )

        if item is None:
            return

        path = item.data(
            0,
            Qt.UserRole,
        )

        if path:
            self.open_local_path_requested.emit(
                str(path)
            )

    def _project_file_context_menu(
        self,
        pos,
    ):
        item = self.project_file_tree.itemAt(
            pos
        )

        if item is None:
            return

        path_value = item.data(
            0,
            Qt.UserRole,
        )

        if not path_value:
            return

        path = Path(
            str(path_value)
        )

        menu = QMenu(
            self
        )

        open_action = menu.addAction(
            "開く"
        )
        folder_action = menu.addAction(
            "親フォルダを開く"
        )
        menu.addSeparator()
        copy_path_action = menu.addAction(
            "フルパスをコピー"
        )
        copy_name_action = menu.addAction(
            "ファイル名をコピー"
        )

        chosen = menu.exec(
            self.project_file_tree.viewport().mapToGlobal(
                pos
            )
        )

        if chosen == open_action:
            self.open_local_path_requested.emit(
                str(path)
            )
        elif chosen == folder_action:
            self.open_local_path_requested.emit(
                str(path.parent)
            )
        elif chosen == copy_path_action:
            QApplication.clipboard().setText(
                str(path)
            )
            self.set_status(
                "ファイルパスをコピーしました"
            )
        elif chosen == copy_name_action:
            QApplication.clipboard().setText(
                path.name
            )
            self.set_status(
                "ファイル名をコピーしました"
            )

    def _project_chat_urls(
        self,
        project,
    ):
        urls = []

        if not project:
            return urls

        primary = (
            project.get(
                "chat_url",
                "",
            )
            or ""
        ).strip()

        if primary:
            urls.append(
                primary
            )

        for url in project.get(
            "chat_urls",
            [],
        ):
            url = (
                str(url)
                if url is not None
                else ""
            ).strip()

            if (
                url
                and url not in urls
            ):
                urls.append(
                    url
                )

        return urls

    @staticmethod
    def _fallback_chat_label(
        url,
    ):
        clean = (
            url
            or ""
        ).rstrip("/")

        tail = clean.rsplit(
            "/",
            1,
        )[-1]

        if (
            tail
            and tail != "chatgpt.com"
        ):
            if len(tail) > 18:
                tail = (
                    tail[:8]
                    + "…"
                    + tail[-6:]
                )
            return tail

        return "ChatGPT"

    def refresh_project_related_chats(
        self,
        *_,
    ):
        self.project_chat_list.clear()

        _idx, project = self._selected_project()

        if project is None:
            if hasattr(
                self,
                "project_chat_summary_label",
            ):
                self.project_chat_summary_label.setText(
                    "0件"
                )
            return

        urls = self._project_chat_urls(
            project
        )

        chat_titles = (
            project.get(
                "chat_titles",
                {},
            )
            if isinstance(
                project.get(
                    "chat_titles",
                    {},
                ),
                dict,
            )
            else {}
        )

        for index, url in enumerate(
            urls
        ):
            title = (
                chat_titles.get(
                    url,
                    "",
                )
                or self._fallback_chat_label(
                    url
                )
            )

            prefix = (
                "★ "
                if index == 0
                else "• "
            )

            item = QListWidgetItem(
                prefix + title
            )
            item.setData(
                Qt.UserRole,
                url,
            )
            item.setToolTip(
                url
            )
            self.project_chat_list.addItem(
                item
            )

        if hasattr(
            self,
            "project_chat_summary_label",
        ):
            self.project_chat_summary_label.setText(
                f"{len(urls)}件 "
                "（★＝主チャット）"
            )

    def open_selected_project_related_chat(
        self,
    ):
        item = self.project_chat_list.currentItem()

        if item is None:
            self.open_project_chat()
            return

        url = item.data(
            Qt.UserRole
        )

        if url:
            self.open_url_requested.emit(
                str(url)
            )

    def _project_chat_context_menu(
        self,
        pos,
    ):
        item = self.project_chat_list.itemAt(
            pos
        )

        if item is None:
            return

        url = (
            item.data(
                Qt.UserRole
            )
            or ""
        ).strip()

        if not url:
            return

        idx, project = self._selected_project()

        if project is None:
            return

        menu = QMenu(
            self
        )

        open_action = menu.addAction(
            "開く"
        )
        primary_action = menu.addAction(
            "主チャットにする"
        )
        rename_action = menu.addAction(
            "表示名を変更"
        )
        menu.addSeparator()
        copy_action = menu.addAction(
            "URLをコピー"
        )
        delete_action = menu.addAction(
            "関連から削除"
        )

        chosen = menu.exec(
            self.project_chat_list.viewport().mapToGlobal(
                pos
            )
        )

        if chosen == open_action:
            self.open_url_requested.emit(
                url
            )
            return

        if chosen == copy_action:
            QApplication.clipboard().setText(
                url
            )
            self.set_status(
                "チャットURLをコピーしました"
            )
            return

        urls = self._project_chat_urls(
            project
        )
        titles = dict(
            project.get(
                "chat_titles",
                {},
            )
            if isinstance(
                project.get(
                    "chat_titles",
                    {},
                ),
                dict,
            )
            else {}
        )

        if chosen == primary_action:
            if url in urls:
                urls.remove(
                    url
                )
                urls.insert(
                    0,
                    url,
                )

                self.project_manager.update(
                    idx,
                    {
                        "chat_url": url,
                        "chat_urls": urls,
                    },
                )
                self.refresh_projects()
                self._select_project_by_index(
                    idx
                )
                self.refresh_project_related_chats()
                self.refresh_current_project_context()
                self.set_status(
                    "主チャットを変更しました"
                )
            return

        if chosen == rename_action:
            current_name = (
                titles.get(
                    url,
                    "",
                )
                or self._fallback_chat_label(
                    url
                )
            )

            value, ok = QInputDialog.getText(
                self,
                "関連チャットの表示名",
                "表示名",
                text=current_name,
            )

            value = value.strip()

            if ok:
                if value:
                    titles[
                        url
                    ] = value
                else:
                    titles.pop(
                        url,
                        None,
                    )

                self.project_manager.update(
                    idx,
                    {
                        "chat_titles": titles,
                    },
                )
                self.refresh_project_related_chats()
            return

        if chosen == delete_action:
            self.remove_selected_project_related_chat()

    def add_current_url_to_selected_project(
        self,
    ):
        idx, project = self._selected_project()

        if project is None:
            return

        url = (
            self.current_page_url
            or ""
        ).strip()

        if (
            not url
            or "chatgpt.com" not in url
        ):
            QMessageBox.information(
                self,
                "関連チャット",
                "ChatGPTのチャットを開いてから追加してください。",
            )
            return

        urls = self._project_chat_urls(
            project
        )

        titles = dict(
            project.get(
                "chat_titles",
                {},
            )
            if isinstance(
                project.get(
                    "chat_titles",
                    {},
                ),
                dict,
            )
            else {}
        )

        changed = False

        if url not in urls:
            urls.append(
                url
            )
            changed = True

        title = (
            self.current_page_title
            or ""
        ).strip()

        if title and titles.get(
            url
        ) != title:
            titles[
                url
            ] = title
            changed = True

        if changed:
            self.project_manager.update(
                idx,
                {
                    "chat_urls": urls,
                    "chat_titles": titles,
                },
            )
            self.refresh_projects()
            self._select_project_by_index(
                idx
            )
            self.refresh_project_related_chats()
            self.refresh_current_project_context()
            self.set_status(
                "現在のチャットを関連チャットへ追加しました"
            )
        else:
            self.set_status(
                "このチャットは既に登録されています"
            )

    def remove_selected_project_related_chat(
        self,
    ):
        idx, project = self._selected_project()
        item = self.project_chat_list.currentItem()

        if (
            project is None
            or item is None
        ):
            return

        target = (
            item.data(
                Qt.UserRole
            )
            or ""
        ).strip()

        urls = self._project_chat_urls(
            project
        )

        if target not in urls:
            return

        urls.remove(
            target
        )

        titles = dict(
            project.get(
                "chat_titles",
                {},
            )
            if isinstance(
                project.get(
                    "chat_titles",
                    {},
                ),
                dict,
            )
            else {}
        )
        titles.pop(
            target,
            None,
        )

        self.project_manager.update(
            idx,
            {
                "chat_url": (
                    urls[0]
                    if urls
                    else ""
                ),
                "chat_urls": urls,
                "chat_titles": titles,
            },
        )

        self.refresh_projects()
        self._select_project_by_index(
            idx
        )
        self.refresh_project_related_chats()
        self.refresh_current_project_context()
        self.set_status(
            "関連チャットを削除しました"
        )

    def _open_project_history_item(
        self,
        item,
    ):
        path = item.data(
            Qt.UserRole
        )

        if path:
            self.open_local_path_requested.emit(
                str(path)
            )

    def refresh_project_history(
        self,
        *_,
    ):
        self._project_history_cache = []

        if self.activity_history_manager is None:
            self._render_project_history()
            return

        _idx, project = self._selected_project()

        if project is None:
            self._render_project_history()
            return

        self._project_history_cache = (
            self.activity_history_manager.recent_for_project(
                project,
                limit=250,
            )
        )
        self._render_project_history()

    def _render_project_history(
        self,
        *_,
    ):
        self.project_history_list.clear()

        query = (
            self.project_history_search_edit.text()
            .strip()
            .lower()
            if hasattr(
                self,
                "project_history_search_edit",
            )
            else ""
        )

        type_filter = (
            self.project_history_type_combo.currentData()
            if hasattr(
                self,
                "project_history_type_combo",
            )
            else "all"
        )

        icons = {
            "download": "⬇",
            "automation": "▶",
            "recovery": "↻",
        }

        visible = []

        for entry in self._project_history_cache:
            event_type = (
                entry.get(
                    "type",
                    "",
                )
                or ""
            )

            if (
                type_filter != "all"
                and event_type
                != type_filter
            ):
                continue

            search_blob = " ".join([
                str(
                    entry.get(
                        "title",
                        "",
                    )
                ),
                str(
                    entry.get(
                        "status",
                        "",
                    )
                ),
                str(
                    entry.get(
                        "detail",
                        "",
                    )
                ),
                str(
                    entry.get(
                        "path",
                        "",
                    )
                ),
            ]).lower()

            if (
                query
                and query not in search_blob
            ):
                continue

            visible.append(
                entry
            )

        for entry in visible[:200]:
            timestamp = (
                entry.get(
                    "timestamp",
                    "",
                )
                or ""
            )

            try:
                dt = datetime.fromisoformat(
                    timestamp
                )
                stamp = dt.strftime(
                    "%m/%d %H:%M:%S"
                )
            except Exception:
                stamp = timestamp

            icon = icons.get(
                entry.get(
                    "type",
                    "",
                ),
                "•",
            )

            status = (
                entry.get(
                    "status",
                    "",
                )
                or ""
            )

            title = (
                entry.get(
                    "title",
                    "",
                )
                or ""
            )

            display = (
                f"{icon} {stamp}  {title}"
            )

            if status:
                display += (
                    f" [{status}]"
                )

            item = QListWidgetItem(
                display
            )

            detail_parts = [
                entry.get(
                    "detail",
                    "",
                ),
                entry.get(
                    "path",
                    "",
                ),
            ]

            detail = "\n".join(
                part
                for part in detail_parts
                if part
            )

            if detail:
                item.setToolTip(
                    detail
                )

            if entry.get(
                "path"
            ):
                item.setData(
                    Qt.UserRole,
                    entry.get(
                        "path"
                    ),
                )

            self.project_history_list.addItem(
                item
            )

        if not visible:
            self.project_history_list.addItem(
                "条件に一致する履歴はありません"
                if self._project_history_cache
                else "履歴はまだありません"
            )

        if hasattr(
            self,
            "project_history_summary_label",
        ):
            self.project_history_summary_label.setText(
                f"{min(len(visible), 200)}件表示 / "
                f"{len(self._project_history_cache)}件"
            )

    def add_project_with_current_page(
        self,
        url: str,
        title: str,
    ):
        clean_title = (
            title
            or "新しいプロジェクト"
        ).strip()

        seed = {
            "name": clean_title,
            "chat_url": (
                url
                if "chatgpt.com" in (
                    url or ""
                )
                else ""
            ),
            "chat_urls": (
                [url]
                if "chatgpt.com" in (
                    url or ""
                )
                else []
            ),
            "chat_titles": (
                {
                    url: clean_title
                }
                if (
                    url
                    and "chatgpt.com" in url
                )
                else {}
            ),
            "status": "Active",
            "next_action": "",
            "progress": 0,
            "local_path": "",
            "tags": [],
            "favorite": False,
            "automation_mode": "repeat",
            "default_prompt": "",
            "prompt_sequence": [],
            "repeat_count": self.repeat_count(),
            "stable_seconds": self.stable_seconds(),
            "cooldown_seconds": self.cooldown_seconds(),
            "timeout_minutes": self.timeout_minutes(),
            "auto_recover": self.auto_recover(),
            "max_retries": self.max_retries(),
            "retry_delay_seconds": self.retry_delay_seconds(),
            "no_activity_seconds": self.no_activity_seconds(),
            "notes": "",
        }

        self.add_project(
            seed
        )

    def add_project(
        self,
        seed=None,
    ):
        dlg = ProjectDialog(
            self,
            seed or {},
            current_url=self.current_page_url,
        )

        if dlg.exec() == QDialog.Accepted:
            item = dlg.value()

            if item["name"]:
                self.project_manager.add(
                    item
                )
                target = len(
                    self.project_manager.all()
                ) - 1
                self.refresh_all()
                self._show_tab_by_name(
                    "プロジェクト"
                )
                self._select_project_by_index(
                    target
                )
                self.set_status(
                    "プロジェクトを追加しました"
                )

    def edit_project(self):
        idx = self._selected_project_index()
        items = self.project_manager.all()

        if not (
            0 <= idx < len(items)
        ):
            return

        # メイン画面上で変更した自動継続設定も先に保存。
        self.save_current_project_automation(
            silent=True
        )
        items = self.project_manager.all()

        dlg = ProjectDialog(
            self,
            items[idx],
            current_url=self.current_page_url,
        )

        if dlg.exec() == QDialog.Accepted:
            item = dlg.value()

            if item["name"]:
                self.project_manager.update(
                    idx,
                    item,
                )
                self.refresh_all()
                self._select_project_by_index(
                    idx
                )
                self.set_status(
                    "プロジェクトを更新しました"
                )

    def delete_project(self):
        idx = self._selected_project_index()

        if idx >= 0:
            self.project_manager.delete(
                idx
            )
            self.refresh_all()

    def open_project_chat(self):
        idx = self._selected_project_index()
        items = self.project_manager.all()

        if 0 <= idx < len(items):
            # ダブルクリック時も、そのプロジェクトの自動継続設定は
            # 既に選択時に読み込まれている。
            url = items[idx].get(
                "chat_url",
                "",
            )

            if url:
                self.open_url_requested.emit(
                    url
                )
            else:
                QMessageBox.information(
                    self,
                    "プロジェクト",
                    "このプロジェクトには関連チャットURLがありません。",
                )

    def open_project_path(self):
        idx = self._selected_project_index()
        items = self.project_manager.all()

        if 0 <= idx < len(items):
            path = items[idx].get(
                "local_path",
                "",
            )

            if path:
                self.open_local_path_requested.emit(
                    path
                )

    # 旧ボタン/旧外部呼出しとの互換用。
    def load_project_prompt(self):
        idx = self._selected_project_index()
        items = self.project_manager.all()

        if 0 <= idx < len(items):
            self.set_automation_mode(
                "repeat"
            )
            self.set_prompt(
                items[idx].get(
                    "default_prompt",
                    "",
                )
            )
            self._show_tab_by_name(
                "プロジェクト"
            )

    def load_project_sequence(self):
        idx = self._selected_project_index()
        items = self.project_manager.all()

        if 0 <= idx < len(items):
            self.set_automation_mode(
                "sequence"
            )
            self.set_sequence_text(
                "\n".join(
                    items[idx].get(
                        "prompt_sequence",
                        [],
                    )
                )
            )
            self._show_tab_by_name(
                "プロジェクト"
            )

    def show_project_notes(self, *_):
        items = self.project_manager.all()
        idx = self._selected_project_index()

        if 0 <= idx < len(items):
            item = items[idx]
            lines = [
                (
                    "状態: "
                    + STATUS_LABELS.get(
                        item.get(
                            "status",
                            "Active",
                        ),
                        item.get(
                            "status",
                            "Active",
                        ),
                    )
                ),
                (
                    f"進捗: "
                    f"{item.get('progress', 0)}%"
                ),
            ]

            if item.get(
                "next_action"
            ):
                lines.append(
                    "次: "
                    + item.get(
                        "next_action",
                        "",
                    )
                )

            tags = item.get(
                "tags",
                [],
            )
            if tags:
                lines.append(
                    "Tags: "
                    + ", ".join(tags)
                )

            if item.get(
                "notes"
            ):
                lines.append(
                    item.get(
                        "notes",
                        "",
                    )
                )

            self.project_notes.setPlainText(
                "\n".join(
                    lines
                )
            )

        else:
            self.project_notes.clear()

    # ------------------------------------------------------------
    # People
    # ------------------------------------------------------------
    def refresh_people(self, *_):
        current_id = self._selected_person_id()
        query = (
            self.people_filter.text()
            .strip()
            .lower()
        )

        items = self.people_manager.all()

        items.sort(
            key=lambda x: (
                not bool(
                    x.get(
                        "favorite",
                        False,
                    )
                ),
                x.get(
                    "name",
                    "",
                ).lower(),
            )
        )

        self.people_list.clear()

        for item in items:
            if (
                self.people_favorites_only.isChecked()
                and not item.get(
                    "favorite"
                )
            ):
                continue

            event_text = []

            for event in item.get(
                "events",
                [],
            ):
                event_text.extend([
                    event.get(
                        "date",
                        "",
                    ),
                    event.get(
                        "title",
                        "",
                    ),
                    event.get(
                        "details",
                        "",
                    ),
                    event.get(
                        "impression_change",
                        "",
                    ),
                ])

            blob = " ".join([
                item.get(
                    "name",
                    "",
                ),
                item.get(
                    "relation",
                    "",
                ),
                item.get(
                    "likes",
                    "",
                ),
                item.get(
                    "dislikes",
                    "",
                ),
                item.get(
                    "impression",
                    "",
                ),
                item.get(
                    "facts",
                    "",
                ),
                item.get(
                    "notes",
                    "",
                ),
                " ".join(
                    item.get(
                        "tags",
                        [],
                    )
                ),
                " ".join(
                    event_text
                ),
            ]).lower()

            if query and query not in blob:
                continue

            prefix = (
                "★ "
                if item.get(
                    "favorite"
                )
                else ""
            )

            subtitle = (
                f" [{item.get('relation')}]"
                if item.get(
                    "relation"
                )
                else ""
            )

            li = QListWidgetItem(
                prefix
                + item.get(
                    "name",
                    "",
                )
                + subtitle
            )
            li.setData(
                Qt.UserRole,
                item.get(
                    "id"
                ),
            )
            self.people_list.addItem(
                li
            )

            if item.get(
                "id"
            ) == current_id:
                self.people_list.setCurrentItem(
                    li
                )

        self.show_person_detail()

    def _selected_person_id(self):
        item = (
            self.people_list.currentItem()
            if hasattr(
                self,
                "people_list",
            )
            else None
        )

        return (
            item.data(
                Qt.UserRole
            )
            if item
            else None
        )

    def _selected_person(self):
        person_id = self._selected_person_id()

        return (
            self.people_manager.get(
                person_id
            )
            if person_id
            else None
        )

    def add_person(self):
        dlg = PersonDialog(self)

        if dlg.exec() == QDialog.Accepted:
            item = dlg.value()

            if item["name"]:
                self.people_manager.add(
                    item
                )
                self.refresh_all()

    def edit_person(self):
        item = self._selected_person()

        if not item:
            return

        dlg = PersonDialog(
            self,
            item,
        )

        if dlg.exec() == QDialog.Accepted:
            new_item = dlg.value()

            if new_item["name"]:
                self.people_manager.update_by_id(
                    item["id"],
                    new_item,
                )
                self.refresh_all()

    def delete_person(self):
        person_id = self._selected_person_id()

        if person_id:
            self.people_manager.delete_by_id(
                person_id
            )
            self.refresh_all()

    def toggle_person_favorite(self):
        person_id = self._selected_person_id()

        if person_id:
            self.people_manager.toggle_favorite(
                person_id
            )
            self.refresh_people()
            self.refresh_global_search()

    def show_person_detail(self, *_):
        item = self._selected_person()

        self.people_event_list.clear()

        if not item:
            self.people_detail.clear()
            return

        lines = [
            f"名前: {item.get('name', '')}"
        ]

        if item.get(
            "relation"
        ):
            lines.append(
                "関係: "
                + item.get(
                    "relation"
                )
            )

        if item.get(
            "likes"
        ):
            lines.append(
                "好き: "
                + item.get(
                    "likes"
                )
            )

        if item.get(
            "dislikes"
        ):
            lines.append(
                "苦手: "
                + item.get(
                    "dislikes"
                )
            )

        if item.get(
            "tags"
        ):
            lines.append(
                "タグ: "
                + ", ".join(
                    item.get(
                        "tags",
                        [],
                    )
                )
            )

        if item.get(
            "impression"
        ):
            lines.append(
                "\n【自分から見た印象】\n"
                + item.get(
                    "impression"
                )
            )

        if item.get(
            "facts"
        ):
            lines.append(
                "\n【事実メモ】\n"
                + item.get(
                    "facts"
                )
            )

        if item.get(
            "notes"
        ):
            lines.append(
                "\n【その他メモ】\n"
                + item.get(
                    "notes"
                )
            )

        self.people_detail.setPlainText(
            "\n".join(lines)
        )

        for event in item.get(
            "events",
            [],
        ):
            text = (
                f"{event.get('date', '')} "
                f"{event.get('title', '')}"
            )

            if event.get(
                "impression_change"
            ):
                text += " ★印象変化"

            li = QListWidgetItem(
                text
            )
            li.setData(
                Qt.UserRole,
                event.get(
                    "id"
                ),
            )

            tooltip = event.get(
                "details",
                "",
            )

            if event.get(
                "impression_change"
            ):
                tooltip += (
                    "\n\n印象の変化:\n"
                    + event.get(
                        "impression_change"
                    )
                )

            li.setToolTip(
                tooltip
            )
            self.people_event_list.addItem(
                li
            )

    def _selected_person_event(self):
        person = self._selected_person()
        event_item = self.people_event_list.currentItem()

        if not person or not event_item:
            return None

        event_id = event_item.data(
            Qt.UserRole
        )

        for event in person.get(
            "events",
            [],
        ):
            if event.get(
                "id"
            ) == event_id:
                return event

        return None

    def add_person_event(self):
        person = self._selected_person()

        if not person:
            QMessageBox.information(
                self,
                "Chappy Hub",
                "先に人物を選択してください。",
            )
            return

        dlg = PersonEventDialog(
            self
        )

        if dlg.exec() == QDialog.Accepted:
            event = dlg.value()

            if not (
                event["title"]
                or event["details"]
            ):
                return

            self.people_manager.add_event(
                person["id"],
                event["date"],
                event["title"],
                event["details"],
                event["impression_change"],
            )

            self.refresh_people()
            self.refresh_global_search()

    def edit_person_event(self):
        person = self._selected_person()
        event = self._selected_person_event()

        if not person or not event:
            return

        dlg = PersonEventDialog(
            self,
            event,
        )

        if dlg.exec() == QDialog.Accepted:
            data = dlg.value()

            self.people_manager.update_event(
                person["id"],
                event["id"],
                data,
            )

            self.refresh_people()
            self.refresh_global_search()

    def delete_person_event(self):
        person = self._selected_person()
        event = self._selected_person_event()

        if not person or not event:
            return

        self.people_manager.delete_event(
            person["id"],
            event["id"],
        )

        self.refresh_people()
        self.refresh_global_search()

    def copy_person_profile(self):
        person = self._selected_person()

        if not person:
            return

        lines = [
            self.people_detail.toPlainText(),
            "",
            "【出来事履歴】",
        ]

        for event in person.get(
            "events",
            [],
        ):
            lines.append(
                f"- {event.get('date', '')} "
                f"{event.get('title', '')}"
            )

            if event.get(
                "details"
            ):
                lines.append(
                    "  "
                    + event.get(
                        "details"
                    )
                )

            if event.get(
                "impression_change"
            ):
                lines.append(
                    "  印象の変化: "
                    + event.get(
                        "impression_change"
                    )
                )

        QApplication.clipboard().setText(
            "\n".join(lines).strip()
        )

    # ------------------------------------------------------------
    # Memo
    # ------------------------------------------------------------
    def refresh_memos(self, *_):
        selected_filter = (
            self.memo_filter.currentText()
        )

        self.memo_list.clear()

        for item in self.memo_manager.all():
            if (
                selected_filter != "すべて"
                and item.get(
                    "category"
                ) != selected_filter
            ):
                continue

            body = item.get(
                "text",
                "",
            ).replace(
                "\n",
                " ",
            )

            if len(body) > 70:
                body = (
                    body[:67]
                    + "..."
                )

            li = QListWidgetItem(
                f"[{item.get('category', '未整理BOX')}] "
                f"{body}"
            )
            li.setData(
                Qt.UserRole,
                item.get(
                    "id"
                ),
            )
            li.setToolTip(
                f"{item.get('created_at', '')}\n\n"
                f"{item.get('text', '')}"
            )
            self.memo_list.addItem(
                li
            )

    def add_memo(self):
        text = self.memo_text.toPlainText().strip()

        if not text:
            return

        self.memo_manager.add(
            self.memo_category.currentText(),
            text,
        )
        self.memo_text.clear()
        self.refresh_all()

    def _selected_memo_id(self):
        item = self.memo_list.currentItem()

        return (
            item.data(
                Qt.UserRole
            )
            if item
            else None
        )

    def _selected_memo(self):
        memo_id = self._selected_memo_id()

        if not memo_id:
            return None

        for item in self.memo_manager.all():
            if item.get(
                "id"
            ) == memo_id:
                return item

        return None

    def delete_memo(self):
        memo_id = self._selected_memo_id()

        if memo_id:
            self.memo_manager.delete_by_id(
                memo_id
            )
            self.refresh_all()

    def copy_memo(self):
        item = self._selected_memo()

        if item:
            QApplication.clipboard().setText(
                item.get(
                    "text",
                    "",
                )
            )

    def edit_memo(self):
        item = self._selected_memo()

        if not item:
            return

        dlg = QDialog(self)
        dlg.setWindowTitle(
            "メモ編集"
        )

        layout = QVBoxLayout(
            dlg
        )

        category = QComboBox()
        category.addItems(
            DEFAULT_CATEGORIES
        )

        idx = category.findText(
            item.get(
                "category",
                "未整理BOX",
            )
        )

        if idx >= 0:
            category.setCurrentIndex(
                idx
            )

        edit = QPlainTextEdit(
            item.get(
                "text",
                "",
            )
        )

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok
            | QDialogButtonBox.Cancel
        )
        buttons.accepted.connect(
            dlg.accept
        )
        buttons.rejected.connect(
            dlg.reject
        )

        layout.addWidget(
            category
        )
        layout.addWidget(
            edit
        )
        layout.addWidget(
            buttons
        )

        if dlg.exec() == QDialog.Accepted:
            self.memo_manager.update_by_id(
                item.get(
                    "id"
                ),
                category.currentText(),
                edit.toPlainText().strip(),
            )
            self.refresh_all()



    # ------------------------------------------------------------
    # 使い方
    # ------------------------------------------------------------
    def _build_help_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)

        title = QLabel("<b>Chappy Hub の使い方</b>")
        layout.addWidget(title)

        self.help_text = QPlainTextEdit()
        self.help_text.setReadOnly(True)
        self.help_text.setPlainText(
            "■ 固定チャット\n"
            "フォルダごとによく使う会話を整理できます。\n"
            "左のチェックでお気に入り、右クリックでプロジェクト化できます。\n"
            "「今開いているチャットを登録」で現在URLを自動入力します。\n\n"

            "■ プロジェクト\n"
            "関連チャット・ファイル・自動継続を1つにまとめる場所です。\n"
            "一覧をダブルクリックすると関連チャットを開きます。\n"
            "追加時は現在開いているChatGPT URLが自動で入ります。\n\n"

            "・ファイル/フォルダを開く\n"
            "PC内の.py、仕様書、プロジェクトフォルダなどを開きます。\n\n"

            "・繰り返し指示\n"
            "毎回まったく同じ文章を送る機能です。\n"
            "例: 「そのまま開発を続けてー！」を5回。\n\n"

            "・手順セット\n"
            "回答ごとに違う文章を順番に送ります。\n"
            "例:\n"
            "  1回目 問題点を整理して\n"
            "  2回目 修正して\n"
            "  3回目 テストして\n"
            "  4回目 さらに改善して\n\n"

            "■ 自己開発\n"
            "専用の「自己開発」タブから起動できます。\n"
            "「自己開発を起動」を押すと、最新のCHAPPY_NEXTと"
            "更新テンプレート一式をまとめて現在チャットへ送信します。\n\n"

            "■ 自動継続\n"
            "プロジェクト画面に統合されています。\n"
            "「同じ指示を繰り返す / 指示を順番に送る」を選ぶと、"
            "片方の入力欄だけ表示されます。\n"
            "回数・安定待ち・待機・タイムアウトは「設定」タブにあります。\n"
            "F8で停止できます。\n\n"

            "■ 検索\n"
            "固定チャット・プロジェクトをまとめて探します。\n"
            "Ctrl+Kでも開けます。\n\n"

            "■ ダウンロード\n"
            "ChatGPT内のファイルリンクを押すと保存先ダイアログが開きます。\n\n"

            "■ バックアップ\n"
            "Chappy Hubに登録したデータをZIPへ保存・復元します。\n"
        )
        layout.addWidget(self.help_text, 1)

        self.tabs.addTab(tab, "使い方")

    # ------------------------------------------------------------
    # Dashboard
    # ------------------------------------------------------------
    def refresh_dashboard(self):
        if not hasattr(
            self,
            "dashboard_projects",
        ):
            return

        self.dashboard_projects.clear()
        self.dashboard_next_actions.clear()

        projects = self.project_manager.all()

        active = [
            (i, item)
            for i, item in enumerate(projects)
            if item.get(
                "status",
                "Active",
            ) == "Active"
        ]
        active.sort(
            key=lambda x: (
                not bool(
                    x[1].get(
                        "favorite",
                        False,
                    )
                ),
                -int(
                    x[1].get(
                        "progress",
                        0,
                    )
                ),
                x[1].get(
                    "name",
                    "",
                ).lower(),
            )
        )

        for i, item in active[:8]:
            row_text = (
                f"{'★ ' if item.get('favorite') else ''}"
                f"{item.get('name', '')} — "
                f"{item.get('progress', 0)}%"
            )
            li = QListWidgetItem(
                row_text
            )
            li.setData(
                Qt.UserRole,
                i,
            )
            self.dashboard_projects.addItem(
                li
            )

            if item.get(
                "next_action"
            ):
                ni = QListWidgetItem(
                    f"{item.get('name', '')}: "
                    f"{item.get('next_action', '')}"
                )
                ni.setData(
                    Qt.UserRole,
                    i,
                )
                self.dashboard_next_actions.addItem(
                    ni
                )

    def _open_dashboard_project(self, item):
        idx = item.data(Qt.UserRole)
        if idx is None:
            return

        self.project_favorites_only.setChecked(False)
        self.project_status_filter.setCurrentIndex(0)
        self.refresh_projects()
        self._show_tab_by_name(
            "プロジェクト"
        )

        for row in range(self.project_list.count()):
            candidate = self.project_list.item(row)
            if candidate.data(Qt.UserRole) == idx:
                self.project_list.setCurrentRow(row)
                break

    # ------------------------------------------------------------
    # Preset
    # ------------------------------------------------------------
    def refresh_presets(self):
        selected = self.preset_combo.currentText()
        self.preset_combo.clear()

        for item in self.preset_manager.all():
            self.preset_combo.addItem(
                item["name"]
            )

        idx = self.preset_combo.findText(
            selected
        )

        if idx >= 0:
            self.preset_combo.setCurrentIndex(
                idx
            )

    def load_selected_preset(self):
        item = self.preset_manager.get(
            self.preset_combo.currentText()
        )

        if item:
            self.set_prompt(
                item["prompt"]
            )

    def add_current_as_preset(self):
        name, ok = QInputDialog.getText(
            self,
            "プリセット追加",
            "プリセット名",
        )

        if not ok or not name.strip():
            return

        if not self.prompt().strip():
            QMessageBox.warning(
                self,
                "Chappy Hub",
                "先に通常Promptを入力してください。",
            )
            return

        self.preset_manager.upsert(
            name.strip(),
            self.prompt(),
        )
        self.refresh_presets()

    def delete_selected_preset(self):
        name = self.preset_combo.currentText()

        if name:
            self.preset_manager.delete(
                name
            )
            self.refresh_presets()
