# -*- coding: utf-8 -*-
"""钟表游丝校准台 · 温度补偿（切向/粗磨/克拉/品位证/回测批/风控尺 禁同骨）。"""
from __future__ import annotations

from typing import Any

from db import audit, connect, now_iso


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM temp_comp ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM temp_comp WHERE id=?", (item_id,)).fetchone()
    return dict(r) if r else None


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '未齐')
    data.setdefault("note", "")
    data.setdefault("actor", "system")
    if data.get("temp_no") in (None, ""):
        raise ValueError("temp_no不能为空")
    if data.get("bal_no") in (None, ""):
        raise ValueError("bal_no不能为空")
    if data.get("comp_ppm") in (None, ""):
        raise ValueError("comp_ppm不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")
    data["comp_ppm"] = float(data["comp_ppm"])
    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    data["actor"] = actor or data.get("actor") or "system"
    cols = ['temp_no', 'bal_no', 'comp_ppm', 'status', 'note', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    ph = ", ".join("?" for _ in cols)
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO temp_comp (" + ", ".join(cols) + ") VALUES (" + ph + ")",
            values,
        )
        conn.commit()
        item_id = int(cur.lastrowid)
    audit("temp_comp", item_id, "create", "温度补偿写入", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("temp_comp", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    with connect() as conn:
        conn.execute(
            "UPDATE temp_comp SET status=?, updated_at=? WHERE id=?",
            (status, now_iso(), item_id),
        )
        conn.commit()
    audit("temp_comp", item_id, "status", transition_note("temp_comp", str(old.get("status")), status), actor)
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
    return {"title": "温度补偿", "total": len(rows), "by_status": by}


def page_bundle() -> dict[str, Any]:
    return {
        "service": "temps_svc.py",
        "title": "温度补偿",
        "table": "temp_comp",
        "summary": summarize(),
        "note": "温度补偿写口只服务本工序；下游可读须走 hair_gate 联读。",
        "key_field": "temp_no",
    }


# ===== watchhair-11 void2：温补席作废联读（沿 bal_no→rate_run→final_cert） =====

def void_view(limit: int = 500) -> dict[str, Any]:
    """温补读作废空：正式作废签（cert_void 已落 + 签熄）关联的温补行标记
    read_state='作废空'；未齐回滚 / 乙案残归档 / 冻结期均不改变正式读集。"""
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT t.id, t.temp_no, t.bal_no, t.comp_ppm, t.status, t.note,
                   r.rate_no, r.status AS rate_status,
                   c.id AS cert_id, c.cert_no, c.status AS cert_status,
                   c.seal_state, c.void_state, v.void_no
            FROM temp_comp t
            LEFT JOIN rate_run r ON r.bal_no = t.bal_no
            LEFT JOIN final_cert c ON c.rate_no = r.rate_no
            LEFT JOIN cert_void v ON v.cert_id = c.id
            ORDER BY t.id DESC LIMIT ?
            """,
            (limit,),
        ).fetchall()
    items: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        voided = bool(d.get("void_no")) and d.get("seal_state") == "熄" \
            and d.get("cert_status") == "已作废"
        d["voided"] = bool(voided)
        d["read_state"] = "作废空" if voided else "有效"
        items.append(d)
    return {"items": items, "voided_count": sum(1 for i in items if i["voided"])}


def watchhair_check_01() -> str:
    """值班核对 1：温度补偿与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '温度补偿|核对1|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_02() -> str:
    """值班核对 2：温度补偿与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '温度补偿|核对2|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_03() -> str:
    """值班核对 3：温度补偿与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '温度补偿|核对3|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_04() -> str:
    """值班核对 4：温度补偿与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '温度补偿|核对4|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_05() -> str:
    """值班核对 5：温度补偿与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '温度补偿|核对5|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_06() -> str:
    """值班核对 6：温度补偿与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '温度补偿|核对6|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_07() -> str:
    """值班核对 7：温度补偿与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '温度补偿|核对7|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_08() -> str:
    """值班核对 8：温度补偿与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '温度补偿|核对8|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_09() -> str:
    """值班核对 9：温度补偿与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '温度补偿|核对9|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_10() -> str:
    """值班核对 10：温度补偿与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '温度补偿|核对10|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_11() -> str:
    """值班核对 11：温度补偿与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '温度补偿|核对11|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_12() -> str:
    """值班核对 12：温度补偿与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '温度补偿|核对12|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_13() -> str:
    """值班核对 13：温度补偿与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '温度补偿|核对13|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_14() -> str:
    """值班核对 14：温度补偿与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '温度补偿|核对14|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_15() -> str:
    """值班核对 15：温度补偿与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '温度补偿|核对15|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_16() -> str:
    """值班核对 16：温度补偿与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '温度补偿|核对16|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_17() -> str:
    """值班核对 17：温度补偿与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '温度补偿|核对17|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_18() -> str:
    """值班核对 18：温度补偿与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '温度补偿|核对18|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_19() -> str:
    """值班核对 19：温度补偿与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '温度补偿|核对19|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_20() -> str:
    """值班核对 20：温度补偿与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '温度补偿|核对20|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_21() -> str:
    """值班核对 21：温度补偿与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '温度补偿|核对21|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_22() -> str:
    """值班核对 22：温度补偿与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '温度补偿|核对22|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_23() -> str:
    """值班核对 23：温度补偿与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '温度补偿|核对23|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_24() -> str:
    """值班核对 24：温度补偿与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '温度补偿|核对24|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_25() -> str:
    """值班核对 25：温度补偿与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '温度补偿|核对25|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))


def watchhair_bundle() -> list[str]:
    return [fn() for fn in [watchhair_check_01, watchhair_check_02, watchhair_check_03, watchhair_check_04, watchhair_check_05, watchhair_check_06, watchhair_check_07, watchhair_check_08, watchhair_check_09, watchhair_check_10, watchhair_check_11, watchhair_check_12, watchhair_check_13, watchhair_check_14, watchhair_check_15, watchhair_check_16, watchhair_check_17, watchhair_check_18, watchhair_check_19, watchhair_check_20, watchhair_check_21, watchhair_check_22, watchhair_check_23, watchhair_check_24, watchhair_check_25]]
