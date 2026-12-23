"""Taomu Manuscript Tracker refined Midnight-Slate & Warm-Peach PyQt6 themes."""

from __future__ import annotations

LIGHT_QSS = """
* {
    font-family: "PingFang SC", "Microsoft YaHei UI", "Segoe UI", -apple-system, sans-serif;
    font-size: 13px;
}

QMainWindow, QDialog, QWidget#CentralRoot {
    background-color: #F7F6F3;
    color: #1E2430;
}

QFrame#Sidebar {
    background-color: #EFECE6;
    border-right: 1px solid #E2DDD4;
}

QLabel#BrandTitle {
    font-size: 16px;
    font-weight: 700;
    color: #161C28;
}

QLabel#BrandSubtitle {
    font-size: 11px;
    color: #6B7280;
}

QPushButton.NavButton {
    text-align: left;
    padding: 10px 14px;
    border: none;
    border-radius: 9px;
    color: #464E5D;
    background-color: transparent;
    font-weight: 500;
}

QPushButton.NavButton:hover {
    background-color: #E5E0D7;
    color: #161C28;
}

QPushButton.NavButton[active="true"] {
    background-color: #1E293B;
    color: #FFFFFF;
    font-weight: 600;
}

QFrame.Card, QFrame.StatCard, QFrame.PublisherCard, QFrame.AccountCard {
    background-color: #FFFFFF;
    border: 1px solid #E5E1D8;
    border-radius: 12px;
}

QFrame.PublisherCard:hover {
    border: 1px solid #E0704A;
    background-color: #FFFDFB;
}

QLabel.StatNumber {
    font-size: 24px;
    font-weight: 700;
    color: #1E293B;
}

QLabel.StatLabel {
    font-size: 12px;
    color: #6B7280;
}

QLabel.SectionHeading {
    font-size: 19px;
    font-weight: 700;
    color: #161C28;
}

QLabel.GroupHeading {
    font-size: 14px;
    font-weight: 700;
    color: #334155;
    padding-top: 6px;
}

QLabel.MutedText {
    color: #6B7280;
}

QPushButton {
    background-color: #FFFFFF;
    color: #1E293B;
    border: 1px solid #D7D2C8;
    border-radius: 8px;
    padding: 6px 13px;
    font-weight: 500;
}

QPushButton:hover {
    background-color: #F3F0EA;
    border-color: #BFC5CE;
}

QPushButton:disabled {
    color: #9CA3AF;
    background-color: #F3F2EE;
}

QPushButton#PrimaryBtn, QPushButton.PrimaryBtn {
    background-color: #1E293B;
    color: #FFFFFF;
    border: 1px solid #1E293B;
    font-weight: 600;
}

QPushButton#PrimaryBtn:hover, QPushButton.PrimaryBtn:hover {
    background-color: #2E3D54;
}

QPushButton.AccentBtn {
    background-color: #E06A4B;
    color: #FFFFFF;
    border: 1px solid #D45E3F;
    font-weight: 600;
}

QPushButton.AccentBtn:hover {
    background-color: #CC593B;
}

QPushButton.DangerBtn {
    background-color: #FFF5F5;
    color: #B43737;
    border: 1px solid #F0C4C4;
}

QPushButton.DangerBtn:hover {
    background-color: #FDE8E8;
}

QPushButton.FilterChip {
    background-color: #ECE9E2;
    color: #475569;
    border: 1px solid transparent;
    border-radius: 15px;
    padding: 5px 13px;
    font-size: 12px;
}

QPushButton.FilterChip:hover {
    background-color: #E1DDD3;
}

QPushButton.FilterChip[active="true"] {
    background-color: #1E293B;
    color: #FFFFFF;
    font-weight: 600;
}

QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox {
    background-color: #FFFFFF;
    color: #1E2430;
    border: 1px solid #D5D0C6;
    border-radius: 8px;
    padding: 6px 10px;
}

QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus {
    border: 1px solid #E06A4B;
}

QComboBox QAbstractItemView {
    background-color: #FFFFFF;
    color: #1E2430;
    border: 1px solid #D5D0C6;
    selection-background-color: #F4EAE4;
    selection-color: #1E2430;
    padding: 4px;
}

QTableWidget, QListWidget {
    background-color: #FFFFFF;
    border: 1px solid #E5E1D8;
    border-radius: 10px;
    gridline-color: #F0EDE6;
    selection-background-color: #F5EAE4;
    selection-color: #1E2430;
    outline: 0;
}

QHeaderView::section {
    background-color: #F4F2EC;
    color: #475569;
    padding: 8px 10px;
    border: none;
    border-bottom: 1px solid #E2DDD4;
    font-weight: 600;
}

QTableWidget::item {
    padding: 8px 10px;
}

QStatusBar {
    background-color: #EFECE6;
    color: #555E6D;
    border-top: 1px solid #E2DDD4;
}

QScrollArea, QWidget#ScrollHost {
    border: none;
    background-color: transparent;
}

QFrame#PromoBanner {
    background-color: #F2EFE9;
    border-bottom: 1px solid #E2DDD4;
}

QLabel#PromoBadge {
    background-color: #E2DDD4;
    color: #334155;
    border-radius: 5px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 700;
}

QLabel.PromoTitle {
    color: #1E2430;
    font-size: 12px;
    font-weight: 500;
}

QLabel.PromoSep {
    color: #C7C2B8;
    font-size: 12px;
}

QPushButton.PromoLink {
    background-color: transparent;
    border: none;
    padding: 2px 4px;
    color: #2563EB;
    font-family: "Consolas", "SF Mono", "Menlo", monospace;
    font-size: 12px;
    font-weight: 700;
}

QPushButton.PromoLink:hover {
    background-color: transparent;
    color: #1D4ED8;
    text-decoration: underline;
}

QFrame#DeadlineAlertBanner {
    background-color: #FEF2F2;
    border: 1px solid #FECACA;
    border-radius: 10px;
}

QLabel#DeadlineAlertText {
    color: #B91C1C;
    font-size: 12.5px;
    font-weight: 600;
}
"""

DARK_QSS = """
* {
    font-family: "PingFang SC", "Microsoft YaHei UI", "Segoe UI", -apple-system, sans-serif;
    font-size: 13px;
}

QMainWindow, QDialog, QWidget#CentralRoot {
    background-color: #111620;
    color: #E8ECF2;
}

QFrame#Sidebar {
    background-color: #171D2A;
    border-right: 1px solid #262F42;
}

QLabel#BrandTitle {
    font-size: 16px;
    font-weight: 700;
    color: #F3F6FA;
}

QLabel#BrandSubtitle {
    font-size: 11px;
    color: #8E99AD;
}

QPushButton.NavButton {
    text-align: left;
    padding: 10px 14px;
    border: none;
    border-radius: 9px;
    color: #B4BECE;
    background-color: transparent;
    font-weight: 500;
}

QPushButton.NavButton:hover {
    background-color: #232C3E;
    color: #FFFFFF;
}

QPushButton.NavButton[active="true"] {
    background-color: #E06A4B;
    color: #FFFFFF;
    font-weight: 600;
}

QFrame.Card, QFrame.StatCard, QFrame.PublisherCard, QFrame.AccountCard {
    background-color: #1A2130;
    border: 1px solid #283246;
    border-radius: 12px;
}

QFrame.PublisherCard:hover {
    border: 1px solid #E8815F;
}

QLabel.StatNumber {
    font-size: 24px;
    font-weight: 700;
    color: #F3F6FA;
}

QLabel.StatLabel, QLabel.MutedText {
    color: #8E99AD;
}

QLabel.SectionHeading {
    font-size: 19px;
    font-weight: 700;
    color: #F3F6FA;
}

QLabel.GroupHeading {
    font-size: 14px;
    font-weight: 700;
    color: #CBD5E1;
    padding-top: 6px;
}

QPushButton {
    background-color: #222B3C;
    color: #E8ECF2;
    border: 1px solid #334058;
    border-radius: 8px;
    padding: 6px 13px;
}

QPushButton:hover {
    background-color: #2C374D;
}

QPushButton#PrimaryBtn, QPushButton.PrimaryBtn, QPushButton.AccentBtn {
    background-color: #E06A4B;
    color: #FFFFFF;
    border: 1px solid #E87D5F;
    font-weight: 600;
}

QPushButton.DangerBtn {
    background-color: #351E22;
    color: #F7A3A8;
    border: 1px solid #633339;
}

QPushButton.FilterChip {
    background-color: #1F2736;
    color: #B4BECE;
    border: 1px solid transparent;
    border-radius: 15px;
    padding: 5px 13px;
    font-size: 12px;
}

QPushButton.FilterChip[active="true"] {
    background-color: #E06A4B;
    color: #FFFFFF;
    font-weight: 600;
}

QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox {
    background-color: #141A26;
    color: #E8ECF2;
    border: 1px solid #334058;
    border-radius: 8px;
    padding: 6px 10px;
}

QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus {
    border: 1px solid #E8815F;
}

QComboBox QAbstractItemView {
    background-color: #1A2130;
    color: #E8ECF2;
    border: 1px solid #334058;
    selection-background-color: #2B364C;
    selection-color: #FFFFFF;
}

QTableWidget, QListWidget {
    background-color: #1A2130;
    border: 1px solid #283246;
    border-radius: 10px;
    gridline-color: #232C3E;
    selection-background-color: #2B364C;
    selection-color: #F3F6FA;
    outline: 0;
}

QHeaderView::section {
    background-color: #202838;
    color: #B4BECE;
    padding: 8px 10px;
    border: none;
    border-bottom: 1px solid #2F3B52;
    font-weight: 600;
}

QStatusBar {
    background-color: #171D2A;
    color: #8E99AD;
    border-top: 1px solid #262F42;
}

QScrollArea, QWidget#ScrollHost {
    border: none;
    background-color: transparent;
}

QFrame#PromoBanner {
    background-color: #171D2A;
    border-bottom: 1px solid #262F42;
}

QLabel#PromoBadge {
    background-color: #232C3E;
    color: #CBD5E1;
    border-radius: 5px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 700;
}

QLabel.PromoTitle {
    color: #E2E8F0;
    font-size: 12px;
    font-weight: 500;
}

QLabel.PromoSep {
    color: #334058;
    font-size: 12px;
}

QPushButton.PromoLink {
    background-color: transparent;
    border: none;
    padding: 2px 4px;
    color: #60A5FA;
    font-family: "Consolas", "SF Mono", "Menlo", monospace;
    font-size: 12px;
    font-weight: 700;
}

QPushButton.PromoLink:hover {
    background-color: transparent;
    color: #93C5FD;
    text-decoration: underline;
}

QFrame#DeadlineAlertBanner {
    background-color: #361C20;
    border: 1px solid #6E2D35;
    border-radius: 10px;
}

QLabel#DeadlineAlertText {
    color: #FCA5A5;
    font-size: 12.5px;
    font-weight: 600;
}
"""


def get_stylesheet(theme: str) -> str:
    return DARK_QSS if theme == "dark" else LIGHT_QSS
