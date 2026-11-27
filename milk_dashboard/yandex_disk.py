from __future__ import annotations

import ipaddress
import json
import socket
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .config import (
    OPERATION_POLL_SECONDS,
    OPERATION_TIMEOUT_SECONDS,
    YANDEX_API_URL,
    YANDEX_COPY_API_URL,
    YANDEX_DOWNLOAD_API_URL,
    YANDEX_MOVE_API_URL,
    YANDEX_UPLOAD_API_URL,
)

ALLOWED_DOWNLOAD_HOST_SUFFIXES = (".yandex.ru", ".yandex.net", ".yandex.com")
API_HOST = "cloud-api.yandex.net"
MAX_REDIRECTS = 5


class YandexDiskError(Exception):
    """Безопасная для пользователя ошибка Яндекс Диска."""


class AuthenticationError(YandexDiskError):
    pass


class ResourceNotFoundError(YandexDiskError):
    pass


class RequestTimeoutError(YandexDiskError):
    pass


class NetworkError(YandexDiskError):
    pass


class InvalidResponseError(YandexDiskError):
    pass


class HttpError(Exception):
    def __init__(
        self,
        status_code: int,
        reason: str = "",
        api_message: str | None = None,
    ) -> None:
        super().__init__(reason)
        self.status_code = status_code
        self.reason = reason
        self.api_message = api_message


class TransportError(Exception):
    pass


class TransportTimeout(Exception):
    pass


class HttpTransport(Protocol):
    def request_json(
        self,
        url: str,
        *,
        headers: dict[str, str],
        timeout: float,
    ) -> dict[str, Any]:
        ...

    def download(
        self,
        url: str,
        *,
        headers: dict[str, str],
        destination: Path,
        timeout: float,
    ) -> None:
        ...

    def mutate_json(
        self,
        url: str,
        *,
        method: str,
        params: dict[str, str],
        headers: dict[str, str],
        timeout: float,
    ) -> "ApiResponse":
        ...

    def upload(
        self,
        url: str,
        *,
        source: Path,
        headers: dict[str, str],
        timeout: float,
    ) -> int:
        ...


@dataclass(frozen=True, slots=True)
class ApiResponse:
    status: int
    payload: dict[str, Any]


@dataclass(frozen=True, slots=True)
class DiskResource:
    name: str
    path: str
    modified: datetime | None
    size: int | None
    md5: str | None
    sha256: str | None
    etag: str | None
    resource_type: str = "file"

    def fingerprint(self) -> tuple[object, ...]:
        if self.sha256:
            return ("sha256", self.sha256)
        if self.md5:
            return ("md5", self.md5)
        if self.etag:
            return ("etag", self.etag)
        return ("modified+size", self.modified, self.size, self.name)


class _SafeRedirectHandler(HTTPRedirectHandler):
    max_redirections = MAX_REDIRECTS

    def __init__(self) -> None:
        self._redirect_count = 0

    def reset(self) -> None:
        self._redirect_count = 0

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if self._redirect_count >= self.max_redirections:
            raise NetworkError("Слишком много перенаправлений при загрузке файла.")
        _validate_download_url(newurl)
        self._redirect_count += 1
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if redirected is not None:
            host = urlsplit(newurl).hostname or ""
            if host.lower() != API_HOST:
                redirected.remove_header("Authorization")
        return redirected


class UrllibHttpTransport:
    """HTTP-транспорт только для разрешённых адресов Яндекс Диска."""

    def __init__(self) -> None:
        self._redirect_handler = _SafeRedirectHandler()
        self._opener = build_opener(self._redirect_handler)

    def request_json(
        self,
        url: str,
        *,
        headers: dict[str, str],
        timeout: float,
    ) -> dict[str, Any]:
        _validate_api_url(url)
        request = Request(url, headers=headers, method="GET")
        self._redirect_handler.reset()
        try:
            with self._opener.open(request, timeout=timeout) as response:
                raw = response.read(1024 * 1024 + 1)
        except HTTPError as exc:
            raise _http_error_from_exception(exc) from exc
        except (TimeoutError, socket.timeout) as exc:
            raise TransportTimeout() from exc
        except URLError as exc:
            if isinstance(exc.reason, (TimeoutError, socket.timeout)):
                raise TransportTimeout() from exc
            raise TransportError() from exc
        except OSError as exc:
            raise TransportError() from exc

        if len(raw) > 1024 * 1024:
            raise InvalidResponseError("Ответ Яндекс Диска слишком большой.")
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise InvalidResponseError("Яндекс Диск вернул некорректный ответ.") from exc
        if not isinstance(payload, dict):
            raise InvalidResponseError("Яндекс Диск вернул некорректный ответ.")
        return payload

    def download(
        self,
        url: str,
        *,
        headers: dict[str, str],
        destination: Path,
        timeout: float,
    ) -> None:
        _validate_download_url(url)
        request = Request(url, headers=headers, method="GET")
        self._redirect_handler.reset()
        try:
            with self._opener.open(request, timeout=timeout) as response:
                with destination.open("wb") as output:
                    while True:
                        chunk = response.read(1024 * 256)
                        if not chunk:
                            break
                        output.write(chunk)
        except HTTPError as exc:
            raise _http_error_from_exception(exc) from exc
        except (TimeoutError, socket.timeout) as exc:
            raise TransportTimeout() from exc
        except URLError as exc:
            if isinstance(exc.reason, (TimeoutError, socket.timeout)):
                raise TransportTimeout() from exc
            raise TransportError() from exc
        except OSError as exc:
            raise TransportError() from exc

    def mutate_json(
        self,
        url: str,
        *,
        method: str,
        params: dict[str, str],
        headers: dict[str, str],
        timeout: float,
    ) -> ApiResponse:
        _validate_api_url(url)
        full_url = f"{url}?{urlencode(params)}" if params else url
        request = Request(full_url, headers=headers, method=method)
        self._redirect_handler.reset()
        try:
            with self._opener.open(request, timeout=timeout) as response:
                status = response.status
                raw = response.read(1024 * 1024 + 1)
        except HTTPError as exc:
            raise _http_error_from_exception(exc) from exc
        except (TimeoutError, socket.timeout) as exc:
            raise TransportTimeout() from exc
        except URLError as exc:
            if isinstance(exc.reason, (TimeoutError, socket.timeout)):
                raise TransportTimeout() from exc
            raise TransportError() from exc
        except OSError as exc:
            raise TransportError() from exc
        if len(raw) > 1024 * 1024:
            raise InvalidResponseError("Ответ Яндекс Диска слишком большой.")
        try:
            payload = json.loads(raw.decode("utf-8")) if raw else {}
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise InvalidResponseError("Яндекс Диск вернул некорректный ответ.") from exc
        if not isinstance(payload, dict):
            raise InvalidResponseError("Яндекс Диск вернул некорректный ответ.")
        return ApiResponse(status, payload)

    def upload(
        self,
        url: str,
        *,
        source: Path,
        headers: dict[str, str],
        timeout: float,
    ) -> int:
        _validate_download_url(url)
        request = Request(url, headers=headers, method="PUT")
        self._redirect_handler.reset()
        try:
            with source.open("rb") as input_file:
                with self._opener.open(
                    request, data=input_file, timeout=timeout
                ) as response:
                    response.read()
                    return response.status
        except HTTPError as exc:
            raise _http_error_from_exception(exc) from exc
        except (TimeoutError, socket.timeout) as exc:
            raise TransportTimeout() from exc
        except URLError as exc:
            if isinstance(exc.reason, (TimeoutError, socket.timeout)):
                raise TransportTimeout() from exc
            raise TransportError() from exc
        except OSError as exc:
            raise TransportError() from exc


class YandexDiskClient:
    """Клиент чтения одного постоянного ресурса Яндекс Диска."""

    def __init__(
        self,
        token: str,
        *,
        transport: HttpTransport | None = None,
        timeout: float = 30.0,
        api_url: str = YANDEX_API_URL,
        download_api_url: str = YANDEX_DOWNLOAD_API_URL,
        upload_api_url: str = YANDEX_UPLOAD_API_URL,
        copy_api_url: str = YANDEX_COPY_API_URL,
        move_api_url: str = YANDEX_MOVE_API_URL,
        operation_timeout: float = OPERATION_TIMEOUT_SECONDS,
        operation_poll_seconds: float = OPERATION_POLL_SECONDS,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if not token or not token.strip():
            raise ValueError("OAuth-токен Яндекс Диска не задан.")
        self._token = token.strip()
        self._transport = transport or UrllibHttpTransport()
        self._timeout = timeout
        self._api_url = api_url
        self._download_api_url = download_api_url
        self._upload_api_url = upload_api_url
        self._copy_api_url = copy_api_url
        self._move_api_url = move_api_url
        self._operation_timeout = operation_timeout
        self._operation_poll_seconds = operation_poll_seconds
        self._sleep = sleep

    def get_resource(
        self,
        disk_path: str,
        *,
        expected_type: str | None = "file",
    ) -> DiskResource:
        payload = self._request_json(
            self._api_url,
            disk_path,
            context="Не удалось получить сведения о файле на Яндекс Диске.",
        )
        resource_type = payload.get("type")
        if expected_type is not None and resource_type != expected_type:
            raise ResourceNotFoundError(
                "По указанному пути на Яндекс Диске нет нужного ресурса."
            )
        name = payload.get("name")
        path = payload.get("path")
        if not isinstance(name, str) or not name:
            raise InvalidResponseError("Яндекс Диск не вернул имя файла.")
        if not isinstance(path, str) or not path:
            path = disk_path

        return DiskResource(
            name=name,
            path=path,
            modified=_parse_datetime(payload.get("modified")),
            size=_parse_optional_int(payload.get("size")),
            md5=_parse_optional_str(payload.get("md5")),
            sha256=_parse_optional_str(payload.get("sha256")),
            etag=_parse_optional_str(payload.get("etag")),
            resource_type=resource_type if isinstance(resource_type, str) else "file",
        )

    def get_download_href(self, disk_path: str) -> str:
        payload = self._request_json(
            self._download_api_url,
            disk_path,
            context="Не удалось получить ссылку для скачивания с Яндекс Диска.",
        )
        href = payload.get("href")
        if not isinstance(href, str) or not href:
            raise InvalidResponseError("Яндекс Диск не вернул ссылку для скачивания.")
        _validate_download_url(href)
        return href

    def download(self, resource: DiskResource, destination: Path) -> None:
        href = self.get_download_href(resource.path)
        try:
            self._transport.download(
                href,
                headers={"Accept": "application/octet-stream"},
                destination=destination,
                timeout=self._timeout,
            )
        except HttpError as exc:
            raise _map_http_error(exc) from exc
        except TransportTimeout as exc:
            raise RequestTimeoutError(
                "Превышено время ожидания скачивания файла с Яндекс Диска."
            ) from exc
        except TransportError as exc:
            raise NetworkError(
                "Ошибка сети при скачивании файла с Яндекс Диска. "
                "Повторите попытку."
            ) from exc
        except YandexDiskError:
            raise
        except Exception as exc:
            raise NetworkError("Не удалось скачать файл с Яндекс Диска.") from exc

    def upload_file(self, local_path: Path, disk_path: str) -> DiskResource:
        href = self._request_json(
            self._upload_api_url,
            disk_path,
            context="Не удалось получить ссылку для загрузки на Яндекс Диск.",
        ).get("href")
        if not isinstance(href, str) or not href:
            raise InvalidResponseError("Яндекс Диск не вернул ссылку для загрузки.")
        _validate_download_url(href)
        try:
            upload_status = self._transport.upload(
                href,
                source=local_path,
                headers={"Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"},
                timeout=self._timeout,
            )
        except HttpError as exc:
            raise _map_http_error(exc) from exc
        except TransportTimeout as exc:
            raise RequestTimeoutError("Превышено время ожидания загрузки файла.") from exc
        except TransportError as exc:
            raise NetworkError("Ошибка сети при загрузке файла на Яндекс Диск.") from exc
        except YandexDiskError:
            raise
        except Exception as exc:
            raise NetworkError("Не удалось загрузить файл на Яндекс Диск.") from exc
        if upload_status == 202:
            deadline = time.monotonic() + self._operation_timeout
            while True:
                try:
                    return self.get_resource(disk_path)
                except ResourceNotFoundError:
                    if time.monotonic() >= deadline:
                        raise RequestTimeoutError(
                            "Превышено время ожидания появления файла на Диске."
                        )
                    self._sleep(self._operation_poll_seconds)
        return self.get_resource(disk_path)

    def copy_resource(
        self,
        source_path: str,
        destination_path: str,
        *,
        overwrite: bool = False,
    ) -> DiskResource:
        response = self._mutate(
            "POST",
            self._copy_api_url,
            {
                "path": destination_path,
                "url": source_path,
                "overwrite": "true" if overwrite else "false",
            },
            context="Не удалось создать архивную копию на Яндекс Диске.",
        )
        self._wait_for_operation(response)
        return self.get_resource(destination_path)

    def move_resource(self, source_path: str, destination_path: str) -> DiskResource:
        response = self._mutate(
            "POST",
            self._move_api_url,
            {"path": destination_path, "url": source_path, "overwrite": "true"},
            context="Не удалось заменить рабочий файл на Яндекс Диске.",
        )
        self._wait_for_operation(response)
        return self.get_resource(destination_path)

    def delete_resource(self, disk_path: str) -> None:
        response = self._mutate(
            "DELETE",
            self._api_url,
            {"path": disk_path, "permanently": "false"},
            context="Не удалось удалить временный файл на Яндекс Диске.",
        )
        self._wait_for_operation(response)

    def ensure_folder(self, disk_path: str) -> None:
        normalized = disk_path.rstrip("/")
        if normalized in ("disk:", "disk:/", ""):
            return
        try:
            self.get_resource(normalized, expected_type="dir")
            return
        except ResourceNotFoundError:
            pass
        parent = normalized.rsplit("/", 1)[0]
        if not parent:
            parent = "disk:/"
        self.ensure_folder(parent)
        response = self._mutate(
            "PUT",
            self._api_url,
            {"path": normalized},
            context="Не удалось создать папку на Яндекс Диске.",
        )
        if response.status not in (201, 409):
            self._wait_for_operation(response)
        self.get_resource(normalized, expected_type="dir")

    def _mutate(
        self,
        method: str,
        endpoint: str,
        params: dict[str, str],
        *,
        context: str,
    ) -> ApiResponse:
        try:
            return self._transport.mutate_json(
                endpoint,
                method=method,
                params=params,
                headers={
                    "Authorization": f"OAuth {self._token}",
                    "Accept": "application/json",
                },
                timeout=self._timeout,
            )
        except HttpError as exc:
            raise _map_http_error(exc) from exc
        except TransportTimeout as exc:
            raise RequestTimeoutError("Превышено время ожидания ответа Яндекс Диска.") from exc
        except TransportError as exc:
            raise NetworkError("Ошибка сети при обращении к Яндекс Диску.") from exc
        except YandexDiskError:
            raise
        except Exception as exc:
            raise NetworkError(context) from exc

    def _wait_for_operation(self, response: ApiResponse) -> dict[str, Any]:
        if response.status != 202:
            if response.status >= 400:
                raise NetworkError("Яндекс Диск отклонил операцию.")
            return response.payload
        href = response.payload.get("href")
        if not isinstance(href, str) or not href:
            raise InvalidResponseError("Яндекс Диск не вернул ссылку операции.")
        _validate_api_url(href)
        deadline = time.monotonic() + self._operation_timeout
        while True:
            payload = self._request_url(
                href,
                context="Не удалось проверить операцию Яндекс Диска.",
            )
            status = payload.get("status")
            if status == "success":
                return payload
            if status == "failed":
                reason = payload.get("error") or payload.get("message") or "неизвестная ошибка"
                raise NetworkError(f"Операция Яндекс Диска завершилась ошибкой: {reason}")
            if time.monotonic() >= deadline:
                raise RequestTimeoutError(
                    "Превышено время ожидания завершения операции Яндекс Диска."
                )
            self._sleep(self._operation_poll_seconds)

    def _request_json(
        self,
        endpoint: str,
        disk_path: str,
        *,
        context: str,
    ) -> dict[str, Any]:
        url = f"{endpoint}?{urlencode({'path': disk_path})}"
        return self._request_url(url, context=context)

    def _request_url(self, url: str, *, context: str) -> dict[str, Any]:
        _validate_api_url(url)
        try:
            return self._transport.request_json(
                url,
                headers={
                    "Authorization": f"OAuth {self._token}",
                    "Accept": "application/json",
                },
                timeout=self._timeout,
            )
        except HttpError as exc:
            raise _map_http_error(exc) from exc
        except TransportTimeout as exc:
            raise RequestTimeoutError(
                "Превышено время ожидания ответа Яндекс Диска."
            ) from exc
        except TransportError as exc:
            raise NetworkError(
                "Ошибка сети при обращении к Яндекс Диску. "
                "Проверьте подключение и повторите попытку."
            ) from exc
        except YandexDiskError:
            raise
        except Exception as exc:
            raise NetworkError(context) from exc


def _http_error_from_exception(error: HTTPError) -> HttpError:
    api_message: str | None = None
    try:
        raw = error.read(64 * 1024)
        payload = json.loads(raw.decode("utf-8"))
        message = payload.get("message") if isinstance(payload, dict) else None
        if isinstance(message, str) and 0 < len(message) <= 500:
            api_message = message
    except Exception:
        pass
    finally:
        error.close()
    return HttpError(error.code, error.reason, api_message)


def _map_http_error(error: HttpError) -> YandexDiskError:
    if error.status_code == 401:
        return AuthenticationError("OAuth-токен Яндекс Диска неверный или отозван.")
    if error.status_code == 403:
        if error.api_message and "прав" in error.api_message.lower():
            return AuthenticationError(
                "Яндекс Диск запретил доступ: у OAuth-приложения недостаточно прав. "
                "Выдайте новый токен с правом чтения Диска "
                "(scope cloud_api:disk.read)."
            )
        return AuthenticationError("Нет доступа к указанному файлу на Яндекс Диске.")
    if error.status_code == 404:
        return ResourceNotFoundError(
            "Файл не найден на Яндекс Диске по указанному пути."
        )
    if error.status_code == 429:
        return NetworkError(
            "Слишком много запросов к Яндекс Диску. Повторите попытку позже."
        )
    if error.status_code >= 500:
        return NetworkError("Яндекс Диск временно недоступен. Повторите попытку позже.")
    return NetworkError(
        "Яндекс Диск отклонил запрос. Проверьте путь к файлу в конфигурации."
    )


def _parse_datetime(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed


def _parse_optional_int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            return None
    return None


def _parse_optional_str(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _validate_api_url(url: str) -> None:
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.hostname != API_HOST:
        raise NetworkError("Недопустимый адрес API Яндекс Диска.")


def _validate_download_url(url: str) -> None:
    if _is_allowed_url(url):
        return
    scheme, host = _safe_scheme_and_host(url)
    raise NetworkError(
        f"Недопустимый адрес загрузки: схема={scheme}, хост={host}."
    )


def _is_allowed_url(url: str) -> bool:
    try:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").lower()
    except ValueError:
        return False
    if parsed.scheme != "https" or not host:
        return False
    if parsed.username is not None or parsed.password is not None:
        return False
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        return False
    return host.endswith(ALLOWED_DOWNLOAD_HOST_SUFFIXES)


def _safe_scheme_and_host(url: str) -> tuple[str, str]:
    try:
        parsed = urlsplit(url)
        return parsed.scheme or "—", parsed.hostname or "—"
    except ValueError:
        return "—", "—"
