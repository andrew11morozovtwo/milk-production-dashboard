from __future__ import annotations

from datetime import date

from .config import NO_SYNC_WARNING_MESSAGE, STALE_WARNING_MESSAGE
from .models import SyncMetadata


def freshness_message(
    metadata: SyncMetadata | None,
    today: date,
) -> str | None:
    """Предупреждение основано на локальной дате синхронизации, не на данных Excel."""

    if metadata is None:
        return NO_SYNC_WARNING_MESSAGE
    synced_date = metadata.synced_at
    if synced_date.tzinfo is not None:
        synced_date = synced_date.astimezone()
    if synced_date.date() < today:
        return STALE_WARNING_MESSAGE
    return None
