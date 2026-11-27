from __future__ import annotations

import math

from PySide6.QtCharts import (
    QBarCategoryAxis,
    QBarSeries,
    QBarSet,
    QCategoryAxis,
    QChart,
    QHorizontalBarSeries,
    QLineSeries,
    QValueAxis,
)
from PySide6.QtCore import QMargins, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QPen

from .. import config
from ..models import DashboardSnapshot

_VOLUME_METRICS = {"gross_yield", "revenue", "herd", "calves"}


def farm_color(farm: str, index: int) -> str:
    return config.FARM_COLORS.get(
        farm, config.FALLBACK_FARM_COLORS[index % len(config.FALLBACK_FARM_COLORS)]
    )


def create_daily_chart(
    metric: str,
    snapshot: DashboardSnapshot,
    *,
    chart_type: str = "line",
) -> QChart | None:
    if snapshot.is_empty:
        return None

    all_points = [
        point
        for farm in snapshot.farms
        for point in snapshot.series.get(metric, {}).get(farm, ())
    ]
    if not all_points:
        return None

    chart = _new_chart()
    axis_x = QCategoryAxis(chart)
    _configure_category_axis(axis_x, snapshot.dates)
    axis_y = QValueAxis(chart)
    _configure_value_axis(
        axis_y,
        [point.value for point in all_points],
        include_zero=metric in _VOLUME_METRICS,
        metric=metric,
    )

    chart.addAxis(axis_x, Qt.AlignBottom)
    chart.addAxis(axis_y, Qt.AlignLeft)

    for index, farm in enumerate(snapshot.farms):
        points = snapshot.series.get(metric, {}).get(farm, ())
        if not points:
            continue
        color = QColor(farm_color(farm, index))
        date_indexes = {date: i for i, date in enumerate(snapshot.dates)}

        if chart_type == "bar":
            bar_series = QBarSeries(chart)
            bar_series.setBarWidth(0.72)
            bar_set = QBarSet(farm, bar_series)
            bar_set.setColor(color)
            bar_set.setBorderColor(color)
            point_values = {point.date: point.value for point in points}
            for date in snapshot.dates:
                bar_set.append(point_values.get(date, math.nan))
            bar_series.append(bar_set)
            chart.addSeries(bar_series)
            bar_series.attachAxis(axis_x)
            bar_series.attachAxis(axis_y)
        else:
            line_series = QLineSeries(chart)
            line_series.setName(farm)
            line_series.setColor(color)
            line_series.setPen(QPen(color, 2.4))
            line_series.setPointsVisible(True)
            line_series.setPointLabelsVisible(False)
            for point in points:
                line_series.append(date_indexes[point.date], point.value)
            chart.addSeries(line_series)
            line_series.attachAxis(axis_x)
            line_series.attachAxis(axis_y)

    if chart_type == "bar" and len(snapshot.farms) == 1:
        # QBarSet не имеет собственного имени в легенде: используем серию.
        chart.legend().setVisible(False)
    else:
        chart.legend().setVisible(True)

    return chart


def create_distribution_chart(snapshot: DashboardSnapshot) -> QChart | None:
    if snapshot.is_empty or not snapshot.state.directions or not snapshot.farms:
        return None

    chart = _new_chart()
    series = QHorizontalBarSeries(chart)
    series.setBarWidth(0.58)

    for direction in snapshot.state.directions:
        label = config.DIRECTION_LABELS[direction]
        color = QColor(config.DIRECTION_COLORS[direction])
        bar_set = QBarSet(label, series)
        bar_set.setColor(color)
        bar_set.setBorderColor(color)
        for farm in snapshot.farms:
            bar_set.append(snapshot.distribution.get(farm, {}).get(direction, 0.0))
        series.append(bar_set)

    category_axis = QBarCategoryAxis(chart)
    category_axis.append(snapshot.farms)
    category_axis.setLabelsFont(QFont("Segoe UI", 9))
    category_axis.setLabelsColor(QColor(config.COLORS["muted"]))
    category_axis.setGridLineVisible(False)

    values = [
        value
        for farm in snapshot.farms
        for value in snapshot.distribution.get(farm, {}).values()
    ]
    value_axis = QValueAxis(chart)
    _configure_value_axis(
        value_axis,
        values,
        include_zero=True,
        metric="volume",
    )
    value_axis.setTitleText("")

    chart.addAxis(value_axis, Qt.AlignBottom)
    chart.addAxis(category_axis, Qt.AlignLeft)
    chart.addSeries(series)
    series.attachAxis(value_axis)
    series.attachAxis(category_axis)
    chart.legend().setVisible(True)
    return chart


def _new_chart() -> QChart:
    chart = QChart()
    chart.setBackgroundBrush(QBrush(QColor(255, 255, 255, 0)))
    chart.setPlotAreaBackgroundBrush(QBrush(QColor("#FFFFFF")))
    chart.setBackgroundRoundness(0)
    chart.setMargins(QMargins(10, 8, 12, 8))
    chart.setAnimationOptions(QChart.NoAnimation)
    chart.legend().setAlignment(Qt.AlignBottom)
    chart.legend().setFont(QFont("Segoe UI", 9))
    chart.legend().setLabelColor(QColor(config.COLORS["muted"]))
    return chart


def _configure_category_axis(axis: QCategoryAxis, dates) -> None:
    if not dates:
        return
    count = len(dates)
    step = max(1, math.ceil(count / 9))
    for index, date in enumerate(dates):
        label = date.strftime("%d.%m") if index % step == 0 or index == count - 1 else ""
        axis.append(label, index)
    axis.setLabelsPosition(QCategoryAxis.AxisLabelsPositionOnValue)
    axis.setLabelsFont(QFont("Segoe UI", 8))
    axis.setLabelsColor(QColor(config.COLORS["muted"]))
    axis.setGridLineVisible(False)
    axis.setLineVisible(True)
    axis.setLinePen(QPen(QColor(config.COLORS["border"]), 1))
    if count == 1:
        axis.setRange(-0.5, 0.5)


def _configure_value_axis(
    axis: QValueAxis,
    values: list[float],
    *,
    include_zero: bool,
    metric: str,
) -> None:
    finite_values = [value for value in values if math.isfinite(value)]
    if not finite_values:
        finite_values = [0.0]
    minimum = min(finite_values)
    maximum = max(finite_values)
    if include_zero:
        minimum = min(minimum, 0.0)
    span = maximum - minimum
    if span <= 1e-9:
        if metric == "fat":
            padding = 0.1
        elif metric in ("price", "per_cow"):
            padding = 0.5
        else:
            padding = max(abs(maximum) * 0.1, 1.0)
    else:
        padding = span * 0.12
    lower = max(0.0, minimum - padding) if include_zero else minimum - padding
    upper = maximum + padding
    if upper <= lower:
        upper = lower + 1.0

    axis.setRange(lower, upper)
    axis.setTickCount(5)
    axis.setMinorTickCount(2)
    axis.setLabelsFont(QFont("Segoe UI", 8))
    axis.setLabelsColor(QColor(config.COLORS["muted"]))
    if metric in ("price", "per_cow"):
        axis.setLabelFormat("%.2f")
    elif metric == "fat":
        axis.setLabelFormat("%.1f")
    else:
        axis.setLabelFormat("%.0f")
    axis.setGridLineVisible(True)
    axis.setGridLinePen(QPen(QColor("#EEF2F6"), 1))
    axis.setMinorGridLineVisible(False)
    axis.setLinePen(QPen(QColor(config.COLORS["border"]), 1))
