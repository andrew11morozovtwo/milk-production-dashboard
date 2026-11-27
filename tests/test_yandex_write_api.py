from __future__ import annotations

from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from milk_dashboard.yandex_disk import ApiResponse, YandexDiskClient


class WriteTransport:
    def __init__(self):
        self.json_calls = []
        self.mutations = []
        self.uploads = []

    def request_json(self, url, *, headers, timeout):
        self.json_calls.append((url, headers))
        if "/resources/upload" in url:
            return {"href": "https://uploader.dst.yandex.ru/upload-target"}
        return {
            "type": "file",
            "name": "file.xlsx",
            "path": "disk:/file.xlsx",
            "size": 4,
            "sha256": "hash",
        }

    def mutate_json(self, url, *, method, params, headers, timeout):
        self.mutations.append((url, method, params, headers))
        return ApiResponse(201, {})

    def upload(self, url, *, source, headers, timeout):
        self.uploads.append((url, source.read_bytes(), headers))
        return 201


def test_upload_uses_separate_href_without_oauth(tmp_path):
    source = tmp_path / "file.xlsx"
    source.write_bytes(b"data")
    transport = WriteTransport()
    client = YandexDiskClient("test-secret", transport=transport)

    resource = client.upload_file(source, "disk:/file.xlsx")

    assert resource.name == "file.xlsx"
    assert transport.uploads[0][1] == b"data"
    assert "Authorization" not in transport.uploads[0][2]
    assert transport.json_calls[0][1]["Authorization"] == "OAuth test-secret"


def test_copy_move_delete_use_expected_api_parameters():
    transport = WriteTransport()
    client = YandexDiskClient("test-secret", transport=transport)

    client.copy_resource("disk:/old.xlsx", "disk:/archive/old.xlsx")
    client.move_resource("disk:/temp/new.xlsx", "disk:/current.xlsx")
    client.delete_resource("disk:/temp/new.xlsx")

    assert transport.mutations[0][0].endswith("/resources/copy")
    assert transport.mutations[0][1] == "POST"
    assert transport.mutations[0][2]["url"] == "disk:/old.xlsx"
    assert transport.mutations[1][0].endswith("/resources/move")
    assert transport.mutations[1][2]["overwrite"] == "true"
    assert transport.mutations[2][0].endswith("/resources")
    assert transport.mutations[2][1] == "DELETE"


def test_upload_link_request_encodes_path():
    transport = WriteTransport()
    client = YandexDiskClient("test-secret", transport=transport)
    source = Path(__file__)
    client.upload_file(source, "disk:/Папка с пробелом/файл.xlsx")
    query = parse_qs(urlsplit(transport.json_calls[0][0]).query)
    assert query["path"] == ["disk:/Папка с пробелом/файл.xlsx"]
