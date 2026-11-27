from __future__ import annotations

from urllib.parse import urlsplit
from urllib.request import Request

import pytest

from milk_dashboard.yandex_disk import (
    AuthenticationError,
    NetworkError,
    RequestTimeoutError,
    ResourceNotFoundError,
    YandexDiskClient,
    _SafeRedirectHandler,
)
from tests.mocks import FakeTransport, resource_payload
from milk_dashboard.yandex_disk import HttpError, TransportTimeout


def test_get_resource_and_download_with_oauth(tmp_path):
    payload = resource_payload()
    transport = FakeTransport(json_payload=payload, download_bytes=b"excel-bytes")
    client = YandexDiskClient("test-secret", transport=transport, timeout=5)

    resource = client.get_resource("disk:/Молочное производство/Текущие/Молочное_производство.xlsx")
    destination = tmp_path / "download.xlsx"
    client.download(resource, destination)

    assert resource.name == "Молочное_производство.xlsx"
    assert resource.sha256 == "new-hash"
    assert destination.read_bytes() == b"excel-bytes"
    assert transport.json_calls[0][1]["Authorization"] == "OAuth test-secret"
    assert any("/resources/download" in call[0] for call in transport.json_calls)
    assert "Authorization" not in transport.download_calls[0][1]


@pytest.mark.parametrize(
    ("status", "expected_error"),
    [
        (401, AuthenticationError),
        (403, AuthenticationError),
        (404, ResourceNotFoundError),
        (429, NetworkError),
        (500, NetworkError),
    ],
)
def test_http_errors_are_mapped(status, expected_error):
    transport = FakeTransport(json_error=HttpError(status))
    client = YandexDiskClient("test-secret", transport=transport)
    with pytest.raises(expected_error) as error:
        client.get_resource("disk:/file.xlsx")
    assert "test-secret" not in str(error.value)


def test_forbidden_with_insufficient_scope_has_actionable_message():
    transport = FakeTransport(
        json_error=HttpError(
            403,
            api_message="Доступ запрещён. Возможно, у приложения недостаточно прав.",
        )
    )
    client = YandexDiskClient("test-secret", transport=transport)
    with pytest.raises(AuthenticationError, match="недостаточно прав"):
        client.get_resource("disk:/file.xlsx")


def test_timeout_is_mapped():
    transport = FakeTransport(json_error=TransportTimeout())
    client = YandexDiskClient("test-secret", transport=transport)
    with pytest.raises(RequestTimeoutError):
        client.get_resource("disk:/file.xlsx")


def test_untrusted_download_address_is_rejected(tmp_path):
    transport = FakeTransport(
        json_payload=resource_payload(href="https://example.com/file.xlsx"),
        download_bytes=b"excel-bytes",
    )
    client = YandexDiskClient("test-secret", transport=transport)
    with pytest.raises(NetworkError, match="Недопустимый адрес"):
        resource = client.get_resource("disk:/file.xlsx")
        client.download(resource, tmp_path / "download.xlsx")
    assert transport.download_calls == []


@pytest.mark.parametrize(
    "host",
    [
        "downloader.disk.yandex.ru",
        "downloader.dst.yandex.ru",
        "downloader.disk.yandex.net",
        "downloader.disk.yandex.com",
    ],
)
def test_allowed_yandex_download_hosts(tmp_path, host):
    href = f"https://{host}/file"
    transport = FakeTransport(
        json_payload=resource_payload(href=href),
        download_bytes=b"excel-bytes",
    )
    client = YandexDiskClient("test-secret", transport=transport)
    resource = client.get_resource("disk:/file.xlsx")

    client.download(resource, tmp_path / "download.xlsx")

    assert (tmp_path / "download.xlsx").read_bytes() == b"excel-bytes"


@pytest.mark.parametrize(
    "url",
    [
        "http://downloader.disk.yandex.ru/file?token=test-secret",
        "https://evil-yandex.ru/file?token=test-secret",
        "https://yandex.ru.evil.com/file?token=test-secret",
        "https://user:pass@downloader.disk.yandex.ru/file?token=test-secret",
        "https://127.0.0.1/file?token=test-secret",
        "https://[::1]/file?token=test-secret",
        "https://yandex.ru/file?token=test-secret",
    ],
)
def test_rejected_download_addresses_expose_only_scheme_and_host(
    tmp_path, url, caplog
):
    transport = FakeTransport(
        json_payload=resource_payload(href=url),
        download_bytes=b"must-not-download",
    )
    client = YandexDiskClient("test-secret", transport=transport)
    resource = client.get_resource("disk:/file.xlsx")

    with pytest.raises(NetworkError) as error:
        client.download(resource, tmp_path / "download.xlsx")

    message = str(error.value)
    parsed = urlsplit(url)
    assert parsed.scheme in message
    assert parsed.hostname in message
    assert url not in message
    assert "test-secret" not in message
    assert "test-secret" not in caplog.text
    assert transport.download_calls == []


def test_redirect_limit_and_authorization_stripping():
    handler = _SafeRedirectHandler()
    request = Request(
        "https://cloud-api.yandex.net/v1/disk/resources",
        headers={"Authorization": "OAuth test-secret"},
    )

    for index in range(5):
        redirected = handler.redirect_request(
            request,
            None,
            302,
            "Found",
            {},
            f"https://downloader.disk.yandex.ru/{index}",
        )
        assert redirected is not None
        assert not redirected.has_header("Authorization")

    with pytest.raises(NetworkError, match="Слишком много перенаправлений"):
        handler.redirect_request(
            request,
            None,
            302,
            "Found",
            {},
            "https://downloader.disk.yandex.ru/too-many",
        )
