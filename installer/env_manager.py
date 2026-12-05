from __future__ import annotations

import secrets
from pathlib import Path
from typing import Any

SECRET_KEYS = ("SECRET_KEY", "ACCESS_SECRET", "REFRESH_SECRET")
MIN_SECRET_LENGTH = 32

REQUIRED_KEYS = (
    "FLASK_ENV",
    "SECRET_KEY",
    "ACCESS_SECRET",
    "REFRESH_SECRET",
    "MYSQL_HOST",
    "MYSQL_PORT",
    "MYSQL_USER",
    "MYSQL_PASSWORD",
    "MYSQL_DB",
    "REDIS_HOST",
    "REDIS_PORT",
    "REDIS_DB",
    "ENABLE_AVATARS",
)

ENV_EXAMPLE_TEMPLATE = """# Режим работы сервера (development / production)
FLASK_ENV=development

# Криптографические ключи (минимум 32 символа для HS256)
SECRET_KEY=
ACCESS_SECRET=
REFRESH_SECRET=

# Подключение к MySQL
MYSQL_HOST=localhost
MYSQL_PORT=3306
MYSQL_USER=root
MYSQL_PASSWORD=
MYSQL_DB=volchat

# Подключение к Redis
REDIS_HOST=localhost
REDIS_PORT=6379
REDIS_DB=0

# Опциональные модули
ENABLE_AVATARS=true
"""


def _parse_env(path: Path) -> dict[str, str]:
    """Читает пары KEY=VALUE из существующего .env, игнорируя комментарии."""
    values: dict[str, str] = {}
    if not path.exists():
        return values

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
            val = val[1:-1]
        values[key] = val
    return values


def _format_value(value: str) -> str:
    """Экранирует значение кавычками, если в нём есть пробелы или символ '#'."""
    if any(ch in value for ch in (" ", "#", '"', "'")):
        escaped = value.replace('"', '\\"')
        return f'"{escaped}"'
    return value


def _is_valid_secret(value: str | None) -> bool:
    """Проверяет, что секретный ключ не является заглушкой и имеет длину >= 32 байт."""
    if not value or len(value) < MIN_SECRET_LENGTH:
        return False
    weak_prefixes = ("ваша_", "другая_", "Volchatus", "changeme")
    return not value.startswith(weak_prefixes)


def _ensure_gitignore(gitignore_path: Path) -> None:
    """Гарантирует, что файл .env добавлен в .gitignore."""
    if not gitignore_path.exists():
        gitignore_path.write_text(".env\nvenv/\n__pycache__/\n", encoding="utf-8")
        return

    content = gitignore_path.read_text(encoding="utf-8")
    lines = {line.strip() for line in content.splitlines()}
    if ".env" not in lines:
        prefix = "" if content.endswith("\n") or not content else "\n"
        gitignore_path.write_text(f"{content}{prefix}.env\n", encoding="utf-8")


def _validate_int_key(values: dict[str, str], key: str, *, min_value: int, max_value: int | None = None) -> None:
    """Проверяет, что целочисленный параметр .env корректен и укладывается в диапазон."""
    raw = values.get(key, "").strip()
    try:
        num = int(raw)
    except ValueError as exc:
        raise ValueError(f"Параметр {key} должен быть целым числом (получено {raw!r}).") from exc
    if num < min_value or (max_value is not None and num > max_value):
        bounds = f"{min_value}..{max_value}" if max_value is not None else f">= {min_value}"
        raise ValueError(f"Параметр {key}={num} вне допустимого диапазона ({bounds}).")


def sync_env_file(
        config: Any,
        *,
        check_only: bool = False,
        env_path: str | Path = ".env",
) -> dict[str, str]:
    """Создаёт или обновляет .env на основе ответов CLI и проверяет его целостность."""
    target = Path(env_path)
    existing = _parse_env(target)

    # В режиме --check только валидируем текущий файл без записи на диск
    if check_only:
        if not target.exists():
            raise ValueError(f"Файл {target} не найден. Запустите установщик без флага --check.")
        missing = [k for k in REQUIRED_KEYS if k not in existing]
        if missing:
            raise ValueError(f"В {target} отсутствуют обязательные ключи: {', '.join(missing)}")
        _validate_int_key(existing, "MYSQL_PORT", min_value=1, max_value=65_535)
        _validate_int_key(existing, "REDIS_PORT", min_value=1, max_value=65_535)
        _validate_int_key(existing, "REDIS_DB", min_value=0)
        weak = [k for k in SECRET_KEYS if not _is_valid_secret(existing.get(k))]
        if weak:
            raise ValueError(f"Слабые или короткие секретные ключи (< 32 символов): {', '.join(weak)}")
        return existing

    # Сохраняем старые валидные ключи или берём новые сгенерированные
    resolved_secrets: dict[str, str] = {}
    for key in SECRET_KEYS:
        old_val = existing.get(key)
        if _is_valid_secret(old_val):
            resolved_secrets[key] = old_val  # type: ignore[assignment]
        else:
            fallback = secrets.token_urlsafe(48)
            resolved_secrets[key] = getattr(config, key.lower(), fallback)

    merged: dict[str, str] = {
        "FLASK_ENV": str(config.flask_env),
        "SECRET_KEY": resolved_secrets["SECRET_KEY"],
        "ACCESS_SECRET": resolved_secrets["ACCESS_SECRET"],
        "REFRESH_SECRET": resolved_secrets["REFRESH_SECRET"],
        "MYSQL_HOST": str(config.mysql_host),
        "MYSQL_PORT": str(config.mysql_port),
        "MYSQL_USER": str(config.mysql_user),
        "MYSQL_PASSWORD": str(config.mysql_password),
        "MYSQL_DB": str(config.mysql_db),
        "REDIS_HOST": str(config.redis_host),
        "REDIS_PORT": str(config.redis_port),
        "REDIS_DB": str(config.redis_db),
        "ENABLE_AVATARS": "true" if config.enable_avatars else "false",
    }

    # Дописываем нестандартные ключи, если пользователь добавлял их вручную
    extra_keys = {k: v for k, v in existing.items() if k not in merged}

    lines = [
        "# Конфигурация сервера Volchat (сгенерировано install.py)",
        f"FLASK_ENV={_format_value(merged['FLASK_ENV'])}",
        "",
        "# Секретные ключи для Flask и JWT (минимум 32 символа)",
        f"SECRET_KEY={_format_value(merged['SECRET_KEY'])}",
        f"ACCESS_SECRET={_format_value(merged['ACCESS_SECRET'])}",
        f"REFRESH_SECRET={_format_value(merged['REFRESH_SECRET'])}",
        "",
        "# База данных MySQL",
        f"MYSQL_HOST={_format_value(merged['MYSQL_HOST'])}",
        f"MYSQL_PORT={_format_value(merged['MYSQL_PORT'])}",
        f"MYSQL_USER={_format_value(merged['MYSQL_USER'])}",
        f"MYSQL_PASSWORD={_format_value(merged['MYSQL_PASSWORD'])}",
        f"MYSQL_DB={_format_value(merged['MYSQL_DB'])}",
        "",
        "# Сервер Redis (хранение nonce и брокер сокетов)",
        f"REDIS_HOST={_format_value(merged['REDIS_HOST'])}",
        f"REDIS_PORT={_format_value(merged['REDIS_PORT'])}",
        f"REDIS_DB={_format_value(merged['REDIS_DB'])}",
        "",
        "# Опциональные модули",
        f"ENABLE_AVATARS={_format_value(merged['ENABLE_AVATARS'])}",
    ]

    if extra_keys:
        lines.extend(["", "# Пользовательские переменные"])
        for k, v in extra_keys.items():
            lines.append(f"{k}={_format_value(v)}")

    target.write_text("\n".join(lines) + "\n", encoding="utf-8")

    # Создаём .env.example рядом, если его ещё нет
    example_path = target.parent / ".env.example"
    if not example_path.exists():
        example_path.write_text(ENV_EXAMPLE_TEMPLATE, encoding="utf-8")

    _ensure_gitignore(target.parent / ".gitignore")
    return merged