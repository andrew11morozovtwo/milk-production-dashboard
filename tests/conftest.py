from __future__ import annotations

import os
from datetime import date, datetime
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from milk_dashboard.models import DailyRecord, Dataset


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def sample_records() -> tuple[DailyRecord, ...]:
    return (
        DailyRecord(
            date=date(2026, 10, 1),
            farm="Мрясово",
            gross_yield_l=1000,
            cows=10,
            fat_pct=3.5,
            calves_l=100,
            canteen_l=20,
            sold_l=880,
            price_rub_per_l=50,
        ),
        DailyRecord(
            date=date(2026, 10, 1),
            farm="Абдулово",
            gross_yield_l=800,
            cows=8,
            fat_pct=4.0,
            calves_l=80,
            canteen_l=10,
            sold_l=710,
            price_rub_per_l=55,
        ),
        DailyRecord(
            date=date(2026, 10, 2),
            farm="Мрясово",
            gross_yield_l=1200,
            cows=12,
            fat_pct=3.8,
            calves_l=120,
            canteen_l=30,
            sold_l=1050,
            price_rub_per_l=60,
        ),
        DailyRecord(
            date=date(2026, 10, 3),
            farm="Абдулово",
            gross_yield_l=900,
            cows=9,
            fat_pct=4.2,
            calves_l=90,
            canteen_l=15,
            sold_l=795,
            price_rub_per_l=57,
        ),
    )


@pytest.fixture
def sample_dataset(sample_records) -> Dataset:
    return Dataset(
        records=sample_records,
        farms=("Мрясово", "Абдулово"),
        period_start=date(2026, 10, 1),
        period_end=date(2026, 10, 3),
        last_dates={
            "Мрясово": date(2026, 10, 2),
            "Абдулово": date(2026, 10, 3),
        },
        source_label="Локальный Excel",
        source_name="test.xlsx",
        source_path=None,
        loaded_at=datetime(2026, 10, 4, 12, 0),
        is_test_data=True,
    )


@pytest.fixture
def project_root() -> Path:
    return Path(__file__).resolve().parent.parent
