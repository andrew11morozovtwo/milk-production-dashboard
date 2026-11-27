from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import replace
from datetime import date

from .config import DIRECTION_FIELDS, DIRECTION_KEYS
from .models import (
    DailyRecord,
    DashboardSnapshot,
    Dataset,
    FilterAdjustment,
    FilterState,
    SeriesPoint,
    Summary,
)


def default_filter_state(
    dataset: Dataset,
    directions: Sequence[str] = DIRECTION_KEYS,
    *,
    today: date | None = None,
) -> FilterState:
    """Текущий месяц по сегодня, ограниченный периодом данных.

    Если текущий месяц не пересекается с периодом файла, используется весь
    доступный период, чтобы начальная выборка не была пустой.
    """

    current_date = today or date.today()
    month_start = current_date.replace(day=1)
    start_date = max(month_start, dataset.period_start)
    end_date = min(current_date, dataset.period_end)
    if start_date > end_date:
        start_date = dataset.period_start
        end_date = dataset.period_end

    return FilterState(
        farm=None,
        start_date=start_date,
        end_date=end_date,
        directions=tuple(directions),
    )


def adjust_filter_state(
    state: FilterState,
    dataset: Dataset,
    *,
    today: date | None = None,
) -> FilterAdjustment:
    """Сохранить допустимый выбор после смены набора данных."""

    notices: list[str] = []
    farm = state.farm
    if farm is not None and farm not in dataset.farms:
        notices.append("Выбранная ферма недоступна в новых данных. Показаны все фермы.")
        farm = None

    if farm is None:
        available_records = dataset.records
    else:
        available_records = tuple(
            record for record in dataset.records if record.farm == farm
        )

    if not available_records:
        fallback = default_filter_state(dataset, today=today)
        notices.append("Для выбранной фермы нет данных. Фильтры сброшены.")
        return FilterAdjustment(fallback, tuple(notices))

    minimum = min(record.date for record in available_records)
    maximum = max(record.date for record in available_records)
    start_date = max(state.start_date, minimum)
    end_date = min(state.end_date, maximum)
    if start_date != state.start_date or end_date != state.end_date:
        notices.append("Период скорректирован по доступным датам новых данных.")

    if start_date > end_date:
        fallback = default_filter_state(
            dataset,
            directions=state.directions,
            today=today,
        )
        if farm is not None:
            fallback = FilterState(
                farm=farm,
                start_date=max(fallback.start_date, minimum),
                end_date=min(fallback.end_date, maximum),
                directions=state.directions,
            )
            if fallback.start_date > fallback.end_date:
                fallback = FilterState(farm, minimum, maximum, state.directions)
        notices.append("Выбранный период более не доступен. Использован доступный период.")
        return FilterAdjustment(fallback, tuple(notices))

    return FilterAdjustment(
        FilterState(farm, start_date, end_date, state.directions),
        tuple(notices),
    )


def filter_records(
    records: Iterable[DailyRecord],
    state: FilterState,
) -> tuple[DailyRecord, ...]:
    """Фильтр фермы и периода. Направления здесь намеренно не участвуют."""

    state.validate()
    return tuple(
        record
        for record in records
        if (state.farm is None or record.farm == state.farm)
        and state.start_date <= record.date <= state.end_date
    )


def calculate_summary(
    records: Iterable[DailyRecord],
    *,
    include_breakdown: bool = True,
) -> Summary:
    items = tuple(records)
    if not items:
        return Summary.empty()

    totals = _calculate_totals(items)
    by_farm: dict[str, Summary] = {}
    if include_breakdown:
        farms = _ordered_unique(record.farm for record in items)
        for farm in farms:
            farm_records = tuple(record for record in items if record.farm == farm)
            by_farm[farm] = _calculate_totals(farm_records)

    return replace(totals, by_farm=by_farm)


def build_dashboard(
    records: Iterable[DailyRecord],
    state: FilterState,
) -> DashboardSnapshot:
    selected = filter_records(records, state)
    if not selected:
        return DashboardSnapshot(
            state=state,
            is_empty=True,
            record_count=0,
            summary=Summary.empty(),
            farms=(),
            dates=(),
            series={},
            distribution={},
        )

    farms = _ordered_unique(record.farm for record in selected)
    dates = tuple(sorted({record.date for record in selected}))
    series: dict[str, dict[str, tuple[SeriesPoint, ...]]] = {
        metric: {farm: () for farm in farms}
        for metric in (
            "gross_yield",
            "revenue",
            "price",
            "fat",
            "per_cow",
            "herd",
            "calves",
        )
    }

    for farm in farms:
        metric_points: dict[str, list[SeriesPoint]] = {
            metric: [] for metric in series
        }
        farm_records = sorted(
            (record for record in selected if record.farm == farm),
            key=lambda record: record.date,
        )
        for record in farm_records:
            values = {
                "gross_yield": record.gross_yield_l,
                "revenue": record.sold_l * record.price_rub_per_l,
                "price": (
                    record.price_rub_per_l if record.sold_l > 0 else None
                ),
                "fat": record.fat_pct if record.gross_yield_l > 0 else None,
                "per_cow": (
                    record.gross_yield_l / record.cows if record.cows > 0 else None
                ),
                "herd": float(record.cows),
                "calves": record.calves_l,
            }
            for metric, value in values.items():
                if value is not None and math.isfinite(value):
                    metric_points[metric].append(SeriesPoint(record.date, value))
        for metric, points in metric_points.items():
            series[metric][farm] = tuple(points)

    distribution: dict[str, dict[str, float]] = {}
    for farm in farms:
        farm_records = tuple(record for record in selected if record.farm == farm)
        distribution[farm] = {
            direction: math.fsum(
                float(getattr(record, DIRECTION_FIELDS[direction]))
                for record in farm_records
            )
            for direction in state.directions
        }

    return DashboardSnapshot(
        state=state,
        is_empty=False,
        record_count=len(selected),
        summary=calculate_summary(selected),
        farms=farms,
        dates=dates,
        series=series,
        distribution=distribution,
    )


def _calculate_totals(records: tuple[DailyRecord, ...]) -> Summary:
    gross_yield = math.fsum(record.gross_yield_l for record in records)
    sold = math.fsum(record.sold_l for record in records)
    revenue = math.fsum(
        record.sold_l * record.price_rub_per_l for record in records
    )
    fat_weighted = math.fsum(
        record.fat_pct * record.gross_yield_l for record in records
    )
    calves = math.fsum(record.calves_l for record in records)
    cow_days = math.fsum(float(record.cows) for record in records)

    cows_by_date: dict[object, float] = {}
    for record in records:
        cows_by_date[record.date] = cows_by_date.get(record.date, 0.0) + record.cows
    avg_daily_cows = (
        math.fsum(cows_by_date.values()) / len(cows_by_date)
        if cows_by_date
        else None
    )

    return Summary(
        is_empty=False,
        gross_yield_l=gross_yield,
        sold_l=sold,
        revenue_rub=revenue,
        avg_price_rub_per_l=_safe_div(revenue, sold),
        avg_fat_pct=_safe_div(fat_weighted, gross_yield),
        calves_l=calves,
        cow_days=cow_days,
        avg_daily_cows=avg_daily_cows,
        per_cow_l=_safe_div(gross_yield, cow_days),
        by_farm={},
    )


def _safe_div(numerator: float, denominator: float) -> float | None:
    return numerator / denominator if denominator > 0 else None


def _ordered_unique(values: Iterable[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(values))
