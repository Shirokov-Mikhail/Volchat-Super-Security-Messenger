from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def install_packages(*, enable_avatars: bool = True) -> str:
    """Создаёт venv (если отсутствует), ставит зависимости из requirements.txt и плагины."""
    venv_python = (
        Path("venv") / "Scripts" / "python.exe"
        if os.name == "nt"
        else Path("venv") / "bin" / "python"
    )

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