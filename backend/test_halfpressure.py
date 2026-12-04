import os
import tempfile

os.environ["PRESSKILL_DB"] = tempfile.mktemp(suffix=".db")

from fastapi.testclient import TestClient
from app.main import app
from app.db import db
from app.services import oom as om

c = TestClient(app)


def reset():
    # 每个场景前恢复主节点高压、无半压、压规默认
    with db() as conn:
        conn.execute("UPDATE pressure SET used_mb=7400, total_mb=8192, score=90.3 WHERE node_id=1")
        conn.execute("DELETE FROM inflight")
        conn.execute("DELETE FROM kill_log")
        conn.execute("DELETE FROM events")
        conn.execute("UPDATE rules SET trigger_score=85.0, allow_kill='是', throttle_only='否', frozen='否' WHERE id=1")
        conn.execute("UPDATE nodes SET active='否'")
        conn.execute("UPDATE nodes SET active='是' WHERE id=1")
        conn.execute("UPDATE procs SET alive='是' WHERE node_id=1")
        conn.execute("UPDATE throttle SET mode='关闭', cap_mb=0 WHERE node_id=1")


def score():
    return c.get("/api/压感").json()["压感"]["score"]


def test_now_pressure_doctrine():
    reset()
    c.post("/api/口径", json={"mode": "现压"})
    row = c.post("/api/半压", json={"kind": "升压", "target": "庚"}).json()["半压"]
    hid = row["id"]
    assert row["score_at_start"] == 90.3
    assert row["trigger_at_start"] == 85.0
    # 降压到触发分以下
    r = c.post("/api/压感/降压", json={"delta_mb": 600}).json()
    assert r["降压后分"] < 85.0, r
    # 中途半压态不被改写
    listing = c.get("/api/半压").json()["半压"]
    assert [h for h in listing if h["id"] == hid][0]["state"] == "进行中"
    # 收口：听现压 -> 失败
    out = c.post("/api/半压/收口", json={"id": hid, "success": True}).json()
    assert out["结果"] == "失败", out
    assert out["放行"] == "否", out
    assert out["口径"] == "现压"
    assert out["半压"]["state"] == "失败"
    # 挂这笔半压处决 -> 必须失败（不得按高压放行）
    k = c.post("/api/处决", json={"proc_id": 1, "inflight_id": hid}).json()
    assert k["结果"].startswith("失败"), k


def test_start_pressure_doctrine():
    reset()
    c.post("/api/口径", json={"mode": "起压"})
    row = c.post("/api/半压", json={"kind": "升压", "target": "庚"}).json()["半压"]
    hid = row["id"]
    c.post("/api/压感/降压", json={"delta_mb": 600})
    # 收口：听起压 -> 完成，即便现压已低
    out = c.post("/api/半压/收口", json={"id": hid, "success": True}).json()
    assert out["结果"] == "完成", out
    assert out["放行"] == "是", out
    assert out["口径"] == "起压"
    # 挂这笔半压处决 -> 按起压高压口径放行
    k = c.post("/api/处决", json={"proc_id": 1, "inflight_id": hid}).json()
    assert k["结果"] == "成功", k


def test_no_mixed_accounting():
    # 听现压但失败后半压态不能还按高压放行
    reset()
    c.post("/api/口径", json={"mode": "现压"})
    hid = c.post("/api/半压", json={"kind": "升压", "target": "庚"}).json()["半压"]["id"]
    c.post("/api/压感/降压", json={"delta_mb": 600})
    c.post("/api/半压/收口", json={"id": hid, "success": True})
    k = c.post("/api/处决", json={"proc_id": 1, "inflight_id": hid}).json()
    assert k["结果"].startswith("失败")
    # 听起压却因现压失败：人为传 success=False 时半压失败，不得再放行
    reset()
    c.post("/api/口径", json={"mode": "起压"})
    hid = c.post("/api/半压", json={"kind": "升压", "target": "庚"}).json()["半压"]["id"]
    out = c.post("/api/半压/收口", json={"id": hid, "success": False}).json()
    assert out["结果"] == "失败"
    k = c.post("/api/处决", json={"proc_id": 1, "inflight_id": hid}).json()
    assert k["结果"].startswith("失败")


def test_direct_kill_separate_bag():
    reset()
    # 不经半压直杀，另袋（source=直杀，inflight_id 空，载荷长度不同于半压）
    k = c.post("/api/处决", json={"proc_id": 1, "direct": True}).json()
    assert k["来源"] == "直杀"
    assert k["结果"] == "成功"
    # 半压载荷
    hid = c.post("/api/半压", json={"kind": "升压", "target": "庚"}).json()["半压"]["id"]
    k2 = c.post("/api/处决", json={"proc_id": 2, "inflight_id": hid}).json()
    rows = c.get("/api/处决").json()["回执"]
    direct = [r for r in rows if r["source"] == "直杀"][0]
    half = [r for r in rows if r["source"] == "半压"][0]
    assert direct["payload_len"] != half["payload_len"]


def test_standby_list_untouched():
    reset()
    c.post("/api/节点/切换", json={"node_id": 2})
    before = len(c.get("/api/半压").json()["半压"])
    c.post("/api/节点/切换", json={"node_id": 1})
    c.post("/api/压感/降压", json={"delta_mb": 600})
    c.post("/api/节点/切换", json={"node_id": 2})
    after = len(c.get("/api/半压").json()["半压"])
    assert after - before == 0


def test_persistence_five_fields():
    reset()
    c.post("/api/口径", json={"mode": "现压"})
    hid = c.post("/api/半压", json={"kind": "升压", "target": "庚"}).json()["半压"]["id"]
    c.post("/api/压感/降压", json={"delta_mb": 600})
    c.post("/api/半压/收口", json={"id": hid, "success": True})
    with db() as conn:
        d = dict(conn.execute("SELECT * FROM inflight WHERE id=?", (hid,)).fetchone())
        rules = dict(conn.execute("SELECT * FROM rules WHERE id=1").fetchone())
    # 五格：起压分、收口压分、半压态、处决放行、半压行号
    assert d["id"] == hid
    assert d["score_at_start"] == 90.3
    assert d["score_at_close"] is not None
    assert d["state"] == "失败"
    assert d["admit"] == "否"
    assert d["trigger_at_start"] == rules["trigger_score"] == 85.0


def test_trigger_change_is_not_a_pressure_lever():
    """改触发分不得充当降压入口：半压收口只认起压抄下的触发分。"""
    reset()
    c.post("/api/口径", json={"mode": "现压"})
    hid = c.post("/api/半压", json={"kind": "升压", "target": "庚"}).json()["半压"]["id"]
    # 不降压，只把触发分抬到 95 —— 现压 90.3 现在"低于"触发
    c.post("/api/压规", json={"trigger_score": 95.0})
    out = c.post("/api/半压/收口", json={"id": hid, "success": True}).json()
    # 收口只认起压时抄的 85，仍应完成
    assert out["结果"] == "完成", out
    assert out["半压"]["触发分"] == 85.0, out


def test_restart_persistence():
    """进程重开后：起压分、收口压分、半压态、处决放行、半压行号五格仍可读。"""
    reset()
    c.post("/api/口径", json={"mode": "现压"})
    hid = c.post("/api/半压", json={"kind": "升压", "target": "庚"}).json()["半压"]["id"]
    c.post("/api/压感/降压", json={"delta_mb": 600})
    c.post("/api/半压/收口", json={"id": hid, "success": True})
    # 直接重连数据库（等同重开进程）后读回
    with db() as conn:
        d = dict(conn.execute("SELECT * FROM inflight WHERE id=?", (hid,)).fetchone())
    assert d["id"] == hid
    assert d["score_at_start"] == 90.3
    assert d["score_at_close"] is not None
    assert d["state"] == "失败"
    assert d["admit"] == "否"
    assert d["anchor"] == "现压"


def test_duika_red_flag_when_mixed():
    """对读必须在混听时报错账。"""
    reset()
    c.post("/api/口径", json={"mode": "现压"})
    hid = c.post("/api/半压", json={"kind": "升压", "target": "庚"}).json()["半压"]["id"]
    c.post("/api/压感/降压", json={"delta_mb": 600})
    c.post("/api/半压/收口", json={"id": hid, "success": True})
    proj = c.get("/api/对读").json()["投影"]
    half = [p for p in proj if p["kind"] == "半压对读"][0]
    assert half["projection"] == "错账无", half  # 一致口径不应报错
    # 人为篡改：把失败半压的 admit 改成"是"，对读须挑出来
    with db() as conn:
        conn.execute("UPDATE inflight SET admit='是' WHERE id=?", (hid,))
    proj = c.get("/api/对读").json()["投影"]
    half = [p for p in proj if p["kind"] == "半压对读"][0]
    assert "混听" in half["projection"] or "红线" in half["projection"], half


def test_manual_fail_of_passed_half_is_not_mixed_accounting():
    """听起压起压过阈、收口按起压应完成；即便人工点失败，也不算混听——对读应仍判无错账。"""
    reset()
    c.post("/api/口径", json={"mode": "起压"})
    c.post("/api/压感/加压", json={"delta_mb": 1600})  # 拉到高压，自动半压
    res = c.post("/api/半压", json={"kind": "升压", "target": "庚"}).json()["半压"]
    hid = res["id"]
    c.post("/api/压感/降压", json={"delta_mb": 600})
    out = c.post("/api/半压/收口", json={"id": hid, "success": False}).json()
    assert out["结果"] == "失败", out
    # 人为回退不是混听：对读仍无错账
    proj = c.get("/api/对读").json()["投影"]
    half = [p for p in proj if p["kind"] == "半压对读"][0]
    assert half["projection"] == "错账无", half


def test_red_line_now_pressure_kill_below_trigger():
    """听现压，现压已低于触发，还硬挂这笔半压处决成功，对读必须红。"""
    reset()
    c.post("/api/口径", json={"mode": "现压"})
    hid = c.post("/api/半压", json={"kind": "升压", "target": "庚"}).json()["半压"]["id"]
    # 半压仍在途，降压到触发下
    c.post("/api/压感/降压", json={"delta_mb": 600})
    # 篡改：把这笔在途半压强行 admit=是、标完成，模拟错账
    with db() as conn:
        conn.execute("UPDATE inflight SET admit='是', state='完成', score_at_close=83.0 WHERE id=?", (hid,))
    # 现在挂它处决：现压 83 < 触发 85，half_kill_gate 应判未过阈 -> 失败
    k = c.post("/api/处决", json={"proc_id": 1, "inflight_id": hid}).json()
    assert k["结果"].startswith("失败"), k
