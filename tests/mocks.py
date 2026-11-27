from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from pathlib import Path

from milk_dashboard.yandex_disk import (
    DiskResource,
    NetworkError,
    ResourceNotFoundError,
)


class FakeDiskClient:
    """In-memory mock API для административных тестов."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.calls: list[tuple] = []
        self.upload_error: Exception | None = None
        self.copy_error: Exception | None = None
        self.move_error: Exception | None = None
        self.delete_error: Exception | None = None

    def get_resource(self, path, *, expected_type="file"):
        self.calls.append(("get", path))
        if path not in self.files:
            raise ResourceNotFoundError("not found")
        data = self.files[path]
        return DiskResource(
            name=path.rsplit("/", 1)[-1],
            path=path,
            modified=datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc),
            size=len(data),
            md5=hashlib.md5(data).hexdigest(),
            sha256=hashlib.sha256(data).hexdigest(),
            etag=None,
            resource_type="file",
        )

    def download(self, resource, destination):
        self.calls.append(("download", resource.path))
        destination.write_bytes(self.files[resource.path])

    def upload_file(self, local_path, disk_path):
        self.calls.append(("upload", disk_path))
        if self.upload_error:
            raise self.upload_error
        self.files[disk_path] = Path(local_path).read_bytes()
        return self.get_resource(disk_path)

    def copy_resource(self, source_path, destination_path, *, overwrite=False):
        self.calls.append(("copy", source_path, destination_path))
        if self.copy_error:
            raise self.copy_error
        if destination_path in self.files and not overwrite:
            raise NetworkError("destination exists")
        self.files[destination_path] = self.files[source_path]
        return self.get_resource(destination_path)

    def move_resource(self, source_path, destination_path):
        self.calls.append(("move", source_path, destination_path))
        if self.move_error:
            raise self.move_error
        self.files[destination_path] = self.files.pop(source_path)
        return self.get_resource(destination_path)

    def delete_resource(self, disk_path):
        self.calls.append(("delete", disk_path))
        if self.delete_error:
            raise self.delete_error
        if disk_path not in self.files:
            raise ResourceNotFoundError("not found")
        del self.files[disk_path]

    def ensure_folder(self, disk_path):
        self.calls.append(("ensure_folder", disk_path))


class FakeTransport:
    def __init__(
        self,
        *,
        json_payload: dict | None = None,
        download_bytes: bytes = b"",
        json_error: Exception | None = None,
        download_error: Exception | None = None,
    ) -> None:
        self.json_payload = json_payload or {}
        self.download_bytes = download_bytes
        self.json_error = json_error
        self.download_error = download_error
        self.json_calls: list[tuple[str, dict[str, str], float]] = []
        self.download_calls: list[tuple[str, dict[str, str], Path, float]] = []

    def request_json(self, url, *, headers, timeout):
        self.json_calls.append((url, headers, timeout))
        if self.json_error is not None:
            raise self.json_error
        return self.json_payload

    def download(self, url, *, headers, destination, timeout):
        self.download_calls.append((url, headers, destination, timeout))
        if self.download_error is not None:
            raise self.download_error
        destination.write_bytes(self.download_bytes)


def resource_payload(
    *,
    name: str = "Молочное_производство.xlsx",
    sha256: str = "new-hash",
    modified: str = "2026-11-25T10:00:00+03:00",
    href: str = "https://downloader.disk.yandex.net/disk/file",
    size: int = 1234,
) -> dict:
    return {
        "type": "file",
        "name": name,
        "path": "disk:/Молочное производство/Текущие/Молочное_производство.xlsx",
        "modified": modified,
        "size": size,
        "sha256": sha256,
        "href": href,
    }
