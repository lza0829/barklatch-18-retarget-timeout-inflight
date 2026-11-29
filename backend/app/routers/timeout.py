from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from app.db import db, write_db
from app.services.common import rows_to_list
from app.services.timeflow import TIMEOUT_MAX, TIMEOUT_MIN, FlowConflict, change_board_timeout

router = APIRouter(tags=["板规超时秒"])


class TimeoutIn(BaseModel):
    board_id: int
    timeout_sec: int = Field(ge=TIMEOUT_MIN, le=TIMEOUT_MAX)
    note: str = ""


@router.post("/板卡/{board_id}/超时")
def update_timeout(board_id: int, body: TimeoutIn):
    """改板规超时秒。不在此路径抛任何会话提问：策略由板规决定，行为完全确定。"""
    if body.board_id != board_id:
        raise HTTPException(400, "路径板号与请求体不一致")
    with write_db() as conn:
        try:
            result = change_board_timeout(conn, board_id, body.timeout_sec, body.note)
        except FlowConflict as exc:
            msg = str(exc)
            raise HTTPException(404 if msg == "板不存在" else 409, msg)
        board = conn.execute("SELECT * FROM boards WHERE id=?", (board_id,)).fetchone()
        return {"板": dict(board), **result}


@router.get("/超时/流水")
def list_changes(board_id: int | None = None):
    with db() as conn:
        if board_id is None:
            rows = conn.execute(
                "SELECT * FROM timeout_changes ORDER BY id DESC LIMIT 120"
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM timeout_changes WHERE board_id=? ORDER BY id DESC LIMIT 120",
                (board_id,),
            ).fetchall()
        return rows_to_list(rows)


@router.get("/超时/跟随")
def list_follows(board_id: int | None = None, order_id: int | None = None):
    with db() as conn:
        sql = "SELECT * FROM timeout_follows WHERE 1=1"
        args: list = []
        if board_id is not None:
            sql += " AND board_id=?"
            args.append(board_id)
        if order_id is not None:
            sql += " AND order_id=?"
            args.append(order_id)
        sql += " ORDER BY id DESC LIMIT 120"
        return rows_to_list(conn.execute(sql, args).fetchall())
