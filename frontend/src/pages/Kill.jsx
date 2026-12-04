import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function Kill() {
  const [data, setData] = useState(null);
  const [cands, setCands] = useState([]);
  const [halves, setHalves] = useState([]);
  const [procId, setProcId] = useState("");
  const [inflightId, setInflightId] = useState("");
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const load = async () => {
    try {
      setErr("");
      const [k, c, h] = await Promise.all([api("/处决"), api("/候选"), api("/半压")]);
      setData(k);
      setCands(c.候选 || []);
      setHalves((h.半压 || []).filter((r) => r.state === "进行中" || r.state === "完成"));
      if (!procId && c.候选?.length) setProcId(String(c.候选.find((x) => x.可杀 === "是")?.id || c.候选[0].id));
    } catch (e) { setErr(String(e.message || e)); }
  };
  useEffect(() => { load(); }, []);
  const submit = async (direct) => {
    try {
      setErr("");
      if (direct && cands.find((c) => String(c.id) === String(procId))?.name === "编译器-甲") {
        setMsg("编译器-甲（庚甲）是灰签样例，直杀须另袋登记。");
        return;
      }
      const body = direct
        ? { proc_id: Number(procId), direct: true }
        : { proc_id: Number(procId), inflight_id: inflightId ? Number(inflightId) : null };
      const r = await api("/处决", { method: "POST", body: JSON.stringify(body) });
      setMsg(`${r.结果} · ${r.进程} · 来源 ${r.来源} · ${r.签} · 压感分 ${r.压感分}${r.半压 ? ` · 半压${r.半压.放行}(${r.半压.理由})` : ""}`);
      load();
    } catch (e) { setErr(String(e.message || e)); }
  };
  return (
    <div>
      <h1>处决</h1>
      <p className="lead">对候选下达处决。挂半压的处决按该半压的放行结论；不经半压的直杀另成一袋。</p>
      {err && <div className="err">{err}</div>}
      {msg && <div className="muted">{msg}</div>}
      <div className="row">
        <select value={procId} onChange={(e) => setProcId(e.target.value)}>
          {cands.map((c) => <option key={c.id} value={c.id}>{c.id} {c.name} RSS{c.rss_mb}</option>)}
        </select>
        <select value={inflightId} onChange={(e) => setInflightId(e.target.value)}>
          <option value="">（直杀 · 无半压）</option>
          {halves.map((h) => <option key={h.id} value={h.id}>半压#{h.id} {h.target} [{h.state}]</option>)}
        </select>
        <button className="primary" onClick={() => submit(false)}>下达处决</button>
        <button className="ghost" onClick={() => submit(true)}>直杀（无半压）</button>
        <button onClick={load}>刷新</button>
      </div>
      <div className="card">
        <table>
          <thead><tr><th>ID</th><th>进程</th><th>结果</th><th>来源</th><th>签</th><th>半压行</th><th>载荷长</th><th>压感分</th><th>时刻</th></tr></thead>
          <tbody>
            {(data?.回执 || []).map((r) => (
              <tr key={r.id}>
                <td>{r.id}</td><td>{r.proc_name}</td>
                <td className={String(r.result).startsWith("成功") ? "ok" : "bad"}>{r.result}</td>
                <td>{r.source ?? "直杀"}</td><td>{r.sign ?? "-"}</td><td>{r.inflight_id ?? "-"}</td><td>{r.payload_len ?? "-"}</td>
                <td>{r.score_seen}</td><td>{r.at}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
