"""Modal dialogs for zero-password portal setup, manual manuscripts, and status timelines."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QDesktopServices, QPixmap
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
from ..core.models import ManuscriptRecord, PortalAccount, StatusEvent
from ..core.normalize import format_due_countdown
from ..core.paths import publisher_logo_path
from ..core.scheduler import PollScheduler

STANDARD_STATUS_PRESETS: tuple[str, ...] = (
    "Submitted to Journal",
    "With Editor",
    "Under Review",
    "Required Reviews Completed",
    "Decision in Process",
    "Minor Revision",
    "Major Revision",
    "Accepted",
    "Rejected",
)


class PortalAccountDialog(QDialog):
    """Streamlined zero-password setup dialog: choose preset/URL and jump straight to webpage login."""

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
        self.open_login_after_save: bool = False

        assert self._adapter is not None
        meta = self._adapter.meta

        self.setWindowTitle(f"编辑 {meta.name}" if account else f"连接 {meta.name}")
        self.setMinimumWidth(540)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(14)

        header = QFrame()
        header.setProperty("class", "Card")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(14, 12, 14, 12)
        hl.setSpacing(12)

        badge = QLabel()
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setFixedSize(44, 44)
        logo_file = publisher_logo_path(meta.id)
        if logo_file.exists():
            badge.setPixmap(
                QPixmap(str(logo_file)).scaled(
                    44,
                    44,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
        else:
            badge.setText(meta.badge_text)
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

        help_lbl = QLabel(meta.help_text or meta.summary)
        help_lbl.setWordWrap(True)
        help_lbl.setStyleSheet(
            "background-color: rgba(30, 41, 59, 0.06); padding: 10px 12px; border-radius: 8px;"
        )
        root.addWidget(help_lbl)

        form = QFormLayout()
        form.setSpacing(10)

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
                le.setPlaceholderText(f.placeholder)
                w = le

            self._field_widgets[f.key] = w
            form.addRow(f.label + "：", w)

        root.addLayout(form)

        # Action footer: single clear primary CTA
        footer = QHBoxLayout()
        footer.addStretch(1)
        cancel_btn = QPushButton("取消")
        cancel_btn.clicked.connect(self.reject)

        if meta.supports_interactive_login:
            save_only_btn = QPushButton("仅保存")
            save_only_btn.clicked.connect(lambda: self._submit(open_login=False))
            login_btn = QPushButton("保存并打开网页登录")
            login_btn.setProperty("class", "AccentBtn")
            login_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            login_btn.clicked.connect(lambda: self._submit(open_login=True))
            footer.addWidget(cancel_btn)
            footer.addWidget(save_only_btn)
            footer.addWidget(login_btn)
        else:
            save_btn = QPushButton("保存并同步")
            save_btn.setProperty("class", "PrimaryBtn")
            save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            save_btn.clicked.connect(lambda: self._submit(open_login=False))
            footer.addWidget(cancel_btn)
            footer.addWidget(save_btn)

        root.addLayout(footer)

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

    def _submit(self, *, open_login: bool) -> None:
        assert self._adapter is not None
        for f in self._adapter.meta.fields:
            if not f.required:
                continue
            if not self._read_field(f.key):
                QMessageBox.warning(self, "信息不完整", f"请填写「{f.label}」。")
                return
        self.open_login_after_save = open_login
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
        config: dict[str, Any] = {}
        for f in self._adapter.meta.fields:
            if f.key != "portal_url":
                config[f.key] = self._read_field(f.key)

        return {
            "account_id": self._editing.id if self._editing else None,
            "adapter_id": self._adapter_id,
            "display_name": name,
            "portal_url": portal_url,
            "username": "",
            "password": "",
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
        self.status_combo = QComboBox()
        self.status_combo.setEditable(True)
        for st in STANDARD_STATUS_PRESETS:
            self.status_combo.addItem(st)
        self.status_combo.setCurrentText("Under Review")
        self.date_edit = QLineEdit()
        self.date_edit.setPlaceholderText("YYYY-MM-DD（选填）")
        self.due_edit = QLineEdit()
        self.due_edit.setPlaceholderText("YYYY-MM-DD 或 YYYY-MM-DD HH:MM（返修截稿选填）")
        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText("投稿网页链接（选填）")

        form.addRow("期刊 / 会议：", self.journal_edit)
        form.addRow("稿件编号：", self.id_edit)
        form.addRow("论文标题：", self.title_edit)
        form.addRow("当前状态：", self.status_combo)
        form.addRow("投稿日期：", self.date_edit)
        form.addRow("回复截稿时间：", self.due_edit)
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
        on_due_update=None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._record = record
        self._on_manual_update = on_manual_update
        self._on_due_update = on_due_update
        self.setWindowTitle("稿件详情与状态时间线")
        self.setMinimumSize(640, 520)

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
        stage_lbl = QLabel(f"{record.stage.label_bilingual}  |  原文：{record.raw_status}")
        stage_lbl.setStyleSheet(f"color: {record.stage.color_hex}; font-weight: 600;")
        stage_lbl.setWordWrap(True)
        meta_form.addRow("当前状态：", stage_lbl)
        meta_form.addRow("投稿日期：", QLabel(record.submitted_date or "—"))
        if record.due_date:
            due_text, due_days = format_due_countdown(record.due_date)
            due_lbl = QLabel(due_text)
            due_color = "#DC2626" if (due_days is not None and due_days <= 3) else "#C85A3A"
            due_lbl.setStyleSheet(f"color: {due_color}; font-weight: 700;")
            meta_form.addRow("回复截稿时间：", due_lbl)
        else:
            meta_form.addRow("回复截稿时间：", QLabel("—"))
        meta_form.addRow("最近更新：", QLabel(record.updated_date or record.status_changed_at[:10]))
        root.addWidget(meta_box)

        if on_due_update is not None:
            due_row = QHBoxLayout()
            self._due_edit = QLineEdit(record.due_date)
            self._due_edit.setPlaceholderText("例如 2027-01-05 或 2027-01-05 12:59（留空清除）")
            save_due_btn = QPushButton("保存截稿时间")
            save_due_btn.clicked.connect(self._trigger_due_update)
            due_row.addWidget(QLabel("回复截稿时间："))
            due_row.addWidget(self._due_edit, 1)
            due_row.addWidget(save_due_btn)
            root.addLayout(due_row)

        if record.adapter_id == "manual" and on_manual_update is not None:
            upd_row = QHBoxLayout()
            self._new_status_combo = QComboBox()
            self._new_status_combo.setEditable(True)
            for st in STANDARD_STATUS_PRESETS:
                self._new_status_combo.addItem(st)
            self._new_status_combo.setCurrentText(record.raw_status)
            upd_btn = QPushButton("更新状态")
            upd_btn.setProperty("class", "PrimaryBtn")
            upd_btn.clicked.connect(self._trigger_update)
            upd_row.addWidget(QLabel("手动更新状态："))
            upd_row.addWidget(self._new_status_combo, 1)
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
            try:
                ts = datetime.fromisoformat(ev.detected_at.replace("Z", "+00:00")).astimezone().strftime("%Y-%m-%d %H:%M")
            except Exception:
                ts = ev.detected_at[:16].replace("T", " ")
            head = QLabel(f"{ts}   [{ev.new_stage.label_bilingual}]")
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
        val = self._new_status_combo.currentText().strip()
        if val and self._on_manual_update:
            self._on_manual_update(self._record.uid, val)
            self.accept()

    def _trigger_due_update(self) -> None:
        if self._on_due_update:
            self._on_due_update(self._record.uid, self._due_edit.text().strip())
            self.accept()
