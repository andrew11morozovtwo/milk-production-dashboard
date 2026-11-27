from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest

from milk_dashboard.calculations import (
    build_dashboard,
    calculate_summary,
    default_filter_state,
    filter_records,
)
from milk_dashboard.config import DIRECTION_KEYS
from milk_dashboard.models import DailyRecord, FilterState


def test_summary_all_expected_values(sample_records):
    summary = calculate_summary(sample_records)

    assert summary.is_empty is False
    assert summary.gross_yield_l == pytest.approx(3900)
    assert summary.sold_l == pytest.approx(3435)
    assert summary.revenue_rub == pytest.approx(191365)
    assert summary.avg_price_rub_per_l == pytest.approx(191365 / 3435)
    assert summary.avg_fat_pct == pytest.approx(15040 / 3900)
    assert summary.calves_l == pytest.approx(390)
    assert summary.cow_days == pytest.approx(39)
    assert summary.avg_daily_cows == pytest.approx((18 + 12 + 9) / 3)
    assert summary.per_cow_l == pytest.approx(100)

    mryasovo = summary.by_farm["Мрясово"]
    abdulovo = summary.by_farm["Абдулово"]
    assert mryasovo.gross_yield_l == pytest.approx(2200)
    assert mryasovo.revenue_rub == pytest.approx(107000)
    assert mryasovo.avg_fat_pct == pytest.approx(8060 / 2200)
    assert abdulovo.gross_yield_l == pytest.approx(1700)
    assert abdulovo.revenue_rub == pytest.approx(84365)


def test_filter_is_inclusive_and_ignores_directions(sample_records):
    state = FilterState(
        farm="Мрясово",
        start_date=date(2026, 10, 1),
        end_date=date(2026, 10, 2),
        directions=("sale",),
    )
    selected = filter_records(sample_records, state)
    assert len(selected) == 2
    assert {record.date for record in selected} == {
        date(2026, 10, 1),
        date(2026, 10, 2),
    }
    assert all(record.farm == "Мрясово" for record in selected)


def test_directions_change_only_distribution(sample_records):
    state_all = FilterState(None, date(2026, 10, 1), date(2026, 10, 3), DIRECTION_KEYS)
    state_sale = FilterState(None, date(2026, 10, 1), date(2026, 10, 3), ("sale",))

    all_data = build_dashboard(sample_records, state_all)
    sale_data = build_dashboard(sample_records, state_sale)

    assert all_data.summary == sale_data.summary
    assert all_data.series == sale_data.series
    assert set(all_data.distribution["Мрясово"]) == set(DIRECTION_KEYS)
    assert sale_data.distribution["Мрясово"] == {"sale": pytest.approx(1930)}
    assert sale_data.distribution["Абдулово"] == {"sale": pytest.approx(1505)}


def test_daily_series_are_per_farm_and_missing_day_is_not_zero(sample_records):
    state = FilterState(None, date(2026, 10, 1), date(2026, 10, 3), DIRECTION_KEYS)
    snapshot = build_dashboard(sample_records, state)

    assert snapshot.dates == (
        date(2026, 10, 1),
        date(2026, 10, 2),
        date(2026, 10, 3),
    )
    abdulovo_gross = snapshot.series["gross_yield"]["Абдулово"]
    assert [point.date for point in abdulovo_gross] == [
        date(2026, 10, 1),
        date(2026, 10, 3),
    ]
    assert all(point.value > 0 for point in abdulovo_gross)

    assert snapshot.series["price"]["Мрясово"][1].value == pytest.approx(60)
    assert snapshot.series["fat"]["Абдулово"][1].value == pytest.approx(4.2)
    assert snapshot.series["per_cow"]["Мрясово"][0].value == pytest.approx(100)
    assert snapshot.series["per_cow"]["Абдулово"][0].value == pytest.approx(100)


def test_empty_selection_has_no_fake_zeroes(sample_records):
    state = FilterState(
        "Абдулово",
        date(2026, 10, 2),
        date(2026, 10, 2),
        DIRECTION_KEYS,
    )
    snapshot = build_dashboard(sample_records, state)

    assert snapshot.is_empty is True
    assert snapshot.record_count == 0
    assert snapshot.dates == ()
    assert snapshot.series == {}
    assert snapshot.distribution == {}
    assert snapshot.summary.is_empty is True
    assert snapshot.summary.gross_yield_l is None
    assert snapshot.summary.revenue_rub is None


def test_default_state_uses_current_month_to_today(sample_dataset):
    state = default_filter_state(sample_dataset, today=date(2026, 10, 2))
    assert state.farm is None
    assert state.start_date == date(2026, 10, 1)
    assert state.end_date == date(2026, 10, 2)
    assert state.directions == DIRECTION_KEYS


def test_default_state_is_clamped_to_dataset_period(sample_dataset):
    dataset = replace(
        sample_dataset,
        period_start=date(2026, 10, 10),
        period_end=date(2026, 10, 20),
    )
    state = default_filter_state(dataset, today=date(2026, 10, 15))
    assert state.start_date == date(2026, 10, 10)
    assert state.end_date == date(2026, 10, 15)


def test_default_state_falls_back_to_full_period_outside_current_month(sample_dataset):
    state = default_filter_state(sample_dataset, today=date(2026, 11, 25))
    assert state.start_date == sample_dataset.period_start
    assert state.end_date == sample_dataset.period_end
    assert state.directions == DIRECTION_KEYS


def test_zero_denominators_return_none():
    records = (
        DailyRecord(
            date=date(2026, 10, 1),
            farm="Мрясово",
            gross_yield_l=0,
            cows=0,
            fat_pct=0,
            calves_l=0,
            canteen_l=0,
            sold_l=0,
            price_rub_per_l=0,
        ),
    )
    summary = calculate_summary(records)
    assert summary.avg_price_rub_per_l is None
    assert summary.avg_fat_pct is None
    assert summary.per_cow_l is None
    assert summary.gross_yield_l == 0
    assert summary.revenue_rub == 0


def test_invalid_period_is_rejected():
    with pytest.raises(ValueError, match="Дата начала"):
        FilterState(
            None,
            date(2026, 10, 3),
            date(2026, 10, 1),
            DIRECTION_KEYS,
        ).validate()
