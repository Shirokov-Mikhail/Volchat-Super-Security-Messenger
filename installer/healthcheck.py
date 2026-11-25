from __future__ import annotations

import socket
from typing import Any


def check_mysql(config: Any, *, timeout: float = 3.0) -> str | None:
    """Проверяет сетевую доступность MySQL и (если доступен драйвер) авторизацию."""
    host = str(config.mysql_host)
    port = int(config.mysql_port)

    try:
        with socket.create_connection((host, port), timeout=timeout):
            pass
    except OSError as exc:
        return (
            f"MySQL недоступен на {host}:{port} ({exc}). "
            "Убедитесь, что служба MySQL запущена."
        )

    # Если скрипт запущен внутри venv с установленным mysqlclient, проверим и пароль
    try:
        import MySQLdb  # type: ignore[import-untyped]
    except ImportError:
        return None

    try:
        conn = MySQLdb.connect(
            host=host,
            port=port,
            user=str(config.mysql_user),
            passwd=str(config.mysql_password),
            connect_timeout=int(timeout),
        )
        conn.close()
    except Exception as exc:
        return f"Не удалось авторизоваться в MySQL ({config.mysql_user}@{host}:{port}): {exc}"

    return None


def check_redis(config: Any, *, timeout: float = 3.0) -> str | None:
    """Проверяет доступность Redis через команду PING по протоколу RESP."""
    host = str(config.redis_host)
    port = int(config.redis_port)

    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            sock.sendall(b"*1\r\n$4\r\nPING\r\n")
            response = sock.recv(64)
            if not response.startswith(b"+PONG"):
                return f"Redis на {host}:{port} вернул неожиданный ответ: {response!r}"
    except OSError as exc:
        return (
            f"Redis недоступен на {host}:{port} ({exc}). "
            "Запустите redis-server (или контейнер Redis), иначе регистрация и вход не сработают."
        )

    return None


def check_services(config: Any) -> list[str]:
    """Запускает проверку всех внешних сервисов и возвращает список ошибок."""
    errors: list[str] = []

    mysql_err = check_mysql(config)
    if mysql_err:
        errors.append(mysql_err)

    redis_err = check_redis(config)
    if redis_err:
        errors.append(redis_err)

    return errors