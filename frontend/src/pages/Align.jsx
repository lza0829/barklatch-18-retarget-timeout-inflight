import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function Align() {
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");

  const load = async () => {
    setErr("");
    try {
      setData(await api.align());
    } catch (e) {
      setErr(String(e.message || e));
    }
  };

  useEffect(() => {
    load();
  }, []);

  return (
    <div className="page">
      <h1>对读屏</h1>
      <p className="sub">
        板卡闩态、开窗、待补漏喂、在途喂中单与对读跟随格同屏互证。跟随格并置开喂快照、单内锁定与板规现值，吃快照与吃最新不得混站。
      </p>
      <div className="panel">
        <div className="row">
          <button className="ghost" onClick={load}>
            刷新对读
          </button>
        </div>
        {err && <div className="err">{err}</div>}
      </div>
      {data && (
        <>
          <div className="panel">
            <h3>对读跟随格 · 在途 {data.对读跟随格?.length || 0} 单</h3>
            <table>
              <thead>
                <tr>
                  <th>单号</th>
                  <th>板</th>
                  <th>跟随臂</th>
                  <th>开喂快照秒</th>
                  <th>单内锁定秒</th>
                  <th>板规现值秒</th>
                  <th>最近跟随痕</th>
                  <th>期间改超时</th>
                  <th>按锁定戳期限</th>
                </tr>
              </thead>
              <tbody>
                {(data.对读跟随格 || []).map((g) => (
                  <tr key={g.单.id} className="row-open">
                    <td className="mono">{g.单.id}</td>
                    <td className="mono">{g.单.board_id}</td>
                    <td className="mono">{g.跟随臂}</td>
                    <td className="mono">{g.开喂快照秒}s</td>
                    <td className="mono strong">{g.单内锁定秒}s</td>
                    <td className="mono">{g.板规现值秒}s</td>
                    <td className="mono">
                      {g.最近跟随痕 ? (
                        <span>
                          <span className={g.最近跟随痕.result === "已跟随" ? "tag open" : "tag tripped"}>
                            {g.最近跟随痕.result}
                          </span>{" "}
                          {g.最近跟随痕.old_locked_sec}s→{g.最近跟随痕.new_locked_sec}s
                        </span>
                      ) : (
                        <span className="muted-text">尚无改超时</span>
                      )}
                    </td>
                    <td className="mono">{g.期间超时变更数} 跳</td>
                    <td className="mono">{g.按锁定戳期限}</td>
                  </tr>
                ))}
                {!(data.对读跟随格 || []).length && (
                  <tr>
                    <td colSpan="9" className="muted-text">
                      无在途喂中单
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>

          <div className="panel">
            <h3>板卡投影</h3>
            <table>
              <thead>
                <tr>
                  <th>ID</th>
                  <th>名称</th>
                  <th>板规超时</th>
                  <th>闩态</th>
                  <th>世代</th>
                  <th>最后喂狗</th>
                </tr>
              </thead>
              <tbody>
                {data.板卡投影?.map((b) => (
                  <tr key={b.id}>
                    <td className="mono">{b.id}</td>
                    <td>{b.name}</td>
                    <td className="mono">{b.timeout_sec}s</td>
                    <td>
                      <span className={`tag ${b.latch_state === "开闩" ? "open" : "tripped"}`}>{b.latch_state}</span>
                    </td>
                    <td className="mono">{b.feed_generation}</td>
                    <td className="mono">{b.last_feed_at}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="panel">
            <h3>待补漏喂 · {data.待补漏喂?.length || 0}</h3>
            <table>
              <thead>
                <tr>
                  <th>ID</th>
                  <th>板</th>
                  <th>详情</th>
                </tr>
              </thead>
              <tbody>
                {(data.待补漏喂 || []).map((m) => (
                  <tr key={m.id}>
                    <td className="mono">{m.id}</td>
                    <td className="mono">{m.board_id}</td>
                    <td>{m.detail}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="panel">
            <h3>开窗投影 · {data.开窗投影?.length || 0}</h3>
            <pre className="mono" style={{ whiteSpace: "pre-wrap", color: "#cbb79a", margin: 0 }}>
              {JSON.stringify(data.开窗投影 || [], null, 2)}
            </pre>
          </div>
        </>
      )}
    </div>
  );
}
