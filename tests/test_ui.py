from __future__ import annotations

from datetime import date

from PySide6.QtCharts import QChartView
from PySide6.QtCore import QDate
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QMessageBox

from milk_dashboard.config import (
    DIRECTION_KEYS,
    EMPTY_SELECTION_MESSAGE,
    TOKEN_MISSING_MESSAGE,
)
from milk_dashboard.models import Dataset
from milk_dashboard.ui.main_window import MainWindow, configure_application


class MemoryDataSource:
    label = "Тестовый источник"

    def __init__(self, dataset: Dataset) -> None:
        self.dataset = dataset

    def load(self) -> Dataset:
        return self.dataset


def _make_window(qapp, dataset, *, today=None):
    configure_application(qapp)
    window = MainWindow(MemoryDataSource(dataset), today=today)
    window.show()
    qapp.processEvents()
    return window


def test_initial_filter_is_current_month_to_today(qapp, sample_dataset):
    window = _make_window(qapp, sample_dataset, today=date(2026, 10, 2))
    try:
        state = window._current_filter_state()
        assert state.farm is None
        assert state.start_date == date(2026, 10, 1)
        assert state.end_date == date(2026, 10, 2)
        assert state.directions == DIRECTION_KEYS
        assert window.snapshot.record_count == 3
    finally:
        window.close()


def test_window_loads_all_cards_and_charts(qapp, sample_dataset):
    window = _make_window(qapp, sample_dataset)
    try:
        assert window.dataset is sample_dataset
        assert window.snapshot is not None
        assert window.snapshot.record_count == 4
        assert window.farm_combo.count() == 3
        assert all(card.value_label.text() != "—" for card in window.metric_cards.values())
        assert all(
            isinstance(card.stack.currentWidget(), QChartView)
            for card in window.chart_cards.values()
        )
        image = window.grab()
        assert not image.isNull()
    finally:
        window.close()


def test_empty_selection_and_reset(qapp, sample_dataset):
    window = _make_window(qapp, sample_dataset)
    try:
        window.farm_combo.setCurrentText("Абдулово")
        day_two = QDate(2026, 10, 2)
        window.start_edit.setDate(day_two)
        window.end_edit.setDate(day_two)
        qapp.processEvents()

        assert window.snapshot.is_empty is True
        assert window.snapshot.record_count == 0
        assert not window.empty_banner.isHidden()
        assert window.empty_banner.label.text() == EMPTY_SELECTION_MESSAGE
        assert all(card.value_label.text() == "—" for card in window.metric_cards.values())
        assert all(
            not isinstance(card.stack.currentWidget(), QChartView)
            for card in window.chart_cards.values()
        )

        window.direction_checks["canteen"].setChecked(False)
        window._reset_filters()
        qapp.processEvents()
        state = window._current_filter_state()
        assert state.farm is None
        assert state.start_date == date(2026, 10, 1)
        assert state.end_date == date(2026, 10, 3)
        assert state.directions == DIRECTION_KEYS
        assert all(checkbox.isChecked() for checkbox in window.direction_checks.values())
        assert window.snapshot.is_empty is False
        assert window.empty_banner.isHidden()
    finally:
        window.close()


def test_directions_only_change_distribution(qapp, sample_dataset):
    window = _make_window(qapp, sample_dataset)
    try:
        before_summary = window.snapshot.summary
        before_series = window.snapshot.series
        window.direction_checks["canteen"].setChecked(False)
        qapp.processEvents()

        assert window.snapshot.summary == before_summary
        assert window.snapshot.series == before_series
        assert "canteen" not in window.snapshot.distribution["Мрясово"]
        assert set(window.snapshot.distribution["Мрясово"]) == {"sale", "calves"}

        for checkbox in window.direction_checks.values():
            checkbox.setChecked(False)
        qapp.processEvents()
        assert window.snapshot.is_empty is False
        assert "Направления не выбраны" in window.chart_cards[
            "distribution"
        ].stack.currentWidget().text()
    finally:
        window.close()


def test_refresh_without_disk_configuration_explains_local_mode(
    qapp, sample_dataset, monkeypatch
):
    window = _make_window(qapp, sample_dataset)
    captured = {}

    def capture_information(_parent, _title, message):
        captured["message"] = message

    monkeypatch.setattr(QMessageBox, "information", capture_information)
    try:
        window.refresh_button.click()
        assert captured["message"] == TOKEN_MISSING_MESSAGE
        assert window.refresh_button.isEnabled()
    finally:
        window.close()


def test_farm_popup_has_readable_selection_colors(qapp, sample_dataset):
    window = _make_window(qapp, sample_dataset)
    try:
        window.farm_combo.showPopup()
        qapp.processEvents()
        palette = window.farm_combo.view().palette()
        text_color = palette.color(QPalette.Text)
        base_color = palette.color(QPalette.Base)
        highlight_color = palette.color(QPalette.Highlight)
        highlighted_text_color = palette.color(QPalette.HighlightedText)
        assert text_color != base_color
        assert highlighted_text_color != highlight_color
        window.farm_combo.hidePopup()
    finally:
        window.close()


def test_narrow_window_switches_to_single_chart_column(qapp, sample_dataset):
    window = _make_window(qapp, sample_dataset)
    try:
        assert window._chart_columns == 2
        window.resize(900, 700)
        qapp.processEvents()
        assert window._chart_columns == 1
        assert window._card_columns == 2
        assert window.scroll.verticalScrollBar().maximum() > 0
    finally:
        window.close()


def test_start_date_cannot_be_after_end_date(qapp, sample_dataset):
    window = _make_window(qapp, sample_dataset)
    try:
        window.start_edit.setDate(QDate(2026, 10, 3))
        assert window.start_edit.date() == window.end_edit.date()
        window.end_edit.setDate(QDate(2026, 10, 1))
        assert window.start_edit.date() == window.end_edit.date()
        state = window._current_filter_state()
        assert state.start_date <= state.end_date
    finally:
        window.close()
