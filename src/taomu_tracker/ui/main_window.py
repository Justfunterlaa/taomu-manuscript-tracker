"""Main desktop window with manuscript dashboard, portal manager, settings, and Windows system tray."""

from __future__ import annotations

import pathlib

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QAction, QCloseEvent, QColor, QIcon, QPixmap
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QStackedWidget,
    QSystemTrayIcon,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME_EN, APP_NAME_ZH, APP_VERSION
from ..adapters import get_adapter
from ..core.models import CheckResult, ManuscriptRecord, Stage, StatusChange
from ..core.paths import asset_path, data_dir
from ..core.scheduler import PollScheduler
from ..core.storage import TrackerStore
from .dialogs import ManualManuscriptDialog, ManuscriptDetailDialog, PortalAccountDialog
from .theme import get_stylesheet


class MainWindow(QMainWindow):
    """Primary desktop interface for Taomu Manuscript Tracker."""

    def __init__(self, store: TrackerStore, scheduler: PollScheduler) -> None:
        super().__init__()
        self._store = store
        self._scheduler = scheduler
        self._filter_mode = "active"
        self._force_quit = False
        self._tray_notified_once = False
        self._displayed_records: list[ManuscriptRecord] = []

        self.setWindowTitle(f"{APP_NAME_ZH} - {APP_NAME_EN} v{APP_VERSION}")
        self.resize(1160, 760)
        self.setMinimumSize(940, 620)

        self._app_icon = self._load_icon()
        self.setWindowIcon(self._app_icon)

        self._build_ui()
        self._setup_tray()
        self._connect_signals()
        self._apply_theme()
        self.refresh_all_views()

        # Optional delayed check after startup if enabled accounts exist
        QTimer.singleShot(1500, self._startup_hint)

    def _load_icon(self) -> QIcon:
        ico = asset_path("taomu.ico")
        if ico.exists():
            return QIcon(str(ico))
        png = asset_path("taomu_256.png")
        if png.exists():
            return QIcon(str(png))
        return QIcon()

    # ───────────────────────── UI Construction ─────────────────────────

    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("CentralRoot")
        self.setCentralWidget(root)

        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Left navigation rail
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(220)
        sb_layout = QVBoxLayout(sidebar)
        sb_layout.setContentsMargins(16, 20, 16, 16)
        sb_layout.setSpacing(8)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        logo_lbl = QLabel()
        png_path = asset_path("taomu_256.png")
        if png_path.exists():
            logo_lbl.setPixmap(QPixmap(str(png_path)).scaled(38, 38, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        brand_text = QVBoxLayout()
        brand_text.setSpacing(1)
        t_lbl = QLabel(APP_NAME_ZH)
        t_lbl.setObjectName("BrandTitle")
        s_lbl = QLabel(f"Taomu Ecosystem v{APP_VERSION}")
        s_lbl.setObjectName("BrandSubtitle")
        brand_text.addWidget(t_lbl)
        brand_text.addWidget(s_lbl)
        brand_row.addWidget(logo_lbl)
        brand_row.addLayout(brand_text, 1)
        sb_layout.addLayout(brand_row)
        sb_layout.addSpacing(14)

        self._nav_buttons: list[QPushButton] = []
        for idx, label in enumerate(("投稿看板", "平台与账号", "运行日志", "设置与备份")):
            btn = QPushButton(label)
            btn.setProperty("class", "NavButton")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, i=idx: self._switch_page(i))
            sb_layout.addWidget(btn)
            self._nav_buttons.append(btn)

        sb_layout.addStretch(1)

        self._sync_now_btn = QPushButton("立即查询全部")
        self._sync_now_btn.setObjectName("PrimaryBtn")
        self._sync_now_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._sync_now_btn.clicked.connect(self._on_check_all)
        sb_layout.addWidget(self._sync_now_btn)

        self._add_manual_btn = QPushButton("手动添加稿件")
        self._add_manual_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._add_manual_btn.clicked.connect(self._on_add_manual)
        sb_layout.addWidget(self._add_manual_btn)

        outer.addWidget(sidebar)

        # Main stacked workspace
        self._stack = QStackedWidget()
        self._stack.addWidget(self._build_dashboard_page())
        self._stack.addWidget(self._build_accounts_page())
        self._stack.addWidget(self._build_logs_page())
        self._stack.addWidget(self._build_settings_page())
        outer.addWidget(self._stack, 1)

        self._switch_page(0)
        self.statusBar().showMessage("就绪：所有账号均使用本机 DPAPI 加密存储")

    def _build_dashboard_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 20, 24, 16)
        layout.setSpacing(14)

        # Header row
        head = QHBoxLayout()
        title = QLabel("投稿看板")
        title.setProperty("class", "SectionHeading")
        head.addWidget(title)
        head.addStretch(1)
        self._mark_seen_btn = QPushButton("全部标为已读")
        self._mark_seen_btn.clicked.connect(self._on_mark_all_seen)
        head.addWidget(self._mark_seen_btn)
        export_btn = QPushButton("导出 Markdown")
        export_btn.clicked.connect(self._on_export_markdown)
        head.addWidget(export_btn)
        layout.addLayout(head)

        # Stat cards row
        stats_row = QHBoxLayout()
        stats_row.setSpacing(12)
        self._stat_labels: dict[str, QLabel] = {}
        for key, label_text, accent in (
            ("active", "在投进行中", "#245C4F"),
            ("under_review", "外审中", "#2D7A6E"),
            ("revision", "需修改 / 返修", "#C85A3A"),
            ("accepted", "已接收", "#1F7A4C"),
            ("unseen", "新状态变动", "#B44B2D"),
        ):
            card = QFrame()
            card.setProperty("class", "StatCard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(14, 10, 14, 10)
            cl.setSpacing(2)
            num = QLabel("0")
            num.setProperty("class", "StatNumber")
            num.setStyleSheet(f"color: {accent};")
            cap = QLabel(label_text)
            cap.setProperty("class", "StatLabel")
            cl.addWidget(num)
            cl.addWidget(cap)
            stats_row.addWidget(card)
            self._stat_labels[key] = num
        layout.addLayout(stats_row)

        # Filter chips & search bar
        filter_row = QHBoxLayout()
        filter_row.setSpacing(8)
        self._filter_buttons: dict[str, QPushButton] = {}
        for mode, text in (
            ("active", "进行中"),
            ("under_review", "外审中"),
            ("revision", "需修改"),
            ("accepted", "已接收"),
            ("all", "全部稿件"),
        ):
            chip = QPushButton(text)
            chip.setProperty("class", "FilterChip")
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.clicked.connect(lambda _=False, m=mode: self._set_filter(m))
            filter_row.addWidget(chip)
            self._filter_buttons[mode] = chip

        filter_row.addStretch(1)
        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText("搜索期刊、稿件号、标题或状态...")
        self._search_edit.setFixedWidth(260)
        self._search_edit.textChanged.connect(self._render_manuscript_table)
        filter_row.addWidget(self._search_edit)
        layout.addLayout(filter_row)

        # Manuscripts table
        self._ms_table = QTableWidget(0, 6)
        self._ms_table.setHorizontalHeaderLabels(["期刊 / 会议", "稿件号", "论文标题", "阶段", "原始状态", "更新日期"])
        self._ms_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._ms_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._ms_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._ms_table.verticalHeader().setVisible(False)
        self._ms_table.setAlternatingRowColors(False)
        self._ms_table.setShowGrid(True)
        hdr = self._ms_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Interactive)
        hdr.resizeSection(4, 210)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        self._ms_table.doubleClicked.connect(self._on_open_selected_manuscript)
        layout.addWidget(self._ms_table, 1)

        # Bottom action bar
        foot = QHBoxLayout()
        hint = QLabel("双击任意一行查看完整状态时间线与原网页链接。")
        hint.setProperty("class", "MutedText")
        foot.addWidget(hint)
        foot.addStretch(1)
        detail_btn = QPushButton("查看详情 / 时间线")
        detail_btn.clicked.connect(self._on_open_selected_manuscript)
        del_btn = QPushButton("删除所选稿件")
        del_btn.setProperty("class", "DangerBtn")
        del_btn.clicked.connect(self._on_delete_selected_manuscript)
        foot.addWidget(detail_btn)
        foot.addWidget(del_btn)
        layout.addLayout(foot)

        self._update_filter_chips()
        return page

    def _build_accounts_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 20, 24, 16)
        layout.setSpacing(14)

        head = QHBoxLayout()
        title = QLabel("平台与账号管理")
        title.setProperty("class", "SectionHeading")
        head.addWidget(title)
        head.addStretch(1)
        add_btn = QPushButton("+ 添加投稿平台")
        add_btn.setProperty("class", "PrimaryBtn")
        add_btn.clicked.connect(self._on_add_account)
        head.addWidget(add_btn)
        layout.addLayout(head)

        tip = QLabel(
            "支持 IEEE ScholarOne、IEEE Author Portal、Elsevier 追踪链接、Editorial Manager、Springer Nature、"
            "MDPI、Wiley、PaperCept/IFAC、OpenReview、arXiv 及任意通用投稿网页。账号密码仅用本机 Windows DPAPI 加密保存。"
        )
        tip.setWordWrap(True)
        tip.setProperty("class", "MutedText")
        layout.addWidget(tip)

        self._acct_table = QTableWidget(0, 5)
        self._acct_table.setHorizontalHeaderLabels(["平台名称", "适配器类型", "同步状态", "上次成功", "说明 / 错误提示"])
        self._acct_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._acct_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._acct_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._acct_table.verticalHeader().setVisible(False)
        hdr = self._acct_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self._acct_table.doubleClicked.connect(self._on_edit_selected_account)
        layout.addWidget(self._acct_table, 1)

        actions = QHBoxLayout()
        check_one = QPushButton("立即查询所选平台")
        check_one.setProperty("class", "PrimaryBtn")
        check_one.clicked.connect(self._on_check_selected_account)
        login_one = QPushButton("打开浏览器登录")
        login_one.clicked.connect(self._on_login_selected_account)
        edit_one = QPushButton("编辑配置")
        edit_one.clicked.connect(self._on_edit_selected_account)
        del_one = QPushButton("移除平台")
        del_one.setProperty("class", "DangerBtn")
        del_one.clicked.connect(self._on_delete_selected_account)
        actions.addWidget(check_one)
        actions.addWidget(login_one)
        actions.addWidget(edit_one)
        actions.addStretch(1)
        actions.addWidget(del_one)
        layout.addLayout(actions)
        return page

    def _build_logs_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 20, 24, 16)
        layout.setSpacing(12)

        head = QHBoxLayout()
        title = QLabel("运行日志")
        title.setProperty("class", "SectionHeading")
        head.addWidget(title)
        head.addStretch(1)
        refresh_btn = QPushButton("刷新日志")
        refresh_btn.clicked.connect(self._render_logs)
        head.addWidget(refresh_btn)
        layout.addLayout(head)

        self._log_view = QPlainTextEdit()
        self._log_view.setReadOnly(True)
        layout.addWidget(self._log_view, 1)
        return page

    def _build_settings_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 20, 24, 16)
        layout.setSpacing(16)

        title = QLabel("设置与加密备份")
        title.setProperty("class", "SectionHeading")
        layout.addWidget(title)

        card = QFrame()
        card.setProperty("class", "Card")
        form = QFormLayout(card)
        form.setContentsMargins(18, 16, 18, 16)
        form.setSpacing(12)

        self._interval_combo = QComboBox()
        for mins, label in ((60, "每 1 小时"), (180, "每 3 小时（推荐）"), (360, "每 6 小时"), (720, "每 12 小时")):
            self._interval_combo.addItem(label, mins)
        form.addRow("自动轮询频率：", self._interval_combo)

        self._browser_combo = QComboBox()
        for val, label in (
            ("auto", "自动选择（优先本机 Edge，其次 Chrome / Chromium）"),
            ("msedge", "Microsoft Edge"),
            ("chrome", "Google Chrome"),
            ("chromium", "Playwright Chromium"),
        ):
            self._browser_combo.addItem(label, val)
        form.addRow("浏览器引擎：", self._browser_combo)

        self._theme_combo = QComboBox()
        self._theme_combo.addItem("桃牧暖纸浅色", "light")
        self._theme_combo.addItem("深炭护眼暗色", "dark")
        form.addRow("界面主题：", self._theme_combo)

        self._notify_cb = QCheckBox("稿件状态变化时发送 Windows 桌面通知")
        self._tray_cb = QCheckBox("点击窗口关闭按钮时最小化到系统托盘继续后台查询")
        self._headless_cb = QCheckBox("定时查询时使用无头静默模式（遇到验证码再手动打开浏览器）")
        form.addRow("桌面通知：", self._notify_cb)
        form.addRow("后台常驻：", self._tray_cb)
        form.addRow("查询模式：", self._headless_cb)

        save_btn = QPushButton("保存设置")
        save_btn.setProperty("class", "PrimaryBtn")
        save_btn.clicked.connect(self._on_save_settings)
        form.addRow("", save_btn)
        layout.addWidget(card)

        # Backup & Data Card
        bcard = QFrame()
        bcard.setProperty("class", "Card")
        bl = QVBoxLayout(bcard)
        bl.setContentsMargins(18, 16, 18, 16)
        bl.setSpacing(10)

        btitle = QLabel("数据目录与加密迁移")
        btitle.setStyleSheet("font-weight: 700;")
        bl.addWidget(btitle)
        loc = QLabel(f"当前本地数据目录：{data_dir()}")
        loc.setProperty("class", "MutedText")
        loc.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        bl.addWidget(loc)

        brow = QHBoxLayout()
        exp_btn = QPushButton("导出加密备份 (.taomu)")
        exp_btn.clicked.connect(self._on_export_backup)
        imp_btn = QPushButton("从加密备份恢复")
        imp_btn.clicked.connect(self._on_import_backup)
        clr_btn = QPushButton("清空全部本地数据")
        clr_btn.setProperty("class", "DangerBtn")
        clr_btn.clicked.connect(self._on_clear_all)
        brow.addWidget(exp_btn)
        brow.addWidget(imp_btn)
        brow.addStretch(1)
        brow.addWidget(clr_btn)
        bl.addLayout(brow)
        layout.addWidget(bcard)

        layout.addStretch(1)
        self._load_settings_controls()
        return page

    # ───────────────────────── Tray & Signals ─────────────────────────

    def _setup_tray(self) -> None:
        self._tray = QSystemTrayIcon(self._app_icon, self)
        self._tray.setToolTip(f"{APP_NAME_ZH} v{APP_VERSION}")

        menu = QMenu()
        act_show = QAction("打开主界面", self)
        act_show.triggered.connect(self._restore_from_tray)
        act_check = QAction("立即查询全部稿件", self)
        act_check.triggered.connect(self._on_check_all)
        act_quit = QAction("彻底退出程序", self)
        act_quit.triggered.connect(self.quit_application)

        menu.addAction(act_show)
        menu.addAction(act_check)
        menu.addSeparator()
        menu.addAction(act_quit)
        self._tray.setContextMenu(menu)
        self._tray.activated.connect(self._on_tray_activated)
        self._tray.show()

    def _connect_signals(self) -> None:
        self._scheduler.poll_state_changed.connect(self._on_poll_state_changed)
        self._scheduler.account_checking.connect(self._on_account_checking)
        self._scheduler.account_updated.connect(self._on_account_updated)
        self._scheduler.status_changes_detected.connect(self._on_status_changes)

    def _startup_hint(self) -> None:
        if not self._store.list_accounts():
            self.statusBar().showMessage("欢迎使用桃牧投稿追踪：请先在「平台与账号」添加投稿系统，或点击左下角「手动添加稿件」。")

    def _apply_theme(self) -> None:
        theme = str(self._store.get_settings().get("theme", "light"))
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(get_stylesheet(theme))

    # ───────────────────────── Navigation & Refresh ─────────────────────────

    def _switch_page(self, index: int) -> None:
        self._stack.setCurrentIndex(index)
        for i, btn in enumerate(self._nav_buttons):
            btn.setProperty("active", "true" if i == index else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        if index == 2:
            self._render_logs()

    def _set_filter(self, mode: str) -> None:
        self._filter_mode = mode
        self._update_filter_chips()
        self._render_manuscript_table()

    def _update_filter_chips(self) -> None:
        for mode, btn in self._filter_buttons.items():
            btn.setProperty("active", "true" if mode == self._filter_mode else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def refresh_all_views(self) -> None:
        self._render_manuscript_table()
        self._render_accounts_table()
        self._render_logs()

    def _render_manuscript_table(self) -> None:
        all_items = self._store.list_manuscripts(include_archived=False)
        self._stat_labels["active"].setText(str(sum(1 for m in all_items if m.stage.is_active)))
        self._stat_labels["under_review"].setText(str(sum(1 for m in all_items if m.stage == Stage.UNDER_REVIEW)))
        self._stat_labels["revision"].setText(str(sum(1 for m in all_items if m.stage == Stage.REVISION)))
        self._stat_labels["accepted"].setText(str(sum(1 for m in all_items if m.stage == Stage.ACCEPTED)))
        self._stat_labels["unseen"].setText(str(sum(1 for m in all_items if m.unseen)))

        query = self._search_edit.text().strip().lower()
        filtered: list[ManuscriptRecord] = []
        for m in all_items:
            if self._filter_mode == "active" and not m.stage.is_active:
                continue
            if self._filter_mode == "under_review" and m.stage != Stage.UNDER_REVIEW:
                continue
            if self._filter_mode == "revision" and m.stage != Stage.REVISION:
                continue
            if self._filter_mode == "accepted" and m.stage != Stage.ACCEPTED:
                continue
            if query:
                hay = f"{m.journal} {m.manuscript_id} {m.title} {m.raw_status} {m.stage.label_zh}".lower()
                if query not in hay:
                    continue
            filtered.append(m)

        self._displayed_records = filtered
        self._ms_table.setRowCount(len(filtered))
        for row, m in enumerate(filtered):
            prefix = "● " if m.unseen else ""
            j_item = QTableWidgetItem(prefix + m.journal)
            if m.unseen:
                j_item.setForeground(QColor("#C85A3A"))
            id_item = QTableWidgetItem(m.manuscript_id or "—")
            title_item = QTableWidgetItem(m.title)
            stage_item = QTableWidgetItem(m.stage.label_zh)
            stage_item.setForeground(QColor(m.stage.color_hex))
            status_item = QTableWidgetItem(m.raw_status)
            date_item = QTableWidgetItem(m.updated_date or m.submitted_date or m.status_changed_at[:10])

            for col, item in enumerate((j_item, id_item, title_item, stage_item, status_item, date_item)):
                item.setToolTip(m.raw_status if col in (3, 4) else m.title)
                self._ms_table.setItem(row, col, item)
            self._ms_table.setRowHeight(row, 38)

    def _render_accounts_table(self) -> None:
        accounts = [a for a in self._store.list_accounts() if a.adapter_id != "manual"]
        self._accounts_cache = accounts
        self._acct_table.setRowCount(len(accounts))
        status_labels = {
            "idle": "待查询",
            "ok": "正常",
            "needs_login": "需要登录",
            "error": "查询异常",
        }
        for row, a in enumerate(accounts):
            adapter = get_adapter(a.adapter_id)
            adapter_name = adapter.meta.name if adapter else a.adapter_id
            st_item = QTableWidgetItem(status_labels.get(a.last_status, a.last_status))
            if a.last_status == "ok":
                st_item.setForeground(QColor("#1F7A4C"))
            elif a.last_status in ("needs_login", "error"):
                st_item.setForeground(QColor("#C85A3A"))
            ok_ts = a.last_ok_at[:16].replace("T", " ") if a.last_ok_at else "尚未同步"
            note = a.last_error or a.portal_url or "—"

            self._acct_table.setItem(row, 0, QTableWidgetItem(a.display_name))
            self._acct_table.setItem(row, 1, QTableWidgetItem(adapter_name))
            self._acct_table.setItem(row, 2, st_item)
            self._acct_table.setItem(row, 3, QTableWidgetItem(ok_ts))
            self._acct_table.setItem(row, 4, QTableWidgetItem(note))
            self._acct_table.setRowHeight(row, 36)

    def _render_logs(self) -> None:
        rows = self._store.list_logs(150)
        lines = [
            f"[{r['created_at'][:19].replace('T', ' ')}] [{r['level'].upper()}] {r['source']} | {r['message']}"
            for r in rows
        ]
        self._log_view.setPlainText("\n".join(lines) if lines else "暂无运行日志。")

    def _load_settings_controls(self) -> None:
        cfg = self._store.get_settings()
        idx = self._interval_combo.findData(int(cfg.get("poll_interval_minutes", 180)))
        if idx >= 0:
            self._interval_combo.setCurrentIndex(idx)
        bidx = self._browser_combo.findData(str(cfg.get("browser_channel", "auto")))
        if bidx >= 0:
            self._browser_combo.setCurrentIndex(bidx)
        tidx = self._theme_combo.findData(str(cfg.get("theme", "light")))
        if tidx >= 0:
            self._theme_combo.setCurrentIndex(tidx)
        self._notify_cb.setChecked(bool(cfg.get("notify_enabled", True)))
        self._tray_cb.setChecked(bool(cfg.get("minimize_to_tray", True)))
        self._headless_cb.setChecked(bool(cfg.get("headless_poll", True)))

    # ───────────────────────── User Actions ─────────────────────────

    def _on_check_all(self) -> None:
        if not self._scheduler.check_all():
            QMessageBox.information(self, APP_NAME_ZH, "当前没有可自动查询的平台，或查询任务正在进行中。")

    def _on_add_manual(self) -> None:
        dlg = ManualManuscriptDialog(self)
        if dlg.exec() == dlg.DialogCode.Accepted:
            self._store.add_manual_manuscript(
                journal=dlg.journal_edit.text(),
                manuscript_id=dlg.id_edit.text(),
                title=dlg.title_edit.text(),
                raw_status=dlg.status_edit.text(),
                submitted_date=dlg.date_edit.text(),
                detail_url=dlg.url_edit.text(),
            )
            self.refresh_all_views()
            self.statusBar().showMessage("已添加手动追踪稿件。")

    def _on_open_selected_manuscript(self) -> None:
        row = self._ms_table.currentRow()
        if row < 0 or row >= len(self._displayed_records):
            return
        rec = self._displayed_records[row]
        if rec.unseen:
            self._store.mark_seen(rec.uid)
        events = self._store.get_history(rec.uid)
        dlg = ManuscriptDetailDialog(rec, events, on_manual_update=self._on_manual_status_update, parent=self)
        dlg.exec()
        self.refresh_all_views()

    def _on_manual_status_update(self, uid: str, new_status: str) -> None:
        self._store.update_manual_status(uid, new_status)
        self.refresh_all_views()

    def _on_delete_selected_manuscript(self) -> None:
        row = self._ms_table.currentRow()
        if row < 0 or row >= len(self._displayed_records):
            return
        rec = self._displayed_records[row]
        ans = QMessageBox.question(self, "确认删除", f"确定删除稿件「{rec.title}」及其时间线记录吗？")
        if ans == QMessageBox.StandardButton.Yes:
            self._store.delete_manuscript(rec.uid)
            self.refresh_all_views()

    def _on_mark_all_seen(self) -> None:
        self._store.mark_seen(None)
        self.refresh_all_views()

    def _on_export_markdown(self) -> None:
        md = self._store.export_markdown()
        path, _ = QFileDialog.getSaveFileName(
            self, "导出投稿记录为 Markdown", "taomu-manuscripts.md", "Markdown 文件 (*.md)"
        )
        if path:
            pathlib.Path(path).write_text(md, encoding="utf-8")
            self.statusBar().showMessage(f"已导出至 {path}")

    def _on_add_account(self) -> None:
        dlg = PortalAccountDialog(self._scheduler, None, self)
        if dlg.exec() == dlg.DialogCode.Accepted:
            acct = self._store.upsert_account(**dlg.result_payload())
            self.refresh_all_views()
            self._scheduler.check_account(acct.id)

    def _selected_account(self):
        row = self._acct_table.currentRow()
        if row < 0 or row >= len(getattr(self, "_accounts_cache", [])):
            return None
        return self._accounts_cache[row]

    def _on_edit_selected_account(self) -> None:
        acct = self._selected_account()
        if acct is None:
            return
        dlg = PortalAccountDialog(self._scheduler, acct, self)
        if dlg.exec() == dlg.DialogCode.Accepted:
            self._store.upsert_account(**dlg.result_payload())
            self.refresh_all_views()

    def _on_check_selected_account(self) -> None:
        acct = self._selected_account()
        if acct is not None:
            self._scheduler.check_account(acct.id)

    def _on_login_selected_account(self) -> None:
        acct = self._selected_account()
        if acct is None:
            return
        adapter = get_adapter(acct.adapter_id)
        url = acct.portal_url or (adapter.meta.default_url if adapter else "")
        self.statusBar().showMessage(f"正在为「{acct.display_name}」打开登录窗口，登录后关闭浏览器窗口即可自动同步...")

        def _done(final_url: str, err: str) -> None:
            if err:
                QMessageBox.warning(self, "无法打开浏览器", err)
                return
            if final_url and not acct.portal_url:
                self._store.upsert_account(
                    account_id=acct.id,
                    adapter_id=acct.adapter_id,
                    display_name=acct.display_name,
                    portal_url=final_url,
                    username=acct.username,
                    password=None,
                    config=acct.config,
                    enabled=acct.enabled,
                )
            self._scheduler.check_account(acct.id)

        self._scheduler.launch_interactive_login(url, _done)

    def _on_delete_selected_account(self) -> None:
        acct = self._selected_account()
        if acct is None:
            return
        ans = QMessageBox.question(
            self,
            "确认移除平台",
            f"移除「{acct.display_name}」将同时删除该平台已保存的账号凭据与稿件记录，确定继续吗？",
        )
        if ans == QMessageBox.StandardButton.Yes:
            self._store.delete_account(acct.id)
            self.refresh_all_views()

    def _on_save_settings(self) -> None:
        self._store.save_settings(
            {
                "poll_interval_minutes": self._interval_combo.currentData(),
                "browser_channel": self._browser_combo.currentData(),
                "theme": self._theme_combo.currentData(),
                "notify_enabled": self._notify_cb.isChecked(),
                "minimize_to_tray": self._tray_cb.isChecked(),
                "headless_poll": self._headless_cb.isChecked(),
            }
        )
        self._scheduler.apply_settings()
        self._apply_theme()
        self.statusBar().showMessage("设置已保存。")

    def _on_export_backup(self) -> None:
        pwd, ok = QInputDialog.getText(
            self, "设置备份密码", "请输入不少于 6 位的备份加密密码（密码无法找回）：", QLineEdit.EchoMode.Password
        )
        if not ok or len(pwd) < 6:
            if ok:
                QMessageBox.warning(self, "密码过短", "备份密码至少需要 6 位字符。")
            return
        path, _ = QFileDialog.getSaveFileName(self, "保存加密备份", "taomu-backup.taomu", "桃牧备份 (*.taomu *.json)")
        if not path:
            return
        blob = self._store.export_encrypted_backup(pwd)
        pathlib.Path(path).write_text(blob, encoding="utf-8")
        QMessageBox.information(self, "备份成功", f"加密备份已保存至：\n{path}")

    def _on_import_backup(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "选择加密备份文件", "", "桃牧备份 (*.taomu *.json)")
        if not path:
            return
        pwd, ok = QInputDialog.getText(self, "输入备份密码", "请输入导出该备份时设置的密码：", QLineEdit.EchoMode.Password)
        if not ok or not pwd:
            return
        try:
            acc_n, ms_n = self._store.import_encrypted_backup(pathlib.Path(path).read_text(encoding="utf-8"), pwd)
        except Exception as exc:
            QMessageBox.critical(self, "恢复失败", f"密码错误或备份文件损坏：{exc}")
            return
        self._load_settings_controls()
        self._apply_theme()
        self.refresh_all_views()
        QMessageBox.information(self, "恢复完成", f"已恢复 {acc_n} 个平台配置与 {ms_n} 篇稿件记录。")

    def _on_clear_all(self) -> None:
        ans = QMessageBox.warning(
            self,
            "危险操作确认",
            "确定要清空全部本地平台账号、稿件记录与运行日志吗？此操作不可撤销。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes:
            self._store.clear_all_data()
            self.refresh_all_views()
            self.statusBar().showMessage("全部本地数据已清空。")

    # ───────────────────────── Scheduler Callbacks & Tray Behavior ─────────────────────────

    def _on_poll_state_changed(self, busy: bool) -> None:
        self._sync_now_btn.setEnabled(not busy)
        self._sync_now_btn.setText("正在查询..." if busy else "立即查询全部")
        if not busy:
            self.statusBar().showMessage("查询完成。")

    def _on_account_checking(self, account_id: str) -> None:
        acct = self._store.get_account(account_id)
        if acct:
            self.statusBar().showMessage(f"正在查询：{acct.display_name}...")

    def _on_account_updated(self, result: CheckResult, _changes: list[StatusChange]) -> None:
        self.refresh_all_views()

    def _on_status_changes(self, changes: list[StatusChange]) -> None:
        if not self._store.get_settings().get("notify_enabled", True):
            return
        lines = []
        for ch in changes[:4]:
            if ch.is_new:
                lines.append(f"[{ch.manuscript.journal}] 新稿件：{ch.new_status}")
            else:
                lines.append(f"[{ch.manuscript.journal}] {ch.old_status} → {ch.new_status}")
        if len(changes) > 4:
            lines.append(f"……共 {len(changes)} 处更新")
        self._tray.showMessage(
            f"{APP_NAME_ZH}：稿件状态更新",
            "\n".join(lines),
            self._app_icon,
            8000,
        )

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self._restore_from_tray()

    def _restore_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def quit_application(self) -> None:
        self._force_quit = True
        self._scheduler.shutdown()
        self._tray.hide()
        QApplication.quit()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if not self._force_quit and self._store.get_settings().get("minimize_to_tray", True):
            event.ignore()
            self.hide()
            if not self._tray_notified_once:
                self._tray_notified_once = True
                self._tray.showMessage(
                    APP_NAME_ZH,
                    "程序已最小化到右下角系统托盘继续后台追踪，右键托盘图标可彻底退出。",
                    self._app_icon,
                    4000,
                )
            return
        self._scheduler.shutdown()
        self._tray.hide()
        event.accept()
