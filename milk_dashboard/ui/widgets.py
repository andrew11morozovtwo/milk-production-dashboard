from __future__ import annotations

from html import escape

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
)

from .. import config


class MetricCard(QFrame):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("MetricCard")
        self.setMinimumWidth(240)
        self.setMinimumHeight(116)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(5)

        self.title_label = QLabel(self)
        self.title_label.setObjectName("CardTitle")
        self.value_label = QLabel(self)
        self.value_label.setObjectName("CardValue")
        self.note_label = QLabel(self)
        self.note_label.setObjectName("CardNote")
        self.details_label = QLabel(self)
        self.details_label.setObjectName("CardDetails")
        self.details_label.setTextFormat(Qt.RichText)
        self.details_label.setWordWrap(True)

        layout.addWidget(self.title_label)
        layout.addWidget(self.value_label)
        layout.addWidget(self.note_label)
        layout.addWidget(self.details_label)
        layout.addStretch(1)

    def set_data(
        self,
        title: str,
        value: str,
        note: str = "",
        farm_details: list[tuple[str, str, str]] | None = None,
    ) -> None:
        self.title_label.setText(title)
        self.value_label.setText(value)
        self.note_label.setText(note)
        self.note_label.setVisible(bool(note))
        if farm_details:
            parts = [
                f'<span style="color:{escape(color)}">{escape(farm)}</span>: '
                f"{escape(text)}"
                for farm, text, color in farm_details
            ]
            self.details_label.setText(" · ".join(parts))
            self.details_label.setVisible(True)
        else:
            self.details_label.clear()
            self.details_label.setVisible(False)


class ChartCard(QFrame):
    def __init__(self, title: str, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("ChartCard")
        self.setMinimumWidth(400)
        self.setMinimumHeight(330)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 10)
        layout.setSpacing(8)

        title_label = QLabel(title, self)
        title_label.setObjectName("ChartTitle")
        self.stack = QStackedWidget(self)
        self.stack.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        layout.addWidget(title_label)
        layout.addWidget(self.stack, 1)
        self.set_chart(None, "Нет данных для отображения")

    def set_chart(self, chart, message: str = "Нет данных для отображения") -> None:
        while self.stack.count():
            widget = self.stack.widget(0)
            self.stack.removeWidget(widget)
            widget.deleteLater()

        if chart is None:
            label = QLabel(message, self.stack)
            label.setAlignment(Qt.AlignCenter)
            label.setObjectName("Subtitle")
            label.setWordWrap(True)
            self.stack.addWidget(label)
            self.stack.setCurrentWidget(label)
            return

        from PySide6.QtCharts import QChartView
        from PySide6.QtGui import QBrush, QColor, QPainter

        view = QChartView(chart, self.stack)
        view.setRenderHint(QPainter.Antialiasing)
        view.setBackgroundBrush(QBrush(QColor(config.COLORS["card"])))
        view.setFrameShape(QFrame.NoFrame)
        self.stack.addWidget(view)
        self.stack.setCurrentWidget(view)


class TestBadge(QFrame):
    def __init__(self, text: str, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("TestBadge")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 5, 10, 5)
        label = QLabel(text, self)
        label.setObjectName("TestBadge")
        layout.addWidget(label)
        layout.addStretch(1)


class EmptyBanner(QFrame):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("EmptyBanner")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        self.label = QLabel(config.EMPTY_SELECTION_MESSAGE, self)
        self.label.setObjectName("EmptyBanner")
        self.label.setWordWrap(True)
        layout.addWidget(self.label)
        layout.addStretch(1)
        self.hide()

    def set_message(self, message: str) -> None:
        self.label.setText(message)


class WarningBanner(QFrame):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("WarningBanner")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 9, 14, 9)
        self.label = QLabel(self)
        self.label.setObjectName("WarningBanner")
        self.label.setWordWrap(True)
        layout.addWidget(self.label)
        layout.addStretch(1)
        self.hide()

    def set_message(self, message: str) -> None:
        self.label.setText(message)
