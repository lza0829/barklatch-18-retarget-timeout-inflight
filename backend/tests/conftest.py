from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

# 测试库走临时文件，关闭 fsync 以规避容器/WSL2 挂载盘极慢的 WAL 日志提交。
os.environ.setdefault("BARKLATCH_SYNCHRONOUS", "OFF")


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """每用例一个临时 SQLite 库：切环境变量后惰性解析路径，显式建表播种，不重载模块。"""
    db_file = tmp_path / "barklatch-test.db"
    monkeypatch.setenv("BARKLATCH_DB", str(db_file))

    from app.db import db, init_schema  # noqa: PLC0415
    from app.seed import seed_if_empty  # noqa: PLC0415
    import app.main as main  # noqa: PLC0415

    with db() as conn:
        init_schema(conn)
    seed_if_empty()

    with TestClient(main.app, raise_server_exceptions=False) as c:
        yield c


@pytest.fixture()
def make_board(client):
    """建一块超时 8s 的新板，返回板号。"""
    r = client.post("/api/板卡", json={"name": "测试板", "timeout_sec": 8, "note": ""})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def set_policy(client, policy: str) -> None:
    r = client.post("/api/板规", json={"key": "inflight_timeout_policy", "value": policy})
    assert r.status_code == 200, r.text


def open_order(client, board_id: int) -> dict:
    r = client.post("/api/节拍/喂狗", json={"board_id": board_id, "source": "人工"})
    assert r.status_code == 200, r.text
    return r.json()["单"]


def settle(client, board_id: int):
    return client.post("/api/节拍/收口", json={"board_id": board_id, "source": "收口"})


def change_timeout(client, board_id: int, sec: int):
    return client.post(
        f"/api/板卡/{board_id}/超时", json={"board_id": board_id, "timeout_sec": sec}
    )


def fresh_board(client) -> int:
    """普通辅助函数：建一块超时 8s 的新板并返回板号（区别于同名 fixture 的用法）。"""
    r = client.post("/api/板卡", json={"name": "测试板", "timeout_sec": 8, "note": ""})
    assert r.status_code == 200, r.text
    return r.json()["id"]
