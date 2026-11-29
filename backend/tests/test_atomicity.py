"""半截脏超时跟随回滚、改超时与收口抢锁（真并发 HTTP）、对读格与三入口交错。"""
from __future__ import annotations

import json
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from conftest import change_timeout, fresh_board, open_order, set_policy, settle

BACKEND = Path(__file__).resolve().parents[1]


def _board_timeout(conn, bid):
    row = conn.execute("SELECT timeout_sec FROM boards WHERE id=?", (bid,)).fetchone()
    return row[0]


def test_fault_rolls_back_entire_timeout_change(client, tmp_path, monkeypatch):
    """注入提交前故障：板规、流水、跟随痕必须全部回滚，不留半截脏跟随。"""
    import sqlite3  # noqa: PLC0415

    db_path = tmp_path / "barklatch-test.db"
    bid = fresh_board(client)
    set_policy(client, "最新")
    order = open_order(client, bid)

    monkeypatch.setenv("BARKLATCH_FAULT", "timeout_change")
    r = change_timeout(client, bid, 33)
    assert r.status_code == 500

    # 直连库核对：整笔回滚
    conn = sqlite3.connect(str(db_path))
    try:
        assert _board_timeout(conn, bid) == 8
        assert conn.execute("SELECT COUNT(*) FROM timeout_changes").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM timeout_follows").fetchone()[0] == 0
        locked = conn.execute(
            "SELECT locked_timeout_sec FROM feed_orders WHERE id=?", (order["id"],)
        ).fetchone()[0]
        assert locked == 8
    finally:
        conn.close()

    monkeypatch.delenv("BARKLATCH_FAULT")
    # 故障解除后同板可正常改超时，流水 revision 从 1 起（回滚不留号）
    ok = change_timeout(client, bid, 33)
    assert ok.status_code == 200
    assert ok.json()["变更"]["revision"] == 1
    assert ok.json()["跟随"]["result"] == "已跟随"


def test_fault_rollback_under_snapshot_arm(client, tmp_path, monkeypatch):
    import sqlite3  # noqa: PLC0415

    db_path = tmp_path / "barklatch-test.db"
    bid = fresh_board(client)
    set_policy(client, "快照")
    open_order(client, bid)

    monkeypatch.setenv("BARKLATCH_FAULT", "timeout_change")
    assert change_timeout(client, bid, 19).status_code == 500
    monkeypatch.delenv("BARKLATCH_FAULT")

    conn = sqlite3.connect(str(db_path))
    try:
        assert _board_timeout(conn, bid) == 8
        assert conn.execute("SELECT COUNT(*) FROM timeout_changes").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM timeout_follows").fetchone()[0] == 0
    finally:
        conn.close()


@pytest.fixture()
def live_server(tmp_path):
    """起一个真实 uvicorn 进程，验证跨连接的抢锁行为。"""
    db_path = tmp_path / "barklatch-live.db"
    port = _free_port()
    env = {
        "PATH": __import__("os").environ.get("PATH", ""),
        "BARKLATCH_DB": str(db_path),
        "BARKLATCH_SYNCHRONOUS": __import__("os").environ.get("BARKLATCH_SYNCHRONOUS", "OFF"),
        "PYTHONPATH": str(BACKEND),
    }
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=str(BACKEND),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        _wait_ready(proc, base)
        yield base
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _wait_ready(proc, base: str, timeout: float = 20.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            raise AssertionError(f"server exited early: {proc.stdout.read()}")
        try:
            r = httpx.get(f"{base}/api/健康", timeout=1.0)
            if r.status_code == 200:
                return
        except httpx.TransportError:
            time.sleep(0.2)
    raise AssertionError("server not ready in time")


def _create_board(base: str, timeout: int = 8) -> int:
    r = httpx.post(
        f"{base}/api/板卡", json={"name": f"并发板{timeout}", "timeout_sec": timeout}, timeout=5
    )
    r.raise_for_status()
    return r.json()["id"]


def test_concurrent_change_and_settle_no_dirty_state(live_server):
    """改超时与收口抢锁：两笔各自整笔，不允许半截脏跟随。"""
    base = live_server
    httpx.post(f"{base}/api/板规", json={"key": "inflight_timeout_policy", "value": "最新"})
    bid = _create_board(base)
    httpx.post(f"{base}/api/节拍/喂狗", json={"board_id": bid})

    results = _race(
        lambda: httpx.post(
            f"{base}/api/板卡/{bid}/超时", json={"board_id": bid, "timeout_sec": 25}, timeout=15
        ),
        lambda: httpx.post(f"{base}/api/节拍/收口", json={"board_id": bid}, timeout=15),
    )
    codes = sorted(r.status_code for r in results)
    assert codes == [200, 200]

    order = httpx.get(f"{base}/api/喂中单", params={"board_id": bid}).json()[0]
    assert order["status"] == "已收口"
    changes = httpx.get(f"{base}/api/超时/流水", params={"board_id": bid}).json()
    follows = httpx.get(f"{base}/api/超时/跟随", params={"order_id": order["id"]}).json()
    board = next(b for b in httpx.get(f"{base}/api/板卡").json() if b["id"] == bid)

    # 不变量 1（与事务交错次序无关）：收口结算秒永远等于单内锁定戳，绝不允许半截值。
    assert order["settled_timeout_sec"] == order["locked_timeout_sec"]
    assert order["settled_timeout_sec"] in (8, 25)

    # 不变量 2：跟随痕只可能把锁定戳从 8 带到 25，且与“关联本单的流水”一一对应、整笔存在。
    # 若改超时在收口提交后才执行，它看不到在途单，只落 inflight_order_id 为空的流水、无跟随痕。
    linked_changes = [c for c in changes if c["inflight_order_id"] == order["id"]]
    assert all(f["result"] == "已跟随" for f in follows)
    assert len(follows) == len(linked_changes)
    for f in follows:
        assert (f["old_locked_sec"], f["new_locked_sec"]) == (8, 25)

    # 不变量 3：板规现值与流水自洽——改超时整笔成功则现值=25 且有流水，否则维持 8。
    if changes:
        assert board["timeout_sec"] == 25
        assert changes[0]["new_timeout_sec"] == 25
    else:
        assert board["timeout_sec"] == 8

    # 不变量 4：若收口前已完成跟随，锁定/结算=25；若跟随发生在收口读单之后，结算=8，
    # 此时跟随痕仍完整留档（可重放），不存在“改了一半”。两种终态都合法且互不混站。
    if order["settled_timeout_sec"] == 25:
        assert len(follows) == 1
    else:
        # 按旧秒收口时，跟随可能尚未发生（无痕）或恰在收口后完成（有痕但不回写已收口单）
        assert order["locked_timeout_sec"] == 8
        assert all(f["order_id"] == order["id"] for f in follows)


def test_concurrent_double_change_each_whole_or_rejected(live_server):
    """连改两档并发：每笔要么整笔成功并留痕，要么整笔失败，无半截。"""
    base = live_server
    httpx.post(f"{base}/api/板规", json={"key": "inflight_timeout_policy", "value": "最新"})
    bid = _create_board(base)
    httpx.post(f"{base}/api/节拍/喂狗", json={"board_id": bid})

    results = _race(
        lambda: httpx.post(
            f"{base}/api/板卡/{bid}/超时", json={"board_id": bid, "timeout_sec": 31}, timeout=15
        ),
        lambda: httpx.post(
            f"{base}/api/板卡/{bid}/超时", json={"board_id": bid, "timeout_sec": 37}, timeout=15
        ),
    )
    assert all(r.status_code in (200, 409) for r in results)

    changes = httpx.get(f"{base}/api/超时/流水", params={"board_id": bid}).json()
    board = next(b for b in httpx.get(f"{base}/api/板卡").json() if b["id"] == bid)
    # 每条成功改值都有流水，且板规现值等于最后一条流水的新秒
    for ch in changes:
        assert ch["new_timeout_sec"] in (31, 37)
    if changes:
        assert board["timeout_sec"] == changes[0]["new_timeout_sec"]
    order = httpx.get(f"{base}/api/喂中单", params={"board_id": bid}).json()[0]
    follows = httpx.get(f"{base}/api/超时/跟随", params={"order_id": order["id"]}).json()
    assert len(follows) == len(changes)
    assert order["locked_timeout_sec"] == board["timeout_sec"]


def test_align_grid_reflects_each_arm(live_server):
    """对读跟随格：快照臂不跳新秒，最新臂跳新秒，三值并置不混站。"""
    base = live_server
    # 快照臂板
    httpx.post(f"{base}/api/板规", json={"key": "inflight_timeout_policy", "value": "快照"})
    snap_bid = _create_board(base)
    httpx.post(f"{base}/api/节拍/喂狗", json={"board_id": snap_bid})
    httpx.post(f"{base}/api/板卡/{snap_bid}/超时", json={"board_id": snap_bid, "timeout_sec": 18})

    # 最新臂板
    httpx.post(f"{base}/api/板规", json={"key": "inflight_timeout_policy", "value": "最新"})
    late_bid = _create_board(base)
    httpx.post(f"{base}/api/节拍/喂狗", json={"board_id": late_bid})
    httpx.post(f"{base}/api/板卡/{late_bid}/超时", json={"board_id": late_bid, "timeout_sec": 18})

    grid = {g["单"]["board_id"]: g for g in httpx.get(f"{base}/api/对读").json()["对读跟随格"]}
    snap = grid[snap_bid]
    late = grid[late_bid]

    assert snap["板规现值秒"] == 18 and snap["单内锁定秒"] == 8
    assert snap["最近跟随痕"]["result"] == "锁定拒跟"
    assert late["板规现值秒"] == 18 and late["单内锁定秒"] == 18
    assert late["最近跟随痕"]["result"] == "已跟随"


def test_three_entries_interleave_repro(live_server):
    """喂中单收口、板规超时拨杆、对读跟随格三条入口交错复现，结论一致。"""
    base = live_server
    httpx.post(f"{base}/api/板规", json={"key": "inflight_timeout_policy", "value": "最新"})
    bid = _create_board(base)

    # 入口 1：开喂
    httpx.post(f"{base}/api/节拍/喂狗", json={"board_id": bid})
    # 入口 2：拨杆连改两档
    httpx.post(f"{base}/api/板卡/{bid}/超时", json={"board_id": bid, "timeout_sec": 12})
    httpx.post(f"{base}/api/板卡/{bid}/超时", json={"board_id": bid, "timeout_sec": 16})
    # 入口 3：对读格核对
    grid = {g["单"]["board_id"]: g for g in httpx.get(f"{base}/api/对读").json()["对读跟随格"]}
    assert grid[bid]["单内锁定秒"] == 16
    assert grid[bid]["期间超时变更数"] == 2
    # 回到入口 1 收口
    closed = httpx.post(f"{base}/api/节拍/收口", json={"board_id": bid}).json()["单"]
    assert closed["settled_timeout_sec"] == 16
    # 收口后对读格不再含该单
    grid_after = httpx.get(f"{base}/api/对读").json()["对读跟随格"]
    assert all(g["单"]["board_id"] != bid for g in grid_after)
    # 板详情入口同样可重放
    detail = httpx.get(f"{base}/api/对读/板/{bid}").json()
    assert [f["result"] for f in detail["跟随痕"]] == ["已跟随", "已跟随"]


def _race(fn_a, fn_b):
    """用线程栅栏让两个 HTTP 请求尽量同时发出。"""
    import threading  # noqa: PLC0415

    barrier = threading.Barrier(2)
    out: list = []

    def run(fn):
        barrier.wait()
        try:
            out.append(fn())
        except Exception as exc:  # pragma: no cover - 网络异常不应发生
            out.append(exc)

    t1 = threading.Thread(target=run, args=(fn_a,))
    t2 = threading.Thread(target=run, args=(fn_b,))
    t1.start()
    t2.start()
    t1.join()
    t2.join()
    assert len(out) == 2
    for item in out:
        if isinstance(item, Exception):
            raise item
    return out
