from __future__ import annotations

from .. import config


def build_stylesheet() -> str:
    c = config.COLORS
    return f"""
    QWidget#Root {{
        background: {c['background']};
        color: {c['text']};
    }}
    QMainWindow {{
        background: {c['background']};
    }}
    QLabel {{
        color: {c['text']};
    }}
    QLabel#Title {{
        font-size: 25px;
        font-weight: 700;
    }}
    QLabel#Subtitle {{
        color: {c['muted']};
        font-size: 11px;
    }}
    QLabel#SectionTitle {{
        font-size: 14px;
        font-weight: 700;
    }}
    QLabel#CardTitle {{
        color: {c['muted']};
        font-size: 11px;
        font-weight: 600;
    }}
    QLabel#CardValue {{
        font-size: 24px;
        font-weight: 700;
    }}
    QLabel#CardNote, QLabel#CardDetails {{
        color: {c['muted']};
        font-size: 10px;
    }}
    QLabel#ChartTitle {{
        font-size: 13px;
        font-weight: 700;
    }}
    QLabel#FilterLabel {{
        color: {c['muted']};
        font-size: 10px;
        font-weight: 600;
    }}
    QFrame#Card, QFrame#FilterCard, QFrame#ChartCard, QFrame#SourceCard {{
        background: {c['card']};
        border: 1px solid {c['border']};
        border-radius: 12px;
    }}
    QFrame#MetricCard {{
        background: {c['card']};
        border: 1px solid {c['border']};
        border-radius: 12px;
    }}
    QFrame#TestBadge {{
        background: {c['test_bg']};
        border: 1px solid #F5D48E;
        border-radius: 10px;
    }}
    QLabel#TestBadge {{
        color: {c['test_text']};
        font-size: 10px;
        font-weight: 600;
    }}
    QFrame#EmptyBanner {{
        background: {c['danger_bg']};
        border: 1px solid #FDA29B;
        border-radius: 10px;
    }}
    QLabel#EmptyBanner {{
        color: {c['danger']};
        font-size: 13px;
        font-weight: 600;
    }}
    QFrame#WarningBanner {{
        background: {c['test_bg']};
        border: 1px solid #F5D48E;
        border-radius: 10px;
    }}
    QLabel#WarningBanner {{
        color: {c['test_text']};
        font-size: 11px;
        font-weight: 600;
    }}
    QPushButton {{
        background: {c['card']};
        border: 1px solid {c['border']};
        border-radius: 8px;
        padding: 8px 14px;
        color: {c['text']};
        font-weight: 600;
    }}
    QPushButton:hover {{
        border-color: #B8C2D0;
        background: #F9FAFB;
    }}
    QPushButton#PrimaryButton {{
        background: {c['blue']};
        border-color: {c['blue']};
        color: white;
    }}
    QPushButton#PrimaryButton:hover {{
        background: #1F63BD;
        border-color: #1F63BD;
    }}
    QPushButton#AdminButton {{
        background: #FFF4E5;
        border-color: #F5C58B;
        color: #B45309;
    }}
    QPushButton#AdminButton:hover {{
        background: #FFEDD5;
    }}
    QLineEdit, QPlainTextEdit {{
        background: white;
        color: {c['text']};
        border: 1px solid {c['border']};
        border-radius: 7px;
        padding: 7px 9px;
    }}
    QLineEdit:focus, QPlainTextEdit:focus {{
        border-color: {c['blue']};
    }}
    QFrame#DropArea {{
        background: #F8FAFC;
        border: 2px dashed #B8C2D0;
        border-radius: 10px;
        color: {c['muted']};
    }}
    QLabel#ErrorText {{
        color: {c['danger']};
        font-size: 11px;
    }}
    QComboBox, QDateEdit {{
        background: white;
        color: {c['text']};
        border: 1px solid {c['border']};
        border-radius: 7px;
        padding: 6px 9px;
        min-height: 22px;
    }}
    QComboBox:focus, QDateEdit:focus {{
        border-color: {c['blue']};
    }}
    QComboBox QAbstractItemView {{
        background: white;
        color: {c['text']};
        border: 1px solid {c['border']};
        selection-background-color: {c['blue']};
        selection-color: white;
        outline: 0;
    }}
    QComboBox QAbstractItemView::item {{
        min-height: 28px;
        padding: 4px 8px;
        border: 0;
    }}
    QComboBox QAbstractItemView::item:hover {{
        background: #EAF2FF;
        color: {c['text']};
    }}
    QComboBox QAbstractItemView::item:selected {{
        background: {c['blue']};
        color: white;
    }}
    QCheckBox {{
        spacing: 7px;
        font-size: 11px;
    }}
    QCheckBox::indicator {{
        width: 16px;
        height: 16px;
        border: 1px solid #B8C2D0;
        border-radius: 4px;
        background: white;
    }}
    QCheckBox::indicator:checked {{
        background: {c['blue']};
        border-color: {c['blue']};
    }}
    QScrollArea {{
        border: none;
        background: {c['background']};
    }}
    QStatusBar {{
        background: {c['card']};
        color: {c['muted']};
        border-top: 1px solid {c['border']};
    }}
    """
