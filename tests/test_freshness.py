from __future__ import annotations

from datetime import date, datetime, timedelta

from milk_dashboard.config import NO_SYNC_WARNING_MESSAGE, STALE_WARNING_MESSAGE
from milk_dashboard.freshness import freshness_message
from milk_dashboard.models import SyncMetadata


def _metadata(synced_at: datetime) -> SyncMetadata:
    return SyncMetadata(
        disk_path="disk:/file.xlsx",
        remote_name="file.xlsx",
        remote_modified=None,
        remote_size=None,
        remote_md5=None,
        remote_sha256=None,
        remote_etag=None,
        cache_sha256=None,
        synced_at=synced_at,
    )


def test_no_sync_shows_local_warning():
    assert freshness_message(None, date(2026, 11, 25)) == NO_SYNC_WARNING_MESSAGE


def test_sync_today_has_no_warning():
    metadata = _metadata(datetime(2026, 11, 25, 0, 1))
    assert freshness_message(metadata, date(2026, 11, 25)) is None


def test_sync_yesterday_shows_warning_even_if_less_than_24_hours():
    metadata = _metadata(datetime(2026, 11, 24, 23, 59))
    assert freshness_message(metadata, date(2026, 11, 25)) == STALE_WARNING_MESSAGE


def test_midnight_changes_freshness_by_calendar_date():
    synced_at = datetime(2026, 11, 24, 23, 59)
    metadata = _metadata(synced_at)
    assert freshness_message(metadata, date(2026, 11, 24)) is None
    assert freshness_message(metadata, date(2026, 11, 25)) == STALE_WARNING_MESSAGE
    next_sync = _metadata(synced_at + timedelta(minutes=2))
    assert freshness_message(next_sync, date(2026, 11, 25)) is None
