from __future__ import annotations

import argparse
import getpass
import os
import secrets
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from installer.deps_manager import install_packages
from installer.env_manager import sync_env_file
from installer.healthcheck import check_services


# =============================================================================
# 1. ЦВЕТНОЙ ВЫВОД В ТЕРМИНАЛ (БЕЗ ВНЕШНИХ ЗАВИСИМОСТЕЙ)
# =============================================================================
class Term:
    """ANSI-цвета с поддержкой Windows и отключением при перенаправлении в файл."""

    ENABLED = sys.stdout.isatty() and os.getenv("NO_COLOR") is None

    RESET = "\033[0m" if ENABLED else ""
    BOLD = "\033[1m" if ENABLED else ""
    DIM = "\033[2m" if ENABLED else ""

    RED = "\033[91m" if ENABLED else ""
    GREEN = "\033[92m" if ENABLED else ""
    YELLOW = "\033[93m" if ENABLED else ""
    CYAN = "\033[96m" if ENABLED else ""

    @classmethod
    def init_windows(cls) -> None:
        if os.name == "nt" and cls.ENABLED:
            os.system("")

    @classmethod
    def step(cls, num: int, total: int, title: str) -> None:
        print(f"\n{cls.CYAN}{cls.BOLD}[{num}/{total}] {title}{cls.RESET}")

    @classmethod
    def ok(cls, msg: str) -> None:
        print(f"  {cls.GREEN}✔{cls.RESET} {msg}")

    @classmethod
    def warn(cls, msg: str) -> None:
        print(f"  {cls.YELLOW}⚠{cls.RESET} {msg}")

    @classmethod
    def err(cls, msg: str) -> None:
        print(f"  {cls.RED}✖ {msg}{cls.RESET}", file=sys.stderr)


# =============================================================================
# 2. ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ВВОДА И ЧТЕНИЯ ТЕКУЩЕГО .ENV
# =============================================================================
def _load_existing_defaults(env_path: str | Path = ".env") -> dict[str, str]:
    """Читает текущие значения из .env, чтобы подставлять их как значения по умолчанию."""
    path = Path(env_path)
    data: dict[str, str] = {}
    if not path.exists():
        return data

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
            val = val[1:-1]
        data[key.strip()] = val
    return data


def _resolve_existing_venv_python() -> str:
    """Возвращает путь к Python внутри venv, если окружение уже создано, иначе sys.executable."""
    candidate = (
        Path("venv") / "Scripts" / "python.exe"
        if os.name == "nt"
        else Path("venv") / "bin" / "python"
    )
    return str(candidate) if candidate.exists() else sys.executable


def ask_text(prompt: str, default: str, *, auto: bool = False) -> str:
    if auto:
        return default
    raw = input(f"  {Term.BOLD}?{Term.RESET} {prompt} {Term.DIM}[{default}]{Term.RESET}: ").strip()
    return raw if raw else default


def ask_port(prompt: str, default: int, *, auto: bool = False) -> int:
    if auto:
        return default
    while True:
        raw = input(f"  {Term.BOLD}?{Term.RESET} {prompt} {Term.DIM}[{default}]{Term.RESET}: ").strip()
        if not raw:
            return default
        if raw.isdigit() and 1 <= int(raw) <= 65_535:
            return int(raw)
        Term.warn("Введите корректный номер порта от 1 до 65535.")


def ask_secret(prompt: str, default: str = "", *, auto: bool = False) -> str:
    if auto:
        return default
    hint = "оставить текущий" if default else "пусто"
    raw = getpass.getpass(f"  {Term.BOLD}?{Term.RESET} {prompt} {Term.DIM}[{hint}]{Term.RESET}: ")
    return raw if raw else default


def ask_bool(prompt: str, default: bool = True, *, auto: bool = False) -> bool:
    if auto:
        return default
    hint = "Y/n" if default else "y/N"
    raw = input(f"  {Term.BOLD}?{Term.RESET} {prompt} {Term.DIM}[{hint}]{Term.RESET}: ").strip().lower()
    if not raw:
        return default
    return raw in ("y", "yes", "д", "да")


# =============================================================================
# 3. МОДЕЛЬ КОНФИГУРАЦИИ И CLI-АРГУМЕНТЫ
# =============================================================================
@dataclass(slots=True)
class InstallerConfig:
    flask_env: str
    mysql_host: str
    mysql_port: int
    mysql_user: str
    mysql_password: str
    mysql_db: str
    redis_host: str
    redis_port: int
    redis_db: int
    enable_avatars: bool
    secret_key: str
    access_secret: str
    refresh_secret: str


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="install.py",
        description="Установщик сервера Volchat: настройка .env, зависимостей и БД",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Примеры запуска:\n"
            "  python install.py              Интерактивная установка\n"
            "  python install.py --auto       Быстрая установка со значениями по умолчанию\n"
            "  python install.py --check      Только проверка конфигурации и сервисов\n"
            "  python install.py --reset-db   Полная пересборка таблиц БД с нуля"
        ),
    )
    parser.add_argument("--auto", action="store_true", help="Не задавать вопросы, взять значения по умолчанию")
    parser.add_argument("--check", action="store_true", help="Режим диагностики без изменения файлов и БД")
    parser.add_argument("--reset-db", action="store_true", help="Удалить существующие таблицы перед созданием")
    parser.add_argument("--skip-deps", action="store_true", help="Пропустить создание venv и установку пакетов")
    parser.add_argument("--db", default=None, help="Переопределить имя базы данных (по умолчанию volchat)")
    return parser


def collect_config(args: argparse.Namespace) -> InstallerConfig:
    existing = _load_existing_defaults()
    # В режиме --check или --auto не задаём интерактивные вопросы
    silent = args.auto or args.check

    default_env = existing.get("FLASK_ENV", "development")
    env_mode = ask_text("Режим работы (development / production)", default_env, auto=silent)
    if env_mode not in ("development", "production"):
        Term.warn(f"Неизвестный режим '{env_mode}', установлено значение 'development'")
        env_mode = "development"

    mysql_host = ask_text("MySQL хост", existing.get("MYSQL_HOST", "localhost"), auto=silent)
    mysql_port = ask_port("MySQL порт", int(existing.get("MYSQL_PORT", "3306")), auto=silent)
    mysql_user = ask_text("MySQL пользователь", existing.get("MYSQL_USER", "root"), auto=silent)
    mysql_password = ask_secret("MySQL пароль", existing.get("MYSQL_PASSWORD", ""), auto=silent)
    mysql_db = ask_text("Имя базы данных", args.db or existing.get("MYSQL_DB", "volchat_1"), auto=silent)

    redis_host = ask_text("Redis хост", existing.get("REDIS_HOST", "localhost"), auto=silent)
    redis_port = ask_port("Redis порт", int(existing.get("REDIS_PORT", "6379")), auto=silent)
    redis_db = int(ask_text("Номер базы Redis", existing.get("REDIS_DB", "0"), auto=silent))

    default_avatars = existing.get("ENABLE_AVATARS", "true").lower() in ("true", "1", "yes")
    enable_avatars = ask_bool("Установить плагин аватарок (Pillow)?", default=default_avatars, auto=silent)

    return InstallerConfig(
        flask_env=env_mode,
        mysql_host=mysql_host,
        mysql_port=mysql_port,
        mysql_user=mysql_user,
        mysql_password=mysql_password,
        mysql_db=mysql_db,
        redis_host=redis_host,
        redis_port=redis_port,
        redis_db=redis_db,
        enable_avatars=enable_avatars,
        secret_key=secrets.token_urlsafe(48),
        access_secret=secrets.token_urlsafe(48),
        refresh_secret=secrets.token_urlsafe(48),
    )


def main() -> int:
    Term.init_windows()

    if sys.version_info < (3, 10):
        Term.err("Для работы Volchat требуется Python 3.10 или выше.")
        return 1

    args = build_parser().parse_args()
    print(f"{Term.BOLD}=== Установка сервера Volchat ==={Term.RESET}")

    if args.reset_db and not args.auto and not args.check:
        Term.warn("Внимание: флаг --reset-db удалит все существующие таблицы и переписки!")
        confirm = input(f"  Введите {Term.RED}{Term.BOLD}YES{Term.RESET} для подтверждения: ").strip()
        if confirm != "YES":
            Term.err("Операция отменена пользователем.")
            return 1

    Term.step(1, 4, "Настройка конфигурации (.env)")
    config = collect_config(args)

    try:
        sync_env_file(config, check_only=args.check)
        if args.check:
            Term.ok("Файл .env прошёл проверку целостности и длины ключей")
        else:
            Term.ok("Файл .env обновлён, .env.example и .gitignore проверены")
    except (OSError, ValueError) as exc:
        Term.err(f"Ошибка конфигурации .env: {exc}")
        return 1

    Term.step(2, 4, "Установка зависимостей и плагинов")

    if args.skip_deps or args.check:
        venv_python = _resolve_existing_venv_python()
        Term.warn(f"Установка пакетов пропущена (используется {venv_python})")
    else:
        try:
            venv_python = install_packages(enable_avatars=config.enable_avatars)
            Term.ok(f"Виртуальное окружение и зависимости готовы ({venv_python})")
        except SystemExit:
            return 1

    Term.step(3, 4, "Проверка доступности сервисов (MySQL / Redis)")

    errors = check_services(config)
    if errors:
        for err_text in errors:
            Term.err(err_text)
        return 1
    Term.ok("Подключение к MySQL и Redis успешно проверено")

    Term.step(4, 4, "Генерация схемы базы данных")

    if args.check:
        Term.warn("Режим --check: изменение базы данных не выполняется.")
    else:
        db_cmd = [venv_python, "-m", "installer.db_generator", "--db", config.mysql_db]
        if args.reset_db:
            db_cmd.append("--drop-first")

        db_env = os.environ.copy()
        db_env.update(
            {
                "MYSQL_HOST": config.mysql_host,
                "MYSQL_PORT": str(config.mysql_port),
                "MYSQL_USER": config.mysql_user,
                "MYSQL_PASSWORD": config.mysql_password,
                "MYSQL_DB": config.mysql_db,
            }
        )

        try:
            subprocess.run(db_cmd, check=True, env=db_env)
            Term.ok(f"База данных '{config.mysql_db}' успешно инициализирована")
        except subprocess.CalledProcessError:
            Term.err(f"Не удалось инициализировать БД '{config.mysql_db}'. Проверьте MySQL.")
            return 1

        Path("static/uploads/avatars").mkdir(parents=True, exist_ok=True)
        Term.ok("Рабочие директории проверены")

    print(f"\n{Term.GREEN}{Term.BOLD}Установка завершена!{Term.RESET}")
    print(f"Для запуска сервера выполните: {Term.CYAN}{venv_python} main.py{Term.RESET}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print(f"\n{Term.YELLOW}Установка прервана пользователем (Ctrl+C).{Term.RESET}")
        raise SystemExit(130)