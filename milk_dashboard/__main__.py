from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from .admin_service import AdminService
from .audit import AuditLogger
from .auth import AuthService, PasswordStore
from .cache import CacheStore
from .config import (
    APP_DATA_DIR,
    DEFAULT_EXCEL_PATH,
    HTTP_TIMEOUT_SECONDS,
    LOG_FILENAME,
    PASSWORD_FILENAME,
    YANDEX_ARCHIVE_DIR,
    YANDEX_DISK_PATH,
    YANDEX_DISK_TOKEN,
    YANDEX_TEMP_DIR,
)
from .data_source import LocalExcelDataSource
from .operations import OperationLock
from .sync_service import DashboardRepository
from .ui.main_window import MainWindow, configure_application
from .yandex_disk import YandexDiskClient


def main() -> int:
    app = QApplication(sys.argv)
    configure_application(app)
    token_configured = bool(YANDEX_DISK_TOKEN)
    disk_client = (
        YandexDiskClient(YANDEX_DISK_TOKEN, timeout=HTTP_TIMEOUT_SECONDS)
        if token_configured
        else None
    )
    operation_lock = OperationLock()
    source = DashboardRepository(
        LocalExcelDataSource(DEFAULT_EXCEL_PATH),
        disk_client=disk_client,
        cache_store=CacheStore(APP_DATA_DIR),
        disk_path=YANDEX_DISK_PATH,
        token_configured=token_configured,
        operation_lock=operation_lock,
    )
    auth_service = AuthService(PasswordStore(APP_DATA_DIR / PASSWORD_FILENAME))
    admin_service = (
        AdminService(
            disk_client=disk_client,
            auth_service=auth_service,
            working_path=YANDEX_DISK_PATH,
            archive_dir=YANDEX_ARCHIVE_DIR,
            temp_dir=YANDEX_TEMP_DIR,
            current_dataset_provider=lambda: source.current_dataset,
            operation_lock=operation_lock,
            audit_logger=AuditLogger(APP_DATA_DIR / LOG_FILENAME),
            local_temp_dir=APP_DATA_DIR / "admin_temp",
        )
        if disk_client is not None
        else None
    )
    window = MainWindow(
        source,
        admin_service=admin_service,
        auth_service=auth_service,
    )
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
