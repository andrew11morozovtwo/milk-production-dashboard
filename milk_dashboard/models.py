from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Mapping


@dataclass(frozen=True, slots=True)
class DailyRecord:
    """Одна исходная запись Excel: дата + ферма."""

    date: date
    farm: str
    gross_yield_l: float
    cows: int
    fat_pct: float
    calves_l: float
    canteen_l: float
    sold_l: float
    price_rub_per_l: float
    comment: str = ""


@dataclass(frozen=True, slots=True)
class Dataset:
    """Проверенный набор данных и метаданные источника."""

    records: tuple[DailyRecord, ...]
    farms: tuple[str, ...]
    period_start: date
    period_end: date
    last_dates: Mapping[str, date]
    source_label: str
    source_name: str
    source_path: str | None
    loaded_at: datetime
    is_test_data: bool
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class FilterState:
    farm: str | None
    start_date: date
    end_date: date
    directions: tuple[str, ...]

    def validate(self) -> None:
        if self.start_date > self.end_date:
            raise ValueError("Дата начала не может быть позже даты окончания")


@dataclass(frozen=True, slots=True)
class Summary:
    is_empty: bool
    gross_yield_l: float | None
    sold_l: float | None
    revenue_rub: float | None
    avg_price_rub_per_l: float | None
    avg_fat_pct: float | None
    calves_l: float | None
    cow_days: float | None
    avg_daily_cows: float | None
    per_cow_l: float | None
    by_farm: Mapping[str, "Summary"] = field(default_factory=dict)

    @classmethod
    def empty(cls) -> "Summary":
        return cls(
            is_empty=True,
            gross_yield_l=None,
            sold_l=None,
            revenue_rub=None,
            avg_price_rub_per_l=None,
            avg_fat_pct=None,
            calves_l=None,
            cow_days=None,
            avg_daily_cows=None,
            per_cow_l=None,
            by_farm={},
        )


@dataclass(frozen=True, slots=True)
class SeriesPoint:
    date: date
    value: float


@dataclass(frozen=True, slots=True)
class DashboardSnapshot:
    state: FilterState
    is_empty: bool
    record_count: int
    summary: Summary
    farms: tuple[str, ...]
    dates: tuple[date, ...]
    series: Mapping[str, Mapping[str, tuple[SeriesPoint, ...]]]
    distribution: Mapping[str, Mapping[str, float]]


@dataclass(frozen=True, slots=True)
class SyncMetadata:
    """Метаданные последней успешной синхронизации. Секретов не содержит."""

    disk_path: str
    remote_name: str
    remote_modified: datetime | None
    remote_size: int | None
    remote_md5: str | None
    remote_sha256: str | None
    remote_etag: str | None
    cache_sha256: str | None
    synced_at: datetime


@dataclass(frozen=True, slots=True)
class FilterAdjustment:
    state: FilterState
    notices: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class StartupResult:
    dataset: Dataset
    metadata: SyncMetadata | None
    notice: str | None


@dataclass(frozen=True, slots=True)
class SyncResult:
    dataset: Dataset
    snapshot: DashboardSnapshot
    metadata: SyncMetadata
    adjustment: FilterAdjustment
    changed: bool
