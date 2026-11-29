from __future__ import annotations
from fastapi import APIRouter
from app.db import db
from app.services.common import row_to_dict, rows_to_list
from app.services.timeflow import ORDER_OPEN, deadline_preview

router = APIRouter(tags=["对读屏"])


def _order_projection(conn, order: dict) -> dict:
    """组装对读跟随格：单内锁定戳、开喂快照、板规现值、最近跟随痕并置，便于核混站。"""
    board = conn.execute("SELECT * FROM boards WHERE id=?", (order["board_id"],)).fetchone()
    follow = conn.execute(
        "SELECT * FROM timeout_follows WHERE order_id=? ORDER BY id DESC LIMIT 1",
        (order["id"],),
    ).fetchone()
    changes = conn.execute(
        "SELECT COUNT(*) AS c FROM timeout_changes WHERE inflight_order_id=?",
        (order["id"],),
    ).fetchone()["c"]
    return {
        "单": order,
        "开喂快照秒": order["snapshot_timeout_sec"],
        "单内锁定秒": order["locked_timeout_sec"],
        "板规现值秒": board["timeout_sec"] if board else None,
        "跟随臂": order["policy"],
        "最近跟随痕": row_to_dict(follow),
        "期间超时变更数": changes,
        "按锁定戳期限": deadline_preview(order),
    }


@router.get("/对读")
def align_snapshot():
    with db() as conn:
        boards = rows_to_list(conn.execute("SELECT * FROM boards ORDER BY id").fetchall())
        open_windows = rows_to_list(
            conn.execute("SELECT * FROM reset_windows WHERE status='开窗' ORDER BY id").fetchall()
        )
        open_miss = rows_to_list(
            conn.execute("SELECT * FROM miss_ledgers WHERE status='待补' ORDER BY id").fetchall()
        )
        recent_feeds = rows_to_list(
            conn.execute("SELECT * FROM feed_ticks ORDER BY id DESC LIMIT 12").fetchall()
        )
        recent_writes = rows_to_list(
            conn.execute("SELECT * FROM write_attempts ORDER BY id DESC LIMIT 12").fetchall()
        )
        open_orders = rows_to_list(
            conn.execute(
                "SELECT * FROM feed_orders WHERE status=? ORDER BY id", (ORDER_OPEN,)
            ).fetchall()
        )
        follow_grid = [_order_projection(conn, o) for o in open_orders]
        return {
            "板卡投影": boards,
            "开窗投影": open_windows,
            "待补漏喂": open_miss,
            "近节拍": recent_feeds,
            "近写口": recent_writes,
            "在途喂中单": open_orders,
            "对读跟随格": follow_grid,
        }


@router.get("/对读/板/{board_id}")
def align_board(board_id: int):
    with db() as conn:
        board = row_to_dict(conn.execute("SELECT * FROM boards WHERE id=?", (board_id,)).fetchone())
        win = row_to_dict(
            conn.execute(
                "SELECT * FROM reset_windows WHERE board_id=? ORDER BY id DESC LIMIT 1",
                (board_id,),
            ).fetchone()
        )
        miss = row_to_dict(
            conn.execute(
                "SELECT * FROM miss_ledgers WHERE board_id=? ORDER BY id DESC LIMIT 1",
                (board_id,),
            ).fetchone()
        )
        last_feed = row_to_dict(
            conn.execute(
                "SELECT * FROM feed_ticks WHERE board_id=? ORDER BY id DESC LIMIT 1",
                (board_id,),
            ).fetchone()
        )
        order = conn.execute(
            "SELECT * FROM feed_orders WHERE board_id=? AND status=? ORDER BY id DESC LIMIT 1",
            (board_id, ORDER_OPEN),
        ).fetchone()
        order_view = _order_projection(conn, dict(order)) if order else {}
        follows = rows_to_list(
            conn.execute(
                "SELECT * FROM timeout_follows WHERE board_id=? ORDER BY id DESC LIMIT 20",
                (board_id,),
            ).fetchall()
        )
        changes = rows_to_list(
            conn.execute(
                "SELECT * FROM timeout_changes WHERE board_id=? ORDER BY id DESC LIMIT 20",
                (board_id,),
            ).fetchall()
        )
        return {
            "板": board,
            "最近复位窗": win,
            "最近漏喂": miss,
            "最近节拍": last_feed,
            "在途单": order_view,
            "跟随痕": follows,
            "超时流水": changes,
        }
