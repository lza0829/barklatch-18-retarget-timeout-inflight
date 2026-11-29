"""两臂可区分性与读侧重放：喂中改超时、连改两档、收口秒数、扳闩旁读。"""
from __future__ import annotations

from conftest import change_timeout, fresh_board, open_order, set_policy, settle


def test_snapshot_arm_inflight_change_is_rejected_for_order_but_board_updates(client):
    bid = fresh_board(client)
    set_policy(client, "快照")
    order = open_order(client, bid)
    assert order["snapshot_timeout_sec"] == 8
    assert order["locked_timeout_sec"] == 8
    assert order["policy"] == "快照"

    # 喂中改超时：板规现值变，在途单锁定戳不得被偷改
    r = change_timeout(client, bid, 12)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["板"]["timeout_sec"] == 12
    assert body["跟随"]["result"] == "锁定拒跟"
    assert body["跟随"]["old_locked_sec"] == 8
    assert body["跟随"]["new_locked_sec"] == 8

    # 单内锁定戳仍是开喂快照 8s
    orders = client.get("/api/喂中单", params={"board_id": bid}).json()
    live = next(o for o in orders if o["id"] == order["id"])
    assert live["locked_timeout_sec"] == 8
    assert live["snapshot_timeout_sec"] == 8
    assert live["follow_revision"] == 0


def test_snapshot_arm_settles_by_old_seconds(client):
    """喂中改超时再收口，快照臂必须按旧秒（开喂快照）结算。"""
    bid = fresh_board(client)
    set_policy(client, "快照")
    order = open_order(client, bid)
    change_timeout(client, bid, 30)
    r = settle(client, bid)
    assert r.status_code == 200, r.text
    closed = r.json()["单"]
    assert closed["status"] == "已收口"
    assert closed["settled_timeout_sec"] == 8  # 旧秒，不吃新 30s
    assert closed["locked_timeout_sec"] == 8

    # 板规现值仍是新秒，互不偷赢
    board = client.get("/api/板卡").json()
    assert next(b for b in board if b["id"] == bid)["timeout_sec"] == 30


def test_latest_arm_inflight_order_follows_new_seconds(client):
    bid = fresh_board(client)
    set_policy(client, "最新")
    order = open_order(client, bid)
    assert order["snapshot_timeout_sec"] == 8  # 开喂快照保持原值

    r = change_timeout(client, bid, 15)
    assert r.status_code == 200, r.text
    assert r.json()["跟随"]["result"] == "已跟随"

    live = client.get("/api/喂中单", params={"board_id": bid}).json()[0]
    assert live["locked_timeout_sec"] == 15  # 对读跟随格跳新秒
    assert live["snapshot_timeout_sec"] == 8  # 快照戳没被覆盖
    assert live["follow_revision"] == 1


def test_latest_arm_settles_by_new_seconds(client):
    """喂中改超时再收口，最新臂必须按新秒结算——与快照臂结论可区分。"""
    bid = fresh_board(client)
    set_policy(client, "最新")
    open_order(client, bid)
    change_timeout(client, bid, 22)
    closed = settle(client, bid).json()["单"]
    assert closed["settled_timeout_sec"] == 22  # 新秒
    assert closed["locked_timeout_sec"] == 22
    assert closed["snapshot_timeout_sec"] == 8


def test_two_arms_produce_distinguishable_settlement(client):
    """同一操作序列，两臂收口秒数必须不同，结论可区分。"""
    results = {}
    for policy in ("快照", "最新"):
        bid = fresh_board(client)
        set_policy(client, policy)
        open_order(client, bid)
        change_timeout(client, bid, 40)
        results[policy] = settle(client, bid).json()["单"]["settled_timeout_sec"]
    assert results["快照"] == 8
    assert results["最新"] == 40
    assert results["快照"] != results["最新"]


def test_double_change_leaves_two_follow_traces(client):
    """连改两次超时：最新臂两条已跟随痕，单内锁定戳与跟随版本各核一次。"""
    bid = fresh_board(client)
    set_policy(client, "最新")
    order = open_order(client, bid)
    change_timeout(client, bid, 11)
    change_timeout(client, bid, 14)

    follows = client.get("/api/超时/跟随", params={"order_id": order["id"]}).json()
    assert len(follows) == 2
    # 列表倒序：最新一跳在前
    assert follows[0]["result"] == "已跟随"
    assert (follows[0]["old_locked_sec"], follows[0]["new_locked_sec"]) == (11, 14)
    assert (follows[1]["old_locked_sec"], follows[1]["new_locked_sec"]) == (8, 11)

    live = client.get("/api/喂中单", params={"board_id": bid}).json()[0]
    assert live["locked_timeout_sec"] == 14
    assert live["follow_revision"] == 2

    changes = client.get("/api/超时/流水", params={"board_id": bid}).json()
    assert [c["revision"] for c in changes] == [2, 1]


def test_snapshot_arm_double_change_records_two_rejections(client):
    bid = fresh_board(client)
    set_policy(client, "快照")
    order = open_order(client, bid)
    change_timeout(client, bid, 11)
    change_timeout(client, bid, 14)

    follows = client.get("/api/超时/跟随", params={"order_id": order["id"]}).json()
    assert len(follows) == 2
    assert all(f["result"] == "锁定拒跟" for f in follows)
    assert all(f["new_locked_sec"] == 8 for f in follows)
    live = client.get("/api/喂中单", params={"board_id": bid}).json()[0]
    assert live["locked_timeout_sec"] == 8
    assert live["follow_revision"] == 0


def test_replay_snapshot_arm(client):
    bid = fresh_board(client)
    set_policy(client, "快照")
    order = open_order(client, bid)
    change_timeout(client, bid, 11)
    change_timeout(client, bid, 14)
    replay = client.get(f"/api/喂中单/{order['id']}/重放").json()
    assert replay["重放一致"] is True
    assert replay["重算最终锁定秒"] == 8
    assert replay["单内实际锁定秒"] == 8
    assert len(replay["时间线"]) == 3


def test_replay_latest_arm(client):
    bid = fresh_board(client)
    set_policy(client, "最新")
    order = open_order(client, bid)
    change_timeout(client, bid, 11)
    change_timeout(client, bid, 14)
    replay = client.get(f"/api/喂中单/{order['id']}/重放").json()
    assert replay["重放一致"] is True
    assert replay["重算最终锁定秒"] == 14
    assert [t["重算锁定秒"] for t in replay["时间线"]] == [8, 11, 14]


def test_trip_settles_inflight_by_locked_seconds_not_new_value(client):
    """复位闩旁读不得误吃新秒：扳闩按单内锁定戳收口，而非板规现值。

    快照臂下两者必然分叉（板规现值 50s vs 单内锁定 8s），是判别性用例：
    若扳闩误读板规现值，结算会是 50；正确实现按锁定戳=8。
    """
    bid = fresh_board(client)
    set_policy(client, "快照")
    order = open_order(client, bid)
    change_timeout(client, bid, 50)
    board_now = next(b for b in client.get("/api/板卡").json() if b["id"] == bid)
    assert board_now["timeout_sec"] == 50

    r = client.post("/api/闩/扳闩", json={"board_id": bid, "reason": "超时未喂"})
    assert r.status_code == 200, r.text
    settled = r.json()["收口单"]
    assert settled["id"] == order["id"]
    assert settled["settled_timeout_sec"] == 8  # 单内锁定，不吃板规 50s
    assert settled["close_reason"].startswith("扳闩收口")

    orders = client.get("/api/喂中单", params={"board_id": bid}).json()
    assert orders[0]["status"] == "已收口"
    assert orders[0]["settled_timeout_sec"] == 8


def test_trip_under_latest_arm_uses_followed_locked_value(client):
    """最新臂：连改两档后扳闩，按已跟随到的锁定戳收口，跟随痕可核。"""
    bid = fresh_board(client)
    set_policy(client, "最新")
    order = open_order(client, bid)
    change_timeout(client, bid, 22)
    change_timeout(client, bid, 50)

    r = client.post("/api/闩/扳闩", json={"board_id": bid, "reason": "超时未喂"})
    assert r.status_code == 200, r.text
    settled = r.json()["收口单"]
    assert settled["settled_timeout_sec"] == 50  # 跟随到的锁定戳
    assert settled["snapshot_timeout_sec"] == 8  # 开喂快照未被覆盖
    follows = client.get("/api/超时/跟随", params={"order_id": order["id"]}).json()
    assert [f["new_locked_sec"] for f in follows] == [50, 22]


def test_change_without_inflight_only_writes_flow(client):
    """无在途单时改超时：只落流水，不产生跟随痕。"""
    bid = fresh_board(client)
    r = change_timeout(client, bid, 9)
    assert r.status_code == 200
    assert r.json()["跟随"] is None
    assert client.get("/api/超时/跟随", params={"board_id": bid}).json() == []
    assert len(client.get("/api/超时/流水", params={"board_id": bid}).json()) == 1


def test_duplicate_timeout_rejected(client):
    bid = fresh_board(client)
    r = change_timeout(client, bid, 8)
    assert r.status_code == 409


def test_cannot_open_two_inflight_orders(client):
    bid = fresh_board(client)
    open_order(client, bid)
    r = client.post("/api/节拍/喂狗", json={"board_id": bid})
    assert r.status_code == 409
    assert "先收口" in r.json()["detail"]


def test_settle_without_order_rejected(client):
    bid = fresh_board(client)
    assert settle(client, bid).status_code == 409


def test_closed_order_not_affected_by_later_change(client):
    """收口后的改超时不得回写历史单。"""
    bid = fresh_board(client)
    set_policy(client, "最新")
    order = open_order(client, bid)
    settle(client, bid)
    change_timeout(client, bid, 77)
    again = client.get("/api/喂中单", params={"board_id": bid}).json()[0]
    assert again["id"] == order["id"]
    assert again["locked_timeout_sec"] == 8
    assert again["settled_timeout_sec"] == 8


def test_retire_blocked_while_inflight_allowed_after_settle(client):
    """在途喂中单未收口时撤册硬拒；收口后可撤。"""
    bid = fresh_board(client)
    open_order(client, bid)
    r = client.post(f"/api/板卡/{bid}/撤册")
    assert r.status_code == 409
    settle(client, bid)
    ok = client.post(f"/api/板卡/{bid}/撤册")
    assert ok.status_code == 200, ok.text
    assert all(b["id"] != bid for b in client.get("/api/板卡").json())
