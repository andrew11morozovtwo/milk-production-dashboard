from __future__ import annotations

import os
import tempfile
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from .audit import AuditLogger
from .auth import AuthService
from .cache import sha256_file
from .excel_reader import DataSourceError, read_excel_dataset
from .models import Dataset
from .operations import OperationBusyError, OperationLock
from .yandex_disk import (
    DiskResource,
    ResourceNotFoundError,
    YandexDiskClient,
    YandexDiskError,
)


class WarningConfirmationRequired(Exception):
    pass


class PublicationConflictError(Exception):
    pass


class PublicationError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class AdminInspection:
    local_path: Path
    source_name: str
    dataset: Dataset
    file_sha256: str
    file_size: int
    warnings: tuple[str, ...]
    current_resource: DiskResource | None
    inspected_at: datetime

    @property
    def first_publication(self) -> bool:
        return self.current_resource is None


@dataclass(frozen=True, slots=True)
class PublishResult:
    working_path: str
    archive_path: str | None
    temp_path: str
    row_count: int
    recovered: bool = False


class AdminService:
    """Проверка, скачивание и безопасная публикация Excel из админки."""

    def __init__(
        self,
        *,
        disk_client: YandexDiskClient,
        auth_service: AuthService,
        working_path: str,
        archive_dir: str,
        temp_dir: str,
        current_dataset_provider: Callable[[], Dataset | None],
        operation_lock: OperationLock,
        audit_logger: AuditLogger,
        local_temp_dir: Path,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.disk_client = disk_client
        self.auth_service = auth_service
        self.working_path = working_path
        self.archive_dir = archive_dir.rstrip("/")
        self.temp_dir = temp_dir.rstrip("/")
        self.current_dataset_provider = current_dataset_provider
        self.operation_lock = operation_lock
        self.audit = audit_logger
        self.local_temp_dir = Path(local_temp_dir).expanduser().resolve()
        self._clock = clock or (lambda: datetime.now().astimezone())

    def inspect(self, local_path: Path | str, session_token: str) -> AdminInspection:
        self.auth_service.require_session(session_token)
        path = Path(local_path).expanduser().resolve()
        if path.suffix.lower() != ".xlsx":
            raise DataSourceError("Выберите файл с расширением .xlsx.")
        if not path.is_file():
            raise DataSourceError(f"Файл «{path.name}» не найден.")
        self.audit.event("inspect_start", source_name=path.name)
        try:
            dataset = read_excel_dataset(path, source_name=path.name)
            warnings = list(dataset.warnings)
            current = self.current_dataset_provider()
            if current is not None:
                current_dates = {record.date for record in current.records}
                new_dates = {record.date for record in dataset.records}
                if len(new_dates) < len(current_dates):
                    warnings.append(
                        f"Новый файл содержит меньше дат: {len(new_dates)} "
                        f"против {len(current_dates)} в текущем наборе."
                    )
                if len(dataset.farms) < len(current.farms):
                    warnings.append(
                        f"Новый файл содержит меньше ферм: {len(dataset.farms)} "
                        f"против {len(current.farms)} в текущем наборе."
                    )
            current_resource = self._get_optional_resource(self.working_path)
            inspection = AdminInspection(
                local_path=path,
                source_name=path.name,
                dataset=dataset,
                file_sha256=sha256_file(path),
                file_size=path.stat().st_size,
                warnings=tuple(warnings),
                current_resource=current_resource,
                inspected_at=self._clock(),
            )
        except Exception as exc:
            self.audit.event("inspect_failed", source_name=path.name, reason=_safe_reason(exc))
            raise
        self.audit.event(
            "inspect_success",
            source_name=path.name,
            rows=len(dataset.records),
            warnings=len(inspection.warnings),
            working_path=self.working_path,
        )
        return inspection

    def download_current(self, destination: Path, session_token: str) -> DiskResource:
        self.auth_service.require_session(session_token)
        destination = Path(destination).expanduser().resolve()
        self.audit.event("download_current_start", working_path=self.working_path)
        with self.operation_lock.exclusive():
            resource = self.disk_client.get_resource(self.working_path)
            destination.parent.mkdir(parents=True, exist_ok=True)
            descriptor, temp_name = tempfile.mkstemp(
                prefix=".current-", suffix=".xlsx", dir=destination.parent
            )
            os.close(descriptor)
            temp_path = Path(temp_name)
            try:
                self.disk_client.download(resource, temp_path)
                read_excel_dataset(temp_path, source_name=resource.name)
                if resource.size is not None and temp_path.stat().st_size != resource.size:
                    raise PublicationError("Размер скачанного файла не совпадает с метаданными.")
                if resource.sha256 and sha256_file(temp_path).lower() != resource.sha256.lower():
                    raise PublicationError("Контроль сумма скачанного файла не совпадает.")
                os.replace(temp_path, destination)
            finally:
                temp_path.unlink(missing_ok=True)
            self.audit.event(
                "download_current_success",
                source_name=resource.name,
                working_path=self.working_path,
                destination=str(destination),
            )
            return resource

    def publish(
        self,
        inspection: AdminInspection,
        session_token: str,
        *,
        warnings_accepted: bool = False,
    ) -> PublishResult:
        self.auth_service.require_session(session_token)
        with self.operation_lock.exclusive():
            return self._publish_locked(
                inspection,
                warnings_accepted=warnings_accepted,
            )

    def _publish_locked(
        self,
        inspection: AdminInspection,
        *,
        warnings_accepted: bool,
    ) -> PublishResult:
        if inspection.warnings and not warnings_accepted:
            raise WarningConfirmationRequired(
                "Для публикации необходимо явно подтвердить предупреждения."
            )
        if sha256_file(inspection.local_path) != inspection.file_sha256:
            raise PublicationConflictError(
                "Файл изменился после проверки. Повторите проверку перед публикацией."
            )

        self.disk_client.ensure_folder(self.temp_dir)
        self.disk_client.ensure_folder(self.archive_dir)
        self.disk_client.ensure_folder(self.working_path.rsplit("/", 1)[0])

        now = self._clock()
        suffix = f"{now:%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:8]}"
        stem = Path(inspection.source_name).stem
        temp_path = f"{self.temp_dir}/{stem}_{suffix}.xlsx"
        archive_path: str | None = None
        uploaded = False
        self.audit.event(
            "publish_start",
            source_name=inspection.source_name,
            rows=len(inspection.dataset.records),
            working_path=self.working_path,
            temp_path=temp_path,
            first_publication=inspection.first_publication,
        )

        try:
            uploaded = True
            temp_resource = self.disk_client.upload_file(inspection.local_path, temp_path)
            self._verify_remote_file(
                temp_resource,
                expected_sha256=inspection.file_sha256,
                expected_size=inspection.file_size,
            )

            current_resource = self._get_optional_resource(self.working_path)
            if _fingerprint(current_resource) != _fingerprint(inspection.current_resource):
                raise PublicationConflictError(
                    "Текущий рабочий файл изменился после предварительного просмотра. "
                    "Остановлено. Повторите проверку."
                )

            old_sha256: str | None = None
            if current_resource is not None:
                old_sha256 = self._download_and_hash(current_resource)
                archive_path = f"{self.archive_dir}/{stem}_{suffix}.xlsx"
                archived = self.disk_client.copy_resource(
                    self.working_path,
                    archive_path,
                )
                self._verify_remote_file(
                    archived,
                    expected_sha256=old_sha256,
                    expected_size=current_resource.size,
                )

            try:
                self.disk_client.move_resource(temp_path, self.working_path)
                uploaded = False
                working = self.disk_client.get_resource(self.working_path)
                self._verify_remote_file(
                    working,
                    expected_sha256=inspection.file_sha256,
                    expected_size=inspection.file_size,
                )
            except Exception as replace_error:
                if self._working_file_matches(inspection.file_sha256):
                    working = self.disk_client.get_resource(self.working_path)
                    self._verify_remote_file(
                        working,
                        expected_sha256=inspection.file_sha256,
                        expected_size=inspection.file_size,
                    )
                else:
                    try:
                        self._restore_previous(
                            inspection=inspection,
                            archive_path=archive_path,
                            expected_old_sha256=old_sha256,
                        )
                    except Exception as restore_error:
                        recovery = (
                            f" Архивная копия: {archive_path}."
                            if archive_path
                            else " Архивная копия не создавалась."
                        )
                        raise PublicationError(
                            "Замена рабочего файла не завершилась, "
                            "и автоматическое восстановление не удалось."
                            + recovery
                        ) from restore_error
                    message = (
                        "Первая публикация не завершилась. Рабочий файл удалён."
                        if inspection.first_publication
                        else "Замена рабочего файла не завершилась. "
                        "Предыдущая версия восстановлена из архива."
                    )
                    raise PublicationError(message) from replace_error

            if uploaded:
                self._cleanup_temp(temp_path)
                uploaded = False

            result = PublishResult(
                working_path=self.working_path,
                archive_path=archive_path,
                temp_path=temp_path,
                row_count=len(inspection.dataset.records),
            )
            self.audit.event(
                "publish_success",
                source_name=inspection.source_name,
                rows=result.row_count,
                working_path=result.working_path,
                archive_path=archive_path or "none",
                temp_path=temp_path,
            )
            return result
        except Exception as exc:
            if uploaded:
                self._cleanup_temp(temp_path)
            self.audit.event(
                "publish_failed",
                source_name=inspection.source_name,
                working_path=self.working_path,
                archive_path=archive_path or "none",
                temp_path=temp_path,
                reason=_safe_reason(exc),
            )
            raise

    def _verify_remote_file(
        self,
        resource: DiskResource,
        *,
        expected_sha256: str,
        expected_size: int | None,
    ) -> None:
        if resource.sha256 and resource.sha256.lower() != expected_sha256.lower():
            raise PublicationError("Контрольная сумма файла на Диске не совпадает.")
        if expected_size is not None and resource.size is not None and resource.size != expected_size:
            raise PublicationError("Размер файла на Диске не совпадает с исходным.")
        self.local_temp_dir.mkdir(parents=True, exist_ok=True)
        descriptor, temp_name = tempfile.mkstemp(
            prefix=".verify-", suffix=".xlsx", dir=self.local_temp_dir
        )
        os.close(descriptor)
        temp_path = Path(temp_name)
        try:
            self.disk_client.download(resource, temp_path)
            if sha256_file(temp_path) != expected_sha256:
                raise PublicationError("Скачанная проверочная копия файла повреждена.")
            read_excel_dataset(temp_path, source_name=resource.name)
        finally:
            temp_path.unlink(missing_ok=True)

    def _download_and_hash(self, resource: DiskResource) -> str:
        self.local_temp_dir.mkdir(parents=True, exist_ok=True)
        descriptor, temp_name = tempfile.mkstemp(
            prefix=".hash-", suffix=".xlsx", dir=self.local_temp_dir
        )
        os.close(descriptor)
        temp_path = Path(temp_name)
        try:
            self.disk_client.download(resource, temp_path)
            return sha256_file(temp_path)
        finally:
            temp_path.unlink(missing_ok=True)

    def _working_file_matches(self, expected_sha256: str) -> bool:
        try:
            resource = self.disk_client.get_resource(self.working_path)
            return self._download_and_hash(resource) == expected_sha256
        except (YandexDiskError, OSError, PublicationError):
            return False

    def _restore_previous(
        self,
        *,
        inspection: AdminInspection,
        archive_path: str | None,
        expected_old_sha256: str | None,
    ) -> None:
        if inspection.current_resource is None:
            try:
                self.disk_client.delete_resource(self.working_path)
            except ResourceNotFoundError:
                pass
            return
        if not archive_path or not expected_old_sha256:
            raise PublicationError("Архивная копия для восстановления недоступна.")
        restored = self.disk_client.copy_resource(
            archive_path,
            self.working_path,
            overwrite=True,
        )
        self._verify_remote_file(
            restored,
            expected_sha256=expected_old_sha256,
            expected_size=inspection.current_resource.size,
        )

    def _get_optional_resource(self, path: str) -> DiskResource | None:
        try:
            return self.disk_client.get_resource(path)
        except ResourceNotFoundError:
            return None

    def _cleanup_temp(self, path: str) -> None:
        try:
            self.disk_client.delete_resource(path)
        except ResourceNotFoundError:
            pass
        except Exception as exc:
            self.audit.event("temp_cleanup_failed", temp_path=path, reason=_safe_reason(exc))


def _fingerprint(resource: DiskResource | None) -> tuple[object, ...] | None:
    return resource.fingerprint() if resource is not None else None


def _safe_reason(exc: Exception) -> str:
    if isinstance(exc, (YandexDiskError, DataSourceError, OperationBusyError)):
        return str(exc)
    return type(exc).__name__
