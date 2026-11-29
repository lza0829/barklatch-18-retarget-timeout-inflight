import React, { useEffect, useState } from "react";
import { api } from "../api";

const POLICY_KEY = "inflight_timeout_policy";

export default function Rules() {
  const [rows, setRows] = useState([]);
  const [events, setEvents] = useState([]);
  const [changes, setChanges] = useState([]);
  const [follows, setFollows] = useState([]);
  const [key, setKey] = useState("reset_window_sec");
  const [value, setValue] = useState("20");
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");

  const load = async () => {
    setErr("");
    try {
      const [settings, eventRows, changeRows, followRows] = await Promise.all([
        api.settings(),
        api.events(),
        api.timeoutChanges(),
        api.timeoutFollows(),
      ]);
      setRows(settings);
      setEvents(eventRows);
      setChanges(changeRows);
      setFollows(followRows);
    } catch (e) {
      setErr(String(e.message || e));
    }
  };

  useEffect(() => {
    load();
  }, []);

  const save = async () => {
    setErr("");
    setMsg("");
    try {
      await api.setSetting({ key, value });
      setMsg("板规已写");
      await load();
    } catch (e) {
      setErr(String(e.message || e));
    }
  };

  const switchPolicy = async (policy) => {
    setErr("");
    setMsg("");
    try {
      await api.setSetting({ key: POLICY_KEY, value: policy });
      setMsg(`在途跟随臂已切为「${policy}」`);
      await load();
    } catch (e) {
      setErr(String(e.message || e));
    }
  };

  const currentPolicy = rows.find((r) => r.key === POLICY_KEY)?.value || "快照";

  return (
    <div className="page">
      <h1>板规</h1>
      <p className="sub">
        默认超时、复位窗长、漏喂是否自动开立，以及在途超时跟随臂。臂切换即时落板规，改超时路径不弹任何提问。
      </p>

      <div className="panel">
        <h3>在途超时跟随臂</h3>
        <div className="row">
          <button
            className={currentPolicy === "快照" ? "" : "ghost"}
            onClick={() => switchPolicy("快照")}
          >
            快照臂：开喂快照锁定，事后改超时不得偷改在途单
          </button>
          <button
            className={currentPolicy === "最新" ? "" : "ghost"}
            onClick={() => switchPolicy("最新")}
          >
            最新臂：在途单跟新秒，每跳留可核跟随痕
          </button>
          <span className="mono muted-text">当前：{currentPolicy}臂</span>
        </div>
        {msg && <div className="ok">{msg}</div>}
        {err && <div className="err">{err}</div>}
      </div>

      <div className="panel">
        <h3>通用板规</h3>
        <div className="row">
          <input value={key} onChange={(e) => setKey(e.target.value)} />
          <input value={value} onChange={(e) => setValue(e.target.value)} />
          <button onClick={save}>写入</button>
          <button className="ghost" onClick={load}>
            刷新
          </button>
        </div>
        <table>
          <thead>
            <tr>
              <th>键</th>
              <th>值</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.key}>
                <td className="mono">{r.key}</td>
                <td className="mono">{r.value}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="panel">
        <h3>超时变更流水</h3>
        <table>
          <thead>
            <tr>
              <th>rev</th>
              <th>板</th>
              <th>旧秒</th>
              <th>新秒</th>
              <th>臂</th>
              <th>在途单</th>
              <th>时间</th>
              <th>备注</th>
            </tr>
          </thead>
          <tbody>
            {changes.map((c) => (
              <tr key={c.id}>
                <td className="mono">{c.revision}</td>
                <td className="mono">{c.board_id}</td>
                <td className="mono">{c.old_timeout_sec}s</td>
                <td className="mono strong">{c.new_timeout_sec}s</td>
                <td className="mono">{c.policy}</td>
                <td className="mono">{c.inflight_order_id ?? "-"}</td>
                <td className="mono">{c.at}</td>
                <td>{c.note}</td>
              </tr>
            ))}
            {!changes.length && (
              <tr>
                <td colSpan="8" className="muted-text">
                  暂无超时变更
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      <div className="panel">
        <h3>跟随痕</h3>
        <table>
          <thead>
            <tr>
              <th>ID</th>
              <th>变更rev</th>
              <th>单</th>
              <th>板</th>
              <th>结果</th>
              <th>旧锁定</th>
              <th>新锁定</th>
              <th>说明</th>
              <th>时间</th>
            </tr>
          </thead>
          <tbody>
            {follows.map((f) => (
              <tr key={f.id}>
                <td className="mono">{f.id}</td>
                <td className="mono">{f.revision}</td>
                <td className="mono">{f.order_id}</td>
                <td className="mono">{f.board_id}</td>
                <td>
                  <span className={`tag ${f.result === "已跟随" ? "open" : "tripped"}`}>{f.result}</span>
                </td>
                <td className="mono">{f.old_locked_sec}s</td>
                <td className="mono strong">{f.new_locked_sec}s</td>
                <td>{f.note}</td>
                <td className="mono">{f.at}</td>
              </tr>
            ))}
            {!follows.length && (
              <tr>
                <td colSpan="9" className="muted-text">
                  暂无跟随痕
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      <div className="panel">
        <h3>事件旁读</h3>
        <table>
          <thead>
            <tr>
              <th>ID</th>
              <th>类型</th>
              <th>详情</th>
              <th>时间</th>
            </tr>
          </thead>
          <tbody>
            {events.map((e) => (
              <tr key={e.id}>
                <td className="mono">{e.id}</td>
                <td>{e.kind}</td>
                <td>{e.detail}</td>
                <td className="mono">{e.at}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
