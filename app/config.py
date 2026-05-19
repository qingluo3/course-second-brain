from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parent.parent
APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = APP_DIR / "static"
CONFIG_PATH = PROJECT_ROOT / "config.json"


def load_config() -> dict[str, Any]:
    try:
        with CONFIG_PATH.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def config_value(path: str, default: Any = None) -> Any:
    current: Any = load_config()
    for key in path.split("."):
        if not isinstance(current, dict) or key not in current:
            return default
        current = current[key]
    return current


def path_from_env(name: str, default: Path, config_key: str | None = None) -> Path:
    value = os.getenv(name)
    if value is None and config_key:
        configured = config_value(config_key)
        value = str(configured) if configured not in (None, "") else None
    if value is None:
        return default
    return Path(value).expanduser().resolve()


def database_path() -> Path:
    return path_from_env("SECOND_BRAIN_DB", PROJECT_ROOT / "second_brain.db", "database_path")


def sample_dir() -> Path:
    return path_from_env("SECOND_BRAIN_SAMPLE_DIR", PROJECT_ROOT / "sample_materials", "sample_dir")


def upload_dir() -> Path:
    return path_from_env("SECOND_BRAIN_UPLOAD_DIR", PROJECT_ROOT / "uploaded_materials", "upload_dir")


def str_from_env(name: str, default: str, config_key: str | None = None) -> str:
    value = os.getenv(name)
    if value is None and config_key:
        configured = config_value(config_key)
        value = str(configured) if configured not in (None, "") else None
    return value if value is not None else default


def int_from_env(name: str, default: int, config_key: str | None = None) -> int:
    value = os.getenv(name)
    if value is None and config_key:
        configured = config_value(config_key)
        value = str(configured) if configured not in (None, "") else None
    if value is None:
        return default
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return parsed if parsed > 0 else default


def max_file_bytes() -> int:
    return int_from_env("SECOND_BRAIN_MAX_FILE_BYTES", 50 * 1024 * 1024, "max_file_bytes")


def float_from_env(name: str, default: float, config_key: str | None = None) -> float:
    value = os.getenv(name)
    if value is None and config_key:
        configured = config_value(config_key)
        value = str(configured) if configured not in (None, "") else None
    if value is None:
        return default
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return default
    return parsed if parsed >= 0 else default


STATIC_VERSION = os.getenv("SECOND_BRAIN_STATIC_VERSION", "20260518-doc-clean")
