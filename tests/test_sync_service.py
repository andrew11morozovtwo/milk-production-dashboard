from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from openpyxl import Workbook

from milk_dashboard.cache import CacheStore
from milk_dashboard.config import (
    DIRECTION_KEYS,
    REQUIRED_COLUMNS,
    SOURCE_CACHE_LABEL,
    SOURCE_YANDEX_LABEL,
)
from milk_dashboard.data_source import LocalExcelDataSource
from milk_dashboard.excel_reader import DataSourceError
from milk_dashboard.models import FilterState
from milk_dashboard.sync_service import (
    DashboardRepository,
    SyncNotConfiguredError,
    SyncStorageError,
)
from milk_dashboard.yandex_disk import (
    AuthenticationError,
    RequestTimeoutError,
    ResourceNotFoundError,
    YandexDiskClient,
)
from tests.mocks import FakeTransport, resource_payload
from milk_dashboard.yandex_disk import HttpError, TransportTimeout

DISK_PATH = "disk:/Молочное производство/Текущие/Молочное_производство.xlsx"


def _make_workbook(
    path: Path,
    *,
    farm: str = "Мрясово",
    day: date = date(2026, 10, 1),
    gross: int = 1000,
) -> bytes:
    workbook = Workbook()
    data = workbook.active
    data.title = "Данные"
    data.append(list(REQUIRED_COLUMNS.values()) + ["Комментарий"])
    data.append(
        [
            datetime.combine(day, datetime.min.time()),
            farm,
            gross,
            10,
            3.5,
            100,
            20,
            gross - 120,
            50,
            "Тестовые данные",
        ]
    )
    instruction = workbook.create_sheet("Инструкция")
    instruction.append(["ШАБЛОН", "ТЕСТОВЫЕ ДАННЫЕ"])
    reference = workbook.create_sheet("Справочник")
    reference.append(["Фермы"])
    reference.append(["Мрясово"])
    reference.append(["Абдулово"])
    workbook.save(path)
    workbook.close()
    return path.read_bytes()


def _repository(
    tmp_path: Path,
    *,
    remote_bytes: bytes,
    payload: dict,
    now: datetime,
    token_configured: bool = True,
):
    fallback_path = tmp_path / "fallback.xlsx"
    _make_workbook(fallback_path)
    cache_store = CacheStore(tmp_path / "appdata")
    transport = FakeTransport(json_payload=payload, download_bytes=remote_bytes)
    client = (
        YandexDiskClient("test-secret", transport=transport, timeout=1)
        if token_configured
        else None
    )
    repository = DashboardRepository(
        LocalExcelDataSource(fallback_path),
        disk_client=client,
        cache_store=cache_store,
        disk_path=DISK_PATH,
        token_configured=token_configured,
        clock=lambda: now,
    )
    repository.load()
    return repository, transport


def _state() -> FilterState:
    return FilterState(None, date(2026, 10, 1), date(2026, 10, 1), DIRECTION_KEYS)


def test_successful_download_validates_and_replaces_cache(tmp_path):
    remote_path = tmp_path / "remote.xlsx"
    remote_bytes = _make_workbook(remote_path, day=date(2026, 10, 2), gross=2000)
    now = datetime(2026, 11, 25, 12, 30, tzinfo=timezone.utc)
    repository, transport = _repository(
        tmp_path,
        remote_bytes=remote_bytes,
        payload=resource_payload(),
        now=now,
    )

    result = repository.sync(_state(), today=date(2026, 11, 25))

    assert result.changed is True
    assert result.dataset.source_label == SOURCE_YANDEX_LABEL
    assert result.snapshot.summary.gross_yield_l == pytest.approx(2000)
    assert result.adjustment.state.start_date == date(2026, 10, 2)
    assert repository.cache_store.cache_path.read_bytes() == remote_bytes
    assert repository.metadata.synced_at == now
    assert len(transport.download_calls) == 1
    assert not list(repository.cache_store.directory.glob(".download-*"))


def test_unchanged_file_counts_as_success_without_download(tmp_path):
    remote_path = tmp_path / "remote.xlsx"
    remote_bytes = _make_workbook(remote_path, day=date(2026, 10, 2), gross=2000)
    first_now = datetime(2026, 11, 25, 12, 30, tzinfo=timezone.utc)
    repository, _ = _repository(
        tmp_path,
        remote_bytes=remote_bytes,
        payload=resource_payload(),
        now=first_now,
    )
    repository.sync(_state(), today=date(2026, 11, 25))

    second_now = first_now + timedelta(days=1)
    transport = FakeTransport(
        json_payload=resource_payload(),
        download_bytes=b"must-not-be-used",
    )
    repository.disk_client = YandexDiskClient("test-secret", transport=transport)
    repository._clock = lambda: second_now

    result = repository.sync(_state(), today=date(2026, 11, 26))

    assert result.changed is False
    assert result.metadata.synced_at == second_now
    assert transport.download_calls == []
    assert repository.cache_store.cache_path.read_bytes() == remote_bytes


@pytest.fixture
def seeded_repository(tmp_path):
    remote_path = tmp_path / "remote.xlsx"
    remote_bytes = _make_workbook(remote_path, day=date(2026, 10, 2), gross=2000)
    now = datetime(2026, 11, 25, 12, 30, tzinfo=timezone.utc)
    repository, _ = _repository(
        tmp_path,
        remote_bytes=remote_bytes,
        payload=resource_payload(),
        now=now,
    )
    repository.sync(_state(), today=date(2026, 11, 25))
    return (
        repository,
        repository.cache_store.cache_path.read_bytes(),
        repository.cache_store.metadata_path.read_bytes(),
    )


def test_invalid_token_preserves_old_cache(seeded_repository):
    repository, old_cache, old_metadata = seeded_repository
    transport = FakeTransport(json_error=HttpError(401))
    repository.disk_client = YandexDiskClient("test-secret", transport=transport)

    with pytest.raises(AuthenticationError):
        repository.sync(_state(), today=date(2026, 11, 25))

    assert repository.cache_store.cache_path.read_bytes() == old_cache
    assert repository.cache_store.metadata_path.read_bytes() == old_metadata
    assert repository.current_dataset.records[0].gross_yield_l == 2000


@pytest.mark.parametrize(
    ("transport_error", "expected_error"),
    [
        (HttpError(404), ResourceNotFoundError),
        (TransportTimeout(), RequestTimeoutError),
    ],
)
def test_missing_file_and_timeout_preserve_old_cache(
    seeded_repository, transport_error, expected_error
):
    repository, old_cache, old_metadata = seeded_repository
    transport = FakeTransport(json_error=transport_error)
    repository.disk_client = YandexDiskClient("test-secret", transport=transport)

    with pytest.raises(expected_error):
        repository.sync(_state(), today=date(2026, 11, 25))

    assert repository.cache_store.cache_path.read_bytes() == old_cache
    assert repository.cache_store.metadata_path.read_bytes() == old_metadata


def test_corrupted_excel_preserves_old_cache(seeded_repository):
    repository, old_cache, old_metadata = seeded_repository
    transport = FakeTransport(
        json_payload=resource_payload(sha256="changed-hash"),
        download_bytes=b"not-an-excel",
    )
    repository.disk_client = YandexDiskClient("test-secret", transport=transport)

    with pytest.raises(DataSourceError):
        repository.sync(_state(), today=date(2026, 11, 25))

    assert repository.cache_store.cache_path.read_bytes() == old_cache
    assert repository.cache_store.metadata_path.read_bytes() == old_metadata
    assert not list(repository.cache_store.directory.glob(".download-*"))


def test_storage_failure_rolls_back_cache(seeded_repository, monkeypatch):
    repository, old_cache, old_metadata = seeded_repository
    remote_path = repository.cache_store.directory.parent / "new-remote.xlsx"
    remote_bytes = _make_workbook(remote_path, day=date(2026, 10, 3), gross=3000)
    transport = FakeTransport(
        json_payload=resource_payload(sha256="another-hash"),
        download_bytes=remote_bytes,
    )
    repository.disk_client = YandexDiskClient("test-secret", transport=transport)

    def fail_save(_metadata):
        raise OSError("disk full")

    monkeypatch.setattr(repository.cache_store, "save_metadata", fail_save)
    with pytest.raises(SyncStorageError):
        repository.sync(_state(), today=date(2026, 11, 25))

    assert repository.cache_store.cache_path.read_bytes() == old_cache
    assert repository.cache_store.metadata_path.read_bytes() == old_metadata


def test_startup_prefers_latest_valid_cache(seeded_repository, tmp_path):
    repository, _, _ = seeded_repository
    fallback_path = tmp_path / "fallback.xlsx"
    _make_workbook(fallback_path)
    restarted = DashboardRepository(
        LocalExcelDataSource(fallback_path),
        disk_client=None,
        cache_store=repository.cache_store,
        disk_path=DISK_PATH,
        token_configured=False,
    )

    result = restarted.load_startup()

    assert result.dataset.source_label == SOURCE_CACHE_LABEL
    assert result.dataset.records[0].gross_yield_l == 2000
    assert result.metadata is not None


def test_startup_falls_back_when_cache_is_corrupted(tmp_path):
    fallback_path = tmp_path / "fallback.xlsx"
    _make_workbook(fallback_path)
    cache_store = CacheStore(tmp_path / "appdata")
    cache_store.ensure_directory()
    cache_store.cache_path.write_bytes(b"broken")
    repository = DashboardRepository(
        LocalExcelDataSource(fallback_path),
        disk_client=None,
        cache_store=cache_store,
        disk_path=DISK_PATH,
        token_configured=False,
    )

    result = repository.load_startup()

    assert result.dataset.source_label == "Локальный Excel"
    assert result.metadata is None
    assert result.notice and "повреждён" in result.notice


def test_missing_token_allows_local_work_but_not_sync(tmp_path):
    fallback_path = tmp_path / "fallback.xlsx"
    _make_workbook(fallback_path)
    repository = DashboardRepository(
        LocalExcelDataSource(fallback_path),
        disk_client=None,
        cache_store=CacheStore(tmp_path / "appdata"),
        disk_path=DISK_PATH,
        token_configured=False,
    )
    repository.load()

    assert repository.current_dataset is not None
    with pytest.raises(SyncNotConfiguredError):
        repository.sync(_state(), today=date(2026, 11, 25))


def test_filter_is_adjusted_when_farm_and_dates_disappear(tmp_path):
    remote_path = tmp_path / "remote.xlsx"
    remote_bytes = _make_workbook(
        remote_path,
        farm="Абдулово",
        day=date(2026, 10, 5),
        gross=1500,
    )
    repository, _ = _repository(
        tmp_path,
        remote_bytes=remote_bytes,
        payload=resource_payload(),
        now=datetime(2026, 11, 25, 12, 0, tzinfo=timezone.utc),
    )
    state = FilterState("Мрясово", date(2026, 10, 1), date(2026, 10, 2), DIRECTION_KEYS)

    result = repository.sync(state, today=date(2026, 11, 25))

    assert result.adjustment.state.farm is None
    assert result.adjustment.state.start_date == date(2026, 10, 5)
    assert result.adjustment.state.end_date == date(2026, 10, 5)
    assert result.adjustment.notices
