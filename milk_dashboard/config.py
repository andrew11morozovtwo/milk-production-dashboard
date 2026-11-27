from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env", override=False)

EXCEL_FILENAME = "Молочное_производство_октябрь_ноябрь_2026.xlsx"
DEFAULT_EXCEL_PATH = PROJECT_ROOT / EXCEL_FILENAME

YANDEX_DISK_TOKEN = os.getenv("YANDEX_DISK_TOKEN", "").strip()
YANDEX_DISK_PATH = (
    os.getenv(
        "YANDEX_DISK_PATH",
        "disk:/Молочное производство/Текущие/Молочное_производство.xlsx",
    ).strip()
    or "disk:/Молочное производство/Текущие/Молочное_производство.xlsx"
)
YANDEX_ARCHIVE_DIR = (
    os.getenv(
        "YANDEX_ARCHIVE_DIR",
        "disk:/Молочное производство/Архив/",
    ).strip()
    or "disk:/Молочное производство/Архив/"
)
YANDEX_TEMP_DIR = (
    os.getenv(
        "YANDEX_TEMP_DIR",
        "disk:/Молочное производство/Временные/",
    ).strip()
    or "disk:/Молочное производство/Временные/"
)
YANDEX_API_URL = "https://cloud-api.yandex.net/v1/disk/resources"
YANDEX_DOWNLOAD_API_URL = "https://cloud-api.yandex.net/v1/disk/resources/download"
YANDEX_UPLOAD_API_URL = "https://cloud-api.yandex.net/v1/disk/resources/upload"
YANDEX_COPY_API_URL = "https://cloud-api.yandex.net/v1/disk/resources/copy"
YANDEX_MOVE_API_URL = "https://cloud-api.yandex.net/v1/disk/resources/move"
try:
    HTTP_TIMEOUT_SECONDS = float(os.getenv("MILK_HTTP_TIMEOUT", "30"))
except ValueError:
    HTTP_TIMEOUT_SECONDS = 30.0
if HTTP_TIMEOUT_SECONDS <= 0:
    HTTP_TIMEOUT_SECONDS = 30.0

_default_local_data = Path(
    os.getenv("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))
) / "MilkProductionMVP"
APP_DATA_DIR = Path(
    os.getenv("MILK_APP_DATA_DIR", str(_default_local_data))
).expanduser()
CACHE_FILENAME = "working.xlsx"
METADATA_FILENAME = "sync_metadata.json"
PASSWORD_FILENAME = "admin_password.json"
LOG_FILENAME = "admin.log"
PASSWORD_ITERATIONS = 310_000
ADMIN_MAX_FAILED_ATTEMPTS = 5
ADMIN_LOCKOUT_SECONDS = 5.0
OPERATION_TIMEOUT_SECONDS = 120.0
OPERATION_POLL_SECONDS = 1.0

DATA_SHEET = "Данные"
REFERENCE_SHEET = "Справочник"
INSTRUCTION_SHEET = "Инструкция"

# Точные названия столбцов исходного шаблона. Формульные столбцы J–M
# намеренно не используются: все показатели пересчитываются в Python.
REQUIRED_COLUMNS: dict[str, str] = {
    "date": "Дата",
    "farm": "Ферма",
    "gross_yield_l": "Валовой надой, л",
    "cows": "Коров на дойке, гол.",
    "fat_pct": "Жирность, %",
    "calves_l": "Телятам, л",
    "canteen_l": "В столовую, л",
    "sold_l": "Продано, л",
    "price_rub_per_l": "Цена с НДС, ₽/л",
}

DIRECTION_KEYS: tuple[str, ...] = ("sale", "calves", "canteen")
DIRECTION_LABELS: dict[str, str] = {
    "sale": "Продажа",
    "calves": "Телята",
    "canteen": "Столовая",
}
DIRECTION_FIELDS: dict[str, str] = {
    "sale": "sold_l",
    "calves": "calves_l",
    "canteen": "canteen_l",
}
DIRECTION_COLORS: dict[str, str] = {
    "sale": "#27AE61",
    "calves": "#8B5CF6",
    "canteen": "#9AA9BD",
}

FARM_COLORS: dict[str, str] = {
    "Мрясово": "#2B7AE1",
    "Абдулово": "#F08A25",
}
FALLBACK_FARM_COLORS: tuple[str, ...] = (
    "#2B7AE1",
    "#F08A25",
    "#0EA5E9",
    "#27AE61",
    "#8B5CF6",
    "#EF4444",
)

COLORS = {
    "background": "#F5F6FA",
    "card": "#FFFFFF",
    "text": "#172033",
    "muted": "#667085",
    "border": "#E4E7EC",
    "blue": "#2B7AE1",
    "orange": "#F08A25",
    "green": "#27AE61",
    "danger": "#B42318",
    "danger_bg": "#FEF3F2",
    "test_bg": "#FFF7E6",
    "test_text": "#9A6700",
}

METRIC_TITLES: dict[str, str] = {
    "gross_yield": "Валовой надой по дням, л",
    "revenue": "Выручка по дням с НДС, ₽",
    "price": "Цена за литр с НДС, ₽",
    "fat": "Жирность по дням, %",
    "per_cow": "Надой на одну корову в день, л",
    "herd": "Поголовье коров на дойке, гол.",
    "calves": "Передача телятам по дням, л",
    "distribution": "Распределение валового надоя, л",
}

EMPTY_SELECTION_MESSAGE = "За выбранный период данных нет"
STUB_MESSAGE = "Функция будет подключена на следующем этапе"
SOURCE_LABEL = "Локальный Excel"
SOURCE_YANDEX_LABEL = "Яндекс Диск"
SOURCE_CACHE_LABEL = "Локальный кеш Яндекс Диска"
TEST_DATA_LABEL = "Учебные тестовые данные"

REFRESH_PROGRESS_MESSAGE = "Получаем данные с Яндекс Диска…"
TOKEN_MISSING_MESSAGE = (
    "Подключение к Яндекс Диску не настроено. "
    "Добавьте OAuth-токен в переменную YANDEX_DISK_TOKEN файла .env "
    "и перезапустите приложение."
)
STALE_WARNING_MESSAGE = (
    "Данные не обновлялись сегодня. Нажмите “Обновить данные”"
)
NO_SYNC_WARNING_MESSAGE = (
    "Показан локальный файл. Синхронизация с Диском ещё не выполнена"
)
