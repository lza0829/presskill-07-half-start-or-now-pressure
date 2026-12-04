import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function Half() {
  const [data, setData] = useState(null);
  const [target, setTarget] = useState("庚");
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const load = () => api("/半压").then(setData).catch((e) => setErr(String(e.message || e)));
  useEffect(() => { load(); }, []);
  const open = async () => {
    try {
      setErr("");
      const r = await api("/半压", { method: "POST", body: JSON.stringify({ kind: "升压", target }) });
      setMsg(`已起半压行 ${r.半压?.id} · 起压分 ${r.半压?.score_at_start ?? "-"} · 口径 ${r.半压?.anchor ?? "-"}`);
      load();
    } catch (e) { setErr(String(e.message || e)); }
  };
  const finish = async (id, success) => {
    try {
      setErr("");
      const r = await api("/半压/收口", { method: "POST", body: JSON.stringify({ id, success }) });
      setMsg(`收口 ${r.结果} · 口径听${r.口径} · 听分 ${r.半压?.听分 ?? "-"} / 触发 ${r.半压?.触发分 ?? "-"} · 收口压分 ${r.收口压分} · 放行 ${r.放行}`);
      load();
    } catch (e) { setErr(String(e.message || e)); }
  };
  const switchMode = async (mode) => {
    try {
      setErr("");
      await api("/口径", { method: "POST", body: JSON.stringify({ mode }) });
      setMsg(`收口口径改为 ${mode}（只影响新起的半压，已在途按起时口径）`);
      load();
    } catch (e) { setErr(String(e.message || e)); }
  };
  return (
    <div>
      <h1>半压</h1>
      <p className="lead">升压过程中的在途行。起压时抄下压力分、触发分与收口口径；收口只听一种，半截降压不会改写半压态。</p>
      {err && <div className="err">{err}</div>}
      {msg && <div className="muted">{msg}</div>}
      <div className="card">
        <h2>收口口径</h2>
        <div className="muted">当前新起半压的口径 <b>{data?.口径 ?? "-"}</b>。听起压分：成败按起压时高压口径；听现压分：成败按收口当下压力分。</div>
        <div className="row">
          <button className={data?.口径 === "现压" ? "primary" : "ghost"} onClick={() => switchMode("现压")}>听现压分</button>
          <button className={data?.口径 === "起压" ? "primary" : "ghost"} onClick={() => switchMode("起压")}>听起压分</button>
        </div>
      </div>
      <div className="row">
        <input value={target} onChange={(e) => setTarget(e.target.value)} placeholder="半压名，如 庚" />
        <button className="primary" onClick={open}>开半压</button>
        <button onClick={load}>刷新</button>
      </div>
      <div className="card">
        <table>
          <thead>
            <tr>
              <th>行号</th><th>种类</th><th>目标</th><th>状态</th>
              <th>起压分</th><th>触发分</th><th>口径</th><th>收口压分</th><th>放行</th><th></th>
            </tr>
          </thead>
          <tbody>
            {(data?.半压 || []).map((r) => (
              <tr key={r.id}>
                <td>{r.id}</td><td>{r.kind}</td><td>{r.target}</td>
                <td className={r.state === "失败" ? "bad" : r.state === "完成" ? "ok" : ""}>{r.state}</td>
                <td>{r.score_at_start}{r.target === "庚" ? " (庚)" : ""}</td>
                <td>{r.trigger_at_start ?? "-"}</td>
                <td>{r.anchor ?? "-"}</td>
                <td>{r.score_at_close ?? "-"}</td>
                <td>{r.admit ?? "-"}</td>
                <td>{r.state === "进行中" && (
                  <>
                    <button onClick={() => finish(r.id, true)}>完成</button>{" "}
                    <button onClick={() => finish(r.id, false)}>失败</button>
                  </>
                )}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
