from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from app.db import db, write_db
from app.services.common import row_to_dict, rows_to_list
from app.services.timeflow import (
    FlowConflict,
    close_feed_order,
    open_feed_order,
    replay_order,
)

router = APIRouter(tags=["喂狗节拍"])


class FeedIn(BaseModel):
    board_id: int
    source: str = Field(default="人工")


@router.get("/节拍")
def list_ticks(board_id: int | None = None):
    with db() as conn:
        if board_id is None:
            rows = conn.execute(
                "SELECT * FROM feed_ticks ORDER BY id DESC LIMIT 80"
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM feed_ticks WHERE board_id=? ORDER BY id DESC LIMIT 80",
                (board_id,),
            ).fetchall()
        return rows_to_list(rows)


@router.get("/喂中单")
def list_orders(board_id: int | None = None, status: str | None = None):
    with db() as conn:
        sql = "SELECT * FROM feed_orders WHERE 1=1"
        args: list = []
        if board_id is not None:
            sql += " AND board_id=?"
            args.append(board_id)
        if status is not None:
            sql += " AND status=?"
            args.append(status)
        sql += " ORDER BY id DESC LIMIT 120"
        return rows_to_list(conn.execute(sql, args).fetchall())


@router.get("/喂中单/{order_id}/重放")
def replay(order_id: int):
    """读侧重放：用超时变更流水重算在途单锁定戳，核对是否与单内戳一致（可重放、不混站）。"""
    with db() as conn:
        try:
            return replay_order(conn, order_id)
        except FlowConflict as exc:
            raise HTTPException(404, str(exc))


@router.post("/节拍/喂狗")
def feed(body: FeedIn):
    """开喂：建节拍并同笔开在途喂中单（含开喂超时快照与单内锁定超时戳）。"""
    with write_db() as conn:
        try:
            order = open_feed_order(conn, body.board_id, body.source)
        except FlowConflict as exc:
            msg = str(exc)
            raise HTTPException(404 if msg == "板不存在" else 409, msg)
        tick = conn.execute(
            "SELECT * FROM feed_ticks WHERE id=?", (order["opened_tick_id"],)
        ).fetchone()
        return {"单": order, "节拍": row_to_dict(tick)}


@router.post("/节拍/收口")
def settle(body: FeedIn):
    """在途喂中单收口：严格按单内锁定超时戳结算，同笔提交。"""
    with write_db() as conn:
        try:
            order = close_feed_order(conn, body.board_id, body.source)
        except FlowConflict as exc:
            msg = str(exc)
            raise HTTPException(404 if msg == "板不存在" else 409, msg)
        tick = conn.execute(
            "SELECT * FROM feed_ticks WHERE id=?", (order["settle_tick_id"],)
        ).fetchone()
        return {"单": order, "节拍": row_to_dict(tick)}
