import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function Feeds() {
  const [boards, setBoards] = useState([]);
  const [ticks, setTicks] = useState([]);
  const [orders, setOrders] = useState([]);
  const [boardId, setBoardId] = useState(1);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");

  const load = async () => {
    setErr("");
    try {
      const b = await api.boards();
      setBoards(b);
      const [tickRows, orderRows] = await Promise.all([api.feeds(), api.orders()]);
      setTicks(tickRows);
      setOrders(orderRows);
      if (b.length && !b.find((x) => x.id === boardId)) setBoardId(b[0].id);
    } catch (e) {
      setErr(String(e.message || e));
    }
  };

  useEffect(() => {
    load();
  }, []);

  const run = async (fn, okText) => {
    setErr("");
    setMsg("");
    try {
      await fn();
      setMsg(okText);
      await load();
    } catch (e) {
      setErr(String(e.message || e));
    }
  };

  return (
    <div className="page">
      <h1>喂狗节拍</h1>
      <p className="sub">
        开喂即建在途喂中单，开喂瞬间超时秒快照进单并锁定；收口严格按单内锁定超时戳。已扳闩时须先恢复才能喂。
      </p>
      <div className="panel">
        <div className="row">
          <select value={boardId} onChange={(e) => setBoardId(Number(e.target.value))}>
            {boards.map((b) => (
              <option key={b.id} value={b.id}>
                #{b.id} {b.name} · 板规{b.timeout_sec}s
              </option>
            ))}
          </select>
          <button onClick={() => run(() => api.feed({ board_id: Number(boardId), source: "人工" }), "已开喂建单")}>
            开喂（建在途单）
          </button>
          <button
            className="danger"
            onClick={() => run(() => api.settle({ board_id: Number(boardId), source: "收口" }), "已按单内锁定秒收口")}
          >
            收口在途单
          </button>
          <button className="ghost" onClick={load}>
            刷新
          </button>
        </div>
        <div className="tick-strip">
          {ticks.slice(0, 16).map((t) => (
            <div key={t.id} className="tick on" title={`#${t.board_id} g${t.generation}`} />
          ))}
        </div>
        {err && <div className="err">{err}</div>}
        {msg && <div className="ok">{msg}</div>}
      </div>

      <div className="panel">
        <h3>喂中单 · 单内锁定超时戳</h3>
        <table>
          <thead>
            <tr>
              <th>单号</th>
              <th>板</th>
              <th>状态</th>
              <th>跟随臂</th>
              <th>开喂快照戳</th>
              <th>单内锁定戳</th>
              <th>跟随版本</th>
              <th>收口秒</th>
              <th>开喂时间</th>
              <th>收口时间</th>
            </tr>
          </thead>
          <tbody>
            {orders.map((o) => (
              <tr key={o.id} className={o.status === "喂中" ? "row-open" : ""}>
                <td className="mono">{o.id}</td>
                <td className="mono">{o.board_id}</td>
                <td>
                  <span className={`tag ${o.status === "喂中" ? "tripped" : "open"}`}>{o.status}</span>
                </td>
                <td className="mono">{o.policy}</td>
                <td className="mono">{o.snapshot_timeout_sec}s</td>
                <td className="mono strong">{o.locked_timeout_sec}s</td>
                <td className="mono">rev{o.follow_revision}</td>
                <td className="mono">{o.settled_timeout_sec != null ? `${o.settled_timeout_sec}s` : "-"}</td>
                <td className="mono">{o.opened_at}</td>
                <td className="mono">{o.closed_at || "-"}</td>
              </tr>
            ))}
            {!orders.length && (
              <tr>
                <td colSpan="10" className="muted-text">
                  暂无喂中单
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      <div className="panel">
        <h3>节拍流水</h3>
        <table>
          <thead>
            <tr>
              <th>ID</th>
              <th>板</th>
              <th>世代</th>
              <th>来源</th>
              <th>时间</th>
            </tr>
          </thead>
          <tbody>
            {ticks.map((t) => (
              <tr key={t.id}>
                <td className="mono">{t.id}</td>
                <td className="mono">{t.board_id}</td>
                <td className="mono">{t.generation}</td>
                <td>{t.source}</td>
                <td className="mono">{t.at}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
