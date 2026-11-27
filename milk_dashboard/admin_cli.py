from __future__ import annotations

import argparse
import getpass
import sys

from .auth import InvalidPasswordError, PasswordNotConfiguredError, PasswordStore
from .config import APP_DATA_DIR, PASSWORD_FILENAME


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Установка или смена локального пароля администратора."
    )
    parser.add_argument("command", choices=("set", "change"))
    args = parser.parse_args(argv)
    store = PasswordStore(APP_DATA_DIR / PASSWORD_FILENAME)

    try:
        if args.command == "set":
            if store.is_configured():
                print("Пароль уже установлен. Используйте команду change.")
                return 2
            password = _read_new_password()
            store.set_password(password)
            print("Пароль администратора установлен.")
            return 0

        if not store.is_configured():
            print("Пароль ещё не установлен. Используйте команду set.")
            return 2
        old_password = getpass.getpass("Текущий пароль: ")
        if not store.verify(old_password):
            print("Неверный текущий пароль.")
            return 3
        password = _read_new_password()
        store.set_password(password)
        print("Пароль администратора изменён.")
        return 0
    except (PasswordNotConfiguredError, InvalidPasswordError, ValueError) as exc:
        print(str(exc))
        return 4
    except (KeyboardInterrupt, EOFError):
        print("\nОперация отменена.")
        return 5


def _read_new_password() -> str:
    password = getpass.getpass("Новый пароль: ")
    confirmation = getpass.getpass("Повторите пароль: ")
    if not password:
        raise ValueError("Пароль не может быть пустым.")
    if password != confirmation:
        raise ValueError("Пароли не совпадают.")
    return password


if __name__ == "__main__":
    raise SystemExit(main())
