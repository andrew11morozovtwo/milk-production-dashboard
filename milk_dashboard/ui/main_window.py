from __future__ import annotations

from datetime import date

from PySide6.QtCore import QDate, QSignalBlocker, QTimer, Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .. import config
from ..admin_service import AdminService
from ..auth import AuthService
from ..calculations import build_dashboard, default_filter_state
from ..data_source import DataSource
from ..excel_reader import DataSourceError
from ..freshness import freshness_message
from ..formatting import (
    format_date,
    format_date_range,
    format_datetime,
    format_fat,
    format_liters,
    format_money,
    format_per_cow,
    format_price,
)
from ..operations import OperationBusyError
from ..models import (
    DashboardSnapshot,
    Dataset,
    FilterState,
    SyncMetadata,
    SyncResult,
)
from .admin_window import AdminWindow, PasswordDialog
from .charts import (
    create_daily_chart,
    create_distribution_chart,
    farm_color,
)
from .styles import build_stylesheet
from .sync_worker import SyncWorker
from .widgets import ChartCard, EmptyBanner, MetricCard, TestBadge, WarningBanner


class MainWindow(QMainWindow):
    def __init__(
        self,
        source: DataSource,
        *,
        today: date | None = None,
        admin_service: AdminService | None = None,
        auth_service: AuthService | None = None,
    ) -> None:
        super().__init__()
        self.source = source
        self.admin_service = admin_service
        self.auth_service = auth_service
        self.admin_window: AdminWindow | None = None
        self._fixed_today = today
        self.today = today or date.today()
        self.dataset: Dataset | None = None
        self.snapshot: DashboardSnapshot | None = None
        self.sync_metadata: SyncMetadata | None = None
        self._sync_worker: SyncWorker | None = None
        self._freshness_date = self.today
        self._card_columns = 3
        self._chart_columns = 2

        self.setWindowTitle("Молочное производство — MVP")
        self.setMinimumSize(900, 700)
        self.resize(1480, 960)
        self.setStyleSheet(build_stylesheet())

        self._build_ui()
        self._load_source()

    def _build_ui(self) -> None:
        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setCentralWidget(self.scroll)

        root = QWidget(self.scroll)
        root.setObjectName("Root")
        root.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.scroll.setWidget(root)

        outer = QVBoxLayout(root)
        outer.setContentsMargins(24, 22, 24, 24)
        outer.setSpacing(16)

        outer.addLayout(self._build_header())
        outer.addWidget(self._build_source_card())
        self.freshness_banner = WarningBanner(root)
        outer.addWidget(self.freshness_banner)
        outer.addWidget(self._build_filters())
        self.empty_banner = EmptyBanner(root)
        outer.addWidget(self.empty_banner)

        cards_title = QLabel("Показатели за период", root)
        cards_title.setObjectName("SectionTitle")
        outer.addWidget(cards_title)
        self.cards_layout = QGridLayout()
        self.cards_layout.setHorizontalSpacing(14)
        self.cards_layout.setVerticalSpacing(14)
        outer.addLayout(self.cards_layout)
        self.metric_cards: dict[str, MetricCard] = {}
        for key, title in (
            ("gross", "Валовой надой"),
            ("sold", "Продано молока"),
            ("revenue", "Выручка с НДС"),
            ("price", "Средняя цена за литр"),
            ("fat", "Средняя жирность"),
            ("calves", "Передано телятам"),
        ):
            card = MetricCard(root)
            card.set_data(title, "—")
            self.metric_cards[key] = card
        self._relayout_cards(3)

        charts_title = QLabel("Динамика и распределение", root)
        charts_title.setObjectName("SectionTitle")
        outer.addWidget(charts_title)
        self.charts_layout = QGridLayout()
        self.charts_layout.setHorizontalSpacing(14)
        self.charts_layout.setVerticalSpacing(14)
        outer.addLayout(self.charts_layout)
        self.chart_cards: dict[str, ChartCard] = {}
        chart_order = (
            "gross_yield",
            "revenue",
            "price",
            "fat",
            "per_cow",
            "herd",
            "distribution",
            "calves",
        )
        for key in chart_order:
            self.chart_cards[key] = ChartCard(config.METRIC_TITLES[key], root)
        self._relayout_charts(2)
        outer.addStretch(1)

        self.statusBar().showMessage("Загрузка данных…")

    def _build_header(self) -> QHBoxLayout:
        layout = QHBoxLayout()
        layout.setSpacing(16)
        titles = QVBoxLayout()
        titles.setSpacing(3)
        title = QLabel("Молочное производство", self)
        title.setObjectName("Title")
        subtitle = QLabel("Настольный дашборд · этап 3", self)
        subtitle.setObjectName("Subtitle")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        layout.addLayout(titles)
        layout.addStretch(1)

        self.refresh_button = QPushButton("Обновить данные", self)
        self.refresh_button.setObjectName("PrimaryButton")
        self.refresh_button.clicked.connect(self._start_sync)
        self.admin_button = QPushButton("АДМИН", self)
        self.admin_button.setObjectName("AdminButton")
        self.admin_button.clicked.connect(self._open_admin)
        self.about_button = QPushButton("О программе", self)
        self.about_button.clicked.connect(self._show_about)
        layout.addWidget(self.refresh_button)
        layout.addWidget(self.admin_button)
        layout.addWidget(self.about_button)
        return layout

    def _build_source_card(self) -> QFrame:
        card = QFrame(self)
        card.setObjectName("SourceCard")
        layout = QHBoxLayout(card)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(20)

        left = QVBoxLayout()
        left.setSpacing(3)
        self.source_value_label = QLabel("Источник: Локальный Excel", card)
        self.source_value_label.setObjectName("Subtitle")
        self.period_value_label = QLabel("Период файла: —", card)
        self.period_value_label.setObjectName("Subtitle")
        self.sync_value_label = QLabel("Синхронизация: не выполнялась", card)
        self.sync_value_label.setObjectName("Subtitle")
        self.disk_modified_label = QLabel("Файл на Диске изменён: нет данных", card)
        self.disk_modified_label.setObjectName("Subtitle")
        left.addWidget(self.source_value_label)
        left.addWidget(self.period_value_label)
        left.addWidget(self.sync_value_label)
        left.addWidget(self.disk_modified_label)
        layout.addLayout(left)
        layout.addStretch(1)

        right = QVBoxLayout()
        right.setSpacing(5)
        self.last_dates_label = QLabel("Последние данные: —", card)
        self.last_dates_label.setObjectName("Subtitle")
        self.last_dates_label.setWordWrap(True)
        self.last_dates_label.setAlignment(Qt.AlignRight)
        right.addWidget(self.last_dates_label)
        self.test_badge = TestBadge(config.TEST_DATA_LABEL, card)
        self.test_badge.hide()
        right.addWidget(self.test_badge, 0, Qt.AlignRight)
        layout.addLayout(right)
        return card

    def _build_filters(self) -> QFrame:
        card = QFrame(self)
        card.setObjectName("FilterCard")
        self.filters_panel = card
        layout = QGridLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setHorizontalSpacing(14)
        layout.setVerticalSpacing(10)

        self.farm_combo = QComboBox(card)
        self.farm_combo.setMinimumWidth(190)
        self.start_edit = self._make_date_edit(card)
        self.end_edit = self._make_date_edit(card)

        layout.addLayout(self._make_field("Ферма", self.farm_combo), 0, 0)
        layout.addLayout(self._make_field("Дата начала", self.start_edit), 0, 1)
        layout.addLayout(self._make_field("Дата окончания", self.end_edit), 0, 2)

        buttons = QVBoxLayout()
        buttons.setSpacing(4)
        buttons.addStretch(1)
        self.reset_button = QPushButton("Сбросить фильтры", card)
        self.reset_button.clicked.connect(self._reset_filters)
        buttons.addWidget(self.reset_button)
        buttons.addStretch(1)
        layout.addLayout(buttons, 0, 3)

        directions_label = QLabel("Направления", card)
        directions_label.setObjectName("FilterLabel")
        layout.addWidget(directions_label, 1, 0)
        directions_layout = QHBoxLayout()
        directions_layout.setSpacing(18)
        self.direction_checks: dict[str, QCheckBox] = {}
        for key in config.DIRECTION_KEYS:
            checkbox = QCheckBox(config.DIRECTION_LABELS[key], card)
            checkbox.setChecked(True)
            checkbox.toggled.connect(self._on_directions_changed)
            self.direction_checks[key] = checkbox
            directions_layout.addWidget(checkbox)
        directions_layout.addStretch(1)
        layout.addLayout(directions_layout, 1, 1, 1, 2)
        note = QLabel("Влияет только на график распределения молока", card)
        note.setObjectName("Subtitle")
        note.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        layout.addWidget(note, 1, 3)

        self.farm_combo.currentIndexChanged.connect(self._on_farm_changed)
        self.start_edit.dateChanged.connect(self._on_start_date_changed)
        self.end_edit.dateChanged.connect(self._on_end_date_changed)
        card.setEnabled(False)
        return card

    def _make_date_edit(self, parent) -> QDateEdit:
        edit = QDateEdit(parent)
        edit.setCalendarPopup(True)
        edit.setDisplayFormat("dd.MM.yyyy")
        edit.setMinimumWidth(140)
        return edit

    def _make_field(self, label_text: str, widget: QWidget) -> QVBoxLayout:
        layout = QVBoxLayout()
        layout.setSpacing(4)
        label = QLabel(label_text, widget.parent())
        label.setObjectName("FilterLabel")
        layout.addWidget(label)
        layout.addWidget(widget)
        return layout

    def _load_source(self) -> None:
        try:
            self.dataset = self.source.load()
        except DataSourceError as exc:
            self._show_load_error(str(exc))
            return
        except Exception as exc:
            self._show_load_error(f"Непредвиденная ошибка загрузки: {exc}")
            return

        self.sync_metadata = getattr(self.source, "metadata", None)
        self._populate_source_info()
        self._populate_sync_info()
        self._populate_filters()
        self.filters_panel.setEnabled(True)
        self._refresh_dashboard()
        self._update_freshness_warning()

        startup_notice = getattr(self.source, "startup_notice", None)
        if startup_notice:
            QMessageBox.warning(self, "Локальный кеш", startup_notice)

        self._day_timer = QTimer(self)
        self._day_timer.setInterval(30_000)
        self._day_timer.timeout.connect(self._on_day_timer)
        self._day_timer.start()

    def _populate_source_info(self) -> None:
        dataset = self.dataset
        if dataset is None:
            return
        self.source_value_label.setText(
            f"Источник: {dataset.source_label} · {dataset.source_name}"
        )
        self.period_value_label.setText(
            f"Период файла: {format_date_range(dataset.period_start, dataset.period_end)}"
        )
        last_dates = " · ".join(
            f"{farm}: {format_date(dataset.last_dates[farm])}"
            for farm in dataset.farms
        )
        self.last_dates_label.setText(f"Последние данные: {last_dates}")
        self.test_badge.setVisible(dataset.is_test_data)

    def _populate_sync_info(self) -> None:
        metadata = self.sync_metadata
        if metadata is None:
            self.sync_value_label.setText("Синхронизация: не выполнялась")
            self.disk_modified_label.setText("Файл на Диске изменён: нет данных")
        else:
            self.sync_value_label.setText(
                f"Синхронизация: {format_datetime(metadata.synced_at)}"
            )
            self.disk_modified_label.setText(
                f"Файл на Диске изменён: {format_datetime(metadata.remote_modified)}"
            )

    def _populate_filters(self) -> None:
        dataset = self.dataset
        if dataset is None:
            return
        self._apply_filter_state(default_filter_state(dataset, today=self.today))

    def _apply_filter_state(self, state: FilterState) -> None:
        dataset = self.dataset
        if dataset is None:
            return
        farm_items = ["Все фермы", *dataset.farms]
        current_items = [self.farm_combo.itemText(i) for i in range(self.farm_combo.count())]
        with QSignalBlocker(self.farm_combo):
            if current_items != farm_items:
                self.farm_combo.clear()
                self.farm_combo.addItems(farm_items)
            self.farm_combo.setCurrentText(
                "Все фермы" if state.farm is None else state.farm
            )
        minimum = self._to_qdate(dataset.period_start)
        maximum = self._to_qdate(dataset.period_end)
        for edit in (self.start_edit, self.end_edit):
            with QSignalBlocker(edit):
                edit.setMinimumDate(minimum)
                edit.setMaximumDate(maximum)
        with QSignalBlocker(self.start_edit):
            self.start_edit.setDate(self._to_qdate(state.start_date))
        with QSignalBlocker(self.end_edit):
            self.end_edit.setDate(self._to_qdate(state.end_date))
        for key, checkbox in self.direction_checks.items():
            with QSignalBlocker(checkbox):
                checkbox.setChecked(key in state.directions)

    def _show_load_error(self, message: str) -> None:
        self.dataset = None
        self.snapshot = None
        self.sync_metadata = None
        self.filters_panel.setEnabled(False)
        self.source_value_label.setText(f"Источник: {self.source.label}")
        self.period_value_label.setText("Период файла: —")
        self.sync_value_label.setText("Синхронизация: не выполнялась")
        self.disk_modified_label.setText("Файл на Диске изменён: нет данных")
        self.last_dates_label.setText("Последние данные: —")
        self.test_badge.hide()
        self.freshness_banner.hide()
        self.empty_banner.set_message(f"Ошибка загрузки: {message}")
        self.empty_banner.show()
        for card in self.metric_cards.values():
            card.set_data(card.title_label.text(), "—", "Данные не загружены")
        for card in self.chart_cards.values():
            card.set_chart(None, "Нет данных для отображения")
        self.statusBar().showMessage("Ошибка загрузки данных")

    def _current_filter_state(self):
        dataset = self.dataset
        if dataset is None:
            return None
        farm = None if self.farm_combo.currentIndex() == 0 else self.farm_combo.currentText()
        return FilterState(
            farm=farm,
            start_date=self._from_qdate(self.start_edit.date()),
            end_date=self._from_qdate(self.end_edit.date()),
            directions=tuple(
                key
                for key in config.DIRECTION_KEYS
                if self.direction_checks[key].isChecked()
            ),
        )

    def _on_farm_changed(self, _index: int) -> None:
        self._refresh_dashboard()

    def _on_start_date_changed(self, value: QDate) -> None:
        if value > self.end_edit.date():
            with QSignalBlocker(self.end_edit):
                self.end_edit.setDate(value)
        self._refresh_dashboard()

    def _on_end_date_changed(self, value: QDate) -> None:
        if value < self.start_edit.date():
            with QSignalBlocker(self.start_edit):
                self.start_edit.setDate(value)
        self._refresh_dashboard()

    def _on_directions_changed(self, _checked: bool) -> None:
        self._refresh_dashboard()

    def _reset_filters(self) -> None:
        if self.dataset is None:
            return
        with QSignalBlocker(self.farm_combo):
            self.farm_combo.setCurrentIndex(0)
        with QSignalBlocker(self.start_edit):
            self.start_edit.setDate(self._to_qdate(self.dataset.period_start))
        with QSignalBlocker(self.end_edit):
            self.end_edit.setDate(self._to_qdate(self.dataset.period_end))
        for checkbox in self.direction_checks.values():
            with QSignalBlocker(checkbox):
                checkbox.setChecked(True)
        self._refresh_dashboard()

    def _refresh_dashboard(self) -> None:
        if self.dataset is None:
            return
        state = self._current_filter_state()
        if state is None:
            return
        self.snapshot = build_dashboard(self.dataset.records, state)
        snapshot = self.snapshot
        if snapshot.is_empty:
            self.empty_banner.set_message(config.EMPTY_SELECTION_MESSAGE)
            self.empty_banner.show()
        else:
            self.empty_banner.hide()
        self.statusBar().showMessage(
            f"Строк в выборке: {snapshot.record_count} · "
            f"{format_date_range(state.start_date, state.end_date)}"
        )
        self._update_cards(snapshot)
        self._update_charts(snapshot)

    def _update_cards(self, snapshot: DashboardSnapshot) -> None:
        if snapshot.is_empty:
            for key, title in (
                ("gross", "Валовой надой"),
                ("sold", "Продано молока"),
                ("revenue", "Выручка с НДС"),
                ("price", "Средняя цена за литр"),
                ("fat", "Средняя жирность"),
                ("calves", "Передано телятам"),
            ):
                self.metric_cards[key].set_data(title, "—", "Нет данных")
            return

        summary = snapshot.summary

        def details(field: str, formatter) -> list[tuple[str, str, str]]:
            result: list[tuple[str, str, str]] = []
            for index, farm in enumerate(snapshot.farms):
                farm_summary = summary.by_farm.get(farm)
                if farm_summary is None:
                    continue
                result.append(
                    (
                        farm,
                        formatter(getattr(farm_summary, field)),
                        farm_color(farm, index),
                    )
                )
            return result

        per_cow_note = (
            f"На корову за период: {format_per_cow(summary.per_cow_l)}"
            if summary.per_cow_l is not None
            else "На корову за период: —"
        )
        self.metric_cards["gross"].set_data(
            "Валовой надой",
            format_liters(summary.gross_yield_l),
            per_cow_note,
            details("gross_yield_l", format_liters),
        )
        self.metric_cards["sold"].set_data(
            "Продано молока",
            format_liters(summary.sold_l),
            "За выбранный период",
            details("sold_l", format_liters),
        )
        self.metric_cards["revenue"].set_data(
            "Выручка с НДС",
            format_money(summary.revenue_rub),
            "Продано × цена с НДС",
            details("revenue_rub", format_money),
        )
        self.metric_cards["price"].set_data(
            "Средняя цена за литр",
            format_price(summary.avg_price_rub_per_l),
            "Выручка / проданное молоко",
            details("avg_price_rub_per_l", format_price),
        )
        self.metric_cards["fat"].set_data(
            "Средняя жирность",
            format_fat(summary.avg_fat_pct),
            "Взвешено по валовому надою",
            details("avg_fat_pct", format_fat),
        )
        self.metric_cards["calves"].set_data(
            "Передано телятам",
            format_liters(summary.calves_l),
            "За выбранный период",
            details("calves_l", format_liters),
        )

    def _update_charts(self, snapshot: DashboardSnapshot) -> None:
        specs = (
            ("gross_yield", "line"),
            ("revenue", "bar"),
            ("price", "line"),
            ("fat", "line"),
            ("per_cow", "line"),
            ("herd", "line"),
            ("calves", "bar"),
        )
        for metric, chart_type in specs:
            message = "Нет данных для отображения"
            chart = (
                None
                if snapshot.is_empty
                else create_daily_chart(metric, snapshot, chart_type=chart_type)
            )
            self.chart_cards[metric].set_chart(chart, message)

        if snapshot.is_empty:
            distribution_message = "Нет данных для отображения"
        elif not snapshot.state.directions:
            distribution_message = "Направления не выбраны"
        else:
            distribution_message = "Нет данных для отображения"
        distribution_chart = (
            None if snapshot.is_empty else create_distribution_chart(snapshot)
        )
        self.chart_cards["distribution"].set_chart(
            distribution_chart, distribution_message
        )

    def _start_sync(self) -> None:
        if self._sync_worker is not None and self._sync_worker.isRunning():
            return
        if self.admin_window is not None and self.admin_window._busy:
            self.statusBar().showMessage(
                "Дождитесь завершения административной операции."
            )
            return
        sync_method = getattr(self.source, "sync", None)
        if sync_method is None or not getattr(self.source, "token_configured", False):
            QMessageBox.information(
                self,
                "Яндекс Диск не подключён",
                config.TOKEN_MISSING_MESSAGE,
            )
            return
        state = self._current_filter_state()
        if state is None:
            return

        self.refresh_button.setEnabled(False)
        self.refresh_button.setText("Получаем данные…")
        self.filters_panel.setEnabled(False)
        self.statusBar().showMessage(config.REFRESH_PROGRESS_MESSAGE)
        worker = SyncWorker(
            self.source,
            state,
            today=self._current_today(),
            parent=self,
        )
        worker.succeeded.connect(self._on_sync_success)
        worker.failed.connect(self._on_sync_failure)
        worker.finished.connect(self._on_sync_finished)
        self._sync_worker = worker
        worker.start()

    def _on_sync_success(self, result: SyncResult) -> None:
        self.dataset = result.dataset
        self.sync_metadata = result.metadata
        self._populate_source_info()
        self._populate_sync_info()
        self._apply_filter_state(result.adjustment.state)
        self._refresh_dashboard()
        self._update_freshness_warning()

        if result.changed:
            message = "Данные успешно обновлены с Яндекс Диска."
        else:
            message = (
                "Файл на Яндекс Диске не изменился. "
                "Синхронизация отмечена успешной."
            )
        if result.adjustment.notices:
            message += "\n\n" + "\n".join(result.adjustment.notices)
        QMessageBox.information(self, "Синхронизация завершена", message)

    def _on_sync_failure(self, message: str) -> None:
        self.statusBar().showMessage("Данные не обновлены")
        QMessageBox.critical(self, "Ошибка обновления", message)

    def _on_sync_finished(self) -> None:
        self.refresh_button.setEnabled(True)
        self.refresh_button.setText("Обновить данные")
        self.filters_panel.setEnabled(self.dataset is not None)
        if self._sync_worker is not None:
            self._sync_worker.deleteLater()
            self._sync_worker = None

    def _on_day_timer(self) -> None:
        today = self._current_today()
        if today != self._freshness_date:
            self._update_freshness_warning(today)

    def _update_freshness_warning(self, today: date | None = None) -> None:
        current_date = today or self._current_today()
        self._freshness_date = current_date
        message = freshness_message(self.sync_metadata, current_date)
        if message:
            self.freshness_banner.set_message(message)
            self.freshness_banner.show()
        else:
            self.freshness_banner.hide()

    def _current_today(self) -> date:
        return self._fixed_today or date.today()

    def _open_admin(self) -> None:
        if self.admin_service is None or self.auth_service is None:
            if self.auth_service is not None:
                QMessageBox.information(
                    self,
                    "Яндекс Диск не подключён",
                    config.TOKEN_MISSING_MESSAGE,
                )
            else:
                self._show_stub()
            return
        if self._sync_worker is not None and self._sync_worker.isRunning():
            self.statusBar().showMessage("Дождитесь завершения обновления данных.")
            return
        if self.admin_window is not None:
            self.admin_window.raise_()
            self.admin_window.activateWindow()
            return
        dialog = PasswordDialog(self.auth_service, self)
        if dialog.exec() != QDialog.Accepted or not dialog.session_token:
            return
        window = AdminWindow(self.admin_service, dialog.session_token, self)
        window.busy_changed.connect(self._on_admin_busy)
        window.published.connect(
            lambda: self.statusBar().showMessage(
                "Файл опубликован. Нажмите «Обновить данные»."
            )
        )
        window.finished.connect(self._on_admin_closed)
        self.admin_window = window
        window.show()
        window.raise_()
        window.activateWindow()

    def _on_admin_busy(self, busy: bool) -> None:
        self.refresh_button.setEnabled(not busy and self.dataset is not None)
        self.admin_button.setEnabled(not busy)

    def _on_admin_closed(self) -> None:
        if self.auth_service is not None:
            self.auth_service.logout()
        self.admin_window = None
        self.refresh_button.setEnabled(self.dataset is not None)
        self.admin_button.setEnabled(True)

    def _show_stub(self) -> None:
        QMessageBox.information(
            self,
            "Функция в разработке",
            config.STUB_MESSAGE,
        )

    def _show_about(self) -> None:
        lines = [
            "Молочное производство — MVP настольного приложения.",
            "Показатели рассчитываются локально по исходным полям Excel.",
            "",
            f"Текущий источник: {self.dataset.source_label if self.dataset else self.source.label}",
        ]
        if self.dataset is not None:
            dataset = self.dataset
            lines.extend(
                [
                    f"Файл: {dataset.source_name}",
                    f"Период файла: {format_date_range(dataset.period_start, dataset.period_end)}",
                    "Последние данные: "
                    + "; ".join(
                        f"{farm} — {format_date(dataset.last_dates[farm])}"
                        for farm in dataset.farms
                    ),
                ]
            )
            if self.sync_metadata is not None:
                lines.extend(
                    [
                        f"Синхронизация: {format_datetime(self.sync_metadata.synced_at)}",
                        "Файл на Диске изменён: "
                        f"{format_datetime(self.sync_metadata.remote_modified)}",
                    ]
                )
            if dataset.is_test_data:
                lines.extend(["", config.TEST_DATA_LABEL + "."])
        else:
            lines.append("Данные не загружены.")
        QMessageBox.about(self, "О программе", "\n".join(lines))

    def _relayout_cards(self, columns: int) -> None:
        for index, card in enumerate(self.metric_cards.values()):
            self.cards_layout.removeWidget(card)
            self.cards_layout.addWidget(card, index // columns, index % columns)
        self._card_columns = columns

    def _relayout_charts(self, columns: int) -> None:
        for index, card in enumerate(self.chart_cards.values()):
            self.charts_layout.removeWidget(card)
            self.charts_layout.addWidget(card, index // columns, index % columns)
        self._chart_columns = columns

    def closeEvent(self, event) -> None:
        if self._sync_worker is not None and self._sync_worker.isRunning():
            self.statusBar().showMessage("Дождитесь завершения обновления…")
            event.ignore()
            return
        if self.admin_window is not None and self.admin_window._busy:
            self.statusBar().showMessage(
                "Дождитесь завершения административной операции."
            )
            event.ignore()
            return
        if self.auth_service is not None:
            self.auth_service.logout()
        if self.admin_window is not None:
            self.admin_window.close()
        super().closeEvent(event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        QTimer.singleShot(0, self._update_responsive_layout)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._update_responsive_layout()

    def _update_responsive_layout(self) -> None:
        viewport_width = self.scroll.viewport().width()
        if viewport_width <= 0:
            return
        card_columns = 2 if viewport_width < 900 else 3
        chart_columns = 1 if viewport_width < 1040 else 2
        if card_columns != self._card_columns:
            self._relayout_cards(card_columns)
        if chart_columns != self._chart_columns:
            self._relayout_charts(chart_columns)

    @staticmethod
    def _to_qdate(value: date) -> QDate:
        return QDate(value.year, value.month, value.day)

    @staticmethod
    def _from_qdate(value: QDate) -> date:
        return date(value.year(), value.month(), value.day())


def configure_application(app: QApplication) -> None:
    app.setApplicationName("Молочное производство")
    app.setApplicationVersion("0.3.0")
    app.setStyle("Fusion")
    app.setFont(QFont("Segoe UI", 10))
