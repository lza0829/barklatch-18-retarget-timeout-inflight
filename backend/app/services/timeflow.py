"""在途喂狗与板规超时秒的同笔收束领域服务。

两条在途超时跟随时序臂（由板规 inflight_timeout_policy 决定，改超时路径本身不抛任何提问）：

* 快照臂（POLICY_SNAPSHOT）：开喂瞬间把当时板规超时秒快照进单，单内锁定超时戳=快照值。
  之后改超时只更新板表现值并记流水，在途单内锁定戳不得被偷改，跟随痕记“锁定拒跟”。
* 最新臂（POLICY_LATEST）：在途单跟随最新板规超时秒，每一跳改写单内锁定戳并留“已跟随”痕；
  快照戳仍保留为开喂原值，快照与最新各有落点，互不偷赢。

所有写操作都在调用方给出的同一个 SQLite 连接/事务内完成，要么整笔提交，要么整笔回滚，
不允许出现“板规已写新秒、在途跟随半截”的脏状态。
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

from app.services.common import emit, now_iso

POLICY_SNAPSHOT = "快照"
POLICY_LATEST = "最新"
VALID_POLICIES = (POLICY_SNAPSHOT, POLICY_LATEST)

ORDER_OPEN = "喂中"
ORDER_CLOSED = "已收口"
FOLLOW_LOCKED = "锁定拒跟"
FOLLOW_APPLIED = "已跟随"

TIMEOUT_MIN, TIMEOUT_MAX = 1, 120


class FlowConflict(Exception):
    """领域冲突，路由层翻译成 409。"""


def _setting(conn, key: str, default: str) -> str:
    row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def get_policy(conn) -> str:
    """读当前在途跟随策略；非法或缺省回落快照臂（确定性，不向调用方提问）。"""
    raw = _setting(conn, "inflight_timeout_policy", POLICY_SNAPSHOT)
    return raw if raw in VALID_POLICIES else POLICY_SNAPSHOT


def get_open_order(conn, board_id: int) -> dict | None:
    row = conn.execute(
        "SELECT * FROM feed_orders WHERE board_id=? AND status=? ORDER BY id DESC LIMIT 1",
        (board_id, ORDER_OPEN),
    ).fetchone()
    return dict(row) if row else None


def get_board(conn, board_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM boards WHERE id=?", (board_id,)).fetchone()
    return dict(row) if row else None


def _next_revision(conn, board_id: int) -> int:
    row = conn.execute(
        "SELECT COALESCE(MAX(revision), 0) AS r FROM timeout_changes WHERE board_id=?",
        (board_id,),
    ).fetchone()
    return int(row["r"]) + 1


def open_feed_order(conn, board_id: int, source: str) -> dict:
    """开喂：同笔插入节拍 + 建在途喂中单，单内锁定超时戳取开喂瞬间快照。"""
    board = get_board(conn, board_id)
    if not board:
        raise FlowConflict("板不存在")
    if board["latch_state"] == "已扳闩":
        raise FlowConflict("已扳闩，须先走恢复再喂狗")
    if get_open_order(conn, board_id) is not None:
        raise FlowConflict("已有在途喂中单，须先收口再开下一喂")

    policy = get_policy(conn)
    now = now_iso()
    gen = board["feed_generation"]
    snapshot = int(board["timeout_sec"])

    tick = conn.execute(
        "INSERT INTO feed_ticks(board_id, generation, at, source) VALUES (?,?,?,?)",
        (board_id, gen, now, source),
    )
    order = conn.execute(
        """
        INSERT INTO feed_orders(
            board_id, generation, status, policy,
            snapshot_timeout_sec, locked_timeout_sec, follow_revision,
            opened_at, opened_tick_id
        ) VALUES (?,?,?,?,?,?,?,?,?)
        """,
        (board_id, gen, ORDER_OPEN, policy, snapshot, snapshot, 0, now, tick.lastrowid),
    )
    conn.execute("UPDATE boards SET last_feed_at=? WHERE id=?", (now, board_id))
    emit(
        conn,
        "开喂",
        f"板#{board_id} 世代{gen} 单#{order.lastrowid} {policy}臂 锁定超时{snapshot}s",
        str(order.lastrowid),
    )
    return dict(conn.execute("SELECT * FROM feed_orders WHERE id=?", (order.lastrowid,)).fetchone())


def close_feed_order(conn, board_id: int, source: str) -> dict:
    """喂中单收口：以单内锁定超时戳结算（绝不现场读板表现值），同笔写收口节拍。

    并发安全由调用方的 IMMEDIATE 写事务保证：改超时与收口在库级写锁上串行，
    后到者要么在锁上等待并读到前者已提交的权威值，要么看到已收口单而不再跟随，
    杜绝“按旧值结算、锁定列却被后到事务改写”的写歪斜。
    """
    board = get_board(conn, board_id)
    if not board:
        raise FlowConflict("板不存在")
    order = get_open_order(conn, board_id)
    if order is None:
        raise FlowConflict("无在途喂中单可收口")

    now = now_iso()
    locked = int(order["locked_timeout_sec"])
    tick = conn.execute(
        "INSERT INTO feed_ticks(board_id, generation, at, source) VALUES (?,?,?,?)",
        (board_id, order["generation"], now, source or "收口"),
    )
    conn.execute(
        """
        UPDATE feed_orders
        SET status=?, closed_at=?, close_reason=?, settled_timeout_sec=?, settle_tick_id=?
        WHERE id=?
        """,
        (ORDER_CLOSED, now, "喂狗收口", locked, tick.lastrowid, order["id"]),
    )
    conn.execute("UPDATE boards SET last_feed_at=? WHERE id=?", (now, board_id))
    emit(
        conn,
        "喂中单收口",
        f"板#{board_id} 单#{order['id']} 按单内锁定{locked}s 收口（开喂快照{order['snapshot_timeout_sec']}s）",
        str(order["id"]),
    )
    return dict(conn.execute("SELECT * FROM feed_orders WHERE id=?", (order["id"],)).fetchone())


def settle_open_order_on_trip(conn, board_id: int, reason: str, at: str) -> dict | None:
    """扳闩收口：在途单按单内锁定超时戳结算，板规超时拨杆的现值不得参与。"""
    order = get_open_order(conn, board_id)
    if order is None:
        return None
    locked = int(order["locked_timeout_sec"])
    conn.execute(
        """
        UPDATE feed_orders
        SET status=?, closed_at=?, close_reason=?, settled_timeout_sec=?
        WHERE id=?
        """,
        (ORDER_CLOSED, at, f"扳闩收口：{reason}", locked, order["id"]),
    )
    emit(
        conn,
        "喂中单扳闩收口",
        f"板#{board_id} 单#{order['id']} 按单内锁定{locked}s 扳闩收口，未吃板规现值",
        str(order["id"]),
    )
    return dict(conn.execute("SELECT * FROM feed_orders WHERE id=?", (order["id"],)).fetchone())


def change_board_timeout(conn, board_id: int, new_sec: int, note: str = "") -> dict:
    """改板规超时秒并处理在途跟随，整笔事务。

    返回 {变更, 跟随}。半截脏跟随通过 BARKLATCH_FAULT=timeout_change 故障注入验证：
    注入点在所有写操作之后、事务提交之前抛错，由连接上下文整笔回滚。
    """
    if not (TIMEOUT_MIN <= int(new_sec) <= TIMEOUT_MAX):
        raise FlowConflict(f"超时秒须在 {TIMEOUT_MIN}..{TIMEOUT_MAX} 之间")
    board = get_board(conn, board_id)
    if not board:
        raise FlowConflict("板不存在")
    old_sec = int(board["timeout_sec"])
    if old_sec == int(new_sec):
        raise FlowConflict("超时秒未变化，不落流水")

    policy = get_policy(conn)
    order = get_open_order(conn, board_id)
    revision = _next_revision(conn, board_id)
    at = now_iso()

    conn.execute(
        "UPDATE boards SET timeout_sec=? WHERE id=?",
        (int(new_sec), board_id),
    )
    change = conn.execute(
        """
        INSERT INTO timeout_changes(
            board_id, old_timeout_sec, new_timeout_sec, revision,
            inflight_order_id, policy, at, note
        ) VALUES (?,?,?,?,?,?,?,?)
        """,
        (
            board_id,
            old_sec,
            int(new_sec),
            revision,
            order["id"] if order else None,
            policy,
            at,
            note,
        ),
    )
    change_id = change.lastrowid

    follow_row = None
    if order is not None:
        if policy == POLICY_LATEST:
            # 最新臂：在途单跟新秒，锁定戳跳新值并留可核跟随痕；开喂快照保持原值不动。
            old_locked = int(order["locked_timeout_sec"])
            conn.execute(
                "UPDATE feed_orders SET locked_timeout_sec=?, follow_revision=? WHERE id=?",
                (int(new_sec), revision, order["id"]),
            )
            cur = conn.execute(
                """
                INSERT INTO timeout_follows(
                    change_id, order_id, board_id, revision, result,
                    old_locked_sec, new_locked_sec, at, note
                ) VALUES (?,?,?,?,?,?,?,?,?)
                """,
                (
                    change_id,
                    order["id"],
                    board_id,
                    revision,
                    FOLLOW_APPLIED,
                    old_locked,
                    int(new_sec),
                    at,
                    f"最新臂：单内锁定 {old_locked}s→{new_sec}s",
                ),
            )
            follow_row = dict(
                conn.execute("SELECT * FROM timeout_follows WHERE id=?", (cur.lastrowid,)).fetchone()
            )
        else:
            # 快照臂：改超时不被拒（板规仍更新），但在途单锁定戳拒跟，留拒跟痕可核。
            locked = int(order["locked_timeout_sec"])
            cur = conn.execute(
                """
                INSERT INTO timeout_follows(
                    change_id, order_id, board_id, revision, result,
                    old_locked_sec, new_locked_sec, at, note
                ) VALUES (?,?,?,?,?,?,?,?,?)
                """,
                (
                    change_id,
                    order["id"],
                    board_id,
                    revision,
                    FOLLOW_LOCKED,
                    locked,
                    locked,
                    at,
                    f"快照臂：单内锁定保持{locked}s，拒跟新秒{new_sec}s",
                ),
            )
            follow_row = dict(
                conn.execute("SELECT * FROM timeout_follows WHERE id=?", (cur.lastrowid,)).fetchone()
            )

    emit(
        conn,
        "超时变更",
        f"板#{board_id} 超时{old_sec}s→{new_sec}s rev{revision} {policy}臂"
        + (f" 在途单#{order['id']} {follow_row['result']}" if order and follow_row else " 无在途单"),
        str(change_id),
    )

    # 故障注入：模拟“改超时与收口抢锁半截”。位于全部写之后，异常触发调用方整笔回滚。
    if os.environ.get("BARKLATCH_FAULT") == "timeout_change":
        raise RuntimeError("injected timeout_change fault before commit")

    change_row = dict(
        conn.execute("SELECT * FROM timeout_changes WHERE id=?", (change_id,)).fetchone()
    )
    return {"变更": change_row, "跟随": follow_row}


def deadline_preview(order: dict) -> str:
    """按单内锁定超时戳推算收口期限，供对读格重放（不读板规现值）。"""
    base = datetime.fromisoformat(order["opened_at"])
    return (base + timedelta(seconds=int(order["locked_timeout_sec"]))).replace(microsecond=0).isoformat()


def replay_order(conn, order_id: int) -> dict:
    """读侧重放：按该单期间的超时变更流水，重算每一跳之后单内锁定超时应是多少。

    快照臂：任何跳之后重算锁定都应等于开喂快照；
    最新臂：重算锁定应跟随每跳新秒。最终重算值必须与单内实际锁定戳一致，否则说明被偷改。
    """
    row = conn.execute("SELECT * FROM feed_orders WHERE id=?", (order_id,)).fetchone()
    if row is None:
        raise FlowConflict("喂中单不存在")
    order = dict(row)
    changes = conn.execute(
        "SELECT * FROM timeout_changes WHERE inflight_order_id=? ORDER BY revision",
        (order_id,),
    ).fetchall()
    follows = conn.execute(
        "SELECT * FROM timeout_follows WHERE order_id=? ORDER BY revision",
        (order_id,),
    ).fetchall()

    replayed = int(order["snapshot_timeout_sec"])
    timeline = [
        {
            "跳": 0,
            "事件": "开喂快照",
            "重算锁定秒": replayed,
            "实际跟随结果": None,
        }
    ]
    for idx, ch in enumerate(changes, start=1):
        if order["policy"] == POLICY_LATEST:
            replayed = int(ch["new_timeout_sec"])
        follow = follows[idx - 1] if idx - 1 < len(follows) else None
        timeline.append(
            {
                "跳": idx,
                "事件": f"rev{ch['revision']} {ch['old_timeout_sec']}s→{ch['new_timeout_sec']}s",
                "重算锁定秒": replayed,
                "实际跟随结果": follow["result"] if follow else None,
            }
        )

    stored_locked = int(order["locked_timeout_sec"])
    return {
        "单号": order_id,
        "臂": order["policy"],
        "开喂快照秒": int(order["snapshot_timeout_sec"]),
        "重算最终锁定秒": replayed,
        "单内实际锁定秒": stored_locked,
        "重放一致": replayed == stored_locked,
        "时间线": timeline,
    }
