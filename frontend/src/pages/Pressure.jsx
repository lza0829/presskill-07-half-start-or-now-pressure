import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function Pressure() {
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const load = () => api("/压感").then(setData).catch((e) => setErr(String(e.message || e)));
  useEffect(() => { load(); }, []);
  const p = data?.压感 || {};
  const pct = p.total_mb ? Math.min(100, (p.used_mb / p.total_mb) * 100) : 0;
  const bump = async (delta) => {
    try {
      setErr("");
      const r = await api(delta > 0 ? "/压感/加压" : "/压感/降压", { method: "POST", body: JSON.stringify({ delta_mb: Math.abs(delta) }) });
      if (delta < 0) setMsg(`降压 ${r.降压前分} → ${r.降压后分}（差 ${(r.降压前分 - r.降压后分).toFixed(1)} 分）；在途半压不收口，等半压页判定`);
      else if (r.半压) setMsg(`加压后过触发，自动起半压行 ${r.半压.id}`);
      else setMsg("");
      load();
    } catch (e) { setErr(String(e.message || e)); }
  };
  return (
    <div>
      <h1>压感</h1>
      <p className="lead">看节点内存占用与压力分。过阈要不要重排候选，是候选页的事。降压只动压感，不动在途半压态。</p>
      {err && <div className="err">{err}</div>}
      {msg && <div className="muted">{msg}</div>}
      <div className="grid">
        <div className="card">
          <h2>压力分</h2>
          <div className={`metric ${pct >= 85 ? "kill" : ""}`}>{p.score ?? "-"}</div>
          <div className="bar" style={{ marginTop: 10 }}><i style={{ width: `${pct}%` }} /></div>
          <div className="muted" style={{ marginTop: 8 }}>占用 {p.used_mb ?? "-"} / {p.total_mb ?? "-"} MB · 节点 {data?.节点 ?? "-"}</div>
        </div>
        <div className="card">
          <h2>水位旁读</h2>
          <div className="muted">低 {data?.水位?.low_pct ?? "-"}% · 高 {data?.水位?.high_pct ?? "-"}% · 危 {data?.水位?.crit_pct ?? "-"}%</div>
          <div className="muted" style={{ marginTop: 8 }}>采样 {p.at ?? "-"}</div>
        </div>
      </div>
      <div className="row">
        <button className="primary" onClick={() => bump(200)}>加压 +200</button>
        <button className="ghost" onClick={() => bump(-200)}>降压 -200</button>
        <button onClick={load}>刷新</button>
      </div>
    </div>
  );
}
