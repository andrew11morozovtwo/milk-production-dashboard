from __future__ import annotations

import pytest

from milk_dashboard.yandex_disk import (
    ApiResponse,
    NetworkError,
    RequestTimeoutError,
    YandexDiskClient,
)


class OperationTransport:
    def __init__(self, payloads):
        self.payloads = list(payloads)
        self.calls = []

    def request_json(self, url, *, headers, timeout):
        self.calls.append((url, headers))
        return self.payloads.pop(0)


def operation_response():
    return ApiResponse(
        202,
        {"href": "https://cloud-api.yandex.net/v1/disk/operations/test"},
    )


def test_async_operation_success_is_awaited():
    transport = OperationTransport(
        [{"status": "pending"}, {"status": "success"}]
    )
    client = YandexDiskClient(
        "test-secret",
        transport=transport,
        operation_timeout=5,
        operation_poll_seconds=0,
        sleep=lambda _seconds: None,
    )

    result = client._wait_for_operation(operation_response())

    assert result["status"] == "success"
    assert len(transport.calls) == 2


def test_async_operation_failure_is_reported():
    transport = OperationTransport(
        [{"status": "failed", "error": "DiskQuotaExceeded"}]
    )
    client = YandexDiskClient("test-secret", transport=transport)
    with pytest.raises(NetworkError, match="DiskQuotaExceeded"):
        client._wait_for_operation(operation_response())


def test_async_operation_timeout_is_reported():
    transport = OperationTransport([{"status": "pending"}])
    client = YandexDiskClient(
        "test-secret",
        transport=transport,
        operation_timeout=0,
        sleep=lambda _seconds: None,
    )
    with pytest.raises(RequestTimeoutError, match="ожидания завершения"):
        client._wait_for_operation(operation_response())
