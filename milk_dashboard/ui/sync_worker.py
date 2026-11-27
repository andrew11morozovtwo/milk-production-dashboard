from __future__ import annotations

from datetime import date

from PySide6.QtCore import QThread, Signal

from ..excel_reader import DataSourceError
from ..models import FilterState, SyncResult
from ..operations import OperationBusyError
from ..sync_service import SyncNotConfiguredError, SyncStorageError
from ..yandex_disk import YandexDiskError


class SyncWorker(QThread):
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        source,
        state: FilterState,
        *,
        today: date,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.source = source
        self.state = state
        self.today = today

    def run(self) -> None:
        try:
            result: SyncResult = self.source.sync(self.state, today=self.today)
        except SyncNotConfiguredError:
            self.failed.emit("Подключение к Яндекс Диску не настроено.")
        except (
            YandexDiskError,
            DataSourceError,
            SyncStorageError,
            OperationBusyError,
        ) as exc:
            self.failed.emit(str(exc))
        except Exception:
            # Не показываем traceback и технические детали: в них мог бы оказаться
            # адрес скачивания или другая служебная информация.
            self.failed.emit("Непредвиденная ошибка синхронизации. Данные не изменены.")
        else:
            self.succeeded.emit(result)
