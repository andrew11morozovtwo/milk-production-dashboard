from __future__ import annotations

import hashlib
import json
import os
import tempfile
from datetime import datetime
from pathlib import Path

from .config import CACHE_FILENAME, METADATA_FILENAME
from .models import SyncMetadata


class CacheStore:
    """Пользовательский кеш и атомарное обновление рабочей копии."""

    def __init__(self, directory: Path | str) -> None:
        self.directory = Path(directory).expanduser().resolve()
        self.cache_path = self.directory / CACHE_FILENAME
        self.metadata_path = self.directory / METADATA_FILENAME

    def ensure_directory(self) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)

    def has_cache(self) -> bool:
        return self.cache_path.is_file()

    def load_metadata(self) -> SyncMetadata | None:
        if not self.metadata_path.is_file():
            return None
        try:
            payload = json.loads(self.metadata_path.read_text(encoding="utf-8"))
            return SyncMetadata(
                disk_path=str(payload["disk_path"]),
                remote_name=str(payload["remote_name"]),
                remote_modified=_parse_datetime(payload.get("remote_modified")),
                remote_size=_parse_optional_int(payload.get("remote_size")),
                remote_md5=_parse_optional_str(payload.get("remote_md5")),
                remote_sha256=_parse_optional_str(payload.get("remote_sha256")),
                remote_etag=_parse_optional_str(payload.get("remote_etag")),
                cache_sha256=_parse_optional_str(payload.get("cache_sha256")),
                synced_at=_parse_datetime(payload["synced_at"]),
            )
        except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError):
            return None

    def save_metadata(self, metadata: SyncMetadata) -> None:
        self.ensure_directory()
        payload = {
            "version": 1,
            "disk_path": metadata.disk_path,
            "remote_name": metadata.remote_name,
            "remote_modified": _serialize_datetime(metadata.remote_modified),
            "remote_size": metadata.remote_size,
            "remote_md5": metadata.remote_md5,
            "remote_sha256": metadata.remote_sha256,
            "remote_etag": metadata.remote_etag,
            "cache_sha256": metadata.cache_sha256,
            "synced_at": _serialize_datetime(metadata.synced_at),
        }
        serialized = json.dumps(payload, ensure_ascii=False, indent=2)
        descriptor, temp_name = tempfile.mkstemp(
            prefix=".metadata-", suffix=".json", dir=self.directory
        )
        temp_path = Path(temp_name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as output:
                output.write(serialized)
                output.flush()
                os.fsync(output.fileno())
            os.replace(temp_path, self.metadata_path)
        finally:
            temp_path.unlink(missing_ok=True)

    def commit_download(self, temp_path: Path, metadata: SyncMetadata) -> None:
        """Заменить кеш только после проверки; при сбое восстановить старый файл."""

        self.ensure_directory()
        temp_path = Path(temp_path)
        if not temp_path.is_file():
            raise FileNotFoundError("Временный файл загрузки не найден.")

        backup_path = self.directory / f"{CACHE_FILENAME}.bak"
        backup_exists = self.cache_path.exists()
        if backup_exists:
            os.replace(self.cache_path, backup_path)

        installed = False
        try:
            os.replace(temp_path, self.cache_path)
            installed = True
            self.save_metadata(metadata)
        except Exception:
            if installed:
                self.cache_path.unlink(missing_ok=True)
            if backup_exists and backup_path.exists():
                os.replace(backup_path, self.cache_path)
            raise
        else:
            backup_path.unlink(missing_ok=True)


def sha256_file(path: Path | str) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        while True:
            chunk = source.read(1024 * 256)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _serialize_datetime(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _parse_datetime(value: object) -> datetime:
    if not isinstance(value, str) or not value:
        raise ValueError("Некорректная дата в метаданных.")
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _parse_optional_int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    return None


def _parse_optional_str(value: object) -> str | None:
    return value if isinstance(value, str) and value else None
