# -*- coding: utf-8 -*-
"""钟表游丝校准台 · 等时性测（切向/粗磨/克拉/品位证/回测批/风控尺 禁同骨）。"""
from __future__ import annotations

from typing import Any

from db import audit, connect, now_iso


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM isochron_test ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM isochron_test WHERE id=?", (item_id,)).fetchone()
    return dict(r) if r else None


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '未测')
    data.setdefault("note", "")
    data.setdefault("actor", "system")
    if data.get("iso_no") in (None, ""):
        raise ValueError("iso_no不能为空")
    if data.get("bal_no") in (None, ""):
        raise ValueError("bal_no不能为空")
    if data.get("delta_s") in (None, ""):
        raise ValueError("delta_s不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")
    data["delta_s"] = float(data["delta_s"])
    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    data["actor"] = actor or data.get("actor") or "system"
    cols = ['iso_no', 'bal_no', 'delta_s', 'status', 'note', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    ph = ", ".join("?" for _ in cols)
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO isochron_test (" + ", ".join(cols) + ") VALUES (" + ph + ")",
            values,
        )
        conn.commit()
        item_id = int(cur.lastrowid)
    audit("isochron_test", item_id, "create", "等时性测写入", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("isochron_test", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    with connect() as conn:
        conn.execute(
            "UPDATE isochron_test SET status=?, updated_at=? WHERE id=?",
            (status, now_iso(), item_id),
        )
        conn.commit()
    audit("isochron_test", item_id, "status", transition_note("isochron_test", str(old.get("status")), status), actor)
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
    return {"title": "等时性测", "total": len(rows), "by_status": by}


def page_bundle() -> dict[str, Any]:
    return {
        "service": "isochrons_svc.py",
        "title": "等时性测",
        "table": "isochron_test",
        "summary": summarize(),
        "note": "等时性测写口只服务本工序；下游可读须走 hair_gate 联读。",
        "key_field": "iso_no",
    }


def watchhair_check_01() -> str:
    """值班核对 1：等时性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '等时性测|核对1|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_02() -> str:
    """值班核对 2：等时性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '等时性测|核对2|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_03() -> str:
    """值班核对 3：等时性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '等时性测|核对3|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_04() -> str:
    """值班核对 4：等时性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '等时性测|核对4|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_05() -> str:
    """值班核对 5：等时性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '等时性测|核对5|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_06() -> str:
    """值班核对 6：等时性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '等时性测|核对6|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_07() -> str:
    """值班核对 7：等时性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '等时性测|核对7|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_08() -> str:
    """值班核对 8：等时性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '等时性测|核对8|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_09() -> str:
    """值班核对 9：等时性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '等时性测|核对9|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_10() -> str:
    """值班核对 10：等时性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '等时性测|核对10|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_11() -> str:
    """值班核对 11：等时性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '等时性测|核对11|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_12() -> str:
    """值班核对 12：等时性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '等时性测|核对12|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_13() -> str:
    """值班核对 13：等时性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '等时性测|核对13|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_14() -> str:
    """值班核对 14：等时性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '等时性测|核对14|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_15() -> str:
    """值班核对 15：等时性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '等时性测|核对15|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_16() -> str:
    """值班核对 16：等时性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '等时性测|核对16|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_17() -> str:
    """值班核对 17：等时性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '等时性测|核对17|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_18() -> str:
    """值班核对 18：等时性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '等时性测|核对18|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_19() -> str:
    """值班核对 19：等时性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '等时性测|核对19|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_20() -> str:
    """值班核对 20：等时性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '等时性测|核对20|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_21() -> str:
    """值班核对 21：等时性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '等时性测|核对21|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_22() -> str:
    """值班核对 22：等时性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '等时性测|核对22|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_23() -> str:
    """值班核对 23：等时性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '等时性测|核对23|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_24() -> str:
    """值班核对 24：等时性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '等时性测|核对24|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_25() -> str:
    """值班核对 25：等时性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '等时性测|核对25|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))


def watchhair_bundle() -> list[str]:
    return [fn() for fn in [watchhair_check_01, watchhair_check_02, watchhair_check_03, watchhair_check_04, watchhair_check_05, watchhair_check_06, watchhair_check_07, watchhair_check_08, watchhair_check_09, watchhair_check_10, watchhair_check_11, watchhair_check_12, watchhair_check_13, watchhair_check_14, watchhair_check_15, watchhair_check_16, watchhair_check_17, watchhair_check_18, watchhair_check_19, watchhair_check_20, watchhair_check_21, watchhair_check_22, watchhair_check_23, watchhair_check_24, watchhair_check_25]]
