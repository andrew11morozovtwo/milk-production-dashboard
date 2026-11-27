from __future__ import annotations

import math
import warnings
from datetime import date, datetime
from numbers import Real
from pathlib import Path
from typing import BinaryIO

from openpyxl import load_workbook

from .config import (
    DATA_SHEET,
    INSTRUCTION_SHEET,
    REFERENCE_SHEET,
    REQUIRED_COLUMNS,
    SOURCE_LABEL,
)
from .models import DailyRecord, Dataset


class DataSourceError(Exception):
    """Понятная пользователю ошибка загрузки или проверки источника."""


def read_excel_dataset(
    source: Path | str | BinaryIO,
    *,
    source_name: str | None = None,
) -> Dataset:
    """Прочитать и проверить Excel, не используя сохранённые формулы J–M."""

    path: Path | None = None
    if isinstance(source, (str, Path)):
        path = Path(source).expanduser().resolve()
        if not path.exists():
            raise DataSourceError(
                f"Файл «{path.name}» не найден.\n"
                f"Поместите исходный Excel в рабочую папку: {path.parent}"
            )
        if not path.is_file():
            raise DataSourceError(f"Путь «{path}» не является файлом Excel.")
        workbook_source: Path | BinaryIO = path
        resolved_name = source_name or path.name
    else:
        workbook_source = source
        resolved_name = source_name or "Excel-файл"

    try:
        with warnings.catch_warnings():
            warnings.filterwarnings(
                "ignore",
                message="Data Validation extension is not supported.*",
                category=UserWarning,
            )
            workbook = load_workbook(
                workbook_source,
                read_only=True,
                data_only=False,
            )
    except Exception as exc:  # openpyxl использует несколько типов ошибок
        raise DataSourceError(
            f"Не удалось открыть Excel-файл «{resolved_name}». "
            "Проверьте, что это корректный файл .xlsx."
        ) from exc

    try:
        with warnings.catch_warnings():
            warnings.filterwarnings(
                "ignore",
                message="Data Validation extension is not supported.*",
                category=UserWarning,
            )
            _check_sheets(workbook)
            farms = _read_reference_farms(workbook)
            records, validation_warnings = _read_records(workbook, farms)
            is_test_data = _detect_test_data(workbook, records)
    finally:
        workbook.close()

    if not records:
        raise DataSourceError("Лист «Данные» не содержит строк с данными.")

    farm_order = {farm: index for index, farm in enumerate(farms)}
    records.sort(key=lambda record: (record.date, farm_order[record.farm]))

    observed_farms = {record.farm for record in records}
    ordered_farms = tuple(farm for farm in farms if farm in observed_farms)
    dates = [record.date for record in records]
    last_dates: dict[str, date] = {}
    for record in records:
        previous = last_dates.get(record.farm)
        if previous is None or record.date > previous:
            last_dates[record.farm] = record.date

    return Dataset(
        records=tuple(records),
        farms=ordered_farms,
        period_start=min(dates),
        period_end=max(dates),
        last_dates=last_dates,
        source_label=SOURCE_LABEL,
        source_name=resolved_name,
        source_path=str(path) if path is not None else None,
        loaded_at=datetime.now(),
        is_test_data=is_test_data,
        warnings=tuple(validation_warnings),
    )


def _check_sheets(workbook) -> None:
    missing = [name for name in (DATA_SHEET, REFERENCE_SHEET) if name not in workbook.sheetnames]
    if missing:
        names = ", ".join(f"«{name}»" for name in missing)
        raise DataSourceError(f"В Excel-файле отсутствует обязательный лист: {names}.")


def _read_reference_farms(workbook) -> tuple[str, ...]:
    worksheet = workbook[REFERENCE_SHEET]
    farms: list[str] = []
    for row in worksheet.iter_rows(min_row=2, max_col=1, values_only=True):
        value = row[0]
        if value is None or str(value).strip() == "":
            continue
        farm = str(value).strip()
        if farm not in farms:
            farms.append(farm)
    if not farms:
        raise DataSourceError(f"Лист «{REFERENCE_SHEET}» не содержит списка ферм.")
    return tuple(farms)


def _read_records(
    workbook,
    reference_farms: tuple[str, ...],
) -> tuple[list[DailyRecord], list[str]]:
    worksheet = workbook[DATA_SHEET]
    header_row = next(worksheet.iter_rows(min_row=1, max_row=1, values_only=True), ())
    headers = [str(value).strip() if value is not None else "" for value in header_row]

    duplicates = sorted(
        {header for header in REQUIRED_COLUMNS.values() if headers.count(header) > 1}
    )
    if duplicates:
        raise DataSourceError(
            "В шапке листа «Данные» повторяются обязательные столбцы: "
            + ", ".join(duplicates)
            + "."
        )

    column_indexes: dict[str, int] = {}
    missing: list[str] = []
    for key, expected_header in REQUIRED_COLUMNS.items():
        try:
            column_indexes[key] = headers.index(expected_header)
        except ValueError:
            missing.append(expected_header)
    if missing:
        raise DataSourceError(
            "В листе «Данные» отсутствуют обязательные столбцы: "
            + ", ".join(missing)
            + "."
        )

    comment_index = headers.index("Комментарий") if "Комментарий" in headers else None
    known_farms = set(reference_farms)
    records: list[DailyRecord] = []
    errors: list[str] = []
    warnings: list[str] = []
    seen: dict[tuple[date, str], int] = {}

    for row_number, row in enumerate(
        worksheet.iter_rows(min_row=2, values_only=True), start=2
    ):
        if all(value is None for value in row):
            continue

        def cell(key: str):
            index = column_indexes[key]
            return row[index] if index < len(row) else None

        def add_error(column: str, reason: str) -> None:
            errors.append(
                f"Лист «{DATA_SHEET}», строка {row_number}, "
                f"столбец «{column}»: {reason}"
            )

        raw_date = cell("date")
        raw_farm = cell("farm")
        parsed_date: date | None = None
        parsed_farm: str | None = None

        if isinstance(raw_date, datetime):
            parsed_date = raw_date.date()
        elif isinstance(raw_date, date):
            parsed_date = raw_date
        else:
            add_error(
                REQUIRED_COLUMNS["date"],
                "дата отсутствует или имеет неверный формат.",
            )

        if isinstance(raw_farm, str) and raw_farm.strip():
            parsed_farm = raw_farm.strip()
            if parsed_farm not in known_farms:
                add_error(
                    REQUIRED_COLUMNS["farm"],
                    f"неизвестная ферма «{parsed_farm}».",
                )
        else:
            add_error(REQUIRED_COLUMNS["farm"], "не указана ферма.")

        if parsed_date is not None and parsed_farm is not None:
            key = (parsed_date, parsed_farm)
            if key in seen:
                add_error(
                    f"{REQUIRED_COLUMNS['date']} + {REQUIRED_COLUMNS['farm']}",
                    f"повтор пары «{parsed_date:%d.%m.%Y} + {parsed_farm}» "
                    f"(первое вхождение — строка {seen[key]}).",
                )
            else:
                seen[key] = row_number

        numbers: dict[str, float] = {}
        for key in REQUIRED_COLUMNS:
            if key in ("date", "farm"):
                continue
            value = cell(key)
            if value is None or (isinstance(value, str) and not value.strip()):
                add_error(
                    REQUIRED_COLUMNS[key],
                    f"не заполнено поле «{REQUIRED_COLUMNS[key]}».",
                )
                continue
            if isinstance(value, bool) or not isinstance(value, Real):
                add_error(
                    REQUIRED_COLUMNS[key],
                    f"поле «{REQUIRED_COLUMNS[key]}» должно быть числом.",
                )
                continue
            numeric_value = float(value)
            if not math.isfinite(numeric_value):
                add_error(
                    REQUIRED_COLUMNS[key],
                    f"поле «{REQUIRED_COLUMNS[key]}» содержит недопустимое число.",
                )
                continue
            if numeric_value < 0:
                add_error(
                    REQUIRED_COLUMNS[key],
                    f"поле «{REQUIRED_COLUMNS[key]}» не может быть отрицательным.",
                )
                continue
            if key == "fat_pct" and numeric_value > 10:
                add_error(
                    REQUIRED_COLUMNS[key],
                    "жирность должна быть от 0 до 10 %.",
                )
                continue
            if key == "cows" and (
                not numeric_value.is_integer() or numeric_value <= 0
            ):
                add_error(
                    REQUIRED_COLUMNS[key],
                    "поголовье должно быть целым положительным числом.",
                )
                continue
            numbers[key] = numeric_value

        if parsed_date is None or parsed_farm is None or len(numbers) != 7:
            continue

        comment = ""
        if comment_index is not None and comment_index < len(row):
            raw_comment = row[comment_index]
            if raw_comment is not None:
                comment = str(raw_comment).strip()

        record = DailyRecord(
            date=parsed_date,
            farm=parsed_farm,
            gross_yield_l=numbers["gross_yield_l"],
            cows=int(numbers["cows"]),
            fat_pct=numbers["fat_pct"],
            calves_l=numbers["calves_l"],
            canteen_l=numbers["canteen_l"],
            sold_l=numbers["sold_l"],
            price_rub_per_l=numbers["price_rub_per_l"],
            comment=comment,
        )
        records.append(record)
        balance = (
            record.gross_yield_l
            - record.calves_l
            - record.canteen_l
            - record.sold_l
        )
        if abs(balance) > 0.005:
            warnings.append(
                f"Лист «{DATA_SHEET}», строка {row_number}: "
                f"ненулевой остаток / расхождение баланса: {balance:,.2f} л."
            )

    if errors:
        shown = "\n".join(f"• {error}" for error in errors[:12])
        suffix = (
            f"\n…и ещё {len(errors) - 12} ошибок."
            if len(errors) > 12
            else ""
        )
        raise DataSourceError(
            "Проверка Excel не пройдена. Данные не загружены.\n" + shown + suffix
        )

    return records, warnings


def _detect_test_data(workbook, records: list[DailyRecord]) -> bool:
    if INSTRUCTION_SHEET in workbook.sheetnames:
        worksheet = workbook[INSTRUCTION_SHEET]
        try:
            marker = worksheet.cell(row=1, column=2).value
        except Exception:
            marker = None
        if marker and "ТЕСТОВ" in str(marker).upper():
            return True
    return any("тестов" in record.comment.lower() for record in records)
