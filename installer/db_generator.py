from __future__ import annotations

import argparse
import logging
import os
import re
import time
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from enum import Enum, IntEnum
from pathlib import Path
from textwrap import dedent
from typing import Any, Final, Protocol, TypeAlias

from dotenv import find_dotenv, load_dotenv
from flask import Flask
from flask_mysqldb import MySQL

# =============================================================================
# 1. КОНСТАНТЫ, ТИПЫ И ПРОТОКОЛЫ
# =============================================================================
logger = logging.getLogger("db_generator")

IDENTIFIER_PATTERN: Final[re.Pattern[str]] = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
DEFAULT_CHARSET: Final[str] = "utf8mb4"
DEFAULT_COLLATION: Final[str] = "utf8mb4_general_ci"

TableStatusMap: TypeAlias = dict[str, bool]


class DatabaseSetupError(RuntimeError):
    """Ошибка подключения к MySQL или инициализации схемы БД."""


class RunMode(str, Enum):
    APPLY = "apply"
    DRY_RUN = "dry_run"


class ExitCode(IntEnum):
    OK = 0
    ERROR = 1


class CursorProtocol(Protocol):
    def execute(self, query: str, args: tuple[Any, ...] | None = None) -> Any: ...
    def fetchall(self) -> Sequence[Sequence[Any]]: ...
    def __enter__(self) -> CursorProtocol: ...
    def __exit__(self, *exc_info: object) -> None: ...


class ConnectionProtocol(Protocol):
    def cursor(self) -> CursorProtocol: ...


class MySQLClientProtocol(Protocol):
    @property
    def connection(self) -> ConnectionProtocol: ...


# =============================================================================
# 2. КОНФИГУРАЦИЯ И ВАЛИДАЦИЯ
# =============================================================================
def validate_identifier(name: str) -> str:
    """Проверяет SQL-идентификатор на безопасность (латиница, цифры, '_')."""
    if not IDENTIFIER_PATTERN.fullmatch(name):
        raise ValueError(
            f"Недопустимый SQL-идентификатор: {name!r}. "
            "Разрешены только латинские буквы, цифры и '_' (не с цифры)."
        )
    return name


@dataclass(frozen=True, slots=True, kw_only=True)
class DatabaseConfig:
    host: str = "localhost"
    port: int = 3306
    user: str = "root"
    password: str = ""
    db_name: str = "volchat"
    charset: str = DEFAULT_CHARSET

    def __post_init__(self) -> None:
        """Валидирует имя базы данных и корректность диапазона порта MySQL."""
        validate_identifier(self.db_name)
        if not (1 <= self.port <= 65_535):
            raise ValueError(f"Некорректный порт MySQL: {self.port}")

    @classmethod
    def from_env(
            cls,
            *,
            db_override: str | None = None,
            env_path: str | Path | None = None,
    ) -> DatabaseConfig:
        """Загружает переменные из .env и формирует объект DatabaseConfig."""
        target_env = Path(env_path) if env_path else find_dotenv(usecwd=True)
        if target_env:
            load_dotenv(dotenv_path=target_env, override=True)

        raw_port = os.getenv("MYSQL_PORT", "3306").strip() or "3306"
        try:
            port = int(raw_port)
        except ValueError as exc:
            raise ValueError(f"Некорректный MYSQL_PORT: {raw_port!r}") from exc

        return cls(
            host=os.getenv("MYSQL_HOST", "localhost"),
            port=port,
            user=os.getenv("MYSQL_USER", "root"),
            password=os.getenv("MYSQL_PASSWORD", ""),
            db_name=db_override or os.getenv("MYSQL_DB") or "volchat",
        )


# =============================================================================
# 3. ДЕКЛАРАТИВНАЯ СХЕМА БАЗЫ ДАННЫХ
# =============================================================================
@dataclass(frozen=True, slots=True, kw_only=True)
class TableSchema:
    name: str
    ddl: str

    def __post_init__(self) -> None:
        """Валидирует имя таблицы как безопасный SQL-идентификатор."""
        validate_identifier(self.name)

    @property
    def sql(self) -> str:
        """Возвращает нормализованный DDL-запрос таблицы без лишних отступов."""
        return dedent(self.ddl).strip()


@dataclass(frozen=True, slots=True, kw_only=True)
class ColumnSpec:
    name: str
    definition: str

    def __post_init__(self) -> None:
        """Валидирует имя колонки как безопасный SQL-идентификатор."""
        validate_identifier(self.name)


SCHEMA_TABLES: Final[tuple[TableSchema, ...]] = (
    TableSchema(
        name="users",
        ddl="""
            CREATE TABLE IF NOT EXISTS `users` (
                `id`          INT           NOT NULL AUTO_INCREMENT,
                `Login`       VARCHAR(100)  NOT NULL,
                `email`       VARCHAR(100)  DEFAULT NULL,
                `tel`         VARCHAR(100)  DEFAULT NULL,
                `password`    VARCHAR(300)  DEFAULT NULL,
                `private_key` MEDIUMTEXT    DEFAULT NULL,
                `public_key`  VARCHAR(2000) DEFAULT NULL,
                `iv`          VARCHAR(600)  DEFAULT NULL,
                PRIMARY KEY (`id`),
                UNIQUE KEY `uq_users_login` (`Login`)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci
            """,
    ),
    TableSchema(
        name="chats",
        ddl="""
            CREATE TABLE IF NOT EXISTS `chats` (
                `id`          INT          NOT NULL AUTO_INCREMENT,
                `name`        VARCHAR(100) NOT NULL,
                `type`        VARCHAR(30)  NOT NULL DEFAULT 'local',
                `description` VARCHAR(100) DEFAULT NULL,
                PRIMARY KEY (`id`),
                KEY `idx_chats_name` (`name`)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci
            """,
    ),
    TableSchema(
        name="chat_members",
        ddl="""
            CREATE TABLE IF NOT EXISTS `chat_members` (
                `chat_id`      INT           NOT NULL,
                `user_id`      INT           NOT NULL,
                `role`         VARCHAR(100)  NOT NULL DEFAULT 'member',
                `joined_at`    TIMESTAMP     NOT NULL DEFAULT CURRENT_TIMESTAMP,
                `last_read_id` CHAR(36)      DEFAULT NULL,
                `sender_key`   VARCHAR(600)  DEFAULT NULL,
                `iv`           VARCHAR(2000) DEFAULT NULL,
                PRIMARY KEY (`chat_id`, `user_id`),
                KEY `idx_chat_members_user` (`user_id`),
                CONSTRAINT `fk_chat_members_chat`
                    FOREIGN KEY (`chat_id`) REFERENCES `chats` (`id`) ON DELETE CASCADE,
                CONSTRAINT `fk_chat_members_user`
                    FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci
            """,
    ),
    TableSchema(
        name="messages",
        ddl="""
            CREATE TABLE IF NOT EXISTS `messages` (
                `id`         INT           NOT NULL AUTO_INCREMENT,
                `chat_id`    INT           NOT NULL,
                `type`       VARCHAR(30)   NOT NULL DEFAULT 'text',
                `author_id`  INT           NOT NULL,
                `content`    TEXT          NOT NULL,
                `created_at` TIMESTAMP     NOT NULL DEFAULT CURRENT_TIMESTAMP,
                `parent_id`  INT           DEFAULT NULL,
                `iv`         VARCHAR(2000) NOT NULL DEFAULT '',
                PRIMARY KEY (`id`),
                KEY `idx_messages_chat_created` (`chat_id`, `created_at`),
                KEY `idx_messages_author` (`author_id`),
                KEY `idx_messages_parent` (`parent_id`),
                CONSTRAINT `fk_messages_chat`
                    FOREIGN KEY (`chat_id`) REFERENCES `chats` (`id`) ON DELETE CASCADE,
                CONSTRAINT `fk_messages_author`
                    FOREIGN KEY (`author_id`) REFERENCES `users` (`id`) ON DELETE CASCADE,
                CONSTRAINT `fk_messages_parent`
                    FOREIGN KEY (`parent_id`) REFERENCES `messages` (`id`) ON DELETE SET NULL
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci
            """,
    ),
    TableSchema(
        name="refresh",
        ddl="""
            CREATE TABLE IF NOT EXISTS `refresh` (
                `id`         VARCHAR(36) NOT NULL,
                `created_at` DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
                `max_age`    INT         NOT NULL,
                `expires_at` DATETIME    NOT NULL,
                PRIMARY KEY (`id`),
                KEY `idx_refresh_expires_at` (`expires_at`)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci
            """,
    ),
)

REQUIRED_COLUMNS: Final[dict[str, tuple[ColumnSpec, ...]]] = {
    "users": (
        ColumnSpec(name="id", definition="INT NOT NULL AUTO_INCREMENT PRIMARY KEY"),
        ColumnSpec(name="Login", definition="VARCHAR(100) NOT NULL"),
        ColumnSpec(name="email", definition="VARCHAR(100) DEFAULT NULL"),
        ColumnSpec(name="tel", definition="VARCHAR(100) DEFAULT NULL"),
        ColumnSpec(name="password", definition="VARCHAR(300) DEFAULT NULL"),
        ColumnSpec(name="private_key", definition="MEDIUMTEXT DEFAULT NULL"),
        ColumnSpec(name="public_key", definition="VARCHAR(2000) DEFAULT NULL"),
        ColumnSpec(name="iv", definition="VARCHAR(600) DEFAULT NULL"),
    ),
    "chats": (
        ColumnSpec(name="id", definition="INT NOT NULL AUTO_INCREMENT PRIMARY KEY"),
        ColumnSpec(name="name", definition="VARCHAR(100) NOT NULL"),
        ColumnSpec(name="type", definition="VARCHAR(30) NOT NULL DEFAULT 'local'"),
        ColumnSpec(name="description", definition="VARCHAR(100) DEFAULT NULL"),
    ),
    "chat_members": (
        ColumnSpec(name="chat_id", definition="INT NOT NULL"),
        ColumnSpec(name="user_id", definition="INT NOT NULL"),
        ColumnSpec(name="role", definition="VARCHAR(100) NOT NULL DEFAULT 'member'"),
        ColumnSpec(name="joined_at", definition="TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP"),
        ColumnSpec(name="last_read_id", definition="CHAR(36) DEFAULT NULL"),
        ColumnSpec(name="sender_key", definition="VARCHAR(600) DEFAULT NULL"),
        ColumnSpec(name="iv", definition="VARCHAR(2000) DEFAULT NULL"),
    ),
    "messages": (
        ColumnSpec(name="id", definition="INT NOT NULL AUTO_INCREMENT PRIMARY KEY"),
        ColumnSpec(name="chat_id", definition="INT NOT NULL"),
        ColumnSpec(name="type", definition="VARCHAR(30) NOT NULL DEFAULT 'text'"),
        ColumnSpec(name="author_id", definition="INT NOT NULL"),
        ColumnSpec(name="content", definition="TEXT NOT NULL"),
        ColumnSpec(name="created_at", definition="TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP"),
        ColumnSpec(name="parent_id", definition="INT DEFAULT NULL"),
        ColumnSpec(name="iv", definition="VARCHAR(2000) NOT NULL DEFAULT ''"),
    ),
    "refresh": (
        ColumnSpec(name="id", definition="VARCHAR(36) NOT NULL PRIMARY KEY"),
        ColumnSpec(name="created_at", definition="DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP"),
        ColumnSpec(name="max_age", definition="INT NOT NULL"),
        ColumnSpec(name="expires_at", definition="DATETIME NOT NULL"),
    ),
}


# =============================================================================
# 4. ИНФРАСТРУКТУРА ПОДКЛЮЧЕНИЯ
# =============================================================================
@contextmanager
def mysql_session(config: DatabaseConfig) -> Iterator[MySQL]:
    """Открывает контекст Flask-приложения с настроенным клиентом MySQL."""
    app = Flask(__name__)
    app.config.update(
        MYSQL_HOST=config.host,
        MYSQL_PORT=config.port,
        MYSQL_USER=config.user,
        MYSQL_PASSWORD=config.password,
        MYSQL_CURSORCLASS="Cursor",
        MYSQL_CHARSET=config.charset,
        MYSQL_AUTOCOMMIT=True,
    )
    client = MySQL(app)

    with app.app_context():
        try:
            yield client
        except DatabaseSetupError:
            raise
        except Exception as exc:
            raise DatabaseSetupError(
                f"Ошибка MySQL ({config.user}@{config.host}:{config.port}): {exc}"
            ) from exc


# =============================================================================
# 5. ГЕНЕРАТОР БАЗЫ ДАННЫХ
# =============================================================================
class DatabaseGenerator:
    def __init__(
            self,
            client: MySQLClientProtocol,
            db_name: str,
            tables: Sequence[TableSchema] = SCHEMA_TABLES,
            required_columns: Mapping[str, Sequence[ColumnSpec]] = REQUIRED_COLUMNS,
    ) -> None:
        """Инициализирует генератор клиентом БД, именем базы и схемами таблиц."""
        self._client = client
        self._db_name = validate_identifier(db_name)
        self._tables = tuple(tables)
        self._required_columns: dict[str, tuple[ColumnSpec, ...]] = {
            validate_identifier(tbl): tuple(cols)
            for tbl, cols in required_columns.items()
        }

    def _execute(self, sql: str, params: tuple[Any, ...] | None = None) -> None:
        """Выполняет одиночный SQL-запрос через временный курсор."""
        logger.debug("SQL:\n%s", sql)
        with self._client.connection.cursor() as cur:
            cur.execute(sql, params) if params is not None else cur.execute(sql)

    @contextmanager
    def _foreign_keys_disabled(self) -> Iterator[None]:
        """Временно отключает проверку внешних ключей MySQL."""
        self._execute("SET FOREIGN_KEY_CHECKS = 0")
        try:
            yield
        finally:
            self._execute("SET FOREIGN_KEY_CHECKS = 1")

    def create_database(self) -> None:
        """Создаёт базу данных (utf8mb4), если она не существует, и выбирает её."""
        self._execute(
            f"CREATE DATABASE IF NOT EXISTS `{self._db_name}` "
            f"CHARACTER SET {DEFAULT_CHARSET} COLLATE {DEFAULT_COLLATION}"
        )
        self._execute(f"USE `{self._db_name}`")
        logger.info("Активная БД: '%s'", self._db_name)

    def drop_tables(self) -> None:
        """Удаляет все таблицы схемы в обратном порядке зависимостей."""
        logger.warning("Удаление существующих таблиц в '%s'...", self._db_name)
        with self._foreign_keys_disabled():
            for table in reversed(self._tables):
                logger.info("  DROP TABLE IF EXISTS `%s`", table.name)
                self._execute(f"DROP TABLE IF EXISTS `{table.name}`")

    def create_tables(self) -> None:
        """Последовательно создаёт все таблицы, описанные в схеме."""
        logger.info("Создание структуры (%d таблиц)...", len(self._tables))
        for table in self._tables:
            try:
                self._execute(table.sql)
                logger.info("  Таблица `%s` готова", table.name)
            except Exception as exc:
                raise DatabaseSetupError(
                    f"Ошибка создания таблицы `{table.name}`: {exc}"
                ) from exc

    def _fetch_existing_tables(self) -> set[str]:
        """Возвращает множество имён существующих таблиц схемы в нижнем регистре."""
        with self._client.connection.cursor() as cur:
            cur.execute(
                "SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES "
                "WHERE TABLE_SCHEMA = %s",
                (self._db_name,),
            )
            return {str(row[0]).lower() for row in cur.fetchall()}

    def _fetch_existing_columns(self) -> dict[str, set[str]]:
        """Возвращает карту существующих колонок (таблица -> множество имён) из INFORMATION_SCHEMA."""
        with self._client.connection.cursor() as cur:
            cur.execute(
                "SELECT TABLE_NAME, COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS "
                "WHERE TABLE_SCHEMA = %s",
                (self._db_name,),
            )
            columns_by_table: dict[str, set[str]] = {}
            for table_name, column_name in cur.fetchall():
                columns_by_table.setdefault(str(table_name).lower(), set()).add(
                    str(column_name).lower()
                )
            return columns_by_table

    def _compute_missing_columns(
            self,
            existing_tables: set[str],
            existing_columns: dict[str, set[str]],
    ) -> dict[str, list[ColumnSpec]]:
        """Вычисляет недостающие обязательные колонки для каждой таблицы схемы."""
        missing: dict[str, list[ColumnSpec]] = {}
        for table in self._tables:
            required = self._required_columns.get(table.name, ())
            if table.name.lower() not in existing_tables:
                missing[table.name] = list(required)
                continue
            present = existing_columns.get(table.name.lower(), set())
            missing[table.name] = [
                col for col in required if col.name.lower() not in present
            ]
        return missing

    def migrate_columns(self) -> dict[str, list[str]]:
        """Добавляет недостающие колонки в существующие таблицы через ALTER TABLE ADD COLUMN."""
        existing_tables = self._fetch_existing_tables()
        existing_columns = self._fetch_existing_columns()
        missing_by_table = self._compute_missing_columns(existing_tables, existing_columns)

        added: dict[str, list[str]] = {}
        for table in self._tables:
            if table.name.lower() not in existing_tables:
                continue
            for col in missing_by_table.get(table.name, ()):
                alter_sql = f"ALTER TABLE `{table.name}` ADD COLUMN `{col.name}` {col.definition}"
                try:
                    self._execute(alter_sql)
                    logger.info("  Добавлена колонка `%s.%s`", table.name, col.name)
                    added.setdefault(table.name, []).append(col.name)
                except Exception as exc:
                    raise DatabaseSetupError(
                        f"Ошибка миграции колонки `{table.name}.{col.name}`: {exc}"
                    ) from exc

        if not added:
            logger.info("Миграция колонок: все обязательные колонки уже присутствуют")
        return added

    def verify_columns(self) -> dict[str, list[str]]:
        """Проверяет обязательные колонки в INFORMATION_SCHEMA.COLUMNS и возвращает недостающие."""
        existing_tables = self._fetch_existing_tables()
        existing_columns = self._fetch_existing_columns()
        missing_by_table = self._compute_missing_columns(existing_tables, existing_columns)
        return {
            table_name: [col.name for col in cols]
            for table_name, cols in missing_by_table.items()
        }

    def verify(self) -> TableStatusMap:
        """Проверяет наличие таблиц и обязательных колонок в INFORMATION_SCHEMA."""
        existing_tables = self._fetch_existing_tables()
        existing_columns = self._fetch_existing_columns()
        missing_by_table = self._compute_missing_columns(existing_tables, existing_columns)

        status_map: TableStatusMap = {}
        for table in self._tables:
            table_ok = table.name.lower() in existing_tables
            missing_cols = missing_by_table.get(table.name, [])
            if table_ok and missing_cols:
                col_names = ", ".join(col.name for col in missing_cols)
                logger.error("  Таблица `%s`: отсутствуют колонки: %s", table.name, col_names)
            status_map[table.name] = table_ok and not missing_cols

        return status_map

    def generate(self, *, drop_first: bool = False) -> TableStatusMap:
        """Выполняет полный цикл инициализации и миграции схемы БД."""
        started_at = time.perf_counter()
        logger.info("Инициализация структуры БД '%s'", self._db_name)

        self.create_database()
        if drop_first:
            self.drop_tables()
        self.create_tables()
        if not drop_first:
            self.migrate_columns()

        status_map = self.verify()
        elapsed = time.perf_counter() - started_at

        logger.info("Готово за %.2f с:", elapsed)
        for name, exists in status_map.items():
            logger.info("  %-20s [%s]", name, "OK" if exists else "MISSING")

        return status_map

    @classmethod
    def render_sql(
            cls,
            db_name: str,
            *,
            drop_first: bool = False,
            tables: Sequence[TableSchema] = SCHEMA_TABLES,
            required_columns: Mapping[str, Sequence[ColumnSpec]] = REQUIRED_COLUMNS,
    ) -> str:
        """Генерирует и возвращает полный DDL-скрипт в виде строки."""
        safe_db = validate_identifier(db_name)
        chunks: list[str] = [
            f"CREATE DATABASE IF NOT EXISTS `{safe_db}` "
            f"CHARACTER SET {DEFAULT_CHARSET} COLLATE {DEFAULT_COLLATION};",
            f"USE `{safe_db}`;",
        ]

        if drop_first:
            drops = [f"DROP TABLE IF EXISTS `{t.name}`;" for t in reversed(tables)]
            chunks.append(
                "\n".join(["SET FOREIGN_KEY_CHECKS = 0;", *drops, "SET FOREIGN_KEY_CHECKS = 1;"])
            )

        chunks.extend(f"-- `{table.name}`\n{table.sql};" for table in tables)

        if not drop_first:
            migration_lines = [
                "-- Неразрушающая миграция колонок (проверяется через INFORMATION_SCHEMA.COLUMNS при запуске без --drop-first):",
            ]
            for table in tables:
                for col in required_columns.get(table.name, ()):
                    migration_lines.append(
                        f"-- ALTER TABLE `{table.name}` ADD COLUMN `{col.name}` {col.definition};"
                    )
            chunks.append("\n".join(migration_lines))

        return "\n\n".join(chunks)


# =============================================================================
# 6. ПРОГРАММНЫЙ ИНТЕРФЕЙС ДЛЯ УСТАНОВЩИКА
# =============================================================================
def setup_database(
        config: DatabaseConfig | None = None,
        *,
        drop_first: bool = False,
        db_override: str | None = None,
        env_path: str | Path | None = None,
) -> TableStatusMap:
    """Точка входа для install.py: инициализирует БД и проверяет все таблицы и колонки."""
    resolved_config = config or DatabaseConfig.from_env(
        db_override=db_override,
        env_path=env_path,
    )

    with mysql_session(resolved_config) as client:
        status_map = DatabaseGenerator(client, resolved_config.db_name).generate(
            drop_first=drop_first,
        )

    missing = [name for name, exists in status_map.items() if not exists]
    if missing:
        raise DatabaseSetupError(f"Не удалось создать или проверить таблицы: {', '.join(missing)}")

    return status_map


# =============================================================================
# 7. CLI И ТОЧКА ВХОДА ПРИ ПРЯМОМ ЗАПУСКЕ
# =============================================================================
def configure_logging(*, verbose: bool) -> None:
    """Настраивает базовое логирование приложения с уровнем DEBUG или INFO."""
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s  %(levelname)-8s  %(message)s",
        datefmt="%H:%M:%S",
    )


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Разбирает аргументы командной строки CLI."""
    parser = argparse.ArgumentParser(
        description="Генератор чистой структуры БД volchat с нуля",
    )
    parser.add_argument(
        "--db",
        default=None,
        help="Имя базы данных (по умолчанию из MYSQL_DB в .env или 'volchat')",
    )
    parser.add_argument(
        "--drop-first",
        action="store_true",
        help="Удалить существующие таблицы перед созданием",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Вывести SQL без подключения к MySQL",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Подробный вывод (DEBUG)",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> ExitCode:
    """Точка входа CLI: запускает вывод SQL (dry-run) или инициализацию БД."""
    args = parse_args(argv)
    configure_logging(verbose=args.verbose)

    try:
        config = DatabaseConfig.from_env(db_override=args.db)
        mode = RunMode.DRY_RUN if args.dry_run else RunMode.APPLY

        if mode is RunMode.DRY_RUN:
            print(DatabaseGenerator.render_sql(config.db_name, drop_first=args.drop_first))
            return ExitCode.OK

        setup_database(config, drop_first=args.drop_first)
        return ExitCode.OK
    except (DatabaseSetupError, ValueError) as exc:
        logger.error("%s", exc)
        return ExitCode.ERROR


if __name__ == "__main__":
    raise SystemExit(main())