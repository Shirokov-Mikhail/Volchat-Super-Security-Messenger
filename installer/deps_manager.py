from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def venv_python_path(venv_dir: str | Path) -> Path:
    """Возвращает ожидаемый путь к интерпретатору Python внутри указанного venv."""
    return (
        Path(venv_dir) / "Scripts" / "python.exe"
        if os.name == "nt"
        else Path(venv_dir) / "bin" / "python"
    )


def find_existing_venv_python() -> str:
    """Возвращает Python из активного или существующего .venv/venv, иначе sys.executable."""
    candidates: list[Path] = []
    active_venv = os.getenv("VIRTUAL_ENV")
    if active_venv:
        candidates.append(venv_python_path(active_venv))
    if sys.prefix != sys.base_prefix:
        candidates.append(Path(sys.executable))
    candidates.extend((venv_python_path(".venv"), venv_python_path("venv")))

    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    return sys.executable


def install_packages(*, enable_avatars: bool = True) -> str:
    """Создаёт venv (если отсутствует), ставит зависимости из requirements.txt и плагины."""
    existing = find_existing_venv_python()
    if existing != sys.executable or sys.prefix != sys.base_prefix:
        venv_python = Path(existing)
    else:
        venv_python = venv_python_path("venv")

    if not venv_python.exists():
        print("  Создаю виртуальное окружение venv...")
        try:
            subprocess.run([sys.executable, "-m", "venv", "venv"], check=True)
        except subprocess.CalledProcessError:
            print("\nОшибка при создании виртуального окружения.", file=sys.stderr)
            if sys.platform.startswith("linux"):
                print("На Ubuntu/Debian сначала выполните:", file=sys.stderr)
                print("  sudo apt update && sudo apt install -y python3-venv", file=sys.stderr)
            raise SystemExit(1)

    if not Path("requirements.txt").exists():
        print("\nОшибка: файл requirements.txt не найден в корне проекта.", file=sys.stderr)
        raise SystemExit(1)

    print("  Устанавливаю зависимости из requirements.txt...")
    try:
        subprocess.run(
            [str(venv_python), "-m", "pip", "install", "-r", "requirements.txt"],
            check=True,
        )
        if enable_avatars:
            print("  Устанавливаю плагин аватарок (Pillow)...")
            subprocess.run(
                [str(venv_python), "-m", "pip", "install", "Pillow"],
                check=True,
            )
    except subprocess.CalledProcessError:
        print("\nОшибка при установке Python-пакетов.", file=sys.stderr)
        if sys.platform.startswith("linux"):
            print("На Ubuntu/Debian сначала выполните:", file=sys.stderr)
            print(
                "  sudo apt update && sudo apt install -y "
                "python3-dev default-libmysqlclient-dev build-essential pkg-config",
                file=sys.stderr,
            )
        raise SystemExit(1)

    return str(venv_python)