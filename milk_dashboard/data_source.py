from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Protocol

from .config import SOURCE_LABEL
from .excel_reader import read_excel_dataset
from .models import Dataset


class DataSource(Protocol):
    """Единый интерфейс источника для UI и расчётов."""

    @property
    def label(self) -> str:
        ...

    def load(self) -> Dataset:
        ...


class LocalExcelDataSource:
    """Локальный Excel-файл. Сетевые источники на этапе 1 не реализованы."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path).expanduser().resolve()

    @property
    def label(self) -> str:
        return SOURCE_LABEL

    def load(self) -> Dataset:
        dataset = read_excel_dataset(self.path)
        return replace(
            dataset,
            source_label=self.label,
            source_name=self.path.name,
            source_path=str(self.path),
        )
