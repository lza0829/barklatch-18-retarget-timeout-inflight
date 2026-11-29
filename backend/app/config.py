from __future__ import annotations
import os
from pathlib import Path

PROJECT_NAME = "喂狗闩"
_DEFAULT_DB = Path(__file__).resolve().parents[2] / "data" / "barklatch.db"


def get_db_path() -> Path:
    """每次连接时惰性解析，便于测试按用例切换临时库，无需重载模块。"""
    path = Path(os.environ.get("BARKLATCH_DB", _DEFAULT_DB))
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


DB_PATH = get_db_path()
