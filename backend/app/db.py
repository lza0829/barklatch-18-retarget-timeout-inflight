from __future__ import annotations
import os
import sqlite3
from contextlib import contextmanager
from app.config import get_db_path


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(get_db_path(), check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    # 生产默认 FULL（掉电安全）。测试环境经 BARKLATCH_SYNCHRONOUS=OFF 关闭 fsync，
    # 规避容器/WSL2 挂载盘极慢的日志提交；锁竞争与事务回滚语义不受影响。
    conn.execute(f"PRAGMA synchronous={os.environ.get('BARKLATCH_SYNCHRONOUS', 'FULL')}")
    return conn


@contextmanager
def db():
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@contextmanager
def write_db():
    """立即取库级写锁的写事务（BEGIN IMMEDIATE）。

    所有会改数据的端点都走这里，使“改超时”和“喂中收口”等并发写在同一把写锁上
    严格串行：后到事务在 BEGIN 处等待，待前者提交后再读到权威值，从根上消除
    延迟事务下“先读后写”的写歪斜与半截脏跟随。
    """
    conn = connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS boards (
          id INTEGER PRIMARY KEY,
          name TEXT NOT NULL,
          timeout_sec INTEGER NOT NULL DEFAULT 8,
          latch_state TEXT NOT NULL DEFAULT '开闩',
          feed_generation INTEGER NOT NULL DEFAULT 1,
          last_feed_at TEXT,
          note TEXT
        );
        CREATE TABLE IF NOT EXISTS feed_ticks (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          generation INTEGER NOT NULL,
          at TEXT NOT NULL,
          source TEXT NOT NULL DEFAULT '人工',
          FOREIGN KEY(board_id) REFERENCES boards(id)
        );
        CREATE TABLE IF NOT EXISTS latch_events (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          action TEXT NOT NULL,
          generation INTEGER NOT NULL,
          at TEXT NOT NULL,
          detail TEXT,
          FOREIGN KEY(board_id) REFERENCES boards(id)
        );
        CREATE TABLE IF NOT EXISTS reset_windows (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          status TEXT NOT NULL,
          opened_at TEXT NOT NULL,
          closes_at TEXT,
          forbid_write INTEGER NOT NULL DEFAULT 1,
          FOREIGN KEY(board_id) REFERENCES boards(id)
        );
        CREATE TABLE IF NOT EXISTS write_attempts (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          payload TEXT NOT NULL,
          result TEXT NOT NULL,
          at TEXT NOT NULL,
          note TEXT,
          FOREIGN KEY(board_id) REFERENCES boards(id)
        );
        CREATE TABLE IF NOT EXISTS miss_ledgers (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          status TEXT NOT NULL,
          opened_at TEXT NOT NULL,
          closed_at TEXT,
          detail TEXT NOT NULL,
          FOREIGN KEY(board_id) REFERENCES boards(id)
        );
        CREATE TABLE IF NOT EXISTS events (
          id INTEGER PRIMARY KEY,
          kind TEXT NOT NULL,
          ref TEXT,
          detail TEXT NOT NULL,
          at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS settings (
          key TEXT PRIMARY KEY,
          value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS feed_orders (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          generation INTEGER NOT NULL,
          status TEXT NOT NULL DEFAULT '喂中',
          policy TEXT NOT NULL,
          snapshot_timeout_sec INTEGER NOT NULL,
          locked_timeout_sec INTEGER NOT NULL,
          follow_revision INTEGER NOT NULL DEFAULT 0,
          opened_at TEXT NOT NULL,
          opened_tick_id INTEGER,
          closed_at TEXT,
          close_reason TEXT,
          settled_timeout_sec INTEGER,
          settle_tick_id INTEGER,
          FOREIGN KEY(board_id) REFERENCES boards(id)
        );
        CREATE TABLE IF NOT EXISTS timeout_changes (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          old_timeout_sec INTEGER NOT NULL,
          new_timeout_sec INTEGER NOT NULL,
          revision INTEGER NOT NULL,
          inflight_order_id INTEGER,
          policy TEXT NOT NULL,
          at TEXT NOT NULL,
          note TEXT,
          FOREIGN KEY(board_id) REFERENCES boards(id)
        );
        CREATE TABLE IF NOT EXISTS timeout_follows (
          id INTEGER PRIMARY KEY,
          change_id INTEGER NOT NULL,
          order_id INTEGER NOT NULL,
          board_id INTEGER NOT NULL,
          revision INTEGER NOT NULL,
          result TEXT NOT NULL,
          old_locked_sec INTEGER NOT NULL,
          new_locked_sec INTEGER NOT NULL,
          at TEXT NOT NULL,
          note TEXT,
          FOREIGN KEY(change_id) REFERENCES timeout_changes(id),
          FOREIGN KEY(order_id) REFERENCES feed_orders(id)
        );
        CREATE INDEX IF NOT EXISTS idx_feed_orders_board ON feed_orders(board_id, status);
        CREATE INDEX IF NOT EXISTS idx_timeout_changes_board ON timeout_changes(board_id, id);
        CREATE INDEX IF NOT EXISTS idx_timeout_follows_order ON timeout_follows(order_id, id);
        """
    )
