"""Modal dialogs for publisher setup with presets, manual manuscripts, and status timelines."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..adapters import get_adapter
from ..core.browser import InteractiveLoginResult
from ..core.models import ManuscriptRecord, PortalAccount, StatusEvent
from ..core.scheduler import PollScheduler


class PortalAccountDialog(QDialog):
    """Tailored publisher setup dialog with verified journal presets and interactive login capture."""

    def __init__(
        self,
        scheduler: PollScheduler,
        *,
        adapter_id: str | None = None,
        account: PortalAccount | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._scheduler = scheduler
        self._editing = account
        self._adapter_id = account.adapter_id if account else (adapter_id or "ieee_portal")
        self._adapter = get_adapter(self._adapter_id)
        self._field_widgets: dict[str, QWidget] = {}
        self.captured_snapshots: list[tuple[str, str]] = []

        assert self._adapter is not None
        meta = self._adapter.meta

        self.setWindowTitle(f"编辑 {meta.name}" if account else f"连接 {meta.name}")
        self.setMinimumWidth(560)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(14)

        # Branded publisher header
        header = QFrame()
        header.setProperty("class", "Card")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(14, 12, 14, 12)
        hl.setSpacing(12)

        badge = QLabel(meta.badge_text)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setFixedSize(40, 40)
        badge.setStyleSheet(
            f"background-color: {meta.badge_color}; color: #FFFFFF; "
            "border-radius: 10px; font-weight: 700; font-size: 14px;"
        )
        hl.addWidget(badge)

        htext = QVBoxLayout()
        htext.setSpacing(2)
        htitle = QLabel(meta.name)
        htitle.setStyleSheet("font-size: 15px; font-weight: 700;")
        hsub = QLabel(meta.summary)
        hsub.setWordWrap(True)
        hsub.setProperty("class", "MutedText")
        htext.addWidget(htitle)
        htext.addWidget(hsub)
        hl.addLayout(htext, 1)
        root.addWidget(header)

        # Clear guidance box
        help_lbl = QLabel(meta.help_text or meta.summary)
        help_lbl.setWordWrap(True)
        help_lbl.setStyleSheet(
            "background-color: rgba(30, 41, 59, 0.06); padding: 10px 12px; border-radius: 8px;"
        )
        root.addWidget(help_lbl)

        form = QFormLayout()
        form.setSpacing(10)

        # Optional verified journal preset selector
        self._preset_combo: QComboBox | None = None
        if meta.presets and not account:
            self._preset_combo = QComboBox()
            for preset in meta.presets:
                self._preset_combo.addItem(preset.label, preset)
            self._preset_combo.currentIndexChanged.connect(self._on_preset_changed)
            form.addRow("常用期刊快捷选择：", self._preset_combo)

        self._name_edit = QLineEdit(account.display_name if account else meta.name)
        self._name_edit.setPlaceholderText(f"例如：{meta.name}")
        form.addRow("显示名称：", self._name_edit)

        for f in meta.fields:
            initial = ""
            if account:
                if f.key == "portal_url":
                    initial = account.portal_url
                elif f.key == "username":
                    initial = account.username
                elif f.key == "password":
                    initial = ""
                else:
                    initial = str(account.config.get(f.key, ""))
            elif f.key == "portal_url" and meta.default_url:
                initial = meta.default_url

            if f.multiline:
                w: QWidget = QPlainTextEdit()
                w.setPlainText(initial)
                w.setPlaceholderText(f.placeholder)
                w.setFixedHeight(96)
            else:
                le = QLineEdit()
                le.setText(initial)
                if f.secret:
                    le.setEchoMode(QLineEdit.EchoMode.Password)
                    le.setPlaceholderText(
                        "留空则保持原密码不变" if account else (f.placeholder or "本机 DPAPI 加密保存")
                    )
                else:
                    le.setPlaceholderText(f.placeholder)
                w = le

            self._field_widgets[f.key] = w
            form.addRow(f.label + "：", w)

        root.addLayout(form)

        # Interactive login row
        if meta.supports_interactive_login:
            login_box = QFrame()
            login_box.setProperty("class", "Card")
            lb_layout = QHBoxLayout(login_box)
            lb_layout.setContentsMargins(12, 10, 12, 10)
            lb_layout.setSpacing(10)
            self._login_btn = QPushButton("打开浏览器登录（推荐）")
            self._login_btn.setProperty("class", "AccentBtn")
            self._login_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self._login_btn.clicked.connect(self._on_interactive_login)
            self._login_status = QLabel("登录后切到稿件列表页再关闭浏览器，将自动记录会话并导入稿件。")
            self._login_status.setWordWrap(True)
            self._login_status.setProperty("class", "MutedText")
            lb_layout.addWidget(self._login_btn)
            lb_layout.addWidget(self._login_status, 1)
            root.addWidget(login_box)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        save_btn = buttons.button(QDialogButtonBox.StandardButton.Save)
        save_btn.setText("保存并同步")
        save_btn.setProperty("class", "PrimaryBtn")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        if self._preset_combo is not None:
            self._on_preset_changed(0)

    def _on_preset_changed(self, _index: int) -> None:
        if self._preset_combo is None:
            return
        preset = self._preset_combo.currentData()
        if preset is None:
            return
        url_widget = self._field_widgets.get("portal_url")
        if preset.url and isinstance(url_widget, QLineEdit):
            url_widget.setText(preset.url)
        if preset.display_name:
            self._name_edit.setText(preset.display_name)

    def _on_interactive_login(self) -> None:
        assert self._adapter is not None
        url_widget = self._field_widgets.get("portal_url")
        start_url = url_widget.text().strip() if isinstance(url_widget, QLineEdit) else ""
        if not start_url:
            start_url = self._adapter.meta.default_url
        if not start_url:
            QMessageBox.information(
                self,
                "请先填写网址",
                "该系统需要具体期刊网址才能打开登录页。请先从上方选择期刊预设，或粘贴该期刊的投稿网址。",
            )
            return

        self._login_btn.setEnabled(False)
        self._login_status.setText("浏览器已打开：请完成登录并进入你的稿件列表页，软件会自动实时监测。")
        tmp_acct = PortalAccount(
            id="preview_capture",
            adapter_id=self._adapter_id,
            display_name=self._name_edit.text().strip() or self._adapter.meta.name,
            portal_url=start_url,
        )

        def _on_live_snapshot(page_url: str, page_html: str) -> None:
            assert self._adapter is not None
            found = self._adapter.parse_captured_snapshots(tmp_acct, [(page_url, page_html)])
            if found:
                self.captured_snapshots = [(page_url, page_html)]
                if isinstance(url_widget, QLineEdit) and page_url.startswith(("http://", "https://")):
                    url_widget.setText(page_url)
                self._login_status.setText(
                    f"已实时检测到 {len(found)} 篇稿件！关闭浏览器并点击「保存并同步」即可立即导入。"
                )

        def _done(result: InteractiveLoginResult, err: str) -> None:
            self._login_btn.setEnabled(True)
            if err:
                self._login_status.setText("启动浏览器失败：" + err)
                return
            if result.snapshots:
                self.captured_snapshots = list(result.snapshots)
            if result.final_url and isinstance(url_widget, QLineEdit) and not url_widget.text().strip():
                url_widget.setText(result.final_url)
            if self.captured_snapshots:
                self._login_status.setText(
                    f"已捕获登录会话与浏览页面，点击「保存并同步」即可立即导入稿件。"
                )
            else:
                self._login_status.setText("登录会话已保存，点击「保存并同步」即可开始查询。")

        started = self._scheduler.launch_interactive_login(start_url, _done, on_snapshot=_on_live_snapshot)
        if not started:
            self._login_btn.setEnabled(True)
            self._login_status.setText("已有浏览器登录窗口正在运行，请先关闭它。")

    def _on_accept(self) -> None:
        assert self._adapter is not None
        for f in self._adapter.meta.fields:
            if not f.required:
                continue
            val = self._read_field(f.key)
            if not val:
                QMessageBox.warning(self, "信息不完整", f"请填写「{f.label}」。")
                return
        self.accept()

    def _read_field(self, key: str) -> str:
        w = self._field_widgets.get(key)
        if isinstance(w, QLineEdit):
            return w.text().strip()
        if isinstance(w, QPlainTextEdit):
            return w.toPlainText().strip()
        return ""

    def result_payload(self) -> dict[str, Any]:
        assert self._adapter is not None
        name = self._name_edit.text().strip() or self._adapter.meta.name
        portal_url = self._read_field("portal_url")
        username = self._read_field("username")
        raw_password = self._read_field("password")
        password: str | None = raw_password if raw_password else (None if self._editing else "")

        config: dict[str, Any] = {}
        for f in self._adapter.meta.fields:
            if f.key not in ("portal_url", "username", "password"):
                config[f.key] = self._read_field(f.key)

        return {
            "account_id": self._editing.id if self._editing else None,
            "adapter_id": self._adapter_id,
            "display_name": name,
            "portal_url": portal_url,
            "username": username,
            "password": password,
            "config": config,
        }


class ManualManuscriptDialog(QDialog):
    """Dialog for manually adding a paper when a venue has no online dashboard."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("手动添加稿件")
        self.setMinimumWidth(460)

        layout = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(10)

        self.journal_edit = QLineEdit()
        self.journal_edit.setPlaceholderText("例如：CVPR 2027 / IEEE TPAMI")
        self.id_edit = QLineEdit()
        self.id_edit.setPlaceholderText("例如：TPAMI-2026-12-0042（选填）")
        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText("论文标题")
        self.status_edit = QLineEdit("Under Review")
        self.status_edit.setPlaceholderText("例如：Submitted / With Editor / Under Review / Major Revision")
        self.date_edit = QLineEdit()
        self.date_edit.setPlaceholderText("YYYY-MM-DD（选填）")
        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText("投稿网页链接（选填）")

        form.addRow("期刊 / 会议：", self.journal_edit)
        form.addRow("稿件编号：", self.id_edit)
        form.addRow("论文标题：", self.title_edit)
        form.addRow("当前状态：", self.status_edit)
        form.addRow("投稿日期：", self.date_edit)
        form.addRow("详情链接：", self.url_edit)
        layout.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("添加稿件")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(self._validate)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _validate(self) -> None:
        if not self.journal_edit.text().strip() or not self.title_edit.text().strip():
            QMessageBox.warning(self, "信息不完整", "请填写「期刊 / 会议」与「论文标题」。")
            return
        self.accept()


class ManuscriptDetailDialog(QDialog):
    """Displays complete manuscript metadata, manual status update, and chronological timeline."""

    def __init__(
        self,
        record: ManuscriptRecord,
        events: list[StatusEvent],
        on_manual_update=None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._record = record
        self._on_manual_update = on_manual_update
        self.setWindowTitle("稿件详情与状态时间线")
        self.setMinimumSize(620, 480)

        root = QVBoxLayout(self)
        root.setSpacing(12)

        title = QLabel(record.title)
        title.setWordWrap(True)
        title.setStyleSheet("font-size: 16px; font-weight: 700;")
        root.addWidget(title)

        meta_box = QFrame()
        meta_box.setProperty("class", "Card")
        meta_form = QFormLayout(meta_box)
        meta_form.setContentsMargins(14, 12, 14, 12)
        meta_form.setSpacing(6)
        meta_form.addRow("期刊 / 会议：", QLabel(record.journal))
        meta_form.addRow("稿件编号：", QLabel(record.manuscript_id or "—"))
        stage_lbl = QLabel(f"{record.stage.label_zh}  ({record.raw_status})")
        stage_lbl.setStyleSheet(f"color: {record.stage.color_hex}; font-weight: 600;")
        stage_lbl.setWordWrap(True)
        meta_form.addRow("当前状态：", stage_lbl)
        meta_form.addRow("投稿日期：", QLabel(record.submitted_date or "—"))
        meta_form.addRow("最近更新：", QLabel(record.updated_date or record.status_changed_at[:10]))
        root.addWidget(meta_box)

        if record.adapter_id == "manual" and on_manual_update is not None:
            upd_row = QHBoxLayout()
            self._new_status_edit = QLineEdit(record.raw_status)
            upd_btn = QPushButton("更新状态")
            upd_btn.setProperty("class", "PrimaryBtn")
            upd_btn.clicked.connect(self._trigger_update)
            upd_row.addWidget(QLabel("手动更新状态："))
            upd_row.addWidget(self._new_status_edit, 1)
            upd_row.addWidget(upd_btn)
            root.addLayout(upd_row)

        tl_label = QLabel("状态时间线")
        tl_label.setStyleSheet("font-weight: 700; margin-top: 4px;")
        root.addWidget(tl_label)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        tl_host = QWidget()
        tl_layout = QVBoxLayout(tl_host)
        tl_layout.setSpacing(8)
        for ev in reversed(events):
            row = QFrame()
            row.setProperty("class", "Card")
            rl = QVBoxLayout(row)
            rl.setContentsMargins(12, 8, 12, 8)
            ts = ev.detected_at[:16].replace("T", " ")
            head = QLabel(f"{ts}   [{ev.new_stage.label_zh}]")
            head.setStyleSheet(f"color: {ev.new_stage.color_hex}; font-weight: 600; font-size: 12px;")
            body_text = f"{ev.old_status}  →  {ev.new_status}" if ev.old_status else ev.new_status
            body = QLabel(body_text)
            body.setWordWrap(True)
            rl.addWidget(head)
            rl.addWidget(body)
            tl_layout.addWidget(row)
        tl_layout.addStretch(1)
        scroll.setWidget(tl_host)
        root.addWidget(scroll, 1)

        footer = QHBoxLayout()
        if record.detail_url:
            open_btn = QPushButton("在浏览器中打开原网页")
            open_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(record.detail_url)))
            footer.addWidget(open_btn)
        footer.addStretch(1)
        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(self.accept)
        footer.addWidget(close_btn)
        root.addLayout(footer)

    def _trigger_update(self) -> None:
        val = self._new_status_edit.text().strip()
        if val and self._on_manual_update:
            self._on_manual_update(self._record.uid, val)
            self.accept()
