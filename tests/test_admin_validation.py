from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

from milk_dashboard.config import REQUIRED_COLUMNS
from milk_dashboard.excel_reader import DataSourceError, read_excel_dataset


def _make_book(path: Path) -> Path:
    workbook = Workbook()
    data = workbook.active
    data.title = "Данные"
    data.append(list(REQUIRED_COLUMNS.values()) + ["Комментарий"])
    data.append(
        [
            datetime(2027, 1, 15),
            "Мрясово",
            1000,
            10,
            3.5,
            100,
            20,
            880,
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
    return path


def test_invalid_xlsx_is_critical(tmp_path):
    path = tmp_path / "bad.xlsx"
    path.write_bytes(b"not an excel")
    with pytest.raises(DataSourceError, match="корректный файл .xlsx"):
        read_excel_dataset(path)


def test_missing_sheet_and_column_are_critical(tmp_path):
    path = _make_book(tmp_path / "book.xlsx")
    workbook = load_workbook(path)
    workbook.remove(workbook["Данные"])
    workbook.save(path)
    workbook.close()
    with pytest.raises(DataSourceError, match="отсутствует обязательный лист"):
        read_excel_dataset(path)

    path = _make_book(tmp_path / "book2.xlsx")
    workbook = load_workbook(path)
    workbook["Данные"]["H1"] = "Неверно"
    workbook.save(path)
    workbook.close()
    with pytest.raises(DataSourceError, match="отсутствуют обязательные столбцы"):
        read_excel_dataset(path)


@pytest.mark.parametrize(
    ("cell", "value", "reason"),
    [
        ("C2", None, "не заполнено поле"),
        ("A2", "15.01.2027", "неверный формат"),
        ("C2", "сто", "должно быть числом"),
        ("C2", -1, "отрицательным"),
        ("I2", -1, "отрицательным"),
        ("B2", "Неизвестная", "неизвестная ферма"),
        ("D2", 0, "целым положительным"),
        ("D2", 1.5, "целым положительным"),
        ("E2", 10.1, "от 0 до 10"),
    ],
)
def test_row_errors_include_sheet_row_column_and_reason(
    tmp_path, cell, value, reason
):
    path = _make_book(tmp_path / "book.xlsx")
    workbook = load_workbook(path)
    workbook["Данные"][cell] = value
    workbook.save(path)
    workbook.close()

    with pytest.raises(DataSourceError) as error:
        read_excel_dataset(path)
    message = str(error.value)
    assert "Лист «Данные»" in message
    assert "строка 2" in message
    assert "столбец" in message
    assert reason in message


def test_duplicate_date_and_farm_is_critical(tmp_path):
    path = _make_book(tmp_path / "book.xlsx")
    workbook = load_workbook(path)
    worksheet = workbook["Данные"]
    worksheet.append([cell.value for cell in worksheet[2]])
    workbook.save(path)
    workbook.close()

    with pytest.raises(DataSourceError, match="повтор пары"):
        read_excel_dataset(path)


def test_balance_discrepancy_is_warning_and_future_dates_allowed(tmp_path):
    path = _make_book(tmp_path / "book.xlsx")
    workbook = load_workbook(path)
    workbook["Данные"]["H2"] = 879
    workbook.save(path)
    workbook.close()

    dataset = read_excel_dataset(path)
    assert dataset.period_start.year == 2027
    assert any("расхождение баланса" in warning for warning in dataset.warnings)
