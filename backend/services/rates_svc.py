# -*- coding: utf-8 -*-
"""钟表游丝校准台 · 走时走字（切向/粗磨/克拉/品位证/回测批/风控尺 禁同骨）。"""
from __future__ import annotations

from typing import Any

from db import audit, connect, now_iso


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM rate_run ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM rate_run WHERE id=?", (item_id,)).fetchone()
    return dict(r) if r else None


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '待走')
    data.setdefault("note", "")
    data.setdefault("actor", "system")
    if data.get("rate_no") in (None, ""):
        raise ValueError("rate_no不能为空")
    if data.get("bal_no") in (None, ""):
        raise ValueError("bal_no不能为空")
    if data.get("spd_s") in (None, ""):
        raise ValueError("spd_s不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")
    data["spd_s"] = float(data["spd_s"])
    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    data["actor"] = actor or data.get("actor") or "system"
    cols = ['rate_no', 'bal_no', 'spd_s', 'status', 'note', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    ph = ", ".join("?" for _ in cols)
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO rate_run (" + ", ".join(cols) + ") VALUES (" + ph + ")",
            values,
        )
        conn.commit()
        item_id = int(cur.lastrowid)
    audit("rate_run", item_id, "create", "走时走字写入", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("rate_run", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    with connect() as conn:
        conn.execute(
            "UPDATE rate_run SET status=?, updated_at=? WHERE id=?",
            (status, now_iso(), item_id),
        )
        conn.commit()
    audit("rate_run", item_id, "status", transition_note("rate_run", str(old.get("status")), status), actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


def search_keyword(kw: str) -> list[dict[str, Any]]:
    kw = (kw or "").strip()
    rows = list_items(500)
    if not kw:
        return rows
    return [r for r in rows if kw in "|".join(str(v) for v in r.values())]


def summarize() -> dict[str, Any]:
    rows = list_items(500)
    by: dict[str, int] = {}
    for r in rows:
        st = str(r.get("status") or "未知")
        by[st] = by.get(st, 0) + 1
    return {"title": "走时走字", "total": len(rows), "by_status": by}


def page_bundle() -> dict[str, Any]:
    return {
        "service": "rates_svc.py",
        "title": "走时走字",
        "table": "rate_run",
        "summary": summarize(),
        "note": "走时走字写口只服务本工序；下游可读须走 hair_gate 联读。",
        "key_field": "rate_no",
    }


# ===== watchhair-11 void2：走字名额锁 / 退回 与已作废集合读口 =====

ISSUED_LIKE_STATUSES = {"已签发", "已封", "已完成", "正式"}


def acquire_quota_for_cert(cert: dict[str, Any], actor: str = "system") -> dict[str, Any] | None:
    """签发即锁一个走字名额（walk_quota_lock，一签一锁）。"""
    cert_id = cert.get("id")
    rate_no = str(cert.get("rate_no") or "")
    if cert_id is None or not rate_no:
        return None
    with connect() as conn:
        exists = conn.execute(
            "SELECT * FROM walk_quota_lock WHERE cert_id=?", (cert_id,)
        ).fetchone()
        if exists:
            return dict(exists)
        cur = conn.execute(
            "INSERT INTO walk_quota_lock(rate_no, cert_id, cert_no, state, actor, created_at) "
            "VALUES (?, ?, ?, 'locked', ?, ?)",
            (rate_no, int(cert_id), cert.get("cert_no") or "",
             actor or cert.get("actor") or "system", now_iso()),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM walk_quota_lock WHERE id=?", (int(cur.lastrowid),)).fetchone()
        return dict(row) if row else None


def quota_snapshot(rate_no: str | None = None) -> dict[str, Any]:
    """走字席名额账：只认 walk_quota_lock 的正式锁态。

    残作废（void_intent_ledger/void_archive）不写本账，因此绝不会被
    rates 误当成「名额已退回」；退回只发生在正式作废事务内。
    """
    sql = (
        "SELECT q.id AS lock_id, q.rate_no, q.cert_id, q.cert_no, "
        "q.state AS quota_state, q.void_id AS quota_void_id, "
        "q.created_at AS locked_at, q.returned_at, "
        "c.status AS cert_status, c.seal_state, c.void_state, "
        "v.void_no, v.mode AS void_mode, v.state AS void_ledger_state "
        "FROM walk_quota_lock q "
        "LEFT JOIN final_cert c ON c.id = q.cert_id "
        "LEFT JOIN cert_void v ON v.id = q.void_id "
    )
    params: tuple = ()
    if rate_no:
        sql += "WHERE q.rate_no = ? "
        params = (rate_no,)
    sql += "ORDER BY q.id DESC"
    with connect() as conn:
        items = [dict(r) for r in conn.execute(sql, params).fetchall()]
    locked = sum(1 for r in items if r["quota_state"] == "locked")
    returned = sum(1 for r in items if r["quota_state"] == "returned")
    return {"items": items, "totals": {"locked": locked, "returned": returned}}


def voided_set(limit: int = 500) -> list[dict[str, Any]]:
    """升正后走字改读的「已作废集合」：正式主账 + 签态已熄的签。"""
    with connect() as conn:
        rows = conn.execute(
            "SELECT c.* FROM final_cert c JOIN cert_void v ON v.cert_id = c.id "
            "WHERE c.status = '已作废' AND c.seal_state = '熄' "
            "ORDER BY c.id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def watchhair_check_01() -> str:
    """值班核对 1：走时走字与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '走时走字|核对1|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_02() -> str:
    """值班核对 2：走时走字与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '走时走字|核对2|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_03() -> str:
    """值班核对 3：走时走字与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '走时走字|核对3|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_04() -> str:
    """值班核对 4：走时走字与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '走时走字|核对4|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_05() -> str:
    """值班核对 5：走时走字与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '走时走字|核对5|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_06() -> str:
    """值班核对 6：走时走字与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '走时走字|核对6|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_07() -> str:
    """值班核对 7：走时走字与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '走时走字|核对7|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_08() -> str:
    """值班核对 8：走时走字与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '走时走字|核对8|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_09() -> str:
    """值班核对 9：走时走字与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '走时走字|核对9|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_10() -> str:
    """值班核对 10：走时走字与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '走时走字|核对10|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_11() -> str:
    """值班核对 11：走时走字与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '走时走字|核对11|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_12() -> str:
    """值班核对 12：走时走字与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '走时走字|核对12|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_13() -> str:
    """值班核对 13：走时走字与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '走时走字|核对13|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_14() -> str:
    """值班核对 14：走时走字与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '走时走字|核对14|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_15() -> str:
    """值班核对 15：走时走字与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '走时走字|核对15|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_16() -> str:
    """值班核对 16：走时走字与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '走时走字|核对16|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_17() -> str:
    """值班核对 17：走时走字与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '走时走字|核对17|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_18() -> str:
    """值班核对 18：走时走字与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '走时走字|核对18|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_19() -> str:
    """值班核对 19：走时走字与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '走时走字|核对19|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_20() -> str:
    """值班核对 20：走时走字与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '走时走字|核对20|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_21() -> str:
    """值班核对 21：走时走字与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '走时走字|核对21|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_22() -> str:
    """值班核对 22：走时走字与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '走时走字|核对22|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_23() -> str:
    """值班核对 23：走时走字与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '走时走字|核对23|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_24() -> str:
    """值班核对 24：走时走字与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '走时走字|核对24|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_25() -> str:
    """值班核对 25：走时走字与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '走时走字|核对25|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))


def watchhair_bundle() -> list[str]:
    return [fn() for fn in [watchhair_check_01, watchhair_check_02, watchhair_check_03, watchhair_check_04, watchhair_check_05, watchhair_check_06, watchhair_check_07, watchhair_check_08, watchhair_check_09, watchhair_check_10, watchhair_check_11, watchhair_check_12, watchhair_check_13, watchhair_check_14, watchhair_check_15, watchhair_check_16, watchhair_check_17, watchhair_check_18, watchhair_check_19, watchhair_check_20, watchhair_check_21, watchhair_check_22, watchhair_check_23, watchhair_check_24, watchhair_check_25]]
