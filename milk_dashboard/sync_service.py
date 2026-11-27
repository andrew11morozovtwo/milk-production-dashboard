from __future__ import annotations

import os
import tempfile
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path
from typing import Callable

from .cache import CacheStore, sha256_file
from .calculations import adjust_filter_state, build_dashboard
from .config import SOURCE_CACHE_LABEL, SOURCE_YANDEX_LABEL
from .data_source import DataSource
from .excel_reader import DataSourceError, read_excel_dataset
from .operations import OperationLock
from .models import (
    Dataset,
    FilterState,
    StartupResult,
    SyncMetadata,
    SyncResult,
)
from .yandex_disk import DiskResource, YandexDiskClient


class SyncNotConfiguredError(Exception):
    pass


class SyncStorageError(Exception):
    pass


class DashboardRepository:
    """Загрузка при старте и безопасная синхронизация с Яндекс Диском."""

    def __init__(
        self,
        fallback_source: DataSource,
        *,
        disk_client: YandexDiskClient | None,
        cache_store: CacheStore,
        disk_path: str,
        token_configured: bool,
        clock: Callable[[], datetime] | None = None,
        operation_lock: OperationLock | None = None,
    ) -> None:
        self.fallback_source = fallback_source
        self.disk_client = disk_client
        self.cache_store = cache_store
        self.disk_path = disk_path
        self.token_configured = token_configured
        self.operation_lock = operation_lock or OperationLock()
        self._clock = clock or (lambda: datetime.now().astimezone())
        self.current_dataset: Dataset | None = None
        self.metadata: SyncMetadata | None = None
        self.startup_notice: str | None = None

    @property
    def label(self) -> str:
        if self.current_dataset is not None:
            return self.current_dataset.source_label
        return self.fallback_source.label

    def load_startup(self) -> StartupResult:
        self.cache_store.ensure_directory()
        metadata = self.cache_store.load_metadata()
        dataset: Dataset | None = None
        notice: str | None = None

        if self.cache_store.has_cache():
            try:
                dataset = read_excel_dataset(self.cache_store.cache_path)
                dataset = replace(
                    dataset,
                    source_label=SOURCE_CACHE_LABEL,
                    source_name=(
                        metadata.remote_name
                        if metadata is not None
                        else self.cache_store.cache_path.name
                    ),
                    source_path=str(self.cache_store.cache_path),
                )
            except DataSourceError:
                notice = (
                    "Локальный кеш Яндекс Диска повреждён. "
                    "Использован исходный Excel из проекта."
                )
                dataset = None
                metadata = None

        if dataset is None:
            dataset = self.fallback_source.load()

        self.current_dataset = dataset
        self.metadata = metadata
        self.startup_notice = notice
        return StartupResult(dataset, metadata, notice)

    def load(self) -> Dataset:
        return self.load_startup().dataset

    def sync(
        self,
        state: FilterState,
        *,
        today: date | None = None,
    ) -> SyncResult:
        with self.operation_lock.exclusive():
            return self._sync_locked(state, today=today)

    def _sync_locked(
        self,
        state: FilterState,
        *,
        today: date | None = None,
    ) -> SyncResult:
        if self.disk_client is None or not self.token_configured:
            raise SyncNotConfiguredError(
                "Подключение к Яндекс Диску не настроено."
            )
        if self.current_dataset is None:
            self.load_startup()

        current_dataset = self.current_dataset
        if current_dataset is None:
            raise SyncStorageError("Текущие данные не загружены.")

        resource = self.disk_client.get_resource(self.disk_path)
        current_date = today or self._clock().date()

        if self._resource_is_unchanged(resource):
            new_metadata = replace(
                self.metadata,
                disk_path=self.disk_path,
                remote_name=resource.name,
                remote_modified=resource.modified,
                remote_size=resource.size,
                remote_md5=resource.md5,
                remote_sha256=resource.sha256,
                remote_etag=resource.etag,
                synced_at=self._clock(),
            )
            self._save_metadata(new_metadata)
            self.metadata = new_metadata
            adjustment = adjust_filter_state(state, current_dataset, today=current_date)
            snapshot = build_dashboard(current_dataset.records, adjustment.state)
            return SyncResult(
                dataset=current_dataset,
                snapshot=snapshot,
                metadata=new_metadata,
                adjustment=adjustment,
                changed=False,
            )

        self.cache_store.ensure_directory()
        descriptor, temp_name = tempfile.mkstemp(
            prefix=".download-", suffix=".xlsx", dir=self.cache_store.directory
        )
        os.close(descriptor)
        temp_path = Path(temp_name)
        try:
            self.disk_client.download(resource, temp_path)
            dataset = read_excel_dataset(temp_path, source_name=resource.name)
            dataset = replace(
                dataset,
                source_label=SOURCE_YANDEX_LABEL,
                source_path=self.disk_path,
            )
            adjustment = adjust_filter_state(state, dataset, today=current_date)
            snapshot = build_dashboard(dataset.records, adjustment.state)
            new_metadata = SyncMetadata(
                disk_path=self.disk_path,
                remote_name=resource.name,
                remote_modified=resource.modified,
                remote_size=resource.size,
                remote_md5=resource.md5,
                remote_sha256=resource.sha256,
                remote_etag=resource.etag,
                cache_sha256=sha256_file(temp_path),
                synced_at=self._clock(),
            )
            self._commit_download(temp_path, new_metadata)
            self.metadata = new_metadata
            self.current_dataset = dataset
            return SyncResult(
                dataset=dataset,
                snapshot=snapshot,
                metadata=new_metadata,
                adjustment=adjustment,
                changed=True,
            )
        finally:
            temp_path.unlink(missing_ok=True)

    def _resource_is_unchanged(self, resource: DiskResource) -> bool:
        metadata = self.metadata
        if metadata is None or not self.cache_store.has_cache():
            return False
        if metadata.disk_path != self.disk_path:
            return False
        if metadata.cache_sha256:
            try:
                if sha256_file(self.cache_store.cache_path) != metadata.cache_sha256:
                    return False
            except OSError:
                return False
        return _metadata_fingerprint(metadata) == resource.fingerprint()

    def _save_metadata(self, metadata: SyncMetadata) -> None:
        try:
            self.cache_store.save_metadata(metadata)
        except OSError as exc:
            raise SyncStorageError(
                "Не удалось сохранить метаданные синхронизации в пользовательской папке."
            ) from exc

    def _commit_download(self, temp_path: Path, metadata: SyncMetadata) -> None:
        try:
            self.cache_store.commit_download(temp_path, metadata)
        except OSError as exc:
            raise SyncStorageError(
                "Не удалось сохранить локальную рабочую копию. Предыдущие данные сохранены."
            ) from exc


def _metadata_fingerprint(metadata: SyncMetadata) -> tuple[object, ...]:
    if metadata.remote_sha256:
        return ("sha256", metadata.remote_sha256)
    if metadata.remote_md5:
        return ("md5", metadata.remote_md5)
    if metadata.remote_etag:
        return ("etag", metadata.remote_etag)
    return (
        "modified+size",
        metadata.remote_modified,
        metadata.remote_size,
        metadata.remote_name,
    )
