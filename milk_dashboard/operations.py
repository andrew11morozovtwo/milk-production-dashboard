from __future__ import annotations

import threading
from contextlib import contextmanager


class OperationBusyError(Exception):
    pass


class OperationLock:
    """Общий запрет параллельных сетевых операций обновления и публикации."""

    def __init__(self) -> None:
        self._lock = threading.Lock()

    def try_acquire(self) -> bool:
        return self._lock.acquire(blocking=False)

    def release(self) -> None:
        self._lock.release()

    @contextmanager
    def exclusive(self):
        if not self.try_acquire():
            raise OperationBusyError(
                "Другая операция с Яндекс Диском уже выполняется. Дождитесь её завершения."
            )
        try:
            yield
        finally:
            self.release()
