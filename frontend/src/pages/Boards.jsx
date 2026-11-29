import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function Boards() {
  const [rows, setRows] = useState([]);
  const [orders, setOrders] = useState([]);
  const [name, setName] = useState("新板");
  const [timeoutSec, setTimeoutSec] = useState(8);
  const [drafts, setDrafts] = useState({});
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");

  const load = async () => {
    setErr("");
    try {
      const [boardRows, orderRows] = await Promise.all([api.boards(), api.orders(undefined, "喂中")]);
      setRows(boardRows);
      setOrders(orderRows);
      setDrafts((prev) => {
        const next = { ...prev };
        boardRows.forEach((b) => {
          if (next[b.id] == null) next[b.id] = b.timeout_sec;
        });
        return next;
      });
    } catch (e) {
      setErr(String(e.message || e));
    }
  };

  useEffect(() => {
    load();
  }, []);

  const create = async () => {
    setErr("");
    setMsg("");
    try {
      await api.createBoard({ name, timeout_sec: Number(timeoutSec), note: "" });
      setMsg("已登记");
      await load();
    } catch (e) {
      setErr(String(e.message || e));
    }
  };

  const changeTimeout = async (id) => {
    setErr("");
    setMsg("");
    try {
      const sec = Number(drafts[id]);
      await api.updateTimeout(id, { board_id: id, timeout_sec: sec, note: "板卡册拨杆" });
      setMsg(`板#${id} 超时拨到 ${sec}s`);
      await load();
    } catch (e) {
      setErr(String(e.message || e));
    }
  };

  const retire = async (id) => {
    setErr("");
    setMsg("");
    try {
      await api.retireBoard(id);
      setMsg(`已撤 #${id}`);
      await load();
    } catch (e) {
      setErr(String(e.message || e));
    }
  };

  const openOrderOf = (id) => orders.find((o) => o.board_id === id && o.status === "喂中");

  return (
    <div className="page">
      <h1>板卡册</h1>
      <p className="sub">
        板规超时秒拨杆改值即落超时变更流水；在途喂中单吃快照还是吃最新由板规臂决定，本页不弹任何提问。撤册时若有未收口漏喂或开窗会硬拒。
      </p>
      <div className="panel">
        <div className="row">
          <input value={name} onChange={(e) => setName(e.target.value)} placeholder="板名" />
          <input
            type="number"
            value={timeoutSec}
            onChange={(e) => setTimeoutSec(e.target.value)}
            style={{ width: 100 }}
          />
          <button onClick={create}>登记板卡</button>
          <button className="ghost" onClick={load}>
            刷新
          </button>
        </div>
        {err && <div className="err">{err}</div>}
        {msg && <div className="ok">{msg}</div>}
      </div>
      <div className="panel">
        <table>
          <thead>
            <tr>
              <th>ID</th>
              <th>名称</th>
              <th>板规超时秒</th>
              <th>在途单锁定戳</th>
              <th>闩态</th>
              <th>世代</th>
              <th>最后喂狗</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => {
              const open = openOrderOf(r.id);
              return (
                <tr key={r.id}>
                  <td className="mono">{r.id}</td>
                  <td>{r.name}</td>
                  <td>
                    <div className="lever">
                      <input
                        type="number"
                        min="1"
                        max="120"
                        value={drafts[r.id] ?? r.timeout_sec}
                        onChange={(e) => setDrafts({ ...drafts, [r.id]: e.target.value })}
                        style={{ width: 90 }}
                      />
                      <span className="mono muted-text">现值 {r.timeout_sec}s</span>
                      <button className="ghost" onClick={() => changeTimeout(r.id)}>
                        拨超时
                      </button>
                    </div>
                  </td>
                  <td className="mono">
                    {open ? (
                      <span title={`单#${open.id} · ${open.policy}臂`}>
                        单#{open.id} 锁 {open.locked_timeout_sec}s
                        <span className="muted-text">（快照{open.snapshot_timeout_sec}s）</span>
                      </span>
                    ) : (
                      <span className="muted-text">无在途</span>
                    )}
                  </td>
                  <td>
                    <span className={`tag ${r.latch_state === "开闩" ? "open" : "tripped"}`}>{r.latch_state}</span>
                  </td>
                  <td className="mono">{r.feed_generation}</td>
                  <td className="mono">{r.last_feed_at}</td>
                  <td>
                    <button className="ghost" onClick={() => retire(r.id)}>
                      撤册
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
