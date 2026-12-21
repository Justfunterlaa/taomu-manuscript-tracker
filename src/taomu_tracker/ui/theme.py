"""Taomu Manuscript Tracker editorial warm-terracotta & slate PyQt6 themes."""

from __future__ import annotations

LIGHT_QSS = """
* {
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: 13px;
}

QMainWindow, QDialog, QWidget#CentralRoot {
    background-color: #FAF6F1;
    color: #26221F;
}

QFrame#Sidebar {
    background-color: #F2EBE2;
    border-right: 1px solid #E3D8CA;
}

QLabel#BrandTitle {
    font-size: 17px;
    font-weight: 700;
    color: #26221F;
}

QLabel#BrandSubtitle {
    font-size: 11px;
    color: #7A6F66;
}

QPushButton.NavButton {
    text-align: left;
    padding: 10px 14px;
    border: none;
    border-radius: 8px;
    color: #4D453E;
    background-color: transparent;
    font-weight: 500;
}

QPushButton.NavButton:hover {
    background-color: #E8DDD0;
    color: #26221F;
}

QPushButton.NavButton[active="true"] {
    background-color: #C85A3A;
    color: #FFFFFF;
    font-weight: 600;
}

QFrame.Card {
    background-color: #FFFFFF;
    border: 1px solid #E6DDD2;
    border-radius: 12px;
}

QFrame.StatCard {
    background-color: #FFFFFF;
    border: 1px solid #E6DDD2;
    border-radius: 10px;
}

QLabel.StatNumber {
    font-size: 24px;
    font-weight: 700;
    color: #26221F;
}

QLabel.StatLabel {
    font-size: 12px;
    color: #7A6F66;
}

QLabel.SectionHeading {
    font-size: 18px;
    font-weight: 700;
    color: #26221F;
}

QLabel.MutedText {
    color: #7A6F66;
}

QPushButton {
    background-color: #FFFFFF;
    color: #26221F;
    border: 1px solid #D9CEC0;
    border-radius: 8px;
    padding: 7px 14px;
    font-weight: 500;
}

QPushButton:hover {
    background-color: #F4EDE4;
    border-color: #C6B7A5;
}

QPushButton:disabled {
    color: #A89E94;
    background-color: #F5F0EA;
}

QPushButton#PrimaryBtn, QPushButton.PrimaryBtn {
    background-color: #C85A3A;
    color: #FFFFFF;
    border: 1px solid #B54D2F;
    font-weight: 600;
}

QPushButton#PrimaryBtn:hover, QPushButton.PrimaryBtn:hover {
    background-color: #B44B2D;
}

QPushButton.DangerBtn {
    background-color: #FFF4F3;
    color: #9E3B3B;
    border: 1px solid #E8C0BC;
}

QPushButton.DangerBtn:hover {
    background-color: #FCE6E3;
}

QPushButton.FilterChip {
    background-color: #F3ECE3;
    color: #554C44;
    border: 1px solid transparent;
    border-radius: 15px;
    padding: 5px 13px;
    font-size: 12px;
}

QPushButton.FilterChip:hover {
    background-color: #E7DDD0;
}

QPushButton.FilterChip[active="true"] {
    background-color: #245C4F;
    color: #FFFFFF;
    font-weight: 600;
}

QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox {
    background-color: #FFFFFF;
    color: #26221F;
    border: 1px solid #D8CDC0;
    border-radius: 8px;
    padding: 6px 10px;
}

QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus {
    border: 1px solid #C85A3A;
}

QTableWidget, QListWidget {
    background-color: #FFFFFF;
    border: 1px solid #E6DDD2;
    border-radius: 10px;
    gridline-color: #F0E8DE;
    selection-background-color: #F6E4DC;
    selection-color: #26221F;
    outline: 0;
}

QHeaderView::section {
    background-color: #F6EFE7;
    color: #5B524A;
    padding: 8px 10px;
    border: none;
    border-bottom: 1px solid #E3D8CA;
    font-weight: 600;
}

QTableWidget::item {
    padding: 8px 10px;
}

QStatusBar {
    background-color: #F2EBE2;
    color: #6B6158;
    border-top: 1px solid #E3D8CA;
}

QScrollArea {
    border: none;
    background-color: transparent;
}
"""

DARK_QSS = """
* {
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: 13px;
}

QMainWindow, QDialog, QWidget#CentralRoot {
    background-color: #1B1918;
    color: #EFEAE4;
}

QFrame#Sidebar {
    background-color: #23201E;
    border-right: 1px solid #35302C;
}

QLabel#BrandTitle {
    font-size: 17px;
    font-weight: 700;
    color: #F5EFE8;
}

QLabel#BrandSubtitle {
    font-size: 11px;
    color: #A2978C;
}

QPushButton.NavButton {
    text-align: left;
    padding: 10px 14px;
    border: none;
    border-radius: 8px;
    color: #C7BDB3;
    background-color: transparent;
    font-weight: 500;
}

QPushButton.NavButton:hover {
    background-color: #2F2B28;
    color: #FFFFFF;
}

QPushButton.NavButton[active="true"] {
    background-color: #C85A3A;
    color: #FFFFFF;
    font-weight: 600;
}

QFrame.Card, QFrame.StatCard {
    background-color: #24211F;
    border: 1px solid #35302C;
    border-radius: 12px;
}

QLabel.StatNumber {
    font-size: 24px;
    font-weight: 700;
    color: #F5EFE8;
}

QLabel.StatLabel, QLabel.MutedText {
    color: #A2978C;
}

QLabel.SectionHeading {
    font-size: 18px;
    font-weight: 700;
    color: #F5EFE8;
}

QPushButton {
    background-color: #2B2724;
    color: #EFEAE4;
    border: 1px solid #403A35;
    border-radius: 8px;
    padding: 7px 14px;
}

QPushButton:hover {
    background-color: #36312D;
}

QPushButton#PrimaryBtn, QPushButton.PrimaryBtn {
    background-color: #C85A3A;
    color: #FFFFFF;
    border: 1px solid #D96B48;
    font-weight: 600;
}

QPushButton.DangerBtn {
    background-color: #3A2222;
    color: #F3A6A6;
    border: 1px solid #633434;
}

QPushButton.FilterChip {
    background-color: #2B2724;
    color: #C7BDB3;
    border: 1px solid transparent;
    border-radius: 15px;
    padding: 5px 13px;
    font-size: 12px;
}

QPushButton.FilterChip[active="true"] {
    background-color: #2A6E5E;
    color: #FFFFFF;
    font-weight: 600;
}

QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox {
    background-color: #1F1C1A;
    color: #EFEAE4;
    border: 1px solid #403A35;
    border-radius: 8px;
    padding: 6px 10px;
}

QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus {
    border: 1px solid #D96B48;
}

QTableWidget, QListWidget {
    background-color: #24211F;
    border: 1px solid #35302C;
    border-radius: 10px;
    gridline-color: #312C28;
    selection-background-color: #3E2A22;
    selection-color: #F5EFE8;
    outline: 0;
}

QHeaderView::section {
    background-color: #2B2724;
    color: #C7BDB3;
    padding: 8px 10px;
    border: none;
    border-bottom: 1px solid #3A342F;
    font-weight: 600;
}

QStatusBar {
    background-color: #23201E;
    color: #A2978C;
    border-top: 1px solid #35302C;
}
"""


def get_stylesheet(theme: str) -> str:
    return DARK_QSS if theme == "dark" else LIGHT_QSS
