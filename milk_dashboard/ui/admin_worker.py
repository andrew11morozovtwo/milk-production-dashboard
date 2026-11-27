from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QThread, Signal

from ..auth import InvalidSessionError
from ..excel_reader import DataSourceError
from ..operations import OperationBusyError
from ..yandex_disk import YandexDiskError


class AdminWorker(QThread):
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, service, operation: str, *args, parent=None) -> None:
        super().__init__(parent)
        self.service = service
        self.operation = operation
        self.args = args

    def run(self) -> None:
        try:
            if self.operation == "inspect":
                result = self.service.inspect(Path(self.args[0]), self.args[1])
            elif self.operation == "download":
                result = self.service.download_current(Path(self.args[0]), self.args[1])
            elif self.operation == "publish":
                result = self.service.publish(
                    self.args[0],
                    self.args[1],
                    warnings_accepted=self.args[2],
                )
            else:
                raise ValueError("Неизвестная административная операция.")
        except (
            YandexDiskError,
            DataSourceError,
            InvalidSessionError,
            OperationBusyError,
        ) as exc:
            self.failed.emit(str(exc))
        except Exception as exc:
            self.failed.emit(f"{type(exc).__name__}: {exc}")
        else:
            self.succeeded.emit(result)
