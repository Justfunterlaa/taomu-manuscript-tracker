"""Main desktop window with bilingual manuscript dashboard, publisher logo catalog, SMTP alerts, and system tray."""

from __future__ import annotations

from datetime import datetime
import pathlib
import sys

from PyQt6.QtCore import QThread, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QAction, QCloseEvent, QColor, QDesktopServices, QIcon, QPixmap
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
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
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QSystemTrayIcon,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME_EN, APP_NAME_ZH, APP_VERSION
from ..adapters import get_adapter, list_adapter_metas
from ..adapters.base import AdapterMeta
from ..core.browser import InteractiveLoginResult
from ..core.models import CheckResult, DeadlineAlert, ManuscriptRecord, PortalAccount, Stage, StatusChange
from ..core.normalize import format_due_countdown
from ..core.notifier import (
    RESEND_DEFAULT_FROM,
    SMTP_PRESET_MAP,
    SMTP_PRESETS,
    EmailConfig,
    abbreviate_journal,
    send_test_email,
)
from ..core.paths import asset_path, data_dir, publisher_logo_path
from ..core.scheduler import PollScheduler
from ..core.storage import TrackerStore
from .dialogs import ManualManuscriptDialog, ManuscriptDetailDialog, PortalAccountDialog
from .theme import get_stylesheet


PROMO_LINKS: tuple[tuple[str, str, str], ...] = (
    ("Taomu 海外API中转站", "taomu.xyz", "https://taomu.xyz"),
    ("Taomu 视频生成网站", "aivideo.taomu.xyz", "https://aivideo.taomu.xyz"),
)


def _format_local_dt(iso_utc: str, fmt: str = "%Y-%m-%d %H:%M") -> str:
    """Convert stored UTC ISO timestamps (e.g. 2026-12-21T08:36:27Z) to local wall-clock time."""
    if not iso_utc:
        return ""
    try:
        dt = datetime.fromisoformat(iso_utc.replace("Z", "+00:00"))
        return dt.astimezone().strftime(fmt)
    except Exception:
        return iso_utc[:16].replace("T", " ")


class _TestEmailWorker(QThread):
    """Sends a test SMTP email off the GUI thread."""

    finished_test = pyqtSignal(bool, str)

    def __init__(self, config: EmailConfig) -> None:
        super().__init__()
        self._config = config

    def run(self) -> None:
        try:
            send_test_email(self._config)
            self.finished_test.emit(True, f"测试邮件已成功发送至 {self._config.recipient}，请查收邮箱（如未看到请检查垃圾箱）。")
        except Exception as exc:
            self.finished_test.emit(False, f"测试邮件发送失败：{exc}")


class MainWindow(QMainWindow):
    """Primary desktop interface for Taomu Manuscript Tracker."""

    def __init__(self, store: TrackerStore, scheduler: PollScheduler, *, is_smoke_test: bool = False) -> None:
        super().__init__()
        self._store = store
        self._scheduler = scheduler
        self._is_smoke_test = is_smoke_test
        self._filter_mode = "active"
        self._force_quit = False
        self._tray_notified_once = False
        self._displayed_records: list[ManuscriptRecord] = []
        self._email_worker: _TestEmailWorker | None = None
        self._sync_status_text: str = ""
        self._expired_account: PortalAccount | None = None

        self.setWindowTitle(f"{APP_NAME_ZH} - {APP_NAME_EN} v{APP_VERSION}")
        self.resize(1260, 800)
        self.setMinimumSize(1020, 640)

        self._app_icon = self._load_icon()
        self.setWindowIcon(self._app_icon)

        self._build_ui()
        self._setup_tray()
        self._connect_signals()
        self._apply_theme()
        self.refresh_all_views()

        QTimer.singleShot(1200, self._startup_hint)
        if not self._is_smoke_test:
            QTimer.singleShot(4500, self._maybe_startup_check)

    def _load_icon(self) -> QIcon:
        if sys.platform == "darwin":
            png = asset_path("taomu_256.png")
            if png.exists():
                return QIcon(str(png))
        ico = asset_path("taomu.ico")
        if ico.exists():
            return QIcon(str(ico))
        png = asset_path("taomu_256.png")
        if png.exists():
            return QIcon(str(png))
        return QIcon()

    def _make_publisher_logo(self, adapter_id: str, fallback_text: str, fallback_color: str, size: int = 42) -> QLabel:
        lbl = QLabel()
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl.setFixedSize(size, size)
        logo = publisher_logo_path(adapter_id)
        if logo.exists():
            lbl.setPixmap(
                QPixmap(str(logo)).scaled(
                    size,
                    size,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
        else:
            lbl.setText(fallback_text)
            lbl.setStyleSheet(
                f"background-color: {fallback_color}; color: #FFFFFF; "
                "border-radius: 9px; font-weight: 700; font-size: 13px;"
            )
        return lbl

    # ───────────────────────── UI Construction ─────────────────────────

    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("CentralRoot")
        self.setCentralWidget(root)

        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(224)
        sb_layout = QVBoxLayout(sidebar)
        sb_layout.setContentsMargins(16, 20, 16, 16)
        sb_layout.setSpacing(8)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        logo_lbl = QLabel()
        png_path = asset_path("taomu_256.png")
        if png_path.exists():
            logo_lbl.setPixmap(
                QPixmap(str(png_path)).scaled(
                    40,
                    40,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
        brand_text = QVBoxLayout()
        brand_text.setSpacing(1)
        t_lbl = QLabel(APP_NAME_ZH)
        t_lbl.setObjectName("BrandTitle")
        s_lbl = QLabel(f"Taomu Research v{APP_VERSION}")
        s_lbl.setObjectName("BrandSubtitle")
        brand_text.addWidget(t_lbl)
        brand_text.addWidget(s_lbl)
        brand_row.addWidget(logo_lbl)
        brand_row.addLayout(brand_text, 1)
        sb_layout.addLayout(brand_row)
        sb_layout.addSpacing(16)

        self._nav_buttons: list[QPushButton] = []
        for idx, label in enumerate(("投稿看板", "平台与账号", "运行日志", "设置与提醒")):
            btn = QPushButton(label)
            btn.setProperty("class", "NavButton")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, i=idx: self._switch_page(i))
            sb_layout.addWidget(btn)
            self._nav_buttons.append(btn)

        sb_layout.addStretch(1)

        self._sync_now_btn = QPushButton("立即查询全部")
        self._sync_now_btn.setProperty("class", "AccentBtn")
        self._sync_now_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._sync_now_btn.clicked.connect(self._on_check_all)
        sb_layout.addWidget(self._sync_now_btn)

        self._add_manual_btn = QPushButton("手动添加稿件")
        self._add_manual_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._add_manual_btn.clicked.connect(self._on_add_manual)
        sb_layout.addWidget(self._add_manual_btn)

        outer.addWidget(sidebar)

        right_col = QWidget()
        right_layout = QVBoxLayout(right_col)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)
        right_layout.addWidget(self._build_promo_banner())

        self._stack = QStackedWidget()
        self._stack.addWidget(self._build_dashboard_page())
        self._stack.addWidget(self._build_accounts_page())
        self._stack.addWidget(self._build_logs_page())
        self._stack.addWidget(self._build_settings_page())
        right_layout.addWidget(self._stack, 1)
        outer.addWidget(right_col, 1)

        self._switch_page(0)
        self.statusBar().showMessage("就绪：零密码设计，所有登录均在真实网页内完成")

    def _build_promo_banner(self) -> QFrame:
        banner = QFrame()
        banner.setObjectName("PromoBanner")
        row = QHBoxLayout(banner)
        row.setContentsMargins(24, 7, 24, 7)
        row.setSpacing(10)

        badge = QLabel("赞助推荐")
        badge.setObjectName("PromoBadge")
        row.addWidget(badge)

        for idx, (title, display, url) in enumerate(PROMO_LINKS):
            if idx > 0:
                sep = QLabel("|")
                sep.setProperty("class", "PromoSep")
                row.addWidget(sep)
            t_lbl = QLabel(title)
            t_lbl.setProperty("class", "PromoTitle")
            row.addWidget(t_lbl)
            link_btn = QPushButton(f"{display} ↗")
            link_btn.setProperty("class", "PromoLink")
            link_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            link_btn.setToolTip(f"打开 {url}")
            link_btn.clicked.connect(lambda _=False, target=url: QDesktopServices.openUrl(QUrl(target)))
            row.addWidget(link_btn)

        row.addStretch(1)
        return banner

    def _build_dashboard_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 20, 24, 16)
        layout.setSpacing(12)

        head = QHBoxLayout()
        title = QLabel("投稿看板")
        title.setProperty("class", "SectionHeading")
        head.addWidget(title)
        head.addStretch(1)
        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText("搜索期刊、稿件号、标题或状态...")
        self._search_edit.setFixedWidth(230)
        self._search_edit.textChanged.connect(self._render_manuscript_table)
        head.addWidget(self._search_edit)
        self._dash_refresh_btn = QPushButton("刷新状态")
        self._dash_refresh_btn.setProperty("class", "PrimaryBtn")
        self._dash_refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._dash_refresh_btn.clicked.connect(self._on_check_all)
        head.addWidget(self._dash_refresh_btn)
        self._mark_seen_btn = QPushButton("全部标为已读")
        self._mark_seen_btn.clicked.connect(self._on_mark_all_seen)
        head.addWidget(self._mark_seen_btn)
        export_btn = QPushButton("导出 Markdown")
        export_btn.clicked.connect(self._on_export_markdown)
        head.addWidget(export_btn)
        layout.addLayout(head)

        # Live sync & auto-poll status strip
        sync_bar = QFrame()
        sync_bar.setProperty("class", "Card")
        sb = QHBoxLayout(sync_bar)
        sb.setContentsMargins(14, 8, 14, 8)
        sb.setSpacing(10)
        self._sync_dot = QLabel("●")
        self._sync_dot.setStyleSheet("color: #16A34A; font-size: 11px;")
        self._sync_info_lbl = QLabel("自动轮询就绪")
        self._sync_info_lbl.setProperty("class", "MutedText")
        self._sync_info_lbl.setStyleSheet("font-size: 12px;")
        self._relogin_quick_btn = QPushButton("重新登录")
        self._relogin_quick_btn.setProperty("class", "AccentBtn")
        self._relogin_quick_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._relogin_quick_btn.setVisible(False)
        self._relogin_quick_btn.clicked.connect(self._on_quick_relogin)
        sb.addWidget(self._sync_dot)
        sb.addWidget(self._sync_info_lbl, 1)
        sb.addWidget(self._relogin_quick_btn)
        layout.addWidget(sync_bar)

        # Revision deadline warning banner (auto-shown when any active paper enters the N-day warning window)
        self._due_alert_banner = QFrame()
        self._due_alert_banner.setObjectName("DeadlineAlertBanner")
        db_row = QHBoxLayout(self._due_alert_banner)
        db_row.setContentsMargins(14, 8, 14, 8)
        db_row.setSpacing(10)
        self._due_alert_lbl = QLabel("")
        self._due_alert_lbl.setObjectName("DeadlineAlertText")
        self._due_alert_lbl.setWordWrap(True)
        due_filter_btn = QPushButton("只看需修改")
        due_filter_btn.setProperty("class", "DangerBtn")
        due_filter_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        due_filter_btn.clicked.connect(lambda: self._set_filter("revision"))
        db_row.addWidget(self._due_alert_lbl, 1)
        db_row.addWidget(due_filter_btn)
        self._due_alert_banner.setVisible(False)
        layout.addWidget(self._due_alert_banner)

        # 6 bilingual academic stage stat cards
        stats_row = QHBoxLayout()
        stats_row.setSpacing(10)
        self._stat_labels: dict[str, QLabel] = {}
        for key, zh_text, en_text, accent in (
            ("active", "在投进行中", "Active", "#1E293B"),
            ("editorial", "编辑处理", "With Editor", "#3B6EA5"),
            ("under_review", "外审中", "Under Review", "#245C4F"),
            ("decision", "待决定", "Decision", "#9A6324"),
            ("revision", "需修改", "Revision", "#D96645"),
            ("accepted", "已接收", "Accepted", "#1F7A4C"),
        ):
            card = QFrame()
            card.setProperty("class", "StatCard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(12, 10, 12, 10)
            cl.setSpacing(1)
            num = QLabel("0")
            num.setProperty("class", "StatNumber")
            num.setStyleSheet(f"color: {accent};")
            cap_zh = QLabel(zh_text)
            cap_zh.setStyleSheet("font-size: 12px; font-weight: 600;")
            cap_en = QLabel(en_text)
            cap_en.setProperty("class", "StatLabel")
            cap_en.setStyleSheet("font-size: 11px;")
            cl.addWidget(num)
            cl.addWidget(cap_zh)
            cl.addWidget(cap_en)
            stats_row.addWidget(card)
            self._stat_labels[key] = num
        layout.addLayout(stats_row)

        # Complete bilingual stage filter chips
        filter_row = QHBoxLayout()
        filter_row.setSpacing(6)
        self._filter_buttons: dict[str, QPushButton] = {}
        for mode, text in (
            ("active", "进行中"),
            ("submitted", "Submitted"),
            ("editorial", "With Editor"),
            ("under_review", "Under Review"),
            ("decision", "Decision"),
            ("revision", "Revision"),
            ("accepted", "Accepted"),
            ("rejected", "Rejected"),
            ("all", "全部稿件"),
        ):
            chip = QPushButton(text)
            chip.setProperty("class", "FilterChip")
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.clicked.connect(lambda _=False, m=mode: self._set_filter(m))
            filter_row.addWidget(chip)
            self._filter_buttons[mode] = chip
        filter_row.addStretch(1)
        layout.addLayout(filter_row)

        self._ms_table = QTableWidget(0, 6)
        self._ms_table.setHorizontalHeaderLabels(
            ["期刊 / 会议", "稿件号", "论文标题", "当前状态", "回复截稿时间", "更新日期"]
        )
        self._ms_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._ms_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._ms_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._ms_table.verticalHeader().setVisible(False)
        self._ms_table.setShowGrid(True)
        hdr = self._ms_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        hdr.resizeSection(0, 175)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        self._ms_table.doubleClicked.connect(self._on_open_selected_manuscript)
        layout.addWidget(self._ms_table, 1)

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
        """Clean two-section publisher hub: Connected Platform Cards + Branded Publisher Logo Grid."""
        outer = QWidget()
        outer_layout = QVBoxLayout(outer)
        outer_layout.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        host = QWidget()
        host.setObjectName("ScrollHost")
        layout = QVBoxLayout(host)
        layout.setContentsMargins(24, 20, 24, 24)
        layout.setSpacing(12)

        title = QLabel("平台与账号")
        title.setProperty("class", "SectionHeading")
        layout.addWidget(title)

        sub_tip = QLabel("零密码安全设计：不在软件内收集邮箱或密码，直接弹出官网网页由你登录，进入稿件页后实时同步。")
        sub_tip.setWordWrap(True)
        sub_tip.setProperty("class", "MutedText")
        layout.addWidget(sub_tip)

        conn_head = QLabel("已连接的平台")
        conn_head.setProperty("class", "GroupHeading")
        layout.addWidget(conn_head)

        self._connected_container = QVBoxLayout()
        self._connected_container.setSpacing(10)
        layout.addLayout(self._connected_container)

        section_titles = (
            ("major", "主流出版社与期刊系统"),
            ("conference", "顶会与预印本"),
            ("other", "其他期刊与自定义网站"),
        )
        all_metas = list_adapter_metas()
        for sec_key, sec_title in section_titles:
            metas = [m for m in all_metas if m.section == sec_key]
            if not metas:
                continue
            sec_lbl = QLabel(sec_title)
            sec_lbl.setProperty("class", "GroupHeading")
            layout.addWidget(sec_lbl)

            grid = QGridLayout()
            grid.setSpacing(12)
            cols = 2
            for idx, meta in enumerate(metas):
                card = self._create_publisher_card(meta)
                grid.addWidget(card, idx // cols, idx % cols)
            for c in range(cols):
                grid.setColumnStretch(c, 1)
            layout.addLayout(grid)

        layout.addStretch(1)
        scroll.setWidget(host)
        outer_layout.addWidget(scroll)
        return outer

    def _create_publisher_card(self, meta: AdapterMeta) -> QFrame:
        card = QFrame()
        card.setProperty("class", "PublisherCard")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(14, 12, 14, 12)
        cl.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(12)
        top.addWidget(self._make_publisher_logo(meta.id, meta.badge_text, meta.badge_color, size=44))

        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        name_lbl = QLabel(meta.name)
        name_lbl.setStyleSheet("font-size: 14px; font-weight: 700;")
        pub_lbl = QLabel(meta.publisher)
        pub_lbl.setProperty("class", "MutedText")
        pub_lbl.setStyleSheet("font-size: 11px;")
        title_col.addWidget(name_lbl)
        title_col.addWidget(pub_lbl)
        top.addLayout(title_col, 1)

        add_btn = QPushButton("网页登录" if meta.quick_connect else "连接")
        if meta.quick_connect:
            add_btn.setProperty("class", "PrimaryBtn")
        add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        add_btn.setFixedHeight(30)
        add_btn.clicked.connect(lambda _=False, aid=meta.id: self._on_add_account_for_adapter(aid))
        top.addWidget(add_btn)
        cl.addLayout(top)

        desc = QLabel(meta.summary)
        desc.setWordWrap(True)
        desc.setProperty("class", "MutedText")
        desc.setStyleSheet("font-size: 12px;")
        cl.addWidget(desc)
        cl.addStretch(1)
        return card

    def _create_connected_account_card(self, acct: PortalAccount) -> QFrame:
        adapter = get_adapter(acct.adapter_id)
        badge_text = adapter.meta.badge_text if adapter else "PT"
        badge_color = adapter.meta.badge_color if adapter else "#475569"
        adapter_name = adapter.meta.name if adapter else acct.adapter_id

        card = QFrame()
        card.setProperty("class", "AccountCard")
        row = QHBoxLayout(card)
        row.setContentsMargins(14, 12, 14, 12)
        row.setSpacing(12)

        row.addWidget(self._make_publisher_logo(acct.adapter_id, badge_text, badge_color, size=42))

        info = QVBoxLayout()
        info.setSpacing(3)
        head_line = QHBoxLayout()
        head_line.setSpacing(8)
        name_lbl = QLabel(acct.display_name)
        name_lbl.setStyleSheet("font-size: 14px; font-weight: 700;")
        type_lbl = QLabel(adapter_name)
        type_lbl.setProperty("class", "MutedText")
        type_lbl.setStyleSheet("font-size: 12px;")

        status_map = {
            "ok": ("同步正常", "#166534", "#DCFCE7"),
            "needs_login": ("需要登录 / 验证", "#9A3412", "#FFEDD5"),
            "error": ("同步未完成", "#991B1B", "#FEE2E2"),
            "idle": ("待同步", "#475569", "#F1F5F9"),
        }
        st_text, st_fg, st_bg = status_map.get(acct.last_status, (acct.last_status, "#475569", "#F1F5F9"))
        pill = QLabel(st_text)
        pill.setStyleSheet(
            f"background-color: {st_bg}; color: {st_fg}; padding: 2px 8px; "
            "border-radius: 10px; font-size: 11px; font-weight: 600;"
        )
        head_line.addWidget(name_lbl)
        if acct.display_name.strip().lower() != adapter_name.strip().lower():
            head_line.addWidget(type_lbl)
        head_line.addWidget(pill)
        head_line.addStretch(1)
        info.addLayout(head_line)

        ok_ts = f"上次成功：{_format_local_dt(acct.last_ok_at)}" if acct.last_ok_at else "尚未同步"
        detail_msg = acct.last_error if acct.last_error else (acct.portal_url or "")
        detail_lbl = QLabel(f"{detail_msg}（{ok_ts}）" if detail_msg else ok_ts)
        detail_lbl.setWordWrap(True)
        detail_lbl.setMinimumWidth(180)
        detail_lbl.setProperty("class", "MutedText")
        detail_lbl.setStyleSheet("font-size: 12px;")
        info.addWidget(detail_lbl)
        row.addLayout(info, 1)

        acts = QHBoxLayout()
        acts.setSpacing(6)
        btn_check = QPushButton("查询")
        btn_check.setProperty("class", "PrimaryBtn")
        btn_check.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_check.clicked.connect(lambda _=False, aid=acct.id: self._scheduler.check_account(aid))
        acts.addWidget(btn_check)

        if adapter is None or adapter.meta.supports_interactive_login:
            btn_login = QPushButton("打开网页登录")
            if acct.last_status == "needs_login":
                btn_login.setProperty("class", "AccentBtn")
            btn_login.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_login.clicked.connect(lambda _=False, a=acct: self._login_account(a))
            acts.addWidget(btn_login)

        btn_edit = QPushButton("编辑")
        btn_edit.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_edit.clicked.connect(lambda _=False, a=acct: self._edit_account(a))
        acts.addWidget(btn_edit)

        btn_del = QPushButton("移除")
        btn_del.setProperty("class", "DangerBtn")
        btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_del.clicked.connect(lambda _=False, a=acct: self._delete_account(a))
        acts.addWidget(btn_del)
        row.addLayout(acts)
        return card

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
        outer = QWidget()
        outer_layout = QVBoxLayout(outer)
        outer_layout.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        host = QWidget()
        host.setObjectName("ScrollHost")
        layout = QVBoxLayout(host)
        layout.setContentsMargins(24, 20, 24, 24)
        layout.setSpacing(14)

        title = QLabel("设置与邮箱提醒")
        title.setProperty("class", "SectionHeading")
        layout.addWidget(title)

        # Card 1: General polling & display settings
        card = QFrame()
        card.setProperty("class", "Card")
        form = QFormLayout(card)
        form.setContentsMargins(18, 16, 18, 16)
        form.setSpacing(10)

        sec1 = QLabel("常规与查询设置")
        sec1.setStyleSheet("font-size: 14px; font-weight: 700;")
        form.addRow(sec1)

        self._interval_combo = QComboBox()
        for mins, label in (
            (30, "每 30 分钟"),
            (60, "每 1 小时（推荐，可保持长会话活跃）"),
            (180, "每 3 小时"),
            (360, "每 6 小时"),
            (720, "每 12 小时"),
        ):
            self._interval_combo.addItem(label, mins)
        form.addRow("自动轮询频率：", self._interval_combo)

        self._startup_check_cb = QCheckBox("启动软件后自动在后台静默刷新一次（已开启本机加密会话持久化，重启免重复验证）")
        form.addRow("启动同步：", self._startup_check_cb)

        due_row_widget = QWidget()
        due_row_layout = QHBoxLayout(due_row_widget)
        due_row_layout.setContentsMargins(0, 0, 0, 0)
        due_row_layout.setSpacing(8)
        self._due_alert_cb = QCheckBox("开启返修截稿预警（桌面弹窗与邮件双提醒，进入预警窗口及剩 3/1/0 天提醒一次）")
        self._due_alert_days_spin = QSpinBox()
        self._due_alert_days_spin.setRange(1, 30)
        self._due_alert_days_spin.setValue(7)
        self._due_alert_days_spin.setSuffix(" 天")
        self._due_alert_days_spin.setFixedWidth(84)
        due_row_layout.addWidget(self._due_alert_cb)
        due_row_layout.addWidget(QLabel("提前"))
        due_row_layout.addWidget(self._due_alert_days_spin)
        due_row_layout.addStretch(1)
        form.addRow("截稿预警：", due_row_widget)

        self._browser_combo = QComboBox()
        auto_label = (
            "自动选择（优先本机 Chrome，其次 Edge / Chromium）"
            if sys.platform == "darwin"
            else "自动选择（优先本机 Edge，其次 Chrome / Chromium）"
        )
        for val, label in (
            ("auto", auto_label),
            ("msedge", "Microsoft Edge"),
            ("chrome", "Google Chrome"),
            ("chromium", "Playwright Chromium"),
        ):
            self._browser_combo.addItem(label, val)
        form.addRow("浏览器引擎：", self._browser_combo)

        self._theme_combo = QComboBox()
        self._theme_combo.addItem("桃牧雅白浅色", "light")
        self._theme_combo.addItem("午夜靛蓝暗色", "dark")
        form.addRow("界面主题：", self._theme_combo)

        tray_label = (
            "点击窗口关闭按钮时隐藏至顶部菜单栏继续后台查询"
            if sys.platform == "darwin"
            else "点击窗口关闭按钮时最小化到系统托盘继续后台查询"
        )
        self._notify_cb = QCheckBox("稿件状态变化时发送系统桌面通知")
        self._tray_cb = QCheckBox(tray_label)
        self._headless_cb = QCheckBox("定时查询时使用无头静默模式（不推荐：IEEE / ScholarOne / MDPI 等常拦截无头模式）")
        form.addRow("桌面通知：", self._notify_cb)
        form.addRow("后台常驻：", self._tray_cb)
        form.addRow("查询模式：", self._headless_cb)

        save_row = QHBoxLayout()
        save_btn = QPushButton("保存常规设置")
        save_btn.setProperty("class", "PrimaryBtn")
        save_btn.clicked.connect(self._on_save_settings)
        save_row.addWidget(save_btn)
        save_row.addStretch(1)
        form.addRow("", save_row)
        layout.addWidget(card)

        # Card 2: Email status-change notification (Resend HTTPS API or SMTP)
        ecard = QFrame()
        ecard.setProperty("class", "Card")
        elayout = QVBoxLayout(ecard)
        elayout.setContentsMargins(18, 16, 18, 16)
        elayout.setSpacing(10)

        sec2 = QLabel("状态变更邮箱提醒")
        sec2.setStyleSheet("font-size: 14px; font-weight: 700;")
        elayout.addWidget(sec2)

        self._email_enable_cb = QCheckBox("检测到稿件状态变化（如进入 Under Review / Revision / Accepted）时自动发邮件提醒")
        elayout.addWidget(self._email_enable_cb)

        mode_form = QFormLayout()
        mode_form.setSpacing(10)
        self._email_provider_combo = QComboBox()
        self._email_provider_combo.addItem("Resend 免费 API（推荐：免域名、每月 3000 封、不限校园网端口）", "resend")
        self._email_provider_combo.addItem("传统 SMTP 邮箱（QQ / 163 / Gmail / Outlook）", "smtp")
        self._email_provider_combo.currentIndexChanged.connect(self._on_email_provider_changed)
        mode_form.addRow("发信方式：", self._email_provider_combo)
        elayout.addLayout(mode_form)

        # Panel A: Resend HTTPS API
        self._resend_panel = QWidget()
        rform = QFormLayout(self._resend_panel)
        rform.setContentsMargins(0, 2, 0, 2)
        rform.setSpacing(10)

        guide_row = QHBoxLayout()
        guide_lbl = QLabel("免费注册 resend.com 创建 API Key 即可；默认发件人可直接发往你的 Resend 注册邮箱。")
        guide_lbl.setWordWrap(True)
        guide_lbl.setProperty("class", "MutedText")
        guide_lbl.setStyleSheet("font-size: 12px;")
        open_resend_btn = QPushButton("获取免费 API Key")
        open_resend_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        open_resend_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("https://resend.com/api-keys")))
        guide_row.addWidget(guide_lbl, 1)
        guide_row.addWidget(open_resend_btn)
        rform.addRow("", guide_row)

        self._resend_key_edit = QLineEdit()
        self._resend_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self._resend_key_edit.setPlaceholderText("填写 re_ 开头的 Resend API Key（本机加密保存）")
        rform.addRow("Resend API Key：", self._resend_key_edit)

        self._resend_from_edit = QLineEdit(RESEND_DEFAULT_FROM)
        self._resend_from_edit.setPlaceholderText(RESEND_DEFAULT_FROM)
        rform.addRow("发件人地址：", self._resend_from_edit)
        elayout.addWidget(self._resend_panel)

        # Panel B: Traditional SMTP
        self._smtp_panel = QWidget()
        eform = QFormLayout(self._smtp_panel)
        eform.setContentsMargins(0, 2, 0, 2)
        eform.setSpacing(10)

        self._email_preset_combo = QComboBox()
        for preset in SMTP_PRESETS:
            self._email_preset_combo.addItem(preset.label, preset.id)
        self._email_preset_combo.currentIndexChanged.connect(self._on_email_preset_changed)
        eform.addRow("常用邮箱预设：", self._email_preset_combo)

        self._email_hint_lbl = QLabel()
        self._email_hint_lbl.setWordWrap(True)
        self._email_hint_lbl.setProperty("class", "MutedText")
        self._email_hint_lbl.setStyleSheet("font-size: 12px;")
        eform.addRow("", self._email_hint_lbl)

        host_row = QHBoxLayout()
        host_row.setSpacing(8)
        self._smtp_host_edit = QLineEdit()
        self._smtp_host_edit.setPlaceholderText("例如 smtp.qq.com")
        self._smtp_port_spin = QSpinBox()
        self._smtp_port_spin.setRange(1, 65535)
        self._smtp_port_spin.setValue(465)
        self._smtp_port_spin.setFixedWidth(90)
        self._smtp_ssl_cb = QCheckBox("SSL 加密")
        self._smtp_ssl_cb.setChecked(True)
        host_row.addWidget(self._smtp_host_edit, 1)
        host_row.addWidget(QLabel("端口："))
        host_row.addWidget(self._smtp_port_spin)
        host_row.addWidget(self._smtp_ssl_cb)
        eform.addRow("SMTP 服务器：", host_row)

        self._email_sender_edit = QLineEdit()
        self._email_sender_edit.setPlaceholderText("发件邮箱，例如 123456@qq.com")
        eform.addRow("发件邮箱：", self._email_sender_edit)

        self._email_pwd_edit = QLineEdit()
        self._email_pwd_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self._email_pwd_edit.setPlaceholderText("SMTP 授权码 / 应用专用密码（本机加密保存，留空则保持不变）")
        eform.addRow("邮箱授权码：", self._email_pwd_edit)
        elayout.addWidget(self._smtp_panel)

        # Shared recipient & action buttons
        rec_form = QFormLayout()
        rec_form.setSpacing(10)
        self._email_recipient_edit = QLineEdit()
        self._email_recipient_edit.setPlaceholderText("接收状态更新提醒的邮箱地址（使用 Resend 默认发件人时填你的注册邮箱）")
        rec_form.addRow("收件邮箱：", self._email_recipient_edit)

        email_btns = QHBoxLayout()
        email_btns.setSpacing(10)
        save_email_btn = QPushButton("保存邮箱提醒设置")
        save_email_btn.setProperty("class", "PrimaryBtn")
        save_email_btn.clicked.connect(self._on_save_email_settings)
        self._test_email_btn = QPushButton("发送测试邮件")
        self._test_email_btn.setProperty("class", "AccentBtn")
        self._test_email_btn.clicked.connect(self._on_test_email)
        email_btns.addWidget(save_email_btn)
        email_btns.addWidget(self._test_email_btn)
        email_btns.addStretch(1)
        rec_form.addRow("", email_btns)
        elayout.addLayout(rec_form)
        layout.addWidget(ecard)

        # Card 3: Data directory & encrypted backup
        bcard = QFrame()
        bcard.setProperty("class", "Card")
        bl = QVBoxLayout(bcard)
        bl.setContentsMargins(18, 16, 18, 16)
        bl.setSpacing(10)

        btitle = QLabel("数据目录与加密迁移")
        btitle.setStyleSheet("font-size: 14px; font-weight: 700;")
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
        scroll.setWidget(host)
        outer_layout.addWidget(scroll)

        self._load_settings_controls()
        return outer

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
        self._scheduler.deadline_alerts_detected.connect(self._on_deadline_alerts)
        self._scheduler.status_notice.connect(lambda m: self.statusBar().showMessage(m))

    def _startup_hint(self) -> None:
        if not self._store.list_accounts():
            self.statusBar().showMessage("欢迎使用桃牧投稿追踪：请到「平台与账号」点击出版社卡片直接网页登录。")

    def _maybe_startup_check(self) -> None:
        if self._is_smoke_test or self._force_quit:
            return
        self._scheduler.check_deadline_alerts()
        cfg = self._store.get_settings()
        if not cfg.get("check_on_startup", True):
            return
        auto_accounts = [a for a in self._store.list_accounts() if a.enabled and a.adapter_id != "manual"]
        if auto_accounts and not self._scheduler.is_busy and not self._scheduler.is_login_open:
            self._scheduler.check_all()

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
        self._render_sync_banner()
        self._render_connected_accounts()
        self._render_logs()

    def _render_sync_banner(self) -> None:
        accounts = [a for a in self._store.list_accounts() if a.enabled and a.adapter_id != "manual"]
        self._expired_account = None
        if self._scheduler.is_busy:
            self._sync_dot.setStyleSheet("color: #E06A4B; font-size: 11px;")
            self._sync_info_lbl.setText(self._sync_status_text or "正在后台静默刷新稿件状态...")
            self._relogin_quick_btn.setVisible(False)
            return

        if not accounts:
            self._sync_dot.setStyleSheet("color: #94A3B8; font-size: 11px;")
            self._sync_info_lbl.setText("尚未连接自动追踪平台，请前往「平台与账号」点击出版社卡片完成网页登录。")
            self._relogin_quick_btn.setVisible(False)
            return

        expired = [a for a in accounts if a.last_status == "needs_login"]
        if expired:
            self._expired_account = expired[0]
            names = "、".join(a.display_name for a in expired[:2])
            self._sync_dot.setStyleSheet("color: #D97706; font-size: 11px;")
            self._sync_info_lbl.setText(
                f"{names} 登录会话已过期（重登一次后自动加密保持，重启软件免重复验证）"
            )
            self._relogin_quick_btn.setVisible(True)
            return

        latest_ok = max((a.last_ok_at for a in accounts if a.last_ok_at), default="")
        latest_chk = max((a.last_checked_at for a in accounts if a.last_checked_at), default="")
        ts_str = _format_local_dt(latest_ok or latest_chk) if (latest_ok or latest_chk) else "尚未刷新"
        mins = self._scheduler.poll_interval_minutes
        interval_lbl = f"{mins // 60} 小时" if mins >= 60 and mins % 60 == 0 else f"{mins} 分钟"
        nxt = self._scheduler.next_poll_at
        nxt_str = f"，下次约 {nxt.strftime('%H:%M')}" if nxt else ""
        self._sync_dot.setStyleSheet("color: #16A34A; font-size: 11px;")
        self._sync_info_lbl.setText(
            f"上次刷新：{ts_str}  |  后台自动轮询运行中（每 {interval_lbl}{nxt_str}）"
        )
        self._relogin_quick_btn.setVisible(False)

    def _on_quick_relogin(self) -> None:
        if self._expired_account is not None:
            self._login_account(self._expired_account)

    def _render_manuscript_table(self) -> None:
        all_items = self._store.list_manuscripts(include_archived=False)
        self._stat_labels["active"].setText(str(sum(1 for m in all_items if m.stage.is_active)))
        self._stat_labels["editorial"].setText(str(sum(1 for m in all_items if m.stage == Stage.EDITORIAL)))
        self._stat_labels["under_review"].setText(str(sum(1 for m in all_items if m.stage == Stage.UNDER_REVIEW)))
        self._stat_labels["decision"].setText(str(sum(1 for m in all_items if m.stage == Stage.DECISION)))
        self._stat_labels["revision"].setText(str(sum(1 for m in all_items if m.stage == Stage.REVISION)))
        self._stat_labels["accepted"].setText(str(sum(1 for m in all_items if m.stage == Stage.ACCEPTED)))

        stage_filter_map = {
            "submitted": Stage.SUBMITTED,
            "editorial": Stage.EDITORIAL,
            "under_review": Stage.UNDER_REVIEW,
            "decision": Stage.DECISION,
            "revision": Stage.REVISION,
            "accepted": Stage.ACCEPTED,
            "rejected": Stage.REJECTED,
        }
        query = self._search_edit.text().strip().lower()
        filtered: list[ManuscriptRecord] = []
        for m in all_items:
            if self._filter_mode == "active" and not m.stage.is_active:
                continue
            elif self._filter_mode in stage_filter_map and m.stage != stage_filter_map[self._filter_mode]:
                continue
            if query:
                hay = f"{m.journal} {m.manuscript_id} {m.title} {m.raw_status} {m.due_date} {m.stage.label_bilingual}".lower()
                if query not in hay:
                    continue
            filtered.append(m)

        self._displayed_records = filtered
        cfg = self._store.get_settings()
        due_alert_enabled = bool(cfg.get("due_alert_enabled", True))
        due_alert_days = max(1, min(30, int(cfg.get("due_alert_days", 7))))
        is_dark = str(cfg.get("theme", "light")) == "dark"

        # Update top deadline warning banner across all active manuscripts
        urgent_items: list[tuple[int, ManuscriptRecord, str]] = []
        if due_alert_enabled:
            for m in all_items:
                if not m.stage.is_active or not m.due_date:
                    continue
                d_txt, d_left = format_due_countdown(m.due_date)
                if d_left is not None and d_left <= due_alert_days:
                    urgent_items.append((d_left, m, d_txt))
        urgent_items.sort(key=lambda t: t[0])
        if urgent_items:
            parts = [
                f"{abbreviate_journal(m.journal, m.manuscript_id)}（{m.manuscript_id or m.title[:18]}）{d_txt}"
                for _, m, d_txt in urgent_items[:3]
            ]
            suffix = f" 等共 {len(urgent_items)} 篇" if len(urgent_items) > 3 else ""
            self._due_alert_lbl.setText(
                f"⚠ 截稿预警（{due_alert_days} 天内）：" + "；".join(parts) + suffix
            )
            self._due_alert_banner.setVisible(True)
        else:
            self._due_alert_banner.setVisible(False)

        self._ms_table.setRowCount(len(filtered))
        for row, m in enumerate(filtered):
            prefix = "● " if m.unseen else ""
            j_item = QTableWidgetItem(prefix + m.journal)
            if m.unseen:
                j_item.setForeground(QColor("#E06A4B"))
            id_item = QTableWidgetItem(m.manuscript_id or "—")
            title_item = QTableWidgetItem(m.title)
            status_display = self._format_status_cell(m)
            status_item = QTableWidgetItem(status_display)
            status_item.setForeground(QColor(m.stage.color_hex))

            if m.due_date:
                due_txt, due_days = format_due_countdown(m.due_date)
                in_alert = due_alert_enabled and due_days is not None and due_days <= due_alert_days
                due_item = QTableWidgetItem(f"⚠ {due_txt}" if in_alert else due_txt)
                if due_days is not None and due_days <= 3:
                    due_item.setForeground(QColor("#F87171" if is_dark else "#DC2626"))
                    due_item.setBackground(QColor("#3A1E22" if is_dark else "#FEF2F2"))
                elif in_alert:
                    due_item.setForeground(QColor("#FB923C" if is_dark else "#C85A3A"))
                    due_item.setBackground(QColor("#36281A" if is_dark else "#FFF7ED"))
                else:
                    due_item.setForeground(QColor("#D4A373" if is_dark else "#9A6324"))
                fnt = due_item.font()
                fnt.setBold(bool(in_alert))
                due_item.setFont(fnt)
            else:
                due_item = QTableWidgetItem("—")
                due_item.setForeground(QColor("#94A3B8"))

            date_item = QTableWidgetItem(m.updated_date or m.submitted_date or _format_local_dt(m.status_changed_at, "%Y-%m-%d"))

            for col, item in enumerate((j_item, id_item, title_item, status_item, due_item, date_item)):
                if col == 3:
                    item.setToolTip(m.raw_status)
                elif col == 4:
                    item.setToolTip(f"回复截稿时间：{m.due_date}" if m.due_date else "暂无截稿日期（双击可手动设置）")
                elif col == 0:
                    item.setToolTip(m.journal)
                else:
                    item.setToolTip(m.title)
                self._ms_table.setItem(row, col, item)
            self._ms_table.setRowHeight(row, 42)

    @staticmethod
    def _format_status_cell(m: ManuscriptRecord) -> str:
        """Render a concise non-redundant status label combining Chinese stage and raw status."""
        raw = m.raw_status.strip()
        en = m.stage.label_en
        zh = m.stage.label_zh
        if not raw or raw.lower() == en.lower() or raw == zh:
            return f"{zh} ({en})"
        return f"{zh} ({raw})"

    def _render_connected_accounts(self) -> None:
        while self._connected_container.count():
            item = self._connected_container.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        accounts = [a for a in self._store.list_accounts() if a.adapter_id != "manual"]
        if not accounts:
            empty = QFrame()
            empty.setProperty("class", "Card")
            el = QHBoxLayout(empty)
            el.setContentsMargins(16, 14, 16, 14)
            lbl = QLabel("尚未连接任何投稿平台。请直接点击下方出版社卡片完成连接。")
            lbl.setProperty("class", "MutedText")
            el.addWidget(lbl)
            self._connected_container.addWidget(empty)
            return

        for acct in accounts:
            self._connected_container.addWidget(self._create_connected_account_card(acct))

    def _render_logs(self) -> None:
        rows = self._store.list_logs(150)
        lines = [
            f"[{_format_local_dt(r['created_at'], '%Y-%m-%d %H:%M:%S')}] [{r['level'].upper()}] {r['source']} | {r['message']}"
            for r in rows
        ]
        self._log_view.setPlainText("\n".join(lines) if lines else "暂无运行日志。")

    def _load_settings_controls(self) -> None:
        cfg = self._store.get_settings()
        idx = self._interval_combo.findData(int(cfg.get("poll_interval_minutes", 60)))
        if idx >= 0:
            self._interval_combo.setCurrentIndex(idx)
        self._startup_check_cb.setChecked(bool(cfg.get("check_on_startup", True)))
        self._due_alert_cb.setChecked(bool(cfg.get("due_alert_enabled", True)))
        self._due_alert_days_spin.setValue(max(1, min(30, int(cfg.get("due_alert_days", 7)))))
        bidx = self._browser_combo.findData(str(cfg.get("browser_channel", "auto")))
        if bidx >= 0:
            self._browser_combo.setCurrentIndex(bidx)
        tidx = self._theme_combo.findData(str(cfg.get("theme", "light")))
        if tidx >= 0:
            self._theme_combo.setCurrentIndex(tidx)
        self._notify_cb.setChecked(bool(cfg.get("notify_enabled", True)))
        self._tray_cb.setChecked(bool(cfg.get("minimize_to_tray", True)))
        self._headless_cb.setChecked(bool(cfg.get("headless_poll", False)))

        # Email controls
        self._email_enable_cb.setChecked(bool(cfg.get("email_notify_enabled", False)))
        prov = str(cfg.get("email_provider", "resend"))
        prov_idx = self._email_provider_combo.findData(prov)
        self._email_provider_combo.blockSignals(True)
        if prov_idx >= 0:
            self._email_provider_combo.setCurrentIndex(prov_idx)
        self._email_provider_combo.blockSignals(False)

        self._resend_from_edit.setText(str(cfg.get("resend_from", RESEND_DEFAULT_FROM)) or RESEND_DEFAULT_FROM)
        has_rkey = bool(cfg.get("resend_api_key_enc", ""))
        self._resend_key_edit.setText("")
        self._resend_key_edit.setPlaceholderText(
            "已本机加密保存（留空则保持原 API Key 不变）" if has_rkey else "填写 re_ 开头的 Resend API Key（本机加密保存）"
        )

        pidx = self._email_preset_combo.findData(str(cfg.get("email_preset", "qq")))
        self._email_preset_combo.blockSignals(True)
        if pidx >= 0:
            self._email_preset_combo.setCurrentIndex(pidx)
        self._email_preset_combo.blockSignals(False)
        preset = SMTP_PRESET_MAP.get(str(cfg.get("email_preset", "qq")))
        self._email_hint_lbl.setText(preset.hint if preset else "")
        self._smtp_host_edit.setText(str(cfg.get("email_smtp_host", "smtp.qq.com")))
        self._smtp_port_spin.setValue(int(cfg.get("email_smtp_port", 465)))
        self._smtp_ssl_cb.setChecked(bool(cfg.get("email_use_ssl", True)))
        self._email_sender_edit.setText(str(cfg.get("email_sender", "")))
        self._email_recipient_edit.setText(str(cfg.get("email_recipient", "")))
        has_pwd = bool(cfg.get("email_password_enc", ""))
        self._email_pwd_edit.setText("")
        self._email_pwd_edit.setPlaceholderText(
            "已本机加密保存（留空则保持原授权码不变）" if has_pwd else "SMTP 授权码 / 应用专用密码（本机加密保存）"
        )
        self._on_email_provider_changed(0)

    def _on_email_provider_changed(self, _index: int) -> None:
        is_resend = str(self._email_provider_combo.currentData()) == "resend"
        self._resend_panel.setVisible(is_resend)
        self._smtp_panel.setVisible(not is_resend)

    def _on_email_preset_changed(self, _index: int) -> None:
        pid = str(self._email_preset_combo.currentData())
        preset = SMTP_PRESET_MAP.get(pid)
        if preset is None:
            return
        self._email_hint_lbl.setText(preset.hint)
        if preset.host:
            self._smtp_host_edit.setText(preset.host)
        self._smtp_port_spin.setValue(preset.port)
        self._smtp_ssl_cb.setChecked(preset.use_ssl)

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
                raw_status=dlg.status_combo.currentText(),
                submitted_date=dlg.date_edit.text(),
                due_date=dlg.due_edit.text(),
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
        dlg = ManuscriptDetailDialog(
            rec,
            events,
            on_manual_update=self._on_manual_status_update,
            on_due_update=self._on_update_due_date,
            parent=self,
        )
        dlg.exec()
        self.refresh_all_views()

    def _on_manual_status_update(self, uid: str, new_status: str) -> None:
        self._store.update_manual_status(uid, new_status)
        self.refresh_all_views()

    def _on_update_due_date(self, uid: str, due_date: str) -> None:
        self._store.update_manuscript_due_date(uid, due_date)
        self.refresh_all_views()
        self._scheduler.check_deadline_alerts()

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

    def _on_add_account_for_adapter(self, adapter_id: str) -> None:
        adapter = get_adapter(adapter_id)
        if adapter is not None and adapter.meta.quick_connect:
            existing = next((a for a in self._store.list_accounts() if a.adapter_id == adapter_id), None)
            if existing is None:
                existing = self._store.upsert_account(
                    adapter_id=adapter_id,
                    display_name=adapter.meta.name,
                    portal_url=adapter.meta.default_url,
                )
                self.refresh_all_views()
            self._login_account(existing)
            return

        dlg = PortalAccountDialog(self._scheduler, adapter_id=adapter_id, parent=self)
        if dlg.exec() == dlg.DialogCode.Accepted:
            acct = self._store.upsert_account(**dlg.result_payload())
            self.refresh_all_views()
            if dlg.open_login_after_save:
                self._login_account(acct)
            else:
                self._scheduler.check_account(acct.id)

    def _edit_account(self, acct: PortalAccount) -> None:
        dlg = PortalAccountDialog(self._scheduler, account=acct, parent=self)
        if dlg.exec() == dlg.DialogCode.Accepted:
            updated = self._store.upsert_account(**dlg.result_payload())
            self.refresh_all_views()
            if dlg.open_login_after_save:
                self._login_account(updated)

    def _login_account(self, acct: PortalAccount) -> None:
        adapter = get_adapter(acct.adapter_id)
        url = acct.portal_url or (adapter.meta.default_url if adapter else "")
        self.statusBar().showMessage(
            f"已打开「{acct.display_name}」官方网页：登录并进入稿件列表页后将自动实时同步。"
        )
        synced = {"count": 0}

        def _on_live_snapshot(page_url: str, page_html: str) -> None:
            n = self._scheduler.ingest_interactive_snapshots(acct.id, [(page_url, page_html)])
            if n > 0:
                synced["count"] = max(synced["count"], n)
                self.statusBar().showMessage(
                    f"已实时同步 {n} 篇「{acct.display_name}」稿件到投稿看板！你可以关闭浏览器窗口了。"
                )
                self.refresh_all_views()

        def _done(result: InteractiveLoginResult, err: str) -> None:
            if err:
                QMessageBox.warning(self, "无法打开浏览器", err)
                return
            imported = self._scheduler.ingest_interactive_snapshots(acct.id, result.snapshots)
            if imported > 0 or synced["count"] > 0:
                total = max(imported, synced["count"])
                self.statusBar().showMessage(f"「{acct.display_name}」已成功同步 {total} 篇稿件。")
                self.refresh_all_views()
            else:
                self._scheduler.check_account(acct.id)

        started = self._scheduler.launch_interactive_login(url, _done, on_snapshot=_on_live_snapshot)
        if not started:
            self._scheduler.check_account(acct.id)

    def _delete_account(self, acct: PortalAccount) -> None:
        ans = QMessageBox.question(
            self,
            "确认移除平台",
            f"移除「{acct.display_name}」将同时删除该平台的稿件记录，确定继续吗？",
        )
        if ans == QMessageBox.StandardButton.Yes:
            self._store.delete_account(acct.id)
            self.refresh_all_views()

    def _on_save_settings(self) -> None:
        self._store.save_settings(
            {
                "poll_interval_minutes": self._interval_combo.currentData(),
                "check_on_startup": self._startup_check_cb.isChecked(),
                "due_alert_enabled": self._due_alert_cb.isChecked(),
                "due_alert_days": self._due_alert_days_spin.value(),
                "browser_channel": self._browser_combo.currentData(),
                "theme": self._theme_combo.currentData(),
                "notify_enabled": self._notify_cb.isChecked(),
                "minimize_to_tray": self._tray_cb.isChecked(),
                "headless_poll": self._headless_cb.isChecked(),
            }
        )
        self._scheduler.apply_settings()
        self._apply_theme()
        self.refresh_all_views()
        self._scheduler.check_deadline_alerts()
        self.statusBar().showMessage("常规设置已保存。")

    def _collect_email_form(self) -> EmailConfig:
        provider = str(self._email_provider_combo.currentData())
        sender = self._email_sender_edit.text().strip()
        recipient = self._email_recipient_edit.text().strip() or (sender if provider == "smtp" else "")
        pwd_input = self._email_pwd_edit.text().strip()
        password = pwd_input if pwd_input else self._store.get_email_password()
        rkey_input = self._resend_key_edit.text().strip()
        resend_key = rkey_input if rkey_input else self._store.get_resend_api_key()
        return EmailConfig(
            enabled=self._email_enable_cb.isChecked(),
            provider=provider,
            resend_api_key=resend_key,
            resend_from=self._resend_from_edit.text().strip() or RESEND_DEFAULT_FROM,
            smtp_host=self._smtp_host_edit.text().strip(),
            smtp_port=self._smtp_port_spin.value(),
            use_ssl=self._smtp_ssl_cb.isChecked(),
            sender=sender,
            password=password,
            recipient=recipient,
        )

    def _on_save_email_settings(self) -> None:
        cfg = self._collect_email_form()
        self._store.save_settings(
            {
                "email_notify_enabled": cfg.enabled,
                "email_provider": cfg.provider,
                "resend_from": cfg.resend_from,
                "email_preset": str(self._email_preset_combo.currentData()),
                "email_smtp_host": cfg.smtp_host,
                "email_smtp_port": cfg.smtp_port,
                "email_use_ssl": cfg.use_ssl,
                "email_sender": cfg.sender,
                "email_recipient": cfg.recipient,
            }
        )
        if self._resend_key_edit.text().strip():
            self._store.set_resend_api_key(self._resend_key_edit.text().strip())
        if self._email_pwd_edit.text().strip():
            self._store.set_email_password(self._email_pwd_edit.text().strip())
        self._load_settings_controls()
        self.statusBar().showMessage("邮箱提醒设置已加密保存。")

    def _on_test_email(self) -> None:
        if self._email_worker is not None and self._email_worker.isRunning():
            return
        cfg = self._collect_email_form()
        if not cfg.is_ready():
            tip = (
                "请填写 Resend API Key（re_ 开头）与收件邮箱后再测试发送。"
                if cfg.provider == "resend"
                else "请填写 SMTP 服务器、发件邮箱与邮箱授权码后再测试发送。"
            )
            QMessageBox.warning(self, "配置不完整", tip)
            return
        self._test_email_btn.setEnabled(False)
        self._test_email_btn.setText("正在发送...")
        self._email_worker = _TestEmailWorker(cfg)

        def _done(ok: bool, msg: str) -> None:
            self._test_email_btn.setEnabled(True)
            self._test_email_btn.setText("发送测试邮件")
            if ok:
                self._on_save_email_settings()
                QMessageBox.information(self, "测试成功", msg)
            else:
                QMessageBox.warning(self, "发送失败", msg)

        self._email_worker.finished_test.connect(_done)
        self._email_worker.start()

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
            "确定要清空全部本地平台配置、稿件记录与运行日志吗？此操作不可撤销。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes:
            self._store.clear_all_data()
            self.refresh_all_views()
            self.statusBar().showMessage("全部本地数据已清空。")

    # ───────────────────────── Scheduler Callbacks & Tray Behavior ─────────────────────────

    def _on_poll_state_changed(self, busy: bool) -> None:
        self._sync_now_btn.setEnabled(not busy)
        self._sync_now_btn.setText("正在刷新..." if busy else "立即查询全部")
        self._dash_refresh_btn.setEnabled(not busy)
        self._dash_refresh_btn.setText("正在刷新..." if busy else "刷新状态")
        if not busy:
            self._sync_status_text = ""
            self.statusBar().showMessage("后台查询完成。")
        self._render_sync_banner()

    def _on_account_checking(self, account_id: str) -> None:
        acct = self._store.get_account(account_id)
        if acct:
            msg = f"正在后台静默刷新：{acct.display_name}..."
            self._sync_status_text = msg
            self.statusBar().showMessage(msg)
            self._render_sync_banner()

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

    def _on_deadline_alerts(self, alerts: list[DeadlineAlert]) -> None:
        self.refresh_all_views()
        if not self._store.get_settings().get("notify_enabled", True):
            return
        lines = [
            f"[{abbreviate_journal(a.manuscript.journal, a.manuscript.manuscript_id)}] 截稿：{a.due_display}"
            for a in alerts[:4]
        ]
        if len(alerts) > 4:
            lines.append(f"……共 {len(alerts)} 篇稿件临近截稿")
        self._tray.showMessage(
            f"{APP_NAME_ZH}：返修截稿预警",
            "\n".join(lines),
            self._app_icon,
            10000,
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
                    (
                        "程序已隐藏到顶部菜单栏继续后台追踪，点击 Dock 或菜单栏图标可随时恢复。"
                        if sys.platform == "darwin"
                        else "程序已最小化到右下角系统托盘继续后台追踪，右键托盘图标可彻底退出。"
                    ),
                    self._app_icon,
                    4000,
                )
            return
        self._scheduler.shutdown()
        self._tray.hide()
        event.accept()
