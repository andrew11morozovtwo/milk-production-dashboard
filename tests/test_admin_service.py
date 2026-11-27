from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from openpyxl import Workbook

from milk_dashboard.admin_service import (
    AdminService,
    PublicationConflictError,
    PublicationError,
    WarningConfirmationRequired,
)
from milk_dashboard.audit import AuditLogger
from milk_dashboard.auth import AuthService, InvalidSessionError, PasswordStore
from milk_dashboard.cache import CacheStore
from milk_dashboard.config import DIRECTION_KEYS, REQUIRED_COLUMNS
from milk_dashboard.data_source import LocalExcelDataSource
from milk_dashboard.excel_reader import read_excel_dataset
from milk_dashboard.models import FilterState
from milk_dashboard.operations import OperationBusyError, OperationLock
from milk_dashboard.sync_service import DashboardRepository
from milk_dashboard.yandex_disk import NetworkError
from tests.mocks import FakeDiskClient

WORKING = "disk:/Молочное производство/Текущие/Молочное_производство.xlsx"
ARCHIVE = "disk:/Молочное производство/Архив"
TEMP = "disk:/Молочное производство/Временные"


def _make_workbook(path: Path, rows: list[tuple[date, str, int]]) -> bytes:
    workbook = Workbook()
    data = workbook.active
    data.title = "Данные"
    data.append(list(REQUIRED_COLUMNS.values()) + ["Комментарий"])
    for day, farm, gross in rows:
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
    reference = workbook.create_sheet("Справочник")
    reference.append(["Фермы"])
    reference.append(["Мрясово"])
    reference.append(["Абдулово"])
    workbook.save(path)
    workbook.close()
    return path.read_bytes()


@pytest.fixture
def admin_context(tmp_path):
    old_path = tmp_path / "old.xlsx"
    new_path = tmp_path / "new.xlsx"
    old_bytes = _make_workbook(
        old_path,
        [(date(2026, 10, 1), "Мрясово", 1000), (date(2026, 10, 2), "Мрясово", 1100)],
    )
    new_bytes = _make_workbook(
        new_path,
        [(date(2026, 10, 3), "Мрясово", 1200)],
    )
    disk = FakeDiskClient()
    disk.files[WORKING] = old_bytes
    store = PasswordStore(tmp_path / "password.json", iterations=1000)
    store.set_password("admin-secret")
    auth = AuthService(store)
    token = auth.login("admin-secret")
    lock = OperationLock()
    current_dataset = read_excel_dataset(old_path)
    audit = AuditLogger(tmp_path / "admin.log")
    service = AdminService(
        disk_client=disk,
        auth_service=auth,
        working_path=WORKING,
        archive_dir=ARCHIVE,
        temp_dir=TEMP,
        current_dataset_provider=lambda: current_dataset,
        operation_lock=lock,
        audit_logger=audit,
        local_temp_dir=tmp_path / "local_temp",
        clock=lambda: datetime(2026, 11, 27, 15, 0, tzinfo=timezone.utc),
    )
    inspection = service.inspect(new_path, token)
    return {
        "tmp_path": tmp_path,
        "old_path": old_path,
        "new_path": new_path,
        "old_bytes": old_bytes,
        "new_bytes": new_bytes,
        "disk": disk,
        "auth": auth,
        "token": token,
        "lock": lock,
        "service": service,
        "inspection": inspection,
        "audit": audit,
    }


def test_download_current_saves_actual_disk_file(admin_context):
    destination = admin_context["tmp_path"] / "downloaded.xlsx"
    resource = admin_context["service"].download_current(
        destination, admin_context["token"]
    )
    assert resource.path == WORKING
    assert destination.read_bytes() == admin_context["old_bytes"]


def test_publication_requires_authorization(admin_context):
    with pytest.raises(InvalidSessionError):
        admin_context["service"].publish(
            admin_context["inspection"], "invalid-session"
        )
    assert not any(call[0] == "upload" for call in admin_context["disk"].calls)


def test_valid_inspection_has_preview_and_warning_for_fewer_dates(admin_context):
    inspection = admin_context["inspection"]
    assert len(inspection.dataset.records) == 1
    assert inspection.dataset.period_start == date(2026, 10, 3)
    assert any("меньше дат" in warning for warning in inspection.warnings)


def test_warning_refusal_sends_nothing(admin_context):
    with pytest.raises(WarningConfirmationRequired):
        admin_context["service"].publish(
            admin_context["inspection"],
            admin_context["token"],
            warnings_accepted=False,
        )
    assert not any(call[0] == "upload" for call in admin_context["disk"].calls)


def test_first_publication_without_archive(admin_context):
    disk = admin_context["disk"]
    del disk.files[WORKING]
    service = admin_context["service"]
    inspection = service.inspect(admin_context["new_path"], admin_context["token"])

    result = service.publish(
        inspection,
        admin_context["token"],
        warnings_accepted=True,
    )

    assert inspection.first_publication is True
    assert result.archive_path is None
    assert disk.files[WORKING] == admin_context["new_bytes"]
    assert not any(call[0] == "copy" for call in disk.calls)


def test_successful_archive_and_replace(admin_context):
    disk = admin_context["disk"]
    result = admin_context["service"].publish(
        admin_context["inspection"],
        admin_context["token"],
        warnings_accepted=True,
    )

    assert result.archive_path
    assert disk.files[result.archive_path] == admin_context["old_bytes"]
    assert disk.files[WORKING] == admin_context["new_bytes"]
    assert result.temp_path not in disk.files
    operation_names = [call[0] for call in disk.calls]
    assert operation_names.index("copy") < operation_names.index("move")


def test_temp_upload_failure_preserves_old_file(admin_context):
    disk = admin_context["disk"]
    disk.upload_error = NetworkError("upload failed")
    with pytest.raises(NetworkError, match="upload failed"):
        admin_context["service"].publish(
            admin_context["inspection"],
            admin_context["token"],
            warnings_accepted=True,
        )
    assert disk.files[WORKING] == admin_context["old_bytes"]
    assert not any(path.startswith(TEMP) for path in disk.files)


def test_archive_failure_does_not_replace_working_file(admin_context):
    disk = admin_context["disk"]
    disk.copy_error = NetworkError("archive failed")
    with pytest.raises(NetworkError, match="archive failed"):
        admin_context["service"].publish(
            admin_context["inspection"],
            admin_context["token"],
            warnings_accepted=True,
        )
    assert disk.files[WORKING] == admin_context["old_bytes"]
    assert not any(path.startswith(TEMP) for path in disk.files)
    assert not any(call[0] == "move" for call in disk.calls)


def test_replace_failure_restores_old_file_from_archive(admin_context):
    disk = admin_context["disk"]
    disk.move_error = NetworkError("move failed")
    with pytest.raises(PublicationError, match="восстановлена"):
        admin_context["service"].publish(
            admin_context["inspection"],
            admin_context["token"],
            warnings_accepted=True,
        )
    assert disk.files[WORKING] == admin_context["old_bytes"]
    archive_paths = [path for path in disk.files if path.startswith(ARCHIVE)]
    assert archive_paths
    assert disk.files[archive_paths[0]] == admin_context["old_bytes"]
    assert not any(path.startswith(TEMP) for path in disk.files)


def test_external_change_stops_publication(admin_context):
    disk = admin_context["disk"]
    changed_path = admin_context["tmp_path"] / "changed.xlsx"
    changed_bytes = _make_workbook(
        changed_path,
        [(date(2026, 10, 4), "Мрясово", 1300)],
    )
    disk.files[WORKING] = changed_bytes

    with pytest.raises(PublicationConflictError, match="изменился"):
        admin_context["service"].publish(
            admin_context["inspection"],
            admin_context["token"],
            warnings_accepted=True,
        )
    assert disk.files[WORKING] == changed_bytes
    assert not any(call[0] == "move" for call in disk.calls)
    assert not any(path.startswith(TEMP) for path in disk.files)


def test_parallel_operation_is_rejected(admin_context):
    assert admin_context["lock"].try_acquire()
    try:
        with pytest.raises(OperationBusyError):
            admin_context["service"].publish(
                admin_context["inspection"],
                admin_context["token"],
                warnings_accepted=True,
            )
    finally:
        admin_context["lock"].release()


def test_published_version_is_downloaded_by_refresh(tmp_path):
    old_path = tmp_path / "old.xlsx"
    new_path = tmp_path / "new.xlsx"
    old_bytes = _make_workbook(old_path, [(date(2026, 10, 1), "Мрясово", 1000)])
    new_bytes = _make_workbook(new_path, [(date(2026, 10, 2), "Мрясово", 2000)])
    disk = FakeDiskClient()
    disk.files[WORKING] = old_bytes
    lock = OperationLock()
    repository = DashboardRepository(
        LocalExcelDataSource(old_path),
        disk_client=disk,
        cache_store=CacheStore(tmp_path / "cache"),
        disk_path=WORKING,
        token_configured=True,
        operation_lock=lock,
        clock=lambda: datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc),
    )
    repository.load()
    state = FilterState(None, date(2026, 10, 1), date(2026, 10, 2), DIRECTION_KEYS)
    repository.sync(state, today=date(2026, 11, 27))

    store = PasswordStore(tmp_path / "password.json", iterations=1000)
    store.set_password("admin-secret")
    auth = AuthService(store)
    token = auth.login("admin-secret")
    service = AdminService(
        disk_client=disk,
        auth_service=auth,
        working_path=WORKING,
        archive_dir=ARCHIVE,
        temp_dir=TEMP,
        current_dataset_provider=lambda: repository.current_dataset,
        operation_lock=lock,
        audit_logger=AuditLogger(tmp_path / "admin.log"),
        local_temp_dir=tmp_path / "local_temp",
    )
    inspection = service.inspect(new_path, token)
    service.publish(inspection, token, warnings_accepted=True)

    refreshed = repository.sync(state, today=date(2026, 11, 27))

    assert refreshed.dataset.records[0].gross_yield_l == 2000
    assert disk.files[WORKING] == new_bytes


def test_audit_does_not_contain_password_or_token(admin_context):
    admin_context["service"].publish(
        admin_context["inspection"],
        admin_context["token"],
        warnings_accepted=True,
    )
    log_text = admin_context["audit"].path.read_text(encoding="utf-8")
    assert "admin-secret" not in log_text
    assert admin_context["token"] not in log_text
    assert "Authorization" not in log_text
