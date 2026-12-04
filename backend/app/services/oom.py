from __future__ import annotations
import sqlite3
from app.services.common import now, row_dict


def active_node_id(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT id FROM nodes WHERE active='是' ORDER BY id LIMIT 1").fetchone()
    if not row:
        raise RuntimeError("无活动节点")
    return int(row["id"])


def get_pressure(conn: sqlite3.Connection, node_id: int) -> dict:
    row = conn.execute("SELECT * FROM pressure WHERE node_id=?", (node_id,)).fetchone()
    return row_dict(row)


def get_rules(conn: sqlite3.Connection) -> dict:
    row = conn.execute("SELECT * FROM rules WHERE id=1").fetchone()
    return row_dict(row)


def get_watermarks(conn: sqlite3.Connection, node_id: int) -> dict:
    row = conn.execute("SELECT * FROM watermarks WHERE node_id=?", (node_id,)).fetchone()
    return row_dict(row)


def get_throttle(conn: sqlite3.Connection, node_id: int) -> dict:
    row = conn.execute("SELECT * FROM throttle WHERE node_id=?", (node_id,)).fetchone()
    return row_dict(row)


def add_event(conn: sqlite3.Connection, node_id: int, kind: str, detail: str = "") -> None:
    conn.execute(
        "INSERT INTO events(node_id, kind, detail, at) VALUES (?,?,?,?)",
        (node_id, kind, detail, now()),
    )


def protected_ids(conn: sqlite3.Connection, node_id: int) -> set[int]:
    rows = conn.execute(
        "SELECT proc_id FROM protect WHERE node_id=? AND active='是'",
        (node_id,),
    ).fetchall()
    ids = {int(r["proc_id"]) for r in rows}
    for r in conn.execute(
        "SELECT id FROM procs WHERE node_id=? AND protected='是' AND alive='是'",
        (node_id,),
    ):
        ids.add(int(r["id"]))
    return ids


def list_candidates(conn: sqlite3.Connection, node_id: int) -> list[dict]:
    rules = get_rules(conn)
    sort_key = (rules or {}).get("sort_key") or "oom_score"
    rows = conn.execute(
        "SELECT * FROM procs WHERE node_id=? AND alive='是' ORDER BY id",
        (node_id,),
    ).fetchall()
    prot = protected_ids(conn, node_id)
    items = []
    for r in rows:
        d = row_dict(r)
        d["受护"] = "是" if int(d["id"]) in prot else "否"
        d["可杀"] = "否" if d["受护"] == "是" else "是"
        items.append(d)
    if sort_key == "rss_mb":
        items.sort(key=lambda x: (-int(x["rss_mb"]), int(x["id"])))
    elif sort_key == "started_at":
        items.sort(key=lambda x: (x["started_at"], -int(x["oom_score"])))
    else:
        items.sort(key=lambda x: (-int(x["oom_score"]), -int(x["rss_mb"]), int(x["id"])))
    items.sort(key=lambda x: (0 if x["可杀"] == "是" else 1,))
    return items


def audit_half(conn: sqlite3.Connection, node_id: int) -> list[str]:
    """对读时把错账挑出来。逐行按它自己抄下的口径判，不用全局现压一刀切。

    只听一种口径，只查两种能被对读抓死的错账：
    - 听现压：收口压分低于触发分却 admit='是'，或挂它处决还成功（红线）；
    - 听起压：起压分低于触发分（本就不该起）却 admit='是' 或处决成功。
    "收口过阈却被人工点失败"不在错账内——那是人为回退，不算混听。
    """
    bad: list[str] = []
    rows = conn.execute("SELECT * FROM inflight WHERE node_id=?", (node_id,)).fetchall()
    state_by_id: dict[int, dict] = {}
    for r in rows:
        d = row_dict(r)
        state_by_id[int(d["id"])] = d
        if d.get("state") not in ("完成", "失败"):
            continue
        start_trig = float(d.get("trigger_at_start") or 0)
        if d.get("anchor") == "现压":
            close_ok = float(d.get("score_at_close") or 0) >= start_trig
            if not close_ok and d.get("admit") == "是":
                bad.append(f"混听#{d['id']}:听现压低于触发却放行")
        elif d.get("anchor") == "起压":
            start_ok = float(d.get("score_at_start") or 0) >= start_trig
            if not start_ok and d.get("admit") == "是":
                bad.append(f"错账#{d['id']}:听起压未过阈却放行")

    # 处决放行头：挂半压成功的每笔，必须与对应半压行"听自己口径"的放行结论对得上。
    kills = conn.execute(
        "SELECT * FROM kill_log WHERE node_id=? AND source='半压' AND result='成功' "
        "AND inflight_id IS NOT NULL", (node_id,)
    ).fetchall()
    for k in kills:
        d = state_by_id.get(int(k["inflight_id"]))
        if not d:
            bad.append(f"红线:处决#{k['id']}挂的半压行#{k['inflight_id']}不存在")
            continue
        if d.get("state") == "失败":
            bad.append(f"红线:处决#{k['id']}在半压#{d['id']}已失败时成功")
            continue
        # 听现压口径用处决那一刻的压感复核；听起压口径不看处决当下分。
        if d.get("anchor") == "现压":
            g = half_gate(d, float(dict(k).get("score_seen") or 0), 0.0)
            if g["过阈"] != "是":
                bad.append(f"红线:处决#{k['id']}在现压低于触发时成功")
    return bad


def refresh_verify(conn: sqlite3.Connection, node_id: int) -> None:
    p = get_pressure(conn, node_id)
    alive = conn.execute(
        "SELECT COUNT(*) AS c, COALESCE(SUM(rss_mb),0) AS s FROM procs WHERE node_id=? AND alive='是'",
        (node_id,),
    ).fetchone()
    dead = conn.execute(
        "SELECT COUNT(*) AS c FROM procs WHERE node_id=? AND alive='否'",
        (node_id,),
    ).fetchone()
    th = get_throttle(conn, node_id)
    projections = [
        ("压力册", f"占用{p.get('used_mb',0)}/{p.get('total_mb',0)} 分{p.get('score',0)}"),
        ("进程台账", f"存活{alive['c']} RSS合计{alive['s']} 已死{dead['c']}"),
        ("限流态", f"{th.get('mode','无')}|帽{th.get('cap_mb',0)}"),
    ]
    bad = audit_half(conn, node_id)
    projections.append(("半压对读", "错账无" if not bad else " | ".join(bad)))
    conn.execute("DELETE FROM verify_proj WHERE node_id=?", (node_id,))
    ts = now()
    for kind, proj in projections:
        conn.execute(
            "INSERT INTO verify_proj(node_id, kind, projection, at) VALUES (?,?,?,?)",
            (node_id, kind, proj, ts),
        )


HALF_MODES = ("起压", "现压")
DEFAULT_HALF_MODE = "现压"


def get_setting(conn: sqlite3.Connection, key: str, default: str = "") -> str:
    row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return str(row["value"]) if row else default


def set_setting(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO settings(key, value) VALUES(?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, value),
    )


def get_half_mode(conn: sqlite3.Connection) -> str:
    mode = get_setting(conn, "half_mode", DEFAULT_HALF_MODE)
    return mode if mode in HALF_MODES else DEFAULT_HALF_MODE


def set_half_mode(conn: sqlite3.Connection, mode: str) -> str:
    if mode not in HALF_MODES:
        raise ValueError(f"口径只能是 {'/'.join(HALF_MODES)}")
    set_setting(conn, "half_mode", mode)
    return mode


def half_open(conn: sqlite3.Connection, node_id: int, kind: str, target: str) -> dict:
    """起一笔半压。起压分、触发分、口径、放行基线全部抄下，收口只认这一份。"""
    p = get_pressure(conn, node_id)
    rules = get_rules(conn)
    score = float(p.get("score") or 0)
    trigger = float((rules or {}).get("trigger_score") or 0)
    mode = get_half_mode(conn)
    cur = conn.execute(
        "INSERT INTO inflight(node_id, kind, target, state, score_at_start, "
        "trigger_at_start, allow_kill, anchor, admit, proc_id, at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (
            node_id, kind, target, "进行中", score, trigger,
            (rules or {}).get("allow_kill", "是"), mode, "否", None, now(),
        ),
    )
    row = conn.execute(
        "SELECT * FROM inflight WHERE id=?", (cur.lastrowid,)
    ).fetchone()
    return row_dict(row)


def half_gate(row: dict, cur_score: float, _cur_trigger: float) -> dict:
    """按这笔半压自己抄下的口径给一条判定，绝不在一次判定里混听两种分。

    起压口径：分与触发分都听起压那一刻；
    现压口径：分听收口当下，触发分仍只听起压时抄下的那一份 ——
    压规触发分本拍只旁读，改触发分不得充当降压/放行的杠杆。
    """
    anchor = str(row.get("anchor") or DEFAULT_HALF_MODE)
    if anchor not in HALF_MODES:
        anchor = DEFAULT_HALF_MODE
    triggered_at_start = float(row.get("score_at_start") or 0) >= float(row.get("trigger_at_start") or 0)
    if anchor == "起压":
        ref_score = float(row.get("score_at_start") or 0)
        ref_trigger = float(row.get("trigger_at_start") or 0)
        passed = ref_score >= ref_trigger
    else:
        ref_score = float(cur_score)
        ref_trigger = float(row.get("trigger_at_start") or 0)
        passed = ref_score >= ref_trigger
    return {
        "口径": anchor,
        "听分": ref_score,
        "触发分": ref_trigger,
        "过阈": "是" if passed else "否",
        "起压过阈": "是" if triggered_at_start else "否",
    }


def half_close(conn: sqlite3.Connection, node_id: int, inflight_id: int, success: bool) -> dict:
    row = conn.execute(
        "SELECT * FROM inflight WHERE id=? AND node_id=?", (inflight_id, node_id)
    ).fetchone()
    if not row:
        raise LookupError("半压行不存在")
    d = row_dict(row)
    if d.get("state") != "进行中":
        raise ValueError(f"半压已收口:{d.get('state')}")
    p = get_pressure(conn, node_id)
    rules = get_rules(conn)
    cur_score = float(p.get("score") or 0)
    cur_trigger = float((rules or {}).get("trigger_score") or 0)
    gate = half_gate(d, cur_score, cur_trigger)
    # 收口成败只听一个口径：起压看起点高压口径，现压看收口当下。
    ok = bool(success) and gate["过阈"] == "是"
    state = "完成" if ok else "失败"
    admit = "是" if ok else "否"
    conn.execute(
        "UPDATE inflight SET state=?, score_at_close=?, admit=? WHERE id=?",
        (state, cur_score, admit, inflight_id),
    )
    out = {**d, "state": state, "score_at_close": cur_score, "admit": admit, **gate}
    return out


def half_kill_gate(conn: sqlite3.Connection, node_id: int, inflight_id: int | None) -> dict:
    """处决前对半压的放行复核。

    一次只听一种：这笔半压起时抄了哪种口径，放行就只按哪种分判。
    听起压：按起压分，现压再低也不得否决；
    听现压：按处决当下压感，现压低于触发即不得放行。
    """
    if inflight_id is None:
        return {"放行": "是", "理由": "无半压直杀", "口径": "直杀"}
    row = conn.execute(
        "SELECT * FROM inflight WHERE id=? AND node_id=?", (inflight_id, node_id)
    ).fetchone()
    if not row:
        raise LookupError("半压行不存在")
    d = row_dict(row)
    p = get_pressure(conn, node_id)
    rules = get_rules(conn)
    gate = half_gate(d, float(p.get("score") or 0), float((rules or {}).get("trigger_score") or 0))
    if d.get("state") == "失败":
        return {**d, "放行": "否", "理由": "半压已失败", **gate}
    if gate["过阈"] != "是":
        return {**d, "放行": "否", "理由": "半压未过阈", **gate}
    label = "半压已放行" if d.get("state") == "完成" else "半压过阈"
    return {**d, "放行": "是", "理由": label, **gate}


def recompute_score(conn: sqlite3.Connection, node_id: int) -> float:
    p = get_pressure(conn, node_id)
    if not p or not p.get("total_mb"):
        return 0.0
    used = int(p["used_mb"])
    total = int(p["total_mb"])
    score = round(used / total * 100.0, 1)
    conn.execute(
        "UPDATE pressure SET score=?, at=? WHERE node_id=?",
        (score, now(), node_id),
    )
    return score


def bump_pressure(conn: sqlite3.Connection, node_id: int, delta_mb: int) -> dict:
    p = get_pressure(conn, node_id)
    used = max(0, min(int(p["total_mb"]), int(p["used_mb"]) + delta_mb))
    conn.execute(
        "UPDATE pressure SET used_mb=?, at=? WHERE node_id=?",
        (used, now(), node_id),
    )
    score = recompute_score(conn, node_id)
    out = get_pressure(conn, node_id)
    out["score"] = score
    return out
