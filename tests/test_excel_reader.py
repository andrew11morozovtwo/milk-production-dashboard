from __future__ import annotations

from datetime import date, datetime

import pytest
from openpyxl import Workbook, load_workbook

from milk_dashboard.calculations import calculate_summary
from milk_dashboard.config import REQUIRED_COLUMNS
from milk_dashboard.excel_reader import DataSourceError, read_excel_dataset


def _make_workbook(path, *, farms=("Мрясово", "Абдулово"), include_data=True):
    workbook = Workbook()
    data = workbook.active
    data.title = "Данные"
    headers = list(REQUIRED_COLUMNS.values()) + [
        "Выручка с НДС, ₽",
        "Надой на корову, л",
        "Остаток / расхождение, л",
        "Контроль",
        "Комментарий",
    ]
    data.append(headers)
    rows = [
        [
            datetime(2026, 10, 1),
            "Мрясово",
            1000,
            10,
            3.5,
            100,
            20,
            880,
            50,
        ],
        [
            datetime(2026, 10, 1),
            "Абдулово",
            800,
            8,
            4.0,
            80,
            10,
            710,
            55,
        ],
    ]
    for row_number, values in enumerate(rows, start=2):
        data.append(values + [f"=ROUND(H{row_number}*I{row_number},2)", None, None, None, "Тестовые данные"])

    instruction = workbook.create_sheet("Инструкция")
    instruction.append(["ШАБЛОН", "ТЕСТОВЫЕ ДАННЫЕ"])
    reference = workbook.create_sheet("Справочник")
    reference.append(["Фермы"])
    for farm in farms:
        reference.append([farm])

    if not include_data:
        workbook.remove(data)
    workbook.save(path)
    workbook.close()
    return path


def test_load_valid_workbook(tmp_path):
    path = _make_workbook(tmp_path / "valid.xlsx")
    dataset = read_excel_dataset(path)

    assert dataset.farms == ("Мрясово", "Абдулово")
    assert dataset.period_start == date(2026, 10, 1)
    assert dataset.period_end == date(2026, 10, 1)
    assert len(dataset.records) == 2
    assert dataset.records[0].gross_yield_l == 1000
    assert dataset.records[0].cows == 10
    assert dataset.is_test_data is True
    assert dataset.source_name == "valid.xlsx"


def test_formula_results_are_not_used(tmp_path):
    path = _make_workbook(tmp_path / "formulas.xlsx")
    dataset = read_excel_dataset(path)
    summary = calculate_summary(dataset.records)
    assert summary.revenue_rub == pytest.approx(83050)
    assert summary.avg_price_rub_per_l == pytest.approx(83050 / 1590)


def test_missing_file_has_clear_error(tmp_path):
    with pytest.raises(DataSourceError, match="не найден"):
        read_excel_dataset(tmp_path / "missing.xlsx")


def test_missing_data_sheet(tmp_path):
    path = _make_workbook(tmp_path / "no_data.xlsx", include_data=False)
    with pytest.raises(DataSourceError, match="отсутствует обязательный лист"):
        read_excel_dataset(path)


def test_missing_required_column(tmp_path):
    path = _make_workbook(tmp_path / "no_column.xlsx")
    workbook = load_workbook(path)
    worksheet = workbook["Данные"]
    worksheet["H1"] = "Не то название"
    workbook.save(path)
    workbook.close()

    with pytest.raises(DataSourceError, match="отсутствуют обязательные столбцы"):
        read_excel_dataset(path)


def test_missing_required_value(tmp_path):
    path = _make_workbook(tmp_path / "missing_value.xlsx")
    workbook = load_workbook(path)
    workbook["Данные"]["C2"] = None
    workbook.save(path)
    workbook.close()

    with pytest.raises(DataSourceError, match="не заполнено поле"):
        read_excel_dataset(path)


def test_invalid_date(tmp_path):
    path = _make_workbook(tmp_path / "bad_date.xlsx")
    workbook = load_workbook(path)
    workbook["Данные"]["A2"] = "01.10.2026"
    workbook.save(path)
    workbook.close()

    with pytest.raises(DataSourceError, match="дата отсутствует или имеет неверный формат"):
        read_excel_dataset(path)


def test_invalid_number(tmp_path):
    path = _make_workbook(tmp_path / "bad_number.xlsx")
    workbook = load_workbook(path)
    workbook["Данные"]["C2"] = "сто"
    workbook.save(path)
    workbook.close()

    with pytest.raises(DataSourceError, match="должно быть числом"):
        read_excel_dataset(path)


def test_duplicate_date_and_farm(tmp_path):
    path = _make_workbook(tmp_path / "duplicate.xlsx")
    workbook = load_workbook(path)
    worksheet = workbook["Данные"]
    worksheet.append(
        [
            datetime(2026, 10, 1),
            "Мрясово",
            1000,
            10,
            3.5,
            100,
            20,
            880,
            50,
            None,
            None,
            None,
            None,
            "Тестовые данные",
        ]
    )
    workbook.save(path)
    workbook.close()

    with pytest.raises(DataSourceError, match="повтор пары"):
        read_excel_dataset(path)


def test_unknown_farm(tmp_path):
    path = _make_workbook(tmp_path / "unknown_farm.xlsx")
    workbook = load_workbook(path)
    workbook["Данные"]["B2"] = "Неизвестная"
    workbook.save(path)
    workbook.close()

    with pytest.raises(DataSourceError, match="неизвестная ферма"):
        read_excel_dataset(path)


def test_source_file_is_not_modified(tmp_path):
    path = _make_workbook(tmp_path / "unchanged.xlsx")
    before = path.read_bytes()
    read_excel_dataset(path)
    after = path.read_bytes()
    assert after == before
